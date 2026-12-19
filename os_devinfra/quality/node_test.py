"""Built-in Node JUnit execution and fail-closed, file-attributed evidence."""

from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path, PurePosixPath

from .contracts import ProviderBatch, ProviderOutcome
from .identity import ContractError

NODE_TEST_PROVIDER = "node_test"
# JUnit itself predates this; file attribution arrived in Node 24.11.1.
NODE_MINIMUM = (24, 11, 1)


def node_environment() -> dict[str, str]:
    environment = os.environ.copy()
    # Inherited preloads/test flags may change the command that is attested.
    for key in tuple(environment):
        if key.upper() in {"NODE_OPTIONS", "NODE_TEST_CONTEXT"}:
            del environment[key]
    return environment


def resolve_node_runtime() -> tuple[str, str]:
    found = shutil.which("node")
    if not found:
        raise ContractError("Node environment error: executable missing; use os_organism/setup.ps1")
    path = str(Path(found).resolve())
    try:
        result = subprocess.run(
            (path, "--version"), capture_output=True, text=True,
            encoding="utf-8", check=False, timeout=15, env=node_environment(),
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise ContractError(f"Node environment error: version probe failed: {error}") from error
    version = result.stdout.strip()
    match = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", version)
    if result.returncode != 0 or not match or tuple(map(int, match.groups())) < NODE_MINIMUM:
        raise ContractError(
            f"Node environment error: need >=24.11.1 for JUnit file attribution; got {version!r}"
        )
    return path, version


def node_selectors(batch: ProviderBatch, lane_root: Path) -> tuple[str, ...]:
    selectors = set()
    root = lane_root.resolve()
    for member in batch.members:
        prefix, separator, selector = member.member_id.partition(":")
        parts = PurePosixPath(selector)
        if (
            prefix != NODE_TEST_PROVIDER or not separator or not selector
            or "\\" in selector or ":" in selector or parts.is_absolute()
            or any(part in {"", ".", ".."} for part in selector.split("/"))
            or any(char in selector for char in "*?[]\x00")
            or parts.suffix not in {".js", ".cjs", ".mjs"}
        ):
            raise ContractError(f"invalid repo-relative Node test-file member: {member.member_id!r}")
        target = (root / selector).resolve()
        if not target.is_relative_to(root) or not target.is_file():
            raise ContractError(f"Node test-file member missing or escapes lane: {selector}")
        selectors.add(selector)
    if not selectors:
        raise ContractError("Node batch has no test-file members")
    return tuple(sorted(selectors))


def run_node(argv: tuple[str, ...], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
        check=False, env=node_environment(),
    )


def parse_node_results(output: str, lane_root: Path) -> dict[str, list[str]]:
    """Accept only the built-in JUnit shape; never count file-level smoke as a test."""
    if not isinstance(output, str) or not output.strip() or "<!" in re.sub(r"<!--.*?-->", "", output, flags=re.S):
        raise ContractError("Node result is empty or malformed")
    try:
        root = ET.fromstring(output)
    except ET.ParseError as error:
        raise ContractError(f"Node result is malformed XML: {error}") from error
    if root.tag != "testsuites" or root.attrib:
        raise ContractError("unknown Node result root")
    records: dict[str, list[str]] = {}

    def visit(element: ET.Element, suite_name: str | None = None) -> None:
        if element.tag in {"testsuites", "testsuite"}:
            allowed = {"name", "time", "disabled", "errors", "tests", "failures", "skipped", "timestamp", "hostname"}
            if set(element.attrib) - allowed:
                raise ContractError("unknown Node suite attributes")
            if element.text and element.text.strip():
                raise ContractError("malformed Node suite text")
            if element.tag == "testsuite":
                required = {"name", "time", "disabled", "errors", "tests", "failures", "skipped"}
                if not required <= set(element.attrib) or not element.get("name"):
                    raise ContractError("malformed Node suite attributes")
                suite_name = element.attrib["name"]
                for field in ("disabled", "errors", "tests", "failures", "skipped"):
                    if not re.fullmatch(r"[0-9]+", element.attrib[field]):
                        raise ContractError("malformed Node suite counts")
                try:
                    duration = float(element.attrib["time"])
                except ValueError as error:
                    raise ContractError("malformed Node suite duration") from error
                if not math.isfinite(duration) or duration < 0:
                    raise ContractError("malformed Node suite duration")
                if int(element.attrib["errors"]) or int(element.attrib["disabled"]):
                    raise ContractError("Node suite contains errors or disabled tests")
                if int(element.attrib["failures"]) and not any(child.tag == "failure" for child in element.iter()):
                    raise ContractError("Node suite failure lacks structured testcase failure")
            for child in element:
                visit(child, suite_name)
                if child.tail and child.tail.strip():
                    raise ContractError("malformed Node result text")
            return
        if element.tag != "testcase":
            raise ContractError(f"unknown Node result element: {element.tag}")
        required = {"name", "time", "classname", "file"}
        if not required <= set(element.attrib) or set(element.attrib) - required - {"failure"}:
            raise ContractError("malformed Node testcase attributes or missing file attribution")
        if element.get("classname") not in {"test", suite_name} or not element.get("name"):
            raise ContractError("unknown Node testcase kind")
        try:
            seconds = float(element.attrib["time"])
            file = Path(element.attrib["file"])
            if not file.is_absolute():
                file = lane_root / file
            relative = file.resolve().relative_to(lane_root.resolve()).as_posix()
        except (ValueError, OSError) as error:
            raise ContractError("malformed Node testcase time/file") from error
        if not math.isfinite(seconds) or seconds < 0:
            raise ContractError("malformed Node testcase duration")
        statuses = list(element)
        if len(statuses) > 1 or (element.text and element.text.strip()):
            raise ContractError("malformed Node testcase result")
        outcome = "PASS"
        if statuses:
            status = statuses[0]
            if len(status) or set(status.attrib) != {"type", "message"} or (status.tail and status.tail.strip()):
                raise ContractError("malformed Node testcase status")
            if status.tag == "skipped" and status.get("type") in {"skipped", "todo"}:
                outcome = "SKIP"
            elif status.tag == "failure" and status.get("type") in {
                "testCodeFailure", "subtestsFailed", "cancelledByParent",
                "testTimeoutFailure", "hookFailed", "testAborted",
                "parentAlreadyFinished", "unhandledRejection", "uncaughtException",
                "testPromisePending",
            }:
                outcome = "FAIL"
            else:
                raise ContractError("unknown Node testcase status")
        # The `<failure>` child decides FAIL. Node before v26.15.1 also marks the
        # testcase with a `failure` attribute, which v26.15.1 omits; an attribute
        # on a testcase whose status is not a failure stays inconsistent.
        if "failure" in element.attrib and outcome != "FAIL":
            raise ContractError("inconsistent Node testcase failure")
        # Node emits a synthetic PASS for a file containing no tests. Its name
        # is the file path; it cannot prove that a node:test test ran.
        name = element.attrib["name"].replace("\\", "/")
        synthetic = name in {relative, file.resolve().as_posix()}
        if synthetic:
            if outcome == "FAIL":
                raise ContractError(f"Node environment/file execution failure: {relative}")
            records.setdefault(relative, [])
        else:
            records.setdefault(relative, []).append(outcome)

    visit(root)
    if not records or not any(records.values()):
        raise ContractError("Node result contains no reported tests")
    return records


def node_result(completed: object, batch: ProviderBatch, lane_root: Path) -> tuple[ProviderOutcome, str]:
    code = getattr(completed, "returncode", None)
    if type(code) is not int:
        return ProviderOutcome.EXECUTION_ERROR, "Node environment error: missing integer exit code"
    try:
        records = parse_node_results(getattr(completed, "stdout", None), lane_root)
        for selector in node_selectors(batch, lane_root):
            if selector not in records or not records[selector]:
                raise ContractError(f"Node member missing or reported no tests: {selector}")
            if all(status == "SKIP" for status in records[selector]):
                raise ContractError(f"Node member reported only SKIP: {selector}")
    except ContractError as error:
        return ProviderOutcome.EXECUTION_ERROR, str(error) + "; rc=" + str(code)
    counts = Counter(status for statuses in records.values() for status in statuses)
    detail = f"Node tests: PASS={counts['PASS']} FAIL={counts['FAIL']} SKIP={counts['SKIP']}; rc={code}"
    if counts["FAIL"]:
        return ProviderOutcome.FAIL, detail + "; structured test failure"
    if code != 0:
        return ProviderOutcome.EXECUTION_ERROR, detail + "; environment/process failure"
    return ProviderOutcome.PASS, detail
