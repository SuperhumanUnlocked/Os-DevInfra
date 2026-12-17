"""Bind pytest-family batch members to one invocation's reported node ids.

The pytest plugin is loaded by its full tool-package name with product root first
and tool root second on PYTHONPATH.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from .catalog import FULL_PYTEST_PROVIDER, PYTEST_PROVIDER
from .catalog_devinfra import ELEVATED_PYTEST_PROVIDER, OWNERSHIP_EXEMPT_REASONS, OWNERSHIP_INVENTORY
from .contracts import (
    EvidencePlan, ExecutionContext, GateLevel, PlanLifecycle, PrivilegeLevel, ProviderBatch, ProviderOutcome,
)
from .os_node_trace import (
    OUTCOMES,
    PASSED,
    PLUGIN_MODULE,
    PROGRESS_SCHEMA,
    SKIPPED,
    TRACE_OPTION,
    TRACE_SCHEMA,
    progress_path,
)
from .identity import ContractError
from .temp_root import resolve_temp_root, t3_run_token
from .worlds import WORLD_MEMBER_PREFIXES, WORLD_PROVIDERS

TOOL_ROOT = Path(__file__).resolve().parents[2]
PYTEST_FAMILY_PROVIDERS = frozenset({
    PYTEST_PROVIDER, ELEVATED_PYTEST_PROVIDER, FULL_PYTEST_PROVIDER,
    # BL-147 AP-1b: a dependency world runs pytest too, under its own interpreter.
    *WORLD_PROVIDERS,
})
_ELEVATED_PREFIX = "pytest-elevated:"
_PYTEST_PREFIX = "pytest:"
#: Every member-id prefix that names a pytest selector. Each carries its colon,
#: so no prefix is a prefix of another and the order is immaterial.
_PYTEST_FAMILY_PREFIXES: tuple[str, ...] = (
    _PYTEST_PREFIX, _ELEVATED_PREFIX,
    *(f"{prefix}:" for prefix in WORLD_MEMBER_PREFIXES.values()),
)


#: BL-147 AP-4 WO-4-D (PL R3). A batch's FAIL/ERROR traces are RETAINED_ON_FAIL:
#: the newest this many per lane key survive for diagnosis, and the next run of
#: that lane key prunes the rest (`prepare_node_trace`). Three, the gate-timing
#: window: enough to compare a failure with the two runs before it.
RETAINED_FAIL_TRACES = 3
NODE_TRACE_ROOT = "gepetto-node-trace"
#: BL-206 AP-A3 (WO-206-A3b3). The T3 root: a T3 batch's basetemp and its node
#: trace group, both named by the bound run. T1/T2 traces never lie here, and T3
#: traces never in `NODE_TRACE_ROOT`: the plan's lifecycle decides, not a lane id.
T3_TEMP_ROOT = "gepetto-t3"
_LANE_ID = re.compile(r"[A-Za-z0-9_.-]+")


def lane_key(context: ExecutionContext) -> str:
    """`lane-<id>[-elevated]`: the per-lane, per-privilege subtree of a shared
    temp root (BL-147 AP-4 WO-4-D, PL R4). Lane- and privilege-separated for the
    reason `lane-exec` separates its basetemps: a concurrent gate on another lane
    writes into its own subtree, which this lane's bracket excludes by rule, and
    an elevated run never leaves a file a standard run must prune.
    """
    if not _LANE_ID.fullmatch(context.lane_id) or context.lane_id in (".", ".."):
        raise ContractError(f"lane id {context.lane_id!r} cannot key a temp subtree")
    elevated = context.privilege is PrivilegeLevel.ELEVATED
    return f"lane-{context.lane_id}" + ("-elevated" if elevated else "")


def is_t3_plan(plan: EvidencePlan) -> bool:
    """A T3 (INTEGRATION) plan: its paths are run-specific, under `T3_TEMP_ROOT`."""
    return plan.lifecycle is PlanLifecycle.INTEGRATION


def t3_artifact_name(batch: ProviderBatch) -> str:
    """`<run16>-<batch token>`: the bound T3 run's name for one batch (BL-206 AP-A3).

    Refused without a bound run (`temp_root.pinned_t3_run`): no plan-only name.
    """
    token = batch.id.partition(":")[2]
    if not token:
        raise ContractError(f"provider batch {batch.id!r} has no deterministic identity token")
    return f"{t3_run_token()}-{token}"


def node_trace_path(plan: EvidencePlan, batch: ProviderBatch) -> Path:
    """External trace path.

    T1/T2: `gepetto-node-trace/<lane key>/<plan16>-<token>.nodeids`, from plan
    digest, batch identity and lane. T3: `gepetto-t3/<lane key>/<run16>-<token>
    .nodeids`, beside the batch's basetemp and named by the bound run, so no two
    T3 runs share a trace (BL-206 AP-A3). The elevated shell receives the run id
    on its command line; nothing else is transcribed across shells.
    """
    if is_t3_plan(plan):
        return (resolve_temp_root() / T3_TEMP_ROOT / lane_key(batch.required_context)
                / f"{t3_artifact_name(batch)}.nodeids")
    token = batch.id.partition(":")[2]
    if not token:
        raise ContractError(f"provider batch {batch.id!r} has no deterministic identity token")
    return (
        resolve_temp_root()
        / NODE_TRACE_ROOT
        / lane_key(batch.required_context)
        / f"{plan.plan_digest[-16:]}-{token}.nodeids"
    )


def _trace_group(path: Path) -> str | None:
    """The `<x>.nodeids` a trace file or companion belongs to."""
    name = path.name
    if name.endswith(".nodeids"):
        return name
    head, marker, _tail = name.partition(".nodeids.")
    return head + ".nodeids" if marker else None


def prune_retained_traces(directory: Path, keep: int = RETAINED_FAIL_TRACES,
                          current: str | None = None) -> tuple[Path, ...]:
    """Keep the newest `keep` trace groups in one lane subtree; remove the rest.

    Producer-owned and exact: only files that belong to a `<x>.nodeids` group are
    touched, anything else in the subtree is left for its owner. A file this
    privilege cannot remove is left, never an error -- retention is bounded by
    the next run that can, not enforced by failing a gate.
    """
    if not directory.is_dir():
        return ()
    groups: dict[str, list[Path]] = {}
    for path in directory.iterdir():
        group = _trace_group(path)
        if group is not None and group != current and path.is_file():
            groups.setdefault(group, []).append(path)

    def newest(group: str) -> float:
        return max(item.stat().st_mtime for item in groups[group])

    removed = []
    for group in sorted(groups, key=newest, reverse=True)[max(keep, 0):]:
        for path in groups[group]:
            try:
                path.unlink()
                removed.append(path)
            except OSError:
                pass
    return tuple(removed)


def trace_plugin_argv(plan: EvidencePlan, batch: ProviderBatch) -> tuple[str, ...]:
    """Explicit plugin load + trace path, placed immediately after ``-m pytest``."""
    return (
        "-p", PLUGIN_MODULE,
        f"{TRACE_OPTION}={node_trace_path(plan, batch)}",
    )


def prepare_node_trace(plan: EvidencePlan, batch: ProviderBatch) -> Path | None:
    """Drop a stale trace so a previous PASS cannot cover this invocation.

    The progress file and the workers' collected markers are cleared for the
    same reason the trace is: a previous run's completed 100% left in place
    would be read as this invocation's, and a stale denominator is a worse
    display than none at all.
    """
    if batch.provider not in PYTEST_FAMILY_PROVIDERS:
        return None
    path = node_trace_path(plan, batch)
    path.parent.mkdir(parents=True, exist_ok=True)
    # RETAINED_ON_FAIL (WO-4-D): this run is the next same-lane run, so it bounds
    # what earlier FAIL/ERROR runs left before adding its own. Not at T3: a T3
    # trace is its run's alone, and the run's terminal cleanup removes it
    # (BL-206 AP-A3, t3_cleanup).
    if not is_t3_plan(plan):
        prune_retained_traces(path.parent, current=path.name)
    if path.is_file():
        path.unlink()
    for shard in path.parent.glob(path.name + ".shard.*"):
        shard.unlink()
    progress = progress_path(path)
    if progress.is_file():
        progress.unlink()
    for marker in path.parent.glob(path.name + ".collected.*"):
        marker.unlink()
    return path


def _trace_stamp(path: Path) -> tuple[int, int, str]:
    info = path.lstat()
    if path.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ContractError(f"trace retirement refuses a reparse point: {path}")
    return info.st_ino, info.st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest()


def trace_retirement_candidates(plan: EvidencePlan, batch: ProviderBatch, *, catalog=None
                                ) -> tuple[tuple[Path, tuple[int, int, str]], ...]:
    """Snapshot only validated invocation files after all in-process consumers."""
    if batch.provider not in PYTEST_FAMILY_PROVIDERS:
        return ()
    path = node_trace_path(plan, batch)
    if path.parent.resolve() != path.parent.absolute():
        raise ContractError(f"trace retirement refuses a redirected parent: {path.parent}")
    require_bound_member_coverage(plan, batch, catalog=catalog)
    paths = [path, progress_path(path), *path.parent.glob(path.name + ".shard.*"),
             *path.parent.glob(path.name + ".collected.*")]
    return tuple((item, _trace_stamp(item)) for item in paths if item.exists())


def retire_node_trace(candidates: tuple[tuple[Path, tuple[int, int, str]], ...]) -> None:
    """Called only after durable PASS publication; changed files remain untouched."""
    for path, stamp in candidates:
        if _trace_stamp(path) != stamp:
            raise ContractError(f"trace changed before retirement: {path}")
    for path, _stamp in candidates:
        path.unlink()


def trace_path_from_argv(argv: Sequence[str]) -> Path | None:
    prefix = TRACE_OPTION + "="
    for item in argv:
        if item.startswith(prefix):
            return Path(item[len(prefix):])
    return None


def member_selector(member_id: str) -> str:
    """Strip the provider prefix (plain, elevated, or a dependency world's)."""
    prefix = next((p for p in _PYTEST_FAMILY_PREFIXES if member_id.startswith(p)), None)
    if prefix is None:
        raise ContractError(
            f"member {member_id!r} is not a pytest-family selector"
        )
    selector = member_id[len(prefix):]
    if not selector:
        raise ContractError(f"member {member_id!r} has an empty selector")
    return selector.replace("\\", "/")


def selector_matches_nodeid(selector: str, nodeid: str) -> bool:
    """Whether a catalog selector picks up one reported node id.

    The four shapes a member may take -- a directory, a file, a ``file::Class``,
    and a ``file::[Class::]test`` with or without a parametrise suffix -- and
    nothing looser: the separator is always required, so ``TestX`` cannot
    swallow ``TestXY`` and ``os_organism/E3/tests`` cannot swallow
    ``os_organism/E3/testsuite``.
    """
    node = nodeid.replace("\\", "/")
    target = selector.replace("\\", "/")
    return (
        node == target
        or node.startswith(target + "::")
        or node.startswith(target + "[")
        or node.startswith(target + "/")
    )


def member_selectors(batch: ProviderBatch) -> tuple[str, ...]:
    return tuple(
        member_selector(item.member_id)
        for item in batch.members
        if item.member_id.startswith(_PYTEST_FAMILY_PREFIXES)
    )


def write_node_trace(
    path: Path,
    nodeids: Sequence[str],
    outcome: str = PASSED,
    *,
    seconds: float = 0.0,
    workers: int = 0,
    wall: float = 0.0,
    unrun: Sequence[str] = (),
    deselected: Mapping[str, Sequence[str]] | None = None,
) -> None:
    """Write a v4 trace giving every listed node the same outcome and duration.

    The uniform outcome is what a mocked run wants; a real run writes per-node
    outcomes and durations from the plugin instead. The duration defaults to
    zero because a mocked run measured nothing, and a fabricated number would
    enter the timing store indistinguishable from one that was observed. A
    mocked run also saw nothing it did not report, unless the caller says so.
    """
    if outcome not in OUTCOMES:
        raise ContractError(f"pytest node trace outcome {outcome!r} is not declarable")
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(
        {
            "deselected": {key: sorted(set(value)) for key, value in (deselected or {}).items()},
            "nodes": {
                nodeid: {"outcome": outcome, "seconds": float(seconds)}
                for nodeid in sorted(set(nodeids))
            },
            "schema": TRACE_SCHEMA,
            "session": {"wall": float(wall), "workers": int(workers)},
            "unrun": sorted(set(unrun)),
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        temporary.write_bytes(payload)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def write_covering_trace_from_argv(argv: Sequence[str], batch: ProviderBatch) -> None:
    """Test/fixture helper: write selectors as node ids for a mocked PASS run."""
    path = trace_path_from_argv(argv)
    if path is None:
        return
    write_node_trace(path, member_selectors(batch))


class NodeRecord(NamedTuple):
    """One reported node: what it did, and how long it took doing it."""

    outcome: str
    seconds: float


class TraceSession(NamedTuple):
    """Invocation-level facts. ``workers`` is 0 when the run was serial.

    R18: both numbers are RECORDED and neither is judged here. A batch that
    declared itself parallel and ran with one worker is a slow batch, not an
    invalid one, and no coverage decision reads these fields.
    """

    workers: int
    wall: float


class NodeTrace(NamedTuple):
    session: TraceSession
    nodes: dict[str, NodeRecord]
    #: E4. Collected and never reported; and removed by a filter, with markers.
    unrun: tuple[str, ...] = ()
    deselected: Mapping[str, tuple[str, ...]] = {}


def _finite(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")) or number < 0.0:
        return None
    return number


def load_node_trace(path: Path) -> NodeTrace:
    """The invocation's whole trace: session facts and one record per node.

    Fail-closed on every shape that is not exactly v4. An older file is
    malformed here for the reason each version refused its predecessor: it
    lacks a fact the readers rely on -- a v3 file cannot say which collected or
    deselected tests never ran, and admitting one would read as "none".
    """
    if not path.is_file():
        raise ContractError(f"pytest node trace is missing: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ContractError(f"pytest node trace is unreadable: {error}") from error
    if not isinstance(raw, dict) or raw.get("schema") != TRACE_SCHEMA:
        raise ContractError("pytest node trace is malformed")

    session = raw.get("session")
    workers = session.get("workers") if isinstance(session, dict) else None
    wall = _finite(session.get("wall")) if isinstance(session, dict) else None
    if (
        not isinstance(session, dict)
        or set(session) != {"wall", "workers"}
        or isinstance(workers, bool)
        or not isinstance(workers, int)
        or workers < 0
        or wall is None
    ):
        raise ContractError("pytest node trace session is malformed")

    nodes = raw.get("nodes")
    if not isinstance(nodes, dict):
        raise ContractError("pytest node trace nodes are malformed")
    records: dict[str, NodeRecord] = {}
    for key, value in nodes.items():
        seconds = _finite(value.get("seconds")) if isinstance(value, dict) else None
        if (
            not (isinstance(key, str) and key)
            or not isinstance(value, dict)
            or set(value) != {"outcome", "seconds"}
            or value["outcome"] not in OUTCOMES
            or seconds is None
        ):
            raise ContractError("pytest node trace nodes are malformed")
        records[key] = NodeRecord(value["outcome"], seconds)

    unrun = raw.get("unrun")
    deselected = raw.get("deselected")
    if (
        not isinstance(unrun, list)
        or not all(isinstance(item, str) and item for item in unrun)
        or not isinstance(deselected, dict)
        or not all(
            isinstance(key, str) and key and isinstance(value, list)
            and all(isinstance(marker, str) and marker for marker in value)
            for key, value in deselected.items()
        )
    ):
        raise ContractError("pytest node trace collection is malformed")
    return NodeTrace(
        TraceSession(workers, wall), records, tuple(unrun),
        {key: tuple(value) for key, value in deselected.items()},
    )


def load_reported_nodes(path: Path) -> dict[str, str]:
    """The invocation's reported nodes, each mapped to its outcome.

    A projection of the v3 trace, kept because it is what the coverage refusal
    consumes -- that rule is about whether a member ran, never about how long.
    """
    return {
        nodeid: record.outcome
        for nodeid, record in load_node_trace(path).nodes.items()
    }


def load_reported_durations(path: Path) -> dict[str, float]:
    """Seconds per node, keyed by the EXACT reported node id.

    The same string `selector_matches_nodeid` consumes, so a caller folding
    these into members and families uses one identity throughout and never
    reconciles two producers' spellings of one node.
    """
    return {
        nodeid: record.seconds
        for nodeid, record in load_node_trace(path).nodes.items()
    }


def load_reported_nodeids(path: Path) -> tuple[str, ...]:
    return tuple(sorted(load_node_trace(path).nodes))


def load_trace_progress(path: Path) -> tuple[int, int, float]:
    """Live ``(reported, collected, elapsed)`` for a running invocation.

    Best-effort by design and never raising: it is read while a child process is
    writing it, and a display that could refuse a run would be worse than no
    display. ``(0, 0, 0.0)`` means "nothing to show yet".
    """
    try:
        raw = json.loads(progress_path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return (0, 0, 0.0)
    if not isinstance(raw, dict) or raw.get("schema") != PROGRESS_SCHEMA:
        return (0, 0, 0.0)
    reported = raw.get("reported")
    collected = raw.get("collected")
    elapsed = _finite(raw.get("elapsed"))
    if not isinstance(reported, int) or not isinstance(collected, int):
        return (0, 0, 0.0)
    return (max(0, reported), max(0, collected), elapsed or 0.0)


class LiveProgress(NamedTuple):
    """What the live line may say about a running invocation (BL-147 AP-5, R2).

    `completed` counts call/teardown reports, never setup; `in_flight` names the
    oldest nodes still running with their wall-clock start (epoch seconds);
    `first_report_epoch` is None until the first node reported, which is how a
    reader tells collection from execution.
    """

    reported: int
    completed: int
    collected: int
    in_flight: tuple[tuple[str, float], ...]
    in_flight_count: int
    first_report_epoch: float | None


def load_live_progress(path: Path) -> LiveProgress | None:
    """The v2 progress file, or None. Best-effort and never raising, like
    `load_trace_progress`: it is read while the child is writing it."""
    try:
        raw = json.loads(progress_path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict) or raw.get("schema") != PROGRESS_SCHEMA:
        return None
    counts = [raw.get(key) for key in ("reported", "completed", "collected", "in_flight_count")]
    if not all(isinstance(item, int) and not isinstance(item, bool) for item in counts):
        return None
    flight: list[tuple[str, float]] = []
    for item in raw.get("in_flight") or []:
        if (isinstance(item, list) and len(item) == 2 and isinstance(item[0], str)
                and _finite(item[1]) is not None):
            flight.append((item[0], float(item[1])))
    first = raw.get("first_report_epoch")
    return LiveProgress(
        max(0, counts[0]), max(0, counts[1]), max(0, counts[2]), tuple(flight),
        max(0, counts[3]), float(first) if _finite(first) is not None else None,
    )


def _path_index(nodeids) -> dict[str, list[str]]:
    """Node ids grouped by file path, so a selector scans its own files only."""
    index: dict[str, list[str]] = {}
    for node in nodeids:
        index.setdefault(node.replace("\\", "/").partition("::")[0], []).append(node)
    return index


def _selected(selector: str, index: Mapping[str, list[str]]) -> list[str]:
    """What `selector_matches_nodeid` picks up, read through the path index."""
    path = selector.replace("\\", "/").partition("::")[0]
    files = [path] if path in index else []
    files += [item for item in index if item.startswith(path + "/")]
    return [node for item in files for node in index[item] if selector_matches_nodeid(selector, node)]


def _declared_markers(catalog, reference) -> frozenset[str]:
    if catalog is None:
        return frozenset()
    source = getattr(catalog, "source", catalog)
    member = next((item for item in source.family(reference.family_id).members
                   if item.id == reference.member_id), None)
    return frozenset(member.deselected_markers) if member is not None else frozenset()


def member_coverage_refusals(trace: NodeTrace, batch: ProviderBatch, *, catalog=None, plan=None) -> list[str]:
    """Every reason a bound member's evidence is not what it claims (E4).

    Per bound member, over the nodes its selector picks up in this invocation:

    - NOT RUN: nothing reported. A deleted, renamed or wholly filtered test.
    - ALL SKIPPED (BL-138): every reported node skipped, so nothing executed and
      pytest still exits 0.
    - PARTIAL RUN: a node pytest collected for the member never reported -- the
      session stopped early or lost a worker, and the receipt would credit the
      tests that never ran.
    - SILENT DESELECTION: a filter (`-m`, `--deselect`) removed a node of the
      member, and nobody declared it: not the plan (`batch.deselected_selectors`),
      not the catalog (a `full_pytest_exclusion` carve-out), not the member (a
      marker it lists in `deselected_markers`). This is the live/process case:
      part of a member dropped while the receipt credits all of it.

    A runtime skip inside a member that also ran stays admitted, deliberately:
    it is reported with its outcome, so it is not silent, and the host skips a
    real T3 carries (symlink privilege, POSIX-only branches) would otherwise
    refuse a green gate for the wrong reason.
    """
    reported = {nodeid: record.outcome for nodeid, record in trace.nodes.items()}
    reported_index = _path_index(reported)
    unrun_index = _path_index(trace.unrun)
    deselected_index = _path_index(trace.deselected)
    admitted_out = tuple(batch.deselected_selectors) + (tuple(
        item.physical for item in catalog.repository_selectors if item.kind == "full_pytest_exclusion"
    ) if catalog is not None else ())
    found: dict[str, list[str]] = {"none": [], "skipped": [], "partial": [], "deselected": []}
    development = (plan is not None and plan.lifecycle is PlanLifecycle.DEVELOPMENT
                   and plan.requested_gate in (GateLevel.T1, GateLevel.T2))
    for reference in batch.members:
        selectors=(member_selector(reference.member_id),)
        if catalog is not None:
            from .repository_policy import DEVINFRA
            declaration=catalog.declaration(reference.family_id,'member',reference.member_id)
            if not declaration.product_selectors: raise ContractError('SELF_TEST_NOT_PRODUCT_EVIDENCE')
            selectors=tuple(('devinfra/' if declaration.world==DEVINFRA else '')+item for item in declaration.product_selectors)
        # tier_b is gate-exclusive, never a general license to drop evidence.
        declared = _declared_markers(catalog, reference) - {"tier_b"}
        for selector in selectors:
            label=reference.member_id+(f' -> {selector}' if len(selectors)>1 else '')
            nodes = _selected(selector, reported_index)
            if not nodes:
                found["none"].append(label)
            elif all(reported[node] == SKIPPED for node in nodes):
                found["skipped"].append(label)
            unrun = _selected(selector, unrun_index)
            if unrun:
                found["partial"].append(f"{label} ({len(unrun)} unrun, e.g. {unrun[0]})")
            silent = [
                node for node in _selected(selector, deselected_index)
                if not declared & set(trace.deselected[node])
                and not (development and "tier_b" in trace.deselected[node])
                and not any(selector_matches_nodeid(item, node) for item in admitted_out)
            ]
            if silent:
                found["deselected"].append(f"{label} ({len(silent)} deselected, e.g. {silent[0]})")
    if development and catalog is not None:
        # A broad B-only declaration overlapping observed A execution is
        # inconsistent; it cannot be used to hide that A evidence in a mixed
        # selector. Unbound B declarations never license other deselection.
        from .repository_policy import DEVINFRA
        for family_id in plan.family_ids:
            for member in catalog.family(family_id).members:
                if not member.required or "tier_b" not in member.deselected_markers:
                    continue
                declaration = catalog.declaration(family_id, 'member', member.id)
                for selector in declaration.product_selectors:
                    address = ('devinfra/' if declaration.world == DEVINFRA else '') + selector
                    observed = _selected(address, reported_index)
                    inconsistent = [node for node in _selected(address, deselected_index)
                                    if "tier_b" not in trace.deselected[node]]
                    if observed or inconsistent:
                        found["deselected"].append(f"TIER_B_DECLARATION_INCONSISTENT: {member.id}")
    messages = {
        "none": "bound pytest-family members reported no pytest node: ",
        "skipped": "bound pytest-family members reported only SKIPPED pytest nodes and "
                   "cannot satisfy their Family: ",
        "partial": "MEMBER_PARTIALLY_RUN: bound pytest-family members have collected "
                   "nodes that never reported: ",
        "deselected": "MEMBER_SILENTLY_DESELECTED: bound pytest-family members lost nodes "
                      "to an undeclared deselection: ",
    }
    return [messages[kind] + ", ".join(labels) for kind, labels in found.items() if labels]


def require_bound_member_coverage(plan: EvidencePlan, batch: ProviderBatch, *, catalog=None) -> None:
    """Refuse PASS unless every bound member's declared tests really ran.

    A member satisfies its Family only by really running -- all of it. The
    refusals are `member_coverage_refusals`; this binds them to the
    invocation's own trace.
    """
    if batch.provider not in PYTEST_FAMILY_PROVIDERS:
        return
    refusals = member_coverage_refusals(
        load_node_trace(node_trace_path(plan, batch)), batch, catalog=catalog, plan=plan,
    )
    if refusals:
        raise ContractError("; ".join(refusals))


OWNERSHIP_INVENTORY_SCHEMA = "gepetto-ownership-inventory-v1"


def validate_ownership_inventory(inventory: Mapping[str, Any]) -> set[str]:
    """The inventory's own discipline; returns every declared node id.

    An `exempt` group must name a reason from the fixed catalog set
    (`OWNERSHIP_EXEMPT_REASONS`), so a new exemption cannot be invented by editing
    data alone. Every node sits under the prefix of the group it is filed in, an
    `unregistered` group is never empty and never files an exemptible node, no
    node is listed twice, and the recorded counts are recomputed from the entries:
    a hand edit that touches one and not the other is refused.
    """
    if not isinstance(inventory, Mapping):
        raise ContractError("OWNERSHIP_INVENTORY_INVALID: not an object")
    if inventory.get("schema") != OWNERSHIP_INVENTORY_SCHEMA:
        raise ContractError(f"OWNERSHIP_INVENTORY_INVALID: schema {inventory.get('schema')!r}")
    declared: set[str] = set()
    sizes = {}
    for section in ("exempt", "unregistered"):
        groups = inventory.get(section, {})
        if not isinstance(groups, Mapping) or not all(
            isinstance(nodes, list) and all(isinstance(node, str) for node in nodes)
            for nodes in groups.values()
        ):
            raise ContractError(f"OWNERSHIP_INVENTORY_INVALID: {section}")
        for prefix, nodes in groups.items():
            if section == "exempt" and prefix not in OWNERSHIP_EXEMPT_REASONS:
                raise ContractError(f"OWNERSHIP_EXEMPT_REASON_UNKNOWN: {prefix!r}")
            if section == "unregistered":
                if not nodes:
                    raise ContractError(f"OWNERSHIP_INVENTORY_INVALID: empty unregistered group {prefix!r}")
                exemptible = [n for n in nodes if n.startswith(tuple(OWNERSHIP_EXEMPT_REASONS))]
                if exemptible:
                    raise ContractError(f"OWNERSHIP_INVENTORY_INVALID: exemptible nodes filed as unregistered: {exemptible[:5]}")
            misplaced = [n for n in nodes if not n.startswith(prefix)]
            if misplaced:
                raise ContractError(f"OWNERSHIP_INVENTORY_INVALID: {section} {prefix!r} holds nodes outside it: {misplaced[:5]}")
            twice = [n for n in nodes if n in declared]
            if twice or len(set(nodes)) != len(nodes):
                raise ContractError(f"OWNERSHIP_INVENTORY_INVALID: duplicate entry {(twice or nodes)[:1]}")
            declared.update(nodes)
        sizes[section] = sum(len(nodes) for nodes in groups.values())
    expected = {"exempt": sizes["exempt"], "unregistered": sizes["unregistered"],
                "total": sizes["exempt"] + sizes["unregistered"]}
    if inventory.get("counts") != expected:
        raise ContractError(f"OWNERSHIP_INVENTORY_COUNTS_MISMATCH: recorded {inventory.get('counts')!r}, entries give {expected!r}")
    return declared


def ownership_census(catalog, nodeids, inventory: Mapping[str, Any]) -> None:
    """Every product node a T3 run reported is owned or inventoried.

    Applied by the engine to the nodes T3 really ran: owned means a product-world
    member selector picks the node up; anything else must be listed in the
    product inventory (`unregistered` or `exempt`), and an inventoried node that
    is now owned is stale. Deselected nodes never reach a trace -- which is why
    `repository_policy.require_honest_exclusions` keeps every exclusion inside a
    complete owner's folder.
    """
    from .repository_policy import PRODUCT
    declared = validate_ownership_inventory(inventory)
    selectors = tuple(
        selector for declaration in catalog.repository_selectors
        if declaration.kind == "member" and declaration.world == PRODUCT
        for selector in declaration.product_selectors
    )
    product = sorted({node.replace("\\", "/") for node in nodeids if node.replace("\\", "/").startswith("os_organism/")})
    owned = {node for node in product if any(selector_matches_nodeid(s, node) for s in selectors)}
    unowned = sorted(set(product) - owned - declared)
    if unowned:
        raise ContractError(
            f"UNOWNED_PRODUCT_TESTS: {len(unowned)} reported node(s) are owned by no "
            f"product Family and absent from {OWNERSHIP_INVENTORY}: " + ", ".join(unowned[:10])
        )
    stale = sorted(owned & declared)
    if stale:
        raise ContractError(
            f"STALE_OWNERSHIP_INVENTORY: {len(stale)} node(s) in {OWNERSHIP_INVENTORY} "
            "are owned now; remove them: " + ", ".join(stale[:10])
        )


def require_ownership_census(plan: EvidencePlan, batch: ProviderBatch, *, catalog, lane_root: Path) -> None:
    """Apply `ownership_census` to a T3 policy batch that runs a whole tree."""
    from .contracts import PlanLifecycle
    if catalog is None or plan.lifecycle is not PlanLifecycle.INTEGRATION:
        return
    if batch.provider not in (FULL_PYTEST_PROVIDER, *WORLD_PROVIDERS):
        return
    path = lane_root / OWNERSHIP_INVENTORY
    # No inventory declares no debt: every reported node must then be owned.
    empty = {"schema": OWNERSHIP_INVENTORY_SCHEMA, "counts": {"exempt": 0, "unregistered": 0, "total": 0},
             "exempt": {}, "unregistered": {}}
    try:
        inventory = json.loads(path.read_text(encoding="utf-8")) if path.exists() else empty
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ContractError(f"OWNERSHIP_INVENTORY_INVALID: {path}: {error}") from error
    ownership_census(catalog, load_reported_nodes(node_trace_path(plan, batch)), inventory)


def enforce_bound_member_coverage(
    plan: EvidencePlan, batch: ProviderBatch, outcome: ProviderOutcome, *, catalog=None,
) -> None:
    if outcome is not ProviderOutcome.PASS:
        return
    require_bound_member_coverage(plan, batch, catalog=catalog)


def plant_cohort_carriers(root: Path):
    """Write `proof_slots.policy_carriers()` into a fixture tree; return their inventory.

    Fixture-only (see `plant_member_stubs`). Existing files stay untouched. The
    returned inventory names exactly these carriers -- the nodes a real collection
    of them reports -- and nothing else.
    """
    from .proof_slots import policy_carriers, policy_inventory

    for relative, body, _entry in policy_carriers():
        target = (root / relative).resolve()
        if not target.is_relative_to(root):
            raise ContractError("cohort carrier escapes disposable root")
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(body, encoding="utf-8")
    return policy_inventory()


def plant_member_stubs(lane_root: Path):
    """Write collectable stub tests for catalog members missing from a fixture tree.

    Disposable T3 repos mirror the quality package but not the suite. Pytest
    and Node batches still bind catalog members, so the fixture must report a
    node for every bound selector or coverage refuses PASS. These stubs are
    orchestration fixtures, not product evidence. Existing files stay untouched.

    Cohort Families (BL-182) have no factory members: their members are the
    candidate's tagged tests. So one tagged carrier per slot is planted first
    (`plant_cohort_carriers`), and the catalog the remaining stubs come from is
    built from exactly those carriers; the cohort's own members need no stub.
    Returns that carrier inventory, so a caller can build the same catalog.
    """
    from .catalog import representative_catalog
    from .contracts import ExecutionContext, PrivilegeLevel

    context = ExecutionContext(
        lane_id="fixture",
        worktree_identity=str(lane_root.resolve()),
        privilege=PrivilegeLevel.STANDARD,
        interpreter_identity="fixture|0",
        execution_owner="fixture",
        serialized=False,
    )
    planted: dict[str, tuple[set[str], dict[str, set[str]]]] = {}
    root = lane_root.resolve()
    carriers = plant_cohort_carriers(root)
    catalog = representative_catalog(context, inventory=carriers)
    from .catalog import dynamic_family_ids
    dynamic_families = dynamic_family_ids(catalog)
    for family in catalog.families:
        if family.id in dynamic_families:
            continue
        for member in family.members:
            if not member.required:
                continue
            member_id = member.id
            if member.provider == "node_test":
                # Disposable orchestration evidence only, like the pytest stubs
                # below. Product UI evidence always executes the owned suites.
                relative = member_id.removeprefix("node_test:")
                target = (root / relative).resolve()
                if not target.is_relative_to(root):
                    raise ContractError("Node fixture member escapes disposable root")
                if not target.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(
                        "// Disposable-repo member stub. Not product evidence.\n"
                        "require('node:test').test('fixture member', () => {});\n",
                        encoding="utf-8",
                    )
                continue
            if not member_id.startswith(_PYTEST_FAMILY_PREFIXES):
                continue
            selector = member_selector(member_id)
            path_part, _, rest = selector.partition("::")
            path_part = path_part.replace("\\", "/").rstrip("/")
            if not path_part.endswith(".py"):
                path_part = path_part + "/test_coverage_stub.py"
            functions, classes = planted.setdefault(path_part, (set(), {}))
            if not rest:
                functions.add("test_coverage_stub")
                continue
            head, _, tail = rest.partition("::")
            head = head.split("[", 1)[0]
            if tail or head.startswith("Test"):
                methods = classes.setdefault(head, set())
                method = tail.split("[", 1)[0] if tail else "test_coverage_stub"
                methods.add(method or "test_coverage_stub")
            else:
                functions.add(head)
    for relative, (functions, classes) in planted.items():
        target = root / relative
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        current = target.parent
        while current != root and root in current.parents:
            init = current / "__init__.py"
            if not init.exists():
                init.write_text("", encoding="utf-8")
            current = current.parent
        product_init = root / "os_organism" / "__init__.py"
        if product_init.parent.is_dir() and not product_init.exists():
            product_init.write_text("", encoding="utf-8")
        lines = [
            "# Disposable-repo coverage stub. Not production evidence.\n",
        ]
        for name in sorted(functions):
            lines.append(f"def {name}() -> None:\n    assert True\n")
        for class_name, methods in sorted(classes.items()):
            body = "\n".join(
                f"    def {method}(self) -> None:\n        assert True\n"
                for method in sorted(methods)
            )
            lines.append(f"class {class_name}:\n{body}")
        if not functions and not classes:
            lines.append("def test_coverage_stub() -> None:\n    assert True\n")
        target.write_text("\n".join(lines), encoding="utf-8")
    return carriers


def provider_pythonpath(cwd: Path) -> str:
    """Product imports win; the unique tool namespace resolves from its own root."""
    parts = [str(Path(cwd).resolve()), str(TOOL_ROOT)]
    for entry in os.environ.get("PYTHONPATH", "").split(os.pathsep):
        if entry and entry not in parts:
            parts.append(entry)
    return os.pathsep.join(parts)


def provider_environment(cwd: Path, *, inherit_addopts: bool) -> dict[str, str]:
    """Env for a pytest-family child. Never inherit an outer xdist worker id."""
    environment = dict(os.environ)
    if not inherit_addopts:
        environment.pop("PYTEST_ADDOPTS", None)
    for key in list(environment):
        if key.startswith("PYTEST_XDIST_") or key.startswith("OS_DEVINFRA_PROVIDER_"):
            environment.pop(key, None)
    environment["PYTHONPATH"] = provider_pythonpath(cwd)
    return environment


def product_provider_environment(product_root: Path, canonical_python: Path, world: str,
                                 *, inherit_addopts: bool) -> tuple[dict[str, str], Path]:
    """Bind the real child guard to product-owned interpreter and lock bytes."""
    from .worlds import resolve_product_world
    binding = resolve_product_world(product_root, canonical_python, world)
    environment = provider_environment(product_root, inherit_addopts=inherit_addopts)
    environment.update({
        "OS_DEVINFRA_PROVIDER_PRODUCT_ROOT": str(binding.root),
        "OS_DEVINFRA_PROVIDER_TOOL_ROOT": str(TOOL_ROOT),
        "OS_DEVINFRA_PROVIDER_PYTHON": str(binding.interpreter),
        "OS_DEVINFRA_PROVIDER_LOCK": str(binding.lock),
        "OS_DEVINFRA_PROVIDER_LOCK_SHA256": hashlib.sha256(binding.lock.read_bytes()).hexdigest(),
    })
    return environment, binding.interpreter
