"""Compatibility check: can DevInfra revision R plan these Product candidates? (BL-206 AP-B2, AC13)

Diagnostic only. No gate, plan, receipt or activation path calls it; it writes
nothing into any Product repository and binds to nothing (standalone, PL ruling).

The process the PL starts is a launcher only. It reads revision R from the
DevInfra repository named by `--devinfra-root` (that repository is the source:
`revisions.build_export` archives R's committed blobs from its object store),
builds R's export in a scratch directory, and runs this very module of that
export as a child. Every verdict and every reported identity comes from the
child; the launcher prints its own revision, labelled as launcher, and decides
nothing. It reports NOT_CHECKED for every candidate when it has no child result:
R is not a commit in the source, the export cannot be built, R does not contain
this check, or the child failed, was killed or returned no valid result.

The child first proves it runs from the verified export (its own file is the
export's, `revisions.verify_export` passes against the source, every loaded
`os_devinfra` module lies inside the export), checks every candidate, then
proves it again. A failed proof at start or at end makes every candidate
NOT_CHECKED.

Per candidate, one strict inventory: `catalog.candidate_catalog`, the
production entry point. A candidate is `<lane root>` (its working state:
HEAD, index and worktree as they stand) or `<lane root> at <commit>` (that
commit checked out by `slot_delta.materialize_base` into scratch that borrows
the lane's object store read-only). The verdict is COMPATIBLE when the catalog
builds; INCOMPATIBLE when the strict collection or slot resolution refuses the
candidate's tags (`INCOMPATIBLE_CODES`: a mandatory slot without carrier, an
unknown or malformed tag, a tag outside its slot's world or root); NOT_CHECKED
for every other refusal (world lock mismatch, concurrent source change,
collection error, an unresolved commit, any other failure), with its cause.

    python -B -m os_devinfra.quality.compat_check --devinfra-root <repo> --revision <R>
        --json <out.json> --candidate "<lane root>[ at <commit>]" --python <lane python> [...]
        [--scratch <dir>]

Exit 0 only when every candidate is COMPATIBLE; 2 when any is NOT_CHECKED;
otherwise 1 (some INCOMPATIBLE). Scratch is removed on every path.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCHEMA = "gepetto.compat_check/1"
COMPATIBLE, INCOMPATIBLE, NOT_CHECKED = "COMPATIBLE", "INCOMPATIBLE", "NOT_CHECKED"
#: Refusals of the candidate's own tags by the strict collection and slot resolution.
#: Every other refusal, R's own slot policy refusing itself included, is NOT_CHECKED.
INCOMPATIBLE_CODES = frozenset({
    "SLOT_EMPTY", "SLOT_UNKNOWN", "SLOT_NOT_TAGGABLE", "SLOT_PROVIDER_MISMATCH",
    "SLOT_OUTSIDE_WORLD", "SLOT_OUTSIDE_ROOT", "SLOT_MEMBER_COLLISION",
    "CONSUMER_INVENTORY_SLOT_UNKNOWN", "CONSUMER_INVENTORY_SLOT_MALFORMED",
    "CONSUMER_INVENTORY_SLOT_NOT_LITERAL", "CONSUMER_INVENTORY_NODE_HEADER_DUPLICATE",
    "CONSUMER_INVENTORY_NODE_HEADER_MALFORMED",
})
LAUNCHER_NOTE = "launcher only; decides nothing"
#: The strict rules stop at the first refusal, so an INCOMPATIBLE cause may be incomplete.
FIRST_REFUSAL_NOTE = "first refusal only: the strict rules stop at it; further ones may follow after it is fixed"
CHECK_PATH = "os_devinfra/quality/compat_check.py"
_CODE = re.compile(r"[A-Z][A-Z0-9_]+")
_DETAIL_MAX = 2000
_REMOVE_SECONDS = 30.0


def parse_candidate(spec):
    """`(<lane root>, <commit> | None)` of a `<lane root>[ at <commit>]` spec."""
    root, separator, commit = spec.rpartition(" at ")
    if separator and root.strip() and commit.strip():
        return root.strip(), commit.strip()
    return spec.strip(), None


def exit_code(verdicts):
    verdicts = tuple(verdicts)
    if not verdicts or NOT_CHECKED in verdicts:
        return 2
    return 1 if INCOMPATIBLE in verdicts else 0


def _bounded(text):
    text = " ".join(str(text).split())
    return "".join(c if c.isprintable() else "?" for c in text)[:_DETAIL_MAX]


def classify(error):
    """`(verdict, cause)` of one candidate's refusal; never raises."""
    text = _bounded(error)
    # The collection wraps an inner refusal (`CONSUMER_COLLECTION_UNAVAILABLE:
    # CONSUMER_INVENTORY_SLOT_UNKNOWN: ...`); the innermost code is the cause.
    chain, rest = [], text
    while True:
        head, separator, tail = rest.partition(":")
        if not (separator and _CODE.fullmatch(head.strip())):
            break
        chain.append(head.strip())
        rest = tail.strip()
    if _CODE.fullmatch(rest):  # a code that ends the text, with no colon after it
        chain.append(rest)
    if "canonical world lock differs" in rest:
        code, wrapped = "WORLD_LOCK_MISMATCH", chain
    elif chain:
        code, wrapped = chain[-1], chain[:-1]
    else:
        code, wrapped = type(error).__name__, []
    cause = {"code": code, "detail": text}
    if wrapped:
        cause["wrapped_by"] = wrapped
    if code == "SLOT_EMPTY":
        listed = rest.split(" -- ", 1)[0]
        cause["slots_without_carrier"] = [s.strip() for s in listed.split(",") if s.strip()]
    if code == "CONSUMER_INVENTORY_SLOT_UNKNOWN":
        tag = re.search(r"""['"]([^'"]*)['"]\s*$""", text)
        cause["unknown_tags"] = [tag.group(1)] if tag else []
    # The literal-slot rule also refuses a file it cannot read: that judges no tag.
    unreadable = code == "CONSUMER_INVENTORY_SLOT_NOT_LITERAL" and rest.startswith("unreadable ")
    if code in INCOMPATIBLE_CODES and not unreadable:
        cause.update(complete=False, note=FIRST_REFUSAL_NOTE)
        return INCOMPATIBLE, cause
    return NOT_CHECKED, cause


def _row(spec, python, **values):
    root, commit = parse_candidate(spec)
    row = {"spec": spec, "python": str(python), "lane_root": root, "mode": "commit" if commit else "working",
           "identity": None, "devinfra_revision": None, "export_identity": None,
           "verdict": NOT_CHECKED, "cause": None, "seconds": None}
    row.update(values)
    return row


def render(document):
    """The human lines of a document: header, one line per candidate (+ cause), exit."""
    devinfra = document["devinfra"]
    proof = devinfra.get("proof") or {}
    lines = [f"compat_check devinfra revision={devinfra.get('revision')} export={devinfra.get('export_identity')} "
             f"source={devinfra.get('source_root')} engine={devinfra.get('engine_python')} "
             f"{devinfra.get('engine_version')} proof start={proof.get('start')} end={proof.get('end')}"]
    if document.get("not_checked_reason"):
        reason = document["not_checked_reason"]
        lines.append(f"  no child result: {reason['code']}: {reason['detail']}")
    for row in document["candidates"]:
        identity = row["identity"] or {}
        if row["mode"] == "working":
            shown = (f"source={identity.get('source')} "
                     f"uncommitted={'yes' if identity.get('uncommitted') else 'no' if 'uncommitted' in identity else None}")
        else:
            shown = f"commit={identity.get('commit')}"
        lines.append(f"{row['verdict']} {row['lane_root']} mode={row['mode']} {shown} "
                     f"devinfra={row['devinfra_revision']} export={row['export_identity']} seconds={row['seconds']}")
        cause = row["cause"]
        if cause:
            parts = []
            if cause.get("slots_without_carrier"):
                parts.append("slots without carrier: " + ", ".join(cause["slots_without_carrier"]))
            if cause.get("unknown_tags"):
                parts.append("unknown tags: " + ", ".join(cause["unknown_tags"]))
            parts.append(cause["detail"])
            lines.append(f"  cause {cause['code']}: " + " | ".join(parts))
            if cause.get("note"):
                lines.append(f"  note: {cause['note']}")
    lines.append(f"exit {document['exit_code']}")
    return "\n".join(lines) + "\n"


def _write_json(path, document):
    path = Path(path)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes((json.dumps(document, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    os.replace(temporary, path)


def _remove(path):
    """Remove `path`, retrying while a just-ended process still holds a file; True when gone."""
    from .slot_delta import _remove as remove_tree
    deadline = time.monotonic() + _REMOVE_SECONDS
    while True:
        try:
            if Path(path).exists():
                remove_tree(path)
            return True
        except OSError:
            if time.monotonic() >= deadline:
                return not Path(path).exists()
            time.sleep(0.5)


def _git_read(root, *args):
    """A read-only Git query; never takes an optional lock (no index refresh)."""
    from ..revisions import _git_environment
    env = {**_git_environment(), "GIT_OPTIONAL_LOCKS": "0"}
    return subprocess.run(["git", "--no-replace-objects", "--no-optional-locks", "-C", str(root), *args],
                          env=env, capture_output=True, text=True, timeout=120)


# -- Launcher -----------------------------------------------------------------------

def launcher_identity():
    """The launcher's own revision, as far as it can tell; reported, never used."""
    root = Path(__file__).resolve().parents[2]
    marker = root / ".gepetto-export.json"
    if marker.is_file():
        try:
            data = json.loads(marker.read_text(encoding="utf-8"))
            return {"root": str(root), "kind": "export", "revision": data.get("revision"),
                    "export_identity": data.get("identity"), "note": LAUNCHER_NOTE}
        except (OSError, ValueError):
            pass
    head = _git_read(root, "rev-parse", "HEAD")
    status = _git_read(root, "status", "--porcelain=v1", "--untracked-files=normal")
    return {"root": str(root), "kind": "checkout",
            "revision": head.stdout.strip() if head.returncode == 0 else None,
            "uncommitted": bool(status.stdout.strip()) if status.returncode == 0 else None,
            "note": LAUNCHER_NOTE}


def _launcher_line(launcher):
    extra = (f" export={launcher.get('export_identity')}" if launcher["kind"] == "export"
             else f" uncommitted={launcher.get('uncommitted')}")
    return f"launcher revision={launcher['revision']} {launcher['kind']}={launcher['root']}{extra} ({LAUNCHER_NOTE})\n"


def _no_result(requested, source, revision, code, detail):
    """Every candidate NOT_CHECKED: the launcher has no child result to relay."""
    rows = [_row(spec, python, cause={"code": code, "detail": _bounded(detail)}) for spec, python in requested]
    return {"schema": SCHEMA, "produced_by": "launcher (no child result)",
            "devinfra": {"source_root": str(source), "revision": revision, "export_identity": None,
                         "engine_python": None, "engine_version": None, "proof": {"start": None, "end": None}},
            "not_checked_reason": {"code": code, "detail": _bounded(detail)},
            "candidates": rows, "exit_code": 2}


def _valid_child_result(document, requested, returncode):
    try:
        return (document["schema"] == SCHEMA and document["produced_by"] == "child"
                and [(r["spec"], r["python"]) for r in document["candidates"]]
                == [(spec, str(python)) for spec, python in requested]
                and all(r["verdict"] in (COMPATIBLE, INCOMPATIBLE, NOT_CHECKED) for r in document["candidates"])
                and document["exit_code"] == returncode == exit_code(r["verdict"] for r in document["candidates"]))
    except (KeyError, TypeError):
        return False


def launch(devinfra_root, revision, requested, *, scratch=None, child_timeout=None):
    """Build R's export in scratch, run its check as the child.

    `(document, human text, scratch removed)`. Scratch goes on every path; a
    child still running at the end (a launcher failure, an interrupt) is killed
    first.
    """
    source = Path(devinfra_root).resolve()
    work = Path(tempfile.mkdtemp(prefix="compat-", dir=scratch))
    running = []
    try:
        document, text = _launch(source, revision, requested, work, running, child_timeout)
    except Exception as error:  # noqa: BLE001 - the launcher decides nothing, so its failure is NOT_CHECKED
        document = _no_result(requested, source, revision, "LAUNCHER_FAILED", f"{type(error).__name__}: {error}")
        text = render(document)
    finally:
        for child in running:
            if child.poll() is None:
                child.kill()
                child.wait()
        removed = _remove(work)
    return document, text, removed


def _launch(source, revision, requested, work, running, child_timeout):
    from ..revisions import build_export
    resolved = _git_read(source, "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}")
    if resolved.returncode:
        document = _no_result(requested, source, revision, "REVISION_NOT_COMMIT",
                              f"{revision!r} is not a commit in the DevInfra source {source}: "
                              + (resolved.stderr or resolved.stdout).strip())
        return document, render(document)
    commit = resolved.stdout.strip()
    try:
        (work / "common").mkdir()
        export = build_export(source, commit, work / "common")
    except Exception as error:  # noqa: BLE001 - any build failure is NOT_CHECKED, never a verdict
        document = _no_result(requested, source, commit, "EXPORT_BUILD_FAILED",
                              f"revision {commit} from {source}: {type(error).__name__}: {error}")
        return document, render(document)
    if not (export.path / CHECK_PATH).is_file():
        document = _no_result(requested, source, commit, "REVISION_LACKS_CHECK",
                              f"revision {commit} from {source} does not contain {CHECK_PATH}")
        return document, render(document)
    result = work / "result.json"
    argv = [sys.executable, "-B", "-m", "os_devinfra.quality.compat_check", "--child",
            "--export", str(export.path), "--devinfra-root", str(source), "--revision", commit,
            "--result", str(result), "--scratch", str(work)]
    for spec, python in requested:
        argv += ["--candidate", spec, "--python", str(python)]
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME", "PYTHONSAFEPATH")}
    env.update(PYTHONPATH=str(export.path), PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    child = subprocess.Popen(argv, cwd=export.path, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    running.append(child)
    try:
        out, err = child.communicate(timeout=child_timeout)
    except subprocess.TimeoutExpired:
        child.kill()
        child.communicate()
        document = _no_result(requested, source, commit, "CHILD_TIMEOUT",
                              f"the child exceeded {child_timeout} s and was killed")
        return document, render(document)
    try:
        document = json.loads(result.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        document = None
    if document is None or not _valid_child_result(document, requested, child.returncode):
        last = (err.strip().splitlines() or [""])[-1]
        code = "CHILD_FAILED" if document is None else "CHILD_RESULT_INVALID"
        document = _no_result(requested, source, commit, code,
                              f"child exit {child.returncode}; last stderr line: {last}")
        return document, render(document)
    return document, out


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["--child"]:
        return child_main(argv[1:])
    parser = argparse.ArgumentParser(
        prog="python -m os_devinfra.quality.compat_check",
        description="Can DevInfra revision R plan these Product candidates? (diagnostic only)")
    parser.add_argument("--devinfra-root", required=True, type=Path,
                        help="the DevInfra repository revision R is read from")
    parser.add_argument("--revision", required=True, help="R: any commit-ish of the DevInfra repository")
    parser.add_argument("--json", required=True, type=Path, help="where the machine-readable result is written")
    parser.add_argument("--candidate", action="append", required=True,
                        help='"<lane root>" (working state) or "<lane root> at <commit>"; repeatable')
    parser.add_argument("--python", action="append", required=True, type=Path,
                        help="the candidate's canonical interpreter; one per --candidate, in order")
    parser.add_argument("--scratch", type=Path, help="parent directory for scratch (default: system temp)")
    args = parser.parse_args(argv)
    if len(args.candidate) != len(args.python):
        parser.error("every --candidate needs its own --python")
    launcher = launcher_identity()
    sys.stdout.write(_launcher_line(launcher))
    document, text, removed = launch(args.devinfra_root, args.revision,
                                     list(zip(args.candidate, args.python)), scratch=args.scratch)
    code = document["exit_code"] if removed else 2
    _write_json(args.json, {**document, "launcher": launcher, "scratch_removed": removed, "exit_code": code})
    sys.stdout.write(text)
    if not removed:
        sys.stdout.write("scratch not removed: exit 2\n")
    return code


# -- Child: runs from the scratch export of R ------------------------------------------

def prove_export(export, devinfra_root, revision):
    """The verified export this very module runs from; raises when it does not."""
    from ..revisions import verify_export
    from .identity import ContractError
    export = Path(export).resolve()
    here = Path(__file__).resolve()
    package = here.parents[1].name
    if here != export / package / "quality" / here.name:
        raise ContractError(f"COMPAT_EXPORT_MISMATCH: the check runs from {here}, not from the export {export}")
    verified = verify_export(devinfra_root, revision, export)
    for name, module in tuple(sys.modules.items()):
        if name == package or name.startswith(package + "."):
            origin = getattr(module, "__file__", None)
            if origin is not None and not Path(origin).resolve().is_relative_to(export):
                raise ContractError(f"COMPAT_MODULE_ORIGIN: {name} loaded from {origin}, outside {export}")
    return verified


def _recheck_source(read_identity, root, identity, refusal):
    """A working refusal judges the source read before the collection only if it is still that source.

    One more identity read, no second inventory; never raises.
    """
    try:
        current = read_identity(root)
    except Exception as error:  # noqa: BLE001 - an unreadable source judges nothing
        _verdict, cause = classify(error)
        for key in ("complete", "note"):
            cause.pop(key, None)
        return NOT_CHECKED, {**cause, "withdrawn_refusal": refusal["code"]}
    if identity is None or current != identity:
        return NOT_CHECKED, {"code": "CONSUMER_COLLECTION_SOURCE_CHANGED", "withdrawn_refusal": refusal["code"],
                             "detail": _bounded("the source identity changed during the collection; "
                                                f"its refusal is withdrawn: {refusal['detail']}")}
    return INCOMPATIBLE, refusal


def check_candidate(spec, python, scratch, context):
    """One candidate, one strict inventory; the row. Never raises."""
    from .catalog import candidate_catalog, candidate_inventory
    from .consumer_nodes import source_identity
    from .slot_delta import materialize_base, resolve_base
    started = time.monotonic()
    row = _row(spec, python)
    work = identity = None
    root_text, commit_text = parse_candidate(spec)
    try:
        root = Path(root_text).resolve()
        row["lane_root"] = str(root)
        if commit_text is None:
            identity = source_identity(root)
            status = _git_read(root, "status", "--porcelain=v1", "--untracked-files=normal")
            row["identity"] = {"source": identity,
                               "uncommitted": bool(status.stdout.strip()) if status.returncode == 0 else None}
            catalog = candidate_catalog(context, root, Path(python))
            inventory = candidate_inventory(catalog)
            if inventory is None or inventory.source != identity:
                row["cause"] = {"code": "CONSUMER_COLLECTION_SOURCE_CHANGED",
                                "detail": "the source identity changed between its read and the collection"}
                return row
        else:
            commit = resolve_base(root, commit_text)
            row["identity"] = {"commit": commit}
            work = Path(tempfile.mkdtemp(prefix="candidate-", dir=scratch))
            tree = materialize_base(root, commit, work / "tree")
            candidate_catalog(context, tree, Path(python))
        row["verdict"] = COMPATIBLE
    except Exception as error:  # noqa: BLE001 - one candidate's failure never hides another's result
        row["verdict"], row["cause"] = classify(error)
        if row["verdict"] == INCOMPATIBLE and commit_text is None:
            row["verdict"], row["cause"] = _recheck_source(source_identity, root, identity, row["cause"])
    finally:
        if work is not None:
            _remove(work)
        row["seconds"] = round(time.monotonic() - started, 1)
    return row


def child_main(argv):
    parser = argparse.ArgumentParser(prog="compat_check --child")
    for name in ("--export", "--devinfra-root", "--revision", "--result", "--scratch"):
        parser.add_argument(name, required=True)
    parser.add_argument("--candidate", action="append", required=True)
    parser.add_argument("--python", action="append", required=True)
    args = parser.parse_args(argv)
    from .contracts import ExecutionContext, PrivilegeLevel
    requested = list(zip(args.candidate, args.python))
    devinfra = {"source_root": str(Path(args.devinfra_root).resolve()), "revision": args.revision,
                "export_identity": None, "engine_python": sys.executable,
                "engine_version": platform.python_version(), "proof": {"start": None, "end": None}}
    try:
        export = prove_export(args.export, args.devinfra_root, args.revision)
    except Exception as error:  # noqa: BLE001 - an unproven engine checks nothing
        devinfra["proof"]["start"] = "failed"
        cause = {"code": "EXPORT_PROOF_FAILED", "detail": _bounded(f"at start: {type(error).__name__}: {error}")}
        rows = [_row(spec, python, cause=cause) for spec, python in requested]
    else:
        devinfra["export_identity"] = export.identity
        devinfra["proof"]["start"] = "verified"
        version = sys.version_info
        context = ExecutionContext(lane_id=None, worktree_identity=None, privilege=PrivilegeLevel.STANDARD,
                                   interpreter_identity=f"{sys.executable}|{version.major}.{version.minor}",
                                   execution_owner="compat_check", serialized=False)
        rows = [check_candidate(spec, python, args.scratch, context) for spec, python in requested]
        try:
            prove_export(args.export, args.devinfra_root, args.revision)
            devinfra["proof"]["end"] = "verified"
        except Exception as error:  # noqa: BLE001 - a verdict of an unproven engine is withdrawn
            devinfra["proof"]["end"] = "failed"
            cause = {"code": "EXPORT_PROOF_FAILED", "detail": _bounded(f"at end: {type(error).__name__}: {error}")}
            rows = [{**row, "withdrawn_verdict": row["verdict"], "verdict": NOT_CHECKED, "cause": cause}
                    for row in rows]
    for row in rows:
        row["devinfra_revision"], row["export_identity"] = devinfra["revision"], devinfra["export_identity"]
    document = {"schema": SCHEMA, "produced_by": "child", "devinfra": devinfra, "candidates": rows,
                "exit_code": exit_code(row["verdict"] for row in rows)}
    _write_json(args.result, document)
    sys.stdout.write(render(document))
    return document["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
