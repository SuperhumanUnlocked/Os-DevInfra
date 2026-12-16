"""Record candidate-relative pytest outcomes from the explicitly loaded tool plugin."""

from __future__ import annotations

import json
import math
import os
import threading
import time
from pathlib import Path

TRACE_OPTION = "--os-node-trace"
TRACE_SCHEMA = "gepetto-node-trace-v4"
# v2 (BL-147 AP-5, PL R2): `completed` beside `reported`. A node is REPORTED at
# its setup report and COMPLETED at its call report -- or at its teardown report
# when there was no call (a setup failure or skip). v1 had only `reported`, so a
# run showed 100 % while its longest nodes were still executing; the progress
# file also names the oldest nodes still in flight, by wall-clock start, so a
# reader can say what the run is waiting for without inventing a remainder.
PROGRESS_SCHEMA = "gepetto-node-progress-v2"
#: How many in-flight nodes the progress file names (the oldest ones).
_IN_FLIGHT_SHOWN = 3
PLUGIN_MODULE = "os_devinfra.quality.os_node_trace"

# BL-138. v1 recorded node ids and nothing else, so a member whose every node
# skipped was indistinguishable from one that really ran: `owned_basetemps` in
# test_lane_exec.py skips to protect the live session's basetemp, the node was
# still reported, and coverage read that as evidence. v2 records the OUTCOME
# beside the id, which is the whole difference between attesting and pretending.
#
# v3 (AP-6) adds the two numbers a gate-cost measurement needs and that no
# artifact carried: the DURATION of each node, and the session's worker count
# and wall time. `report.duration` survives xdist's report serialisation
# verbatim (`_pytest/reports.py::_report_to_json`), so the number a worker
# measured is the number the controller merges -- there is no second producer
# and no terminal text is parsed anywhere.
#
# v4 (BL-163 AP-4, E4) adds what the session SAW beside what it reported, so a
# member's declared tests can be compared with the ones that ran: `unrun` lists
# every node pytest collected and never reported (a stopped session, a lost
# worker), and `deselected` maps every node a filter removed before the run
# (`-m`, `--deselect`) to the marker names it carried. A reader can no longer
# mistake "this member's tests ran" for "some of them did".
#
# No older-version compatibility, deliberately. `prepare_node_trace` unlinks a stale
# trace before every invocation, so an older file can only reach a v3 reader by
# accident -- and accepting one would report a measured duration of zero, which
# is worse than refusing to report at all. An older file is malformed to a v3
# reader, which is the same fail-closed treatment any other unknown schema
# already gets.
PASSED = "passed"
FAILED = "failed"
SKIPPED = "skipped"
OUTCOMES: tuple[str, ...] = (PASSED, FAILED, SKIPPED)

# Worst-wins, evaluated across the setup/call/teardown reports of one node.
# `failed` beats `skipped` beats `passed`: a node whose teardown failed did not
# pass, and a node skipped at setup did not run even though its teardown report
# says `passed`. An xfail arrives as `skipped` and is counted as such -- it
# produced no evidence either.
_RANK = {PASSED: 0, SKIPPED: 1, FAILED: 2}

# Two different additions, and confusing them costs a factor of two.
#
# WITHIN one process the three phase reports of one node are three real spans of
# that node's cost, so they SUM.
#
# ACROSS sources at merge time they do NOT. xdist forwards every worker's report
# to the controller, so the controller's own accumulation is already a complete
# echo of every shard -- summing the two counted every node twice and reported a
# 0.30 s test as 0.60 s. The merge therefore takes the MAX of the per-source
# totals, which is exact for the ordinary case (one worker owns a node, and the
# controller's echo equals its shard) and still correct for a rerun distributed
# across two workers, where the controller's echo is the complete sum and is the
# larger of the three. Outcomes already merge by worst-wins, which is the same
# shape.
_SECONDS_PRECISION = 6

# The controller re-writes the progress file when either bound is reached, so a
# fast batch stays responsive on count and a slow one stays responsive on time.
# The 445 s `process` batch reports ~325 nodes, where 25 reports is over half a
# minute -- there the clock is what keeps the display alive.
_PROGRESS_INTERVAL_SECONDS = 2.0
_PROGRESS_INTERVAL_REPORTS = 25


#: BL-206 AP-A2. A skip reason is printed on one line and bounded, so one
#: runaway message cannot push the rest of the list out of a reader's view.
_SKIP_REASON_MAX = 500
SKIP_LIST_TITLE = "gepetto skipped nodes"


def _worst(left: str, right: str) -> str:
    return left if _RANK.get(left, 0) >= _RANK.get(right, 0) else right


def skip_reason(report: object) -> str:
    """The reason one skip report gives, on one bounded line.

    A skip's `longrepr` is `(path, lineno, "Skipped: <reason>")`; xdist relays
    it as a list. An xfail arrives as `skipped` too and carries `wasxfail`.
    """
    wasxfail = getattr(report, "wasxfail", None)
    if wasxfail is not None:
        text = "xfail" + (f": {wasxfail}" if str(wasxfail) else "")
    else:
        longrepr = getattr(report, "longrepr", None)
        if isinstance(longrepr, (tuple, list)) and len(longrepr) == 3:
            text = str(longrepr[2])
        else:
            text = "" if longrepr is None else str(longrepr)
        text = text.removeprefix("Skipped: ")
    text = " ".join(text.split()) or "(no reason given)"
    return text if len(text) <= _SKIP_REASON_MAX else text[:_SKIP_REASON_MAX - 3] + "..."


def _seconds(value: object) -> float:
    """A duration that can be stored: finite, non-negative, rounded.

    pytest sets `report.duration` from a monotonic span, but a plugin ahead of
    this one may replace a report, and a NaN or a negative would poison every
    aggregate downstream. Coerced here, once, rather than defended for at every
    reader.
    """
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(number) or number < 0.0:
        return 0.0
    return round(number, _SECONDS_PRECISION)


def progress_path(trace: Path) -> Path:
    """Where the controller publishes live counts for this invocation."""
    return trace.with_name(trace.name + ".progress")


def collected_path(trace: Path, worker_id: str) -> Path:
    """A worker's one-time report of how many nodes the session collected.

    The xdist controller never collects -- `DSession.pytest_collection` returns
    True to prohibit it -- so `session.items` is empty there and the controller
    cannot know the denominator on its own. Every worker DOES collect the whole
    set, so each drops this marker once and the controller reads it. Written as
    a file rather than an xdist hook because this plugin is stdlib-only: naming
    an xdist hookspec would make it unregisterable wherever xdist is absent,
    which is every serial run.
    """
    return trace.with_name(f"{trace.name}.collected.{worker_id}")


def shard_path(trace: Path, worker_id: str) -> Path:
    return trace.with_name(f"{trace.name}.shard.{worker_id}")


def _write_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        temporary.write_bytes(data)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _write_trace(
    path: Path,
    nodes: dict[str, str],
    seconds: dict[str, float],
    *,
    workers: int,
    wall: float,
    unrun: tuple[str, ...] = (),
    deselected: dict[str, list[str]] | None = None,
) -> None:
    _write_json(path, {
        "deselected": {nodeid: sorted(set(markers)) for nodeid, markers in sorted((deselected or {}).items())},
        "nodes": {
            nodeid: {"outcome": outcome, "seconds": _seconds(seconds.get(nodeid, 0.0))}
            for nodeid, outcome in sorted(nodes.items())
        },
        "schema": TRACE_SCHEMA,
        "session": {"wall": _seconds(wall), "workers": int(workers)},
        "unrun": sorted(set(unrun)),
    })


def _read_collection(path: Path) -> tuple[set[str], dict[str, list[str]]]:
    """One worker's collected node ids and deselections; empty on anything odd.

    Read like a shard, defensively: the marker is written once at collection by
    a sibling that may since have died. A lost marker can only hide a node from
    `unrun` that its sibling workers collected too -- every worker collects the
    whole session -- so the union stays complete while one marker survives.
    """
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return set(), {}
    if not isinstance(raw, dict):
        return set(), {}
    nodeids = raw.get("nodeids")
    deselected = raw.get("deselected")
    collected = {item for item in nodeids if isinstance(item, str) and item} if isinstance(nodeids, list) else set()
    dropped = {
        key: [marker for marker in value if isinstance(marker, str)]
        for key, value in deselected.items() if isinstance(key, str) and isinstance(value, list)
    } if isinstance(deselected, dict) else {}
    return collected, dropped


def _read_shard(path: Path) -> tuple[dict[str, str], dict[str, float], int]:
    """One shard's nodes, durations and worker count; empty on anything odd.

    A shard is written by a sibling process that may have been killed mid-write.
    It is read defensively and skipped rather than raised on -- the merged file
    is where fail-closed validation belongs, and `require_bound_member_coverage`
    already refuses a batch whose members went unreported for any reason.
    """
    empty: tuple[dict[str, str], dict[str, float], int] = ({}, {}, 0)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return empty
    if not isinstance(raw, dict) or raw.get("schema") != TRACE_SCHEMA:
        return empty
    nodes = raw.get("nodes")
    if not isinstance(nodes, dict):
        return empty
    outcomes: dict[str, str] = {}
    seconds: dict[str, float] = {}
    for key, record in nodes.items():
        if not (isinstance(key, str) and key and isinstance(record, dict)):
            continue
        outcome = record.get("outcome")
        if outcome not in OUTCOMES:
            continue
        outcomes[key] = outcome
        seconds[key] = _seconds(record.get("seconds", 0.0))
    session = raw.get("session")
    workers = 0
    if isinstance(session, dict) and isinstance(session.get("workers"), int):
        workers = max(0, session["workers"])
    return outcomes, seconds, workers


def _merge(
    into_nodes: dict[str, str],
    into_seconds: dict[str, float],
    other_nodes: dict[str, str],
    other_seconds: dict[str, float],
) -> None:
    for nodeid, outcome in other_nodes.items():
        into_nodes[nodeid] = _worst(into_nodes.get(nodeid, PASSED), outcome)
        into_seconds[nodeid] = max(
            into_seconds.get(nodeid, 0.0), other_seconds.get(nodeid, 0.0)
        )


class _NodeTracePlugin:
    """Accumulate one outcome and one duration per reported node id."""

    def __init__(self, path: Path, worker_id: str | None, workers: int) -> None:
        self.path = path
        self.node_addresses = {}
        self.repository_root = None
        self.repository_world = None
        self.worker_id = worker_id
        # R18. The worker count is RECORDED and nothing else: this plugin never
        # warns and never refuses on it. A batch that declared itself parallel
        # and ran with one worker is a slow batch, not a wrong one, and letting
        # a measurement decide a verdict is the failure the whole capture exists
        # to avoid. 0 means "no xdist", not "unknown".
        self.workers = workers
        self.nodes: dict[str, str] = {}
        self.seconds: dict[str, float] = {}
        self.collected = 0
        # E4: the ids behind `collected`, and what a filter removed before them.
        self.collected_ids: set[str] = set()
        self.deselected: dict[str, list[str]] = {}
        # BL-206 AP-A2: the reason beside each skip. Printed, never written to
        # the trace: the trace is retired on PASS, the provider output is not.
        self.skip_reasons: dict[str, str] = {}
        self.collection_skips: dict[str, str] = {}
        self.started = time.monotonic()
        self._reports = 0
        self._progress_at = 0.0
        self._progress_reports = 0
        self._resolved_collected = 0
        self.completed: set[str] = set()
        self.in_flight: dict[str, float] = {}
        self.first_report_epoch: float | None = None
        # BL-147 AP-5a F1: hooks and the progress ticker share this state.
        self._lock = threading.RLock()
        self._ticker_stop = threading.Event()
        self._ticker: threading.Thread | None = None

    # --- session ---------------------------------------------------------

    def pytest_sessionstart(self, session: object) -> None:
        """BL-147 AP-5a F1: the progress file is refreshed on a clock too.

        Writes used to happen only on a report, so a node sitting in a long
        setup was invisible: nothing reported while it ran. The controller (or
        a serial run) keeps the file current every interval; workers never
        write progress.
        """
        if self.worker_id is not None:
            return
        self._ticker = threading.Thread(target=self._tick, name="gepetto-node-progress", daemon=True)
        self._ticker.start()

    def _tick(self) -> None:
        # Polled at a quarter of the interval, so the file is never more than
        # 1.25 intervals stale; the interval itself still bounds the writes.
        while not self._ticker_stop.wait(_PROGRESS_INTERVAL_SECONDS / 4):
            try:
                self._maybe_write_progress()
            except Exception:
                return  # Progress may never influence the run producing evidence.

    # --- collection ------------------------------------------------------

    def pytest_collection_finish(self, session: object) -> None:
        items = getattr(session, "items", None)
        self.collected = len(items) if items is not None else 0
        self.collected_ids = {self._address(item) for item in items or ()}
        if self.worker_id is not None:
            # Written even when this worker collected nothing: a session whose
            # filter removed every node still has to say what it removed.
            _write_json(
                collected_path(self.path, self.worker_id),
                {"collected": self.collected, "deselected": self.deselected,
                 "nodeids": sorted(self.collected_ids), "schema": PROGRESS_SCHEMA},
            )

    def _address(self, item) -> str:
        """The id this trace records for an item: its node id, or its address in
        the repository world the run was told about."""
        if self.repository_root is None:
            return str(item.nodeid)
        root=Path(self.repository_root).resolve()
        try: relative=Path(item.path).resolve().relative_to(root).as_posix()
        except ValueError as error: raise RuntimeError('REPOSITORY_NODE_ESCAPE: '+str(item.path)) from error
        suffix=item.nodeid.partition('::')[2]
        return self.repository_world+'/'+relative+('::'+suffix if suffix else '')

    def pytest_collection_modifyitems(self, session, config, items):
        if self.repository_root is None: return
        for item in items:
            self.node_addresses[item.nodeid]=self._address(item)

    def pytest_deselected(self, items) -> None:
        """E4: a deselected node never reaches a report, so this is the only
        place it can be seen. Recorded with the marker names it carried, which
        is what a member's `deselected_markers` declaration is compared with."""
        for item in items:
            names = sorted({marker.name for marker in item.iter_markers()})
            self.deselected[self._address(item)] = names

    def pytest_collectreport(self, report: object) -> None:
        """A module-level skip removes its nodes before they exist, so it is
        seen only here. xdist relays each worker's non-passing collect report
        to the controller once per distinct `longrepr`."""
        if getattr(report, "skipped", False):
            nodeid = str(getattr(report, "nodeid", "") or "")
            if nodeid:
                with self._lock:
                    self.collection_skips.setdefault(nodeid, skip_reason(report))

    def pytest_terminal_summary(self, terminalreporter: object) -> None:
        """BL-206 AP-A2: every skipped node with its own reason, one per line.

        `-rs` folds equal reasons into one counted line; this list does not.
        Printed by the controller (or a serial run), so it lands in the provider
        output the executor keeps beside the receipt (`<receipt>.output.txt`).
        """
        if self.worker_id is not None:
            return
        with self._lock:
            skipped = sorted(nodeid for nodeid, outcome in self.nodes.items() if outcome == SKIPPED)
            lines = [f"SKIPPED {nodeid} :: {self.skip_reasons.get(nodeid, '(no reason reported)')}"
                     for nodeid in skipped]
            lines += [f"SKIPPED (collection) {nodeid} :: {reason}"
                      for nodeid, reason in sorted(self.collection_skips.items())]
        writer = terminalreporter
        writer.write_sep("-", f"{SKIP_LIST_TITLE} ({len(lines)})")  # type: ignore[attr-defined]
        for line in lines:
            writer.write_line(line)  # type: ignore[attr-defined]

    # --- reporting -------------------------------------------------------

    def pytest_runtest_logstart(self, nodeid: str, location: object) -> None:
        """BL-147 AP-5a F1: a node is in flight from its start, not from its
        setup REPORT, which arrives only once a long setup has finished. xdist
        replays each worker's logstart on the controller."""
        if not nodeid:
            return
        nodeid=self.node_addresses.get(str(nodeid),str(nodeid))
        with self._lock:
            if str(nodeid) not in self.completed:
                self.in_flight.setdefault(str(nodeid), time.time())

    def pytest_runtest_logreport(self, report: object) -> None:
        with self._lock:
            self._logreport(report)

    def _logreport(self, report: object) -> None:
        nodeid = getattr(report, "nodeid", "")
        if not nodeid:
            return
        outcome = str(getattr(report, "outcome", PASSED))
        if outcome not in OUTCOMES:
            # An unknown outcome must never read as evidence. Recorded as the
            # worst thing it could be rather than silently as `passed`.
            outcome = FAILED
        nodeid = self.node_addresses.get(str(nodeid),str(nodeid))
        if outcome == SKIPPED:
            self.skip_reasons.setdefault(nodeid, skip_reason(report))
        self.nodes[nodeid] = _worst(self.nodes.get(nodeid, PASSED), outcome)
        self.seconds[nodeid] = self.seconds.get(nodeid, 0.0) + _seconds(
            getattr(report, "duration", 0.0)
        )
        self._track_completion(nodeid, getattr(report, "when", None))
        self._reports += 1
        if self.worker_id is None:
            self._maybe_write_progress()

    def _track_completion(self, nodeid: str, when: object) -> None:
        """PL R2: completed at call, or at teardown when no call happened.

        A report without a phase (a plugin that synthesises one) is counted as
        completed rather than left in flight forever.
        """
        now = time.time()
        if self.first_report_epoch is None:
            self.first_report_epoch = now
        if nodeid in self.completed:
            return
        if when == "setup":
            self.in_flight.setdefault(nodeid, now)
            return
        self.completed.add(nodeid)
        self.in_flight.pop(nodeid, None)

    # --- progress --------------------------------------------------------

    def _known_collected(self) -> int:
        """The denominator: this process's own count, else the workers'."""
        if self.collected:
            return self.collected
        if self._resolved_collected:
            return self._resolved_collected
        best = 0
        for marker in self.path.parent.glob(self.path.name + ".collected.*"):
            try:
                raw = json.loads(marker.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                continue
            if isinstance(raw, dict) and isinstance(raw.get("collected"), int):
                best = max(best, raw["collected"])
        self._resolved_collected = best
        return best

    def _write_progress(self) -> None:
        with self._lock:
            self._write_progress_locked()

    def _write_progress_locked(self) -> None:
        now = time.monotonic()
        oldest = sorted(self.in_flight.items(), key=lambda item: (item[1], item[0]))
        _write_json(progress_path(self.path), {
            "collected": self._known_collected(),
            "completed": len(self.completed),
            "elapsed": _seconds(now - self.started),
            "first_report_epoch": self.first_report_epoch,
            "in_flight": [[nodeid, started] for nodeid, started in oldest[:_IN_FLIGHT_SHOWN]],
            "in_flight_count": len(self.in_flight),
            "reported": len(self.nodes),
            "schema": PROGRESS_SCHEMA,
        })
        self._progress_at = now
        self._progress_reports = self._reports

    def _maybe_write_progress(self) -> None:
        with self._lock:
            self._maybe_write_progress_locked()

    def _maybe_write_progress_locked(self) -> None:
        now = time.monotonic()
        due = (
            self._reports - self._progress_reports >= _PROGRESS_INTERVAL_REPORTS
            or now - self._progress_at >= _PROGRESS_INTERVAL_SECONDS
        )
        if not due:
            return
        try:
            self._write_progress()
        except OSError:
            # Progress is a convenience for a watching operator. It may never
            # influence an invocation, so a failed write is dropped rather than
            # raised into the run that is producing the evidence.
            self._progress_at = now
            self._progress_reports = self._reports

    # --- close -----------------------------------------------------------

    def pytest_sessionfinish(self, session: object, exitstatus: object) -> None:
        self._ticker_stop.set()
        if self._ticker is not None:
            self._ticker.join(timeout=10 * _PROGRESS_INTERVAL_SECONDS)
        wall = time.monotonic() - self.started
        if self.worker_id is not None:
            _write_trace(
                shard_path(self.path, self.worker_id),
                self.nodes,
                self.seconds,
                workers=self.workers,
                wall=wall,
            )
            return
        merged_nodes = dict(self.nodes)
        merged_seconds = dict(self.seconds)
        workers = self.workers
        for shard in self.path.parent.glob(self.path.name + ".shard.*"):
            shard_nodes, shard_seconds, shard_workers = _read_shard(shard)
            _merge(merged_nodes, merged_seconds, shard_nodes, shard_seconds)
            workers = max(workers, shard_workers)
            try:
                shard.unlink()
            except OSError:
                pass
        collected = set(self.collected_ids)
        deselected = dict(self.deselected)
        for marker in self.path.parent.glob(self.path.name + ".collected.*"):
            marker_ids, marker_dropped = _read_collection(marker)
            collected |= marker_ids
            deselected.update(marker_dropped)
        # The controller's own span is the session's span; a shard's is only
        # that worker's slice of it, so `wall` is never merged from shards.
        _write_trace(
            self.path, merged_nodes, merged_seconds, workers=workers, wall=wall,
            unrun=tuple(collected - set(merged_nodes)), deselected=deselected,
        )
        for marker in self.path.parent.glob(self.path.name + ".collected.*"):
            try:
                marker.unlink()
            except OSError:
                pass
        try:
            self._write_progress()
        except OSError:
            pass


def pytest_addoption(parser: object) -> None:
    parser.addoption('--os-node-root',default=None)
    parser.addoption('--os-node-world',default=None)
    parser.addoption(  # type: ignore[attr-defined]
        TRACE_OPTION,
        action="store",
        default=None,
        dest="os_node_trace",
        help="Write reported pytest node ids for os_organism member coverage",
    )


def _worker_identity(config: object) -> tuple[str | None, int]:
    """This process's xdist worker id and the session's worker count.

    `workerinput` is xdist's own handover and carries both, so it is read first;
    the environment variables it also exports are the fallback for a worker that
    reaches this plugin before `config.workerinput` is attached. A controller
    and a serial run have neither, and report 0 workers.
    """
    workerinput = getattr(config, "workerinput", None)
    worker_id = None
    workers = 0
    if isinstance(workerinput, dict):
        worker_id = str(workerinput.get("workerid") or "") or None
        count = workerinput.get("workercount")
        if isinstance(count, int):
            workers = max(0, count)
    if worker_id is None:
        worker_id = os.environ.get("PYTEST_XDIST_WORKER") or None
    if not workers:
        try:
            workers = max(0, int(os.environ.get("PYTEST_XDIST_WORKER_COUNT", "0")))
        except ValueError:
            workers = 0
    return worker_id, workers


def pytest_configure(config: object) -> None:
    _check_provider_origin()
    path_text = config.getoption("os_node_trace", default=None)  # type: ignore[attr-defined]
    if not path_text:
        return
    worker_id, workers = _worker_identity(config)
    plugin = _NodeTracePlugin(Path(path_text), worker_id, workers)
    root=config.getoption('os_node_root',default=None)
    world=config.getoption('os_node_world',default=None)
    if bool(root)!=bool(world) or (world is not None and world!='devinfra'):
        raise RuntimeError('UNKNOWN_REPOSITORY_TRACE_WORLD')
    plugin.repository_root=root
    plugin.repository_world=world
    config.pluginmanager.register(plugin, "gepetto-node-trace")  # type: ignore[attr-defined]


_PROVIDER_BINDING = None


def _check_provider_origin():
    global _PROVIDER_BINDING
    if _PROVIDER_BINDING is None:
        root = os.environ.get("OS_DEVINFRA_PROVIDER_PRODUCT_ROOT")
        _PROVIDER_BINDING = ({name: os.environ["OS_DEVINFRA_PROVIDER_" + name]
            for name in ("PRODUCT_ROOT", "TOOL_ROOT", "PYTHON", "LOCK", "LOCK_SHA256")}
            if root else {})
    if not _PROVIDER_BINDING:
        return
    from os_devinfra.devtools.provenance import check_provider
    binding = _PROVIDER_BINDING
    result = check_provider(binding["PRODUCT_ROOT"], binding["TOOL_ROOT"],
        expected_python=binding["PYTHON"], lock_path=binding["LOCK"],
        lock_sha256=binding["LOCK_SHA256"])
    if not result.ok:
        raise RuntimeError("provider provenance failed: " + result.render())


def pytest_sessionfinish(session, exitstatus):
    # Collection and fixtures can import modules after the startup guard.
    _check_provider_origin()
