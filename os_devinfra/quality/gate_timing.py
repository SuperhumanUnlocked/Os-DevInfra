"""Record gate cost; PASS-wall history also supplies provider timeout bounds.

The store lives in the Product's Git common directory, beside the exports and
caches DevInfra already keeps there: `<common>/gepetto-devinfra/timing/`
(BL-206 AP-A3). Every lane of one repository shares that directory, so the
trend spans them as it did, and emptying the DevInfra temp root no longer
erases the history the timeout decision reads. It is resolved from the
explicit Product root only (`store_root`), never from cwd, the temp-root
variable or the system temp. Being under Git's own directory it is outside
every tracked and untracked file, so `collect_development_changeset` and the
source probes around a provider never see it.

Attribution and reports are diagnostic. PASS walls are operational timeout
inputs. `record_batch` and `read_report` are TOTAL -- they answer, or
they answer `no baseline`, and they never raise into the path that decides a
verdict.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .identity import ContractError, digest_payload
from .member_coverage import member_selector, selector_matches_nodeid

SCHEMA_ID = "gepetto-gate-timing-v1"
WINDOW = 3
_SECONDS_PRECISION = 6

#: Statuses a report can carry. `MEASURED` is the only one that has a delta.
MEASURED = "measured"
NO_BASELINE = "no baseline"
BASIS_CHANGED = "basis changed"
#: BL-147 AP-5 (PL R1). A store another writer holds past the busy budget. It is
#: an answer about the STORE -- reported with its reason, never renamed aside and
#: never a verdict about the gate (P8; the planner treats this module as bounded
#: diagnostics precisely because it cannot alter a receipt).
STORE_BLOCKED = "store blocked"

#: PL R1: `database is locked` is waited out for at most this long, then refused.
BUSY_BUDGET_SECONDS = 30.0
_BUSY_RETRY_SECONDS = 0.25
#: SQLite's own per-statement wait, inside the budget above.
_BUSY_TIMEOUT_SECONDS = 5.0


class StoreBusy(sqlite3.OperationalError):
    """The store stayed locked by another writer for the whole busy budget."""


def _is_busy(error: BaseException) -> bool:
    """`database is locked` / `database is busy` -- contention, never corruption."""
    if isinstance(error, StoreBusy):
        return True
    if not isinstance(error, sqlite3.OperationalError):
        return False
    text = str(error).lower()
    return "locked" in text or "busy" in text


#: Below the Product Git common directory (BL-206 AP-A3).
STORE_RELATIVE = Path("gepetto-devinfra") / "timing"
STORE_NAME = "gate-timing.sqlite3"
#: `execution.TIMEOUT_TABLE`'s `git` row, restated: this module cannot import
#: `execution`, which imports it.
_GIT_SECONDS = 120


class StoreLocationUnresolved(Exception):
    """No store location for this call: answered as STORE_BLOCKED, never raised
    into a verdict and never replaced by another location."""


def store_root(product_root: Path | str | None) -> Path:
    """`<Product Git common dir>/gepetto-devinfra/timing`: the ONE resolver.

    From the explicit Product root only, which must be the top level of its
    worktree (lane 2 resolves to lane 1's common directory, as Git says). No
    fallback of any kind: anything else raises `StoreLocationUnresolved`.
    """
    if product_root is None:
        raise StoreLocationUnresolved("no Product root given")
    root = Path(product_root)
    if not root.is_absolute():
        raise StoreLocationUnresolved(f"Product root is not absolute: {root}")
    root = root.resolve()
    if not root.is_dir():
        raise StoreLocationUnresolved(f"Product root is not a directory: {root}")
    from ..revisions import _git_environment

    def git(*args: str) -> str:
        try:
            completed = subprocess.run(
                ["git", "--no-replace-objects", "-C", str(root), *args],
                env=_git_environment(), capture_output=True, text=True,
                timeout=_GIT_SECONDS, check=False,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise StoreLocationUnresolved(f"git {args[-1]}: {error}") from error
        value = completed.stdout.strip()
        if completed.returncode or not value:
            raise StoreLocationUnresolved(
                f"git {args[-1]} failed in {root}: {completed.stderr.strip()[-300:]}"
            )
        return value

    if Path(git("rev-parse", "--show-toplevel")).resolve() != root:
        raise StoreLocationUnresolved(f"not a worktree top level: {root}")
    common = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir"))
    return common.resolve() / STORE_RELATIVE


def store_path(product_root: Path | str | None) -> Path:
    return store_root(product_root) / STORE_NAME


def _target(path: Path | None, product_root: Path | str | None) -> Path:
    """An explicit store file (self-tests, `--db`) wins; else the resolved one."""
    return Path(path) if path is not None else store_path(product_root)


def _blocked(error: StoreLocationUnresolved) -> str:
    return f"store location unresolved: {error}"


# --- the observation ------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BatchTiming:
    """One completed provider batch, as the attestation path saw it.

    `node_*` and the folded maps are empty for a provider that runs no pytest
    (the PowerShell smoke member has one wall time and nothing else), which is
    exactly why the wall time is the level every provider carries.
    """

    run_id: str
    gate: str
    lane_id: str
    privilege: str
    serialized: bool
    batch_id: str
    provider: str
    basis: str
    plan_digest: str
    catalog_digest: str
    invocation_identity: str
    receipt_digest: str
    outcome: str
    wall_seconds: float
    workers: int = 0
    member_count: int = 0
    node_seconds: float | None = None
    node_count: int | None = None
    families: Mapping[str, tuple[float, int]] = field(default_factory=dict)
    members: Mapping[tuple[str, str], tuple[float, int]] = field(default_factory=dict)
    # BL-147 AP-5 (PL R1). `allocated` is the disjoint share -- each distinct
    # node's seconds split 1/k over the k Families it matched -- so it sums to
    # `node_seconds`; `families` stays the fan-out view used for selection.
    allocated: Mapping[str, float] = field(default_factory=dict)
    domains: Mapping[str, str] = field(default_factory=dict)
    #: When the executor started (UTC ISO), and the batch launch began.
    started_utc: str = ""
    batch_started_utc: str = ""
    #: (phase, start offset s, seconds), in the order they happened.
    phases: tuple[tuple[str, float, float], ...] = ()


@dataclass(frozen=True, slots=True)
class Delta:
    seconds: float
    percent: float


@dataclass(frozen=True, slots=True)
class FamilyReport:
    family_id: str
    seconds: float
    previous_seconds: float | None
    delta: Delta | None


@dataclass(frozen=True, slots=True)
class BatchReport:
    """What the operator is shown: current, delta to the most recent, trend.

    `comparable` is false when the execution SHAPE differs from the entry being
    compared against -- a serial run against a parallel one is a real 4.5x that
    says nothing about the code. The basis fixes the member set and the batch
    form (contract D6); the comparability rule is where execution shape is
    refused, because putting it in the basis would fragment the window instead.
    """

    status: str
    wall_seconds: float
    previous_seconds: float | None
    delta: Delta | None
    trend: tuple[float, ...]
    comparable: bool
    reason: str
    families: tuple[FamilyReport, ...]
    detail: str = ""


def _round(value: float) -> float:
    return round(float(value), _SECONDS_PRECISION)


def _delta(current: float, previous: float | None) -> Delta | None:
    if previous is None:
        return None
    change = _round(current - previous)
    percent = _round(100.0 * change / previous) if previous else 0.0
    return Delta(change, percent)


# --- basis, and the node -> member -> family fold -------------------------


def basis_fingerprint(
    *,
    provider: str,
    members: Iterable[tuple[str, str]],
    scope: Sequence[str] = (),
    deselected: Sequence[str] = (),
) -> str:
    """Member set and batch form, and deliberately nothing else.

    NOT the batch id. `planner._batch_id` hashes the ExecutionContext too, so it
    changes with lane, execution owner, privilege AND serialization -- a window
    keyed on it would fragment into one-entry windows and never produce a trend.
    Execution shape is recorded on the row and handled by the comparability
    rule instead.
    """
    identity = digest_payload("gate-timing-basis-v1", {
        "deselected": sorted(deselected),
        "members": sorted([list(item) for item in members]),
        "provider": provider,
        "scope": list(scope),
    })
    return identity.partition(":")[2][:20]


def _matched_nodes(
    members: Iterable[tuple[str, str]],
    durations: Mapping[str, float],
    selectors: Mapping[tuple[str, str], Sequence[str]] | None,
) -> dict[tuple[str, str], dict[str, None]]:
    """Match unique logical references using one authoritative address mapping.

    Raw-selector callers retain their original behavior. Executors supply
    declaration-resolved selectors; a missing entry must not guess an alias.
    The trace loader owns producer deduplication, not this address matcher.
    """
    matched = {}
    for reference in sorted(set(members)):
        if selectors is None:
            try:
                addresses = (member_selector(reference[1]),)
            except ContractError:
                continue
        else:
            addresses = selectors[reference]
        matched[reference] = dict.fromkeys(
            node for node in durations
            if any(selector_matches_nodeid(address, node) for address in addresses)
        )
    return matched


def fold_durations(
    members: Iterable[tuple[str, str]],
    durations: Mapping[str, float],
    *,
    selectors: Mapping[tuple[str, str], Sequence[str]] | None = None,
) -> tuple[dict[str, tuple[float, int]], dict[tuple[str, str], tuple[float, int]], float, int]:
    """Node durations attributed to members and families.

    Executors supply declaration-resolved physical selectors while result
    keys remain logical. Raw-selector callers use the boundary-aware matcher.

    A node can match SEVERAL members, legitimately and across families:
    `test_lane_exec.py` feeds both `dev.gate_declaration` and
    `dev.basetemp_privilege_isolation`. Attribution therefore FANS OUT -- each
    member really did wait for that node -- while the batch total counts each
    node ONCE. The gap between them is the overlap, and the invariant
    `sum(family) >= node_seconds` stays visible rather than being hidden by a
    "most specific match" rule that would silently discard a second family's
    real evidence.

    Returns ``(families, members, distinct_node_seconds, distinct_node_count)``.
    """
    families: dict[str, tuple[float, int]] = {}
    per_member: dict[tuple[str, str], tuple[float, int]] = {}
    seen: set[str] = set()
    for (family_id, member_id), nodes in _matched_nodes(members, durations, selectors).items():
        total = sum(durations[node] for node in nodes)
        count = len(nodes)
        seen.update(nodes)
        per_member[(family_id, member_id)] = (_round(total), count)
        family_total, family_count = families.get(family_id, (0.0, 0))
        families[family_id] = (_round(family_total + total), family_count + count)
    distinct = _round(sum(durations[nodeid] for nodeid in seen))
    return families, per_member, distinct, len(seen)


def allocate_durations(
    members: Iterable[tuple[str, str]],
    durations: Mapping[str, float],
    *,
    selectors: Mapping[tuple[str, str], Sequence[str]] | None = None,
) -> dict[str, float]:
    """BL-147 AP-5 (PL R1): node seconds split 1/k over the node's Families.

    The same production mapping as `fold_durations`, but DISJOINT: a node that
    k Families matched gives each of them seconds/k, so the allocations sum to
    the distinct node seconds of the batch -- the "100 % of attributed node
    work" AC6 asks for -- where the fan-out view sums to more. Unrounded until
    the end, so the rounding error is bounded by one micro-second per Family.
    """
    matches = _matched_nodes(members, durations, selectors)
    allocated: dict[str, float] = {}
    for nodeid, seconds in durations.items():
        owners = sorted({
            family_id for (family_id, _member), nodes in matches.items()
            if nodeid in nodes
        })
        if not owners:
            continue
        share = float(seconds) / len(owners)
        for family_id in owners:
            allocated[family_id] = allocated.get(family_id, 0.0) + share
    return {family_id: _round(value) for family_id, value in sorted(allocated.items())}


# --- storage --------------------------------------------------------------

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS schema_meta ("
    " key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS run ("
    " run_id TEXT PRIMARY KEY,"
    " started_utc TEXT NOT NULL,"
    " gate TEXT NOT NULL,"
    " lane_id TEXT NOT NULL,"
    " privilege TEXT NOT NULL,"
    " serialized INTEGER NOT NULL,"
    " gate_seconds REAL)",
    "CREATE TABLE IF NOT EXISTS batch_run ("
    " batch_run_id INTEGER PRIMARY KEY AUTOINCREMENT,"
    " run_id TEXT NOT NULL REFERENCES run(run_id) ON DELETE CASCADE,"
    " completed_utc TEXT NOT NULL,"
    " gate TEXT NOT NULL,"
    " batch_id TEXT NOT NULL,"
    " provider TEXT NOT NULL,"
    " basis TEXT NOT NULL,"
    " plan_digest TEXT NOT NULL,"
    " catalog_digest TEXT NOT NULL,"
    " invocation_identity TEXT NOT NULL,"
    " receipt_digest TEXT NOT NULL,"
    " outcome TEXT NOT NULL,"
    " wall_seconds REAL NOT NULL,"
    " node_seconds REAL,"
    " node_count INTEGER,"
    " member_count INTEGER NOT NULL,"
    " workers INTEGER NOT NULL,"
    " serialized INTEGER NOT NULL)",
    "CREATE INDEX IF NOT EXISTS batch_run_window ON batch_run(basis, batch_run_id)",
    "CREATE INDEX IF NOT EXISTS batch_run_lineage ON batch_run(gate, provider, batch_run_id)",
    "CREATE TABLE IF NOT EXISTS family_seconds ("
    " batch_run_id INTEGER NOT NULL REFERENCES batch_run(batch_run_id) ON DELETE CASCADE,"
    " family_id TEXT NOT NULL,"
    " attributed_seconds REAL NOT NULL,"
    " node_count INTEGER NOT NULL,"
    " PRIMARY KEY (batch_run_id, family_id))",
    "CREATE INDEX IF NOT EXISTS family_window ON family_seconds(family_id, batch_run_id)",
    "CREATE TABLE IF NOT EXISTS member_seconds ("
    " batch_run_id INTEGER NOT NULL REFERENCES batch_run(batch_run_id) ON DELETE CASCADE,"
    " family_id TEXT NOT NULL,"
    " member_id TEXT NOT NULL,"
    " seconds REAL NOT NULL,"
    " node_count INTEGER NOT NULL,"
    " PRIMARY KEY (batch_run_id, family_id, member_id))",
    # BL-147 AP-5 (PL R1/R3): the measured phases of one batch.
    "CREATE TABLE IF NOT EXISTS batch_phase ("
    " batch_run_id INTEGER NOT NULL REFERENCES batch_run(batch_run_id) ON DELETE CASCADE,"
    " phase TEXT NOT NULL,"
    " start_seconds REAL NOT NULL,"
    " seconds REAL NOT NULL,"
    " PRIMARY KEY (batch_run_id, phase))",
)

#: BL-147 AP-5. ADDITIVE columns, applied in place to a v1 store: every one is
#: nullable, and every existing writer names its columns, so a lane still on the
#: previous code keeps writing (leaving these NULL) and the schema id stays v1.
_ADDED_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("run", "finished_utc", "TEXT"),
    ("batch_run", "started_utc", "TEXT"),
    ("family_seconds", "allocated_seconds", "REAL"),
    ("family_seconds", "domain", "TEXT"),
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def quarantine(path: Path) -> Path | None:
    """Move a VERIFIED-unusable store aside, with its WAL, and rebuild after.

    Renamed rather than deleted: a corrupt store is the only evidence of
    whatever corrupted it. Its `-wal`/`-shm` travel with it (BL-147 AP-5): the
    copy without its log would be missing exactly the commits that had not been
    checkpointed yet. Copies are DECLARED_PERSISTENT and never pruned here.
    """
    if not path.exists():
        return None
    target = path.with_name(f"{path.name}.corrupt-{_utc_now().replace(':', '')}")
    try:
        os.replace(path, target)
    except OSError:
        return None
    for suffix in ("-wal", "-shm"):
        companion = path.with_name(path.name + suffix)
        try:
            if companion.exists():
                os.replace(companion, target.with_name(target.name + suffix))
        except OSError:
            try:
                companion.unlink()
            except OSError:
                pass
    return target


def verified_unusable(path: Path) -> str | None:
    """Why this store is PROVABLY unusable, or None if it is not (PL R1).

    Lock is not corruption: a store that only failed because another writer
    held it answers None here and is never renamed. Verified means one of:
    the name is not a regular file, SQLite refuses the file as a database,
    `quick_check` reports damage, or the store declares a foreign schema.
    """
    if not path.exists():
        return None
    if not path.is_file():
        return "not a regular file"
    try:
        probe = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=5.0)
    except sqlite3.Error as error:
        return None if _is_busy(error) else f"cannot open: {error}"
    try:
        rows = probe.execute("PRAGMA quick_check").fetchall()
        if rows != [("ok",)]:
            return f"quick_check: {rows[:3]!r}"
        tables = {row[0] for row in probe.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
        if "schema_meta" in tables:
            row = probe.execute("SELECT value FROM schema_meta WHERE key='schema'").fetchone()
            if row is not None and row[0] != SCHEMA_ID:
                return f"foreign schema {row[0]!r}"
        return None
    except sqlite3.Error as error:
        return None if _is_busy(error) else f"unreadable: {error}"
    finally:
        probe.close()


def _migrate(connection: sqlite3.Connection) -> None:
    for table, column, kind in _ADDED_COLUMNS:
        present = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
        if column not in present:
            connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")


def connect(path: Path, *, create: bool = True) -> sqlite3.Connection:
    """A WAL connection with the schema applied. Raises; callers guard.

    Writes only what is missing (BL-147 AP-5): an up-to-date store is opened
    without taking the write lock, so a READ can no longer be the thing that
    finds the store locked.
    """
    target = Path(path)
    if create:
        target.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(target, timeout=_BUSY_TIMEOUT_SECONDS, isolation_level=None)
    try:
        connection.execute(f"PRAGMA busy_timeout={int(_BUSY_TIMEOUT_SECONDS * 1000)}")
        if connection.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal":
            connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
        if not {"schema_meta", "run", "batch_run", "family_seconds",
                "member_seconds", "batch_phase"} <= tables:
            for statement in _SCHEMA:
                connection.execute(statement)
        row = connection.execute(
            "SELECT value FROM schema_meta WHERE key='schema'"
        ).fetchone()
        if row is None:
            connection.execute(
                "INSERT OR IGNORE INTO schema_meta(key, value) VALUES('schema', ?)",
                (SCHEMA_ID,),
            )
            row = connection.execute(
                "SELECT value FROM schema_meta WHERE key='schema'"
            ).fetchone()
        if row is None or row[0] != SCHEMA_ID:
            raise sqlite3.DatabaseError(
                f"gate timing store declares schema {row and row[0]!r}, not {SCHEMA_ID!r}"
            )
        _migrate(connection)
    except Exception:
        connection.close()
        raise
    return connection


def _open_or_rebuild(path: Path) -> sqlite3.Connection:
    """Open; wait out a lock (bounded); rename aside only a verified-bad store.

    PL R1: `database is locked` is contention. It is retried until
    `BUSY_BUDGET_SECONDS` have passed and then refused as `StoreBusy` -- never
    quarantined. Any other open failure is quarantined only when
    `verified_unusable` proves the file bad; otherwise it is raised as it is.
    """
    target = Path(path)
    deadline = time.monotonic() + BUSY_BUDGET_SECONDS
    last: BaseException | None = None
    while True:
        try:
            return connect(target)
        except sqlite3.DatabaseError as error:
            last = error
            if _is_busy(error):
                if time.monotonic() >= deadline:
                    raise StoreBusy(
                        f"database is locked after {BUSY_BUDGET_SECONDS:g} s: {error}"
                    ) from error
                time.sleep(_BUSY_RETRY_SECONDS)
                continue
            if verified_unusable(target) is None:
                raise
            quarantine(target)
            break
    try:
        return connect(target)
    except sqlite3.DatabaseError as error:
        raise error from last


def connect_readonly(path: Path) -> sqlite3.Connection | None:
    """History reads that can neither write, migrate nor quarantine.

    None when there is no store yet. Used for the live plan value and the
    timeout history, which must never be the reason a store changes.
    """
    target = Path(path)
    if not target.is_file():
        return None
    connection = sqlite3.connect(f"file:{target.as_posix()}?mode=ro", uri=True, timeout=5.0)
    connection.execute("PRAGMA busy_timeout=5000")
    return connection


# --- write ----------------------------------------------------------------


def _keep_ids(connection: sqlite3.Connection, basis: str) -> set[int]:
    """The batch_run rows the window rules keep, as a union of two windows.

    Per basis, and per (family, basis): a family's members can be split across
    providers -- `dev.gate_evidence_verified` keeps its `process` members on the
    `pytest` provider while other families' members are substituted into
    full-pytest -- so a family's window can outlive the batch window it started
    in, and dropping it would break "exactly the last 3 per family".
    """
    keep = {
        row[0] for row in connection.execute(
            "SELECT batch_run_id FROM batch_run WHERE basis=?"
            " ORDER BY batch_run_id DESC LIMIT ?",
            (basis, WINDOW),
        )
    }
    families = [
        row[0] for row in connection.execute(
            "SELECT DISTINCT f.family_id FROM family_seconds f"
            " JOIN batch_run b ON b.batch_run_id = f.batch_run_id WHERE b.basis=?",
            (basis,),
        )
    ]
    for family_id in families:
        keep |= {
            row[0] for row in connection.execute(
                "SELECT f.batch_run_id FROM family_seconds f"
                " JOIN batch_run b ON b.batch_run_id = f.batch_run_id"
                " WHERE f.family_id=? AND b.basis=?"
                " ORDER BY f.batch_run_id DESC LIMIT ?",
                (family_id, basis, WINDOW),
            )
        }
    return keep


def _begin_immediate(connection: sqlite3.Connection) -> None:
    """Take the write lock, waiting out contention for at most the busy budget."""
    deadline = time.monotonic() + BUSY_BUDGET_SECONDS
    while True:
        try:
            connection.execute("BEGIN IMMEDIATE")
            return
        except sqlite3.OperationalError as error:
            if not _is_busy(error):
                raise
            if time.monotonic() >= deadline:
                raise StoreBusy(
                    f"database is locked after {BUSY_BUDGET_SECONDS:g} s: {error}"
                ) from error
            time.sleep(_BUSY_RETRY_SECONDS)


def record_batch_unguarded(
    timing: BatchTiming, *, path: Path | None = None, product_root: Path | None = None,
) -> BatchReport:
    """Persist one completed batch and return its report. May raise."""
    connection = _open_or_rebuild(_target(path, product_root))
    try:
        # The report is read BEFORE the insert: the comparison is against the
        # window as it stood, not against a window this run has already joined.
        report = _read_report(connection, timing)
        _begin_immediate(connection)
        try:
            # BL-147 AP-5 (PL R1): `started_utc` is the executor's real start when
            # the caller measured one; the insert time only as a legacy fallback.
            connection.execute(
                "INSERT OR IGNORE INTO run(run_id, started_utc, gate, lane_id,"
                " privilege, serialized) VALUES(?,?,?,?,?,?)",
                (
                    timing.run_id, timing.started_utc or _utc_now(), timing.gate,
                    timing.lane_id, timing.privilege, int(timing.serialized),
                ),
            )
            cursor = connection.execute(
                "INSERT INTO batch_run(run_id, completed_utc, gate, batch_id, provider,"
                " basis, plan_digest, catalog_digest, invocation_identity, receipt_digest,"
                " outcome, wall_seconds, node_seconds, node_count, member_count, workers,"
                " serialized, started_utc) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    timing.run_id, _utc_now(), timing.gate, timing.batch_id,
                    timing.provider, timing.basis, timing.plan_digest,
                    timing.catalog_digest, timing.invocation_identity,
                    timing.receipt_digest, timing.outcome, _round(timing.wall_seconds),
                    None if timing.node_seconds is None else _round(timing.node_seconds),
                    timing.node_count, timing.member_count, int(timing.workers),
                    int(timing.serialized), timing.batch_started_utc or None,
                ),
            )
            batch_run_id = int(cursor.lastrowid or 0)
            family_ids = sorted(set(timing.families) | set(timing.allocated))
            connection.executemany(
                "INSERT INTO family_seconds(batch_run_id, family_id, attributed_seconds,"
                " node_count, allocated_seconds, domain) VALUES(?,?,?,?,?,?)",
                [
                    (
                        batch_run_id, family_id,
                        _round(timing.families.get(family_id, (0.0, 0))[0]),
                        timing.families.get(family_id, (0.0, 0))[1],
                        (None if family_id not in timing.allocated
                         else _round(timing.allocated[family_id])),
                        timing.domains.get(family_id),
                    )
                    for family_id in family_ids
                ],
            )
            connection.executemany(
                "INSERT OR REPLACE INTO batch_phase(batch_run_id, phase, start_seconds,"
                " seconds) VALUES(?,?,?,?)",
                [
                    (batch_run_id, name, _round(start), _round(seconds))
                    for name, start, seconds in timing.phases
                ],
            )
            connection.executemany(
                "INSERT INTO member_seconds(batch_run_id, family_id, member_id, seconds,"
                " node_count) VALUES(?,?,?,?,?)",
                [
                    (batch_run_id, family_id, member_id, _round(seconds), count)
                    for (family_id, member_id), (seconds, count)
                    in sorted(timing.members.items())
                ],
            )
            # Insert first, evict second, one transaction -- "the oldest is
            # evicted AFTER completion", literally.
            keep = _keep_ids(connection, timing.basis)
            doomed = [
                row[0] for row in connection.execute(
                    "SELECT batch_run_id FROM batch_run WHERE basis=?", (timing.basis,)
                )
                if row[0] not in keep
            ]
            if doomed:
                connection.executemany(
                    "DELETE FROM batch_run WHERE batch_run_id=?",
                    [(item,) for item in doomed],
                )
            connection.execute(
                "DELETE FROM run WHERE run_id NOT IN (SELECT run_id FROM batch_run)"
            )
            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise
        return report
    finally:
        connection.close()


def record_batch(
    timing: BatchTiming, *, path: Path | None = None, product_root: Path | None = None,
) -> BatchReport:
    """Total wrapper. A store defect can slow a gate down, never decide it.

    The broad catch is the point, not carelessness: an exception escaping here
    would turn a green batch into an EXECUTION_ERROR, which is exactly the
    failure -- measurement history deciding a verdict -- that P8 forbids and
    that this whole store exists downstream of.
    """
    try:
        return record_batch_unguarded(timing, path=path, product_root=product_root)
    except Exception as error:  # noqa: BLE001 - see docstring
        if isinstance(error, StoreLocationUnresolved):
            # BL-206 AP-A3: no location is an answer about the store.
            return BatchReport(
                status=STORE_BLOCKED, wall_seconds=_round(timing.wall_seconds),
                previous_seconds=None, delta=None, trend=(), comparable=False,
                reason=_blocked(error), families=(),
            )
        if _is_busy(error):
            # PL R1: contention is reported as what it is, with its reason, and
            # the store is left exactly where it was.
            return BatchReport(
                status=STORE_BLOCKED,
                wall_seconds=_round(timing.wall_seconds),
                previous_seconds=None,
                delta=None,
                trend=(),
                comparable=False,
                reason="database is locked",
                families=(),
                detail=f"{type(error).__name__}: {error}",
            )
        return BatchReport(
            status=NO_BASELINE,
            wall_seconds=_round(timing.wall_seconds),
            previous_seconds=None,
            delta=None,
            trend=(),
            comparable=False,
            reason="store unavailable",
            families=(),
            detail=f"{type(error).__name__}: {error}",
        )


def close_run(
    run_id: str, seconds: float, *, path: Path | None = None, accumulate: bool = False,
    product_root: Path | None = None,
) -> bool:
    """Record the gate total (L4). Separate from every batch's wall time.

    The gate total covers provenance, shell resolution and basetemp removal,
    which no batch owns, so it is never summed into `batch_run.wall_seconds`.
    BL-147 AP-5 (PL R1): the close time is recorded beside it as `finished_utc`.
    """
    try:
        connection = _open_or_rebuild(_target(path, product_root))
    except Exception:
        return False
    try:
        _begin_immediate(connection)
        try:
            # `accumulate`: a T3 run is several `execute` invocations under one
            # run id, and its gate total is their sum.
            connection.execute(
                "UPDATE run SET gate_seconds=CASE WHEN ? THEN COALESCE(gate_seconds, 0) + ?"
                " ELSE ? END, finished_utc=? WHERE run_id=?",
                (int(accumulate), _round(seconds), _round(seconds), _utc_now(), run_id),
            )
            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise
        return True
    except Exception:
        return False
    finally:
        connection.close()


# --- read -----------------------------------------------------------------


def _read_report(connection: sqlite3.Connection, timing: BatchTiming) -> BatchReport:
    rows = connection.execute(
        "SELECT batch_run_id, wall_seconds, workers, serialized FROM batch_run"
        " WHERE basis=? ORDER BY batch_run_id DESC LIMIT ?",
        (timing.basis, WINDOW),
    ).fetchall()
    current = _round(timing.wall_seconds)

    if not rows:
        # No window for this basis. Whether that is a first sighting or a
        # changed member set is decided by the LINEAGE -- same gate, same
        # provider -- because the basis and the batch id both move when the
        # member set does, so a batch-keyed test could never fire.
        prior = connection.execute(
            "SELECT basis, member_count FROM batch_run WHERE gate=? AND provider=?"
            " ORDER BY batch_run_id DESC LIMIT 1",
            (timing.gate, timing.provider),
        ).fetchone()
        if prior is None:
            return BatchReport(
                NO_BASELINE, current, None, None, (), False, "no stored run", (),
            )
        return BatchReport(
            BASIS_CHANGED, current, None, None, (), False,
            f"members {prior[1]} -> {timing.member_count}", (),
            detail=f"previous basis {prior[0]}",
        )

    trend = tuple(_round(row[1]) for row in reversed(rows))
    latest_id, previous_seconds, workers, serialized = rows[0]
    previous_seconds = _round(previous_seconds)

    # Comparability: the basis fixes WHAT ran, this fixes HOW. A serial run
    # against a parallel one is a real multiple that says nothing about the code.
    if int(serialized) != int(timing.serialized):
        return BatchReport(
            MEASURED, current, previous_seconds, None, trend, False,
            f"serialized {bool(serialized)} -> {timing.serialized}", (),
        )
    if int(workers) != int(timing.workers):
        return BatchReport(
            MEASURED, current, previous_seconds, None, trend, False,
            f"workers {workers} -> {timing.workers}", (),
        )

    previous_families = {
        row[0]: _round(row[1]) for row in connection.execute(
            "SELECT family_id, attributed_seconds FROM family_seconds WHERE batch_run_id=?",
            (latest_id,),
        )
    }
    families = tuple(sorted(
        (
            FamilyReport(
                family_id,
                _round(seconds),
                previous_families.get(family_id),
                _delta(_round(seconds), previous_families.get(family_id)),
            )
            for family_id, (seconds, _count) in timing.families.items()
        ),
        key=lambda item: (-item.seconds, item.family_id),
    ))
    return BatchReport(
        MEASURED, current, previous_seconds, _delta(current, previous_seconds),
        trend, True, "", families,
    )


def read_report(
    timing: BatchTiming, *, path: Path | None = None, product_root: Path | None = None,
) -> BatchReport:
    """The report this batch would get, without writing anything. Total."""
    try:
        connection = _open_or_rebuild(_target(path, product_root))
    except Exception as error:  # noqa: BLE001 - never blocks a gate
        if isinstance(error, StoreLocationUnresolved):
            return BatchReport(
                STORE_BLOCKED, _round(timing.wall_seconds), None, None, (), False,
                _blocked(error), (),
            )
        busy = _is_busy(error)
        return BatchReport(
            STORE_BLOCKED if busy else NO_BASELINE,
            _round(timing.wall_seconds), None, None, (), False,
            "database is locked" if busy else "store unavailable", (),
            detail=f"{type(error).__name__}: {error}",
        )
    try:
        return _read_report(connection, timing)
    except Exception as error:  # noqa: BLE001 - never blocks a gate
        return BatchReport(
            NO_BASELINE, _round(timing.wall_seconds), None, None, (), False,
            "store unreadable", (), detail=f"{type(error).__name__}: {error}",
        )
    finally:
        connection.close()


def _trend_value(seconds: float) -> str:
    """One stored trend entry, printed so that a real measurement never reads as
    a missing one.

    BL-138 AP-6 WO-5: an ELEVATED line printed `trend 0.00 / 0.00 / 0.00`
    beside `not comparable`. The three rows were real -- 0.002519, 0.002040 and
    0.002202 s, stored at the six decimals the store keeps -- and `.2f`
    flattened every one of them to a value the store uses for nothing. An
    operator reading that block cannot tell a sub-millisecond window from an
    empty one, which is the single thing the trend exists to show.

    So the two-decimal form is kept for everything a gate can feel, and
    anything below a centisecond falls back to significant digits. The line is
    either absent (no window) or the stored numbers; it is never a row of
    zeros.
    """
    return f"{seconds:.2f}" if abs(seconds) >= 0.01 else f"{seconds:.3g}"


def render(report: BatchReport, *, label: str = "") -> str:
    """The operator-facing block. Plain text, no ANSI: it goes to stderr next to
    a D8 result block whose bytes are asserted, and an escape sequence anywhere
    near that stream is a defect."""
    head = f"[*] {label}" if label else "[*] batch"
    lines = [f"{head}  wall {report.wall_seconds:.2f} s"]
    if report.status == NO_BASELINE:
        lines[0] += f"  ({NO_BASELINE}: {report.reason})"
        return "\n".join(lines)
    if report.status == BASIS_CHANGED:
        lines[0] += f"  ({BASIS_CHANGED} - window reset; {report.reason})"
        return "\n".join(lines)
    if report.status == STORE_BLOCKED:
        lines[0] += f"  ({STORE_BLOCKED}: {report.reason}; not recorded)"
        return "\n".join(lines)
    if not report.comparable:
        lines[0] += f"  (not comparable: {report.reason})"
    elif report.delta is not None and report.previous_seconds is not None:
        lines[0] += (
            f"  (prev {report.previous_seconds:.2f} s"
            f"  {report.delta.seconds:+.2f} s  {report.delta.percent:+.1f} %)"
        )
    if report.trend:
        lines.append(
            "    trend " + " / ".join(_trend_value(item) for item in report.trend)
        )
    for item in report.families[:5]:
        line = f"      {item.family_id:<42} {item.seconds:8.2f} s"
        if item.delta is not None:
            line += f"  ({item.delta.seconds:+.2f} s  {item.delta.percent:+.1f} %)"
        lines.append(line)
    return "\n".join(lines)


# --- history: plan value and timeout basis (BL-147 AP-5) -------------------


def comparable_walls(
    *,
    gate: str,
    provider: str,
    catalog_digest: str,
    basis: str,
    path: Path | None = None,
    product_root: Path | None = None,
) -> tuple[float, ...]:
    """PASS walls of the retained window that are comparable to this batch.

    PL R2 names gate, provider and catalog digest; the BASIS (member set and
    batch form) is added because a one-member batch of the same provider and
    catalog is not a plan for a forty-member one -- as a plan value it would
    mislead, and as a timeout basis it would kill a healthy run. Only PASS rows:
    a failed or killed run's wall is not what the batch costs. Read-only, total:
    no store, a locked store or a damaged one all answer "no history".
    """
    try:
        connection = connect_readonly(_target(path, product_root))
    except (sqlite3.Error, StoreLocationUnresolved):
        return ()
    if connection is None:
        return ()
    try:
        rows = connection.execute(
            "SELECT wall_seconds FROM batch_run WHERE gate=? AND provider=?"
            " AND catalog_digest=? AND basis=? AND outcome='PASS'"
            " ORDER BY batch_run_id DESC LIMIT ?",
            (gate, provider, catalog_digest, basis, WINDOW),
        ).fetchall()
    except sqlite3.Error:
        return ()
    finally:
        connection.close()
    return tuple(_round(row[0]) for row in rows)


def plan_seconds(walls: Sequence[float]) -> float | None:
    """The plan value: the median comparable wall, or nothing at all."""
    if not walls:
        return None
    ordered = sorted(walls)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return _round((ordered[middle - 1] + ordered[middle]) / 2.0)


# --- closure report (BL-147 AP-5, PL R3) -----------------------------------

CLOSURE_SCHEMA = "gepetto-gate-closure-v1"
#: The timing sidecar schemas a closure reads (v2 adds allocation and phases).
SIDECAR_SCHEMAS = ("gepetto-gate-timing-sidecar-v1", "gepetto-gate-timing-sidecar-v2")
_TOTAL_BASIS_POINTS = 10_000


def closure_path(receipt: Path) -> Path:
    """`receipt.json` -> `receipt.closure.json`, beside it (retention = receipt's)."""
    return Path(receipt).with_suffix(".closure.json")


def _shares(values: Mapping[str, int]) -> dict[str, int]:
    """Basis points (1/100 %) that sum to EXACTLY 100 % (largest remainder)."""
    total = sum(values.values())
    if total <= 0:
        return {key: 0 for key in values}
    raw = {key: value * _TOTAL_BASIS_POINTS / total for key, value in values.items()}
    floors = {key: int(item) for key, item in raw.items()}
    missing = _TOTAL_BASIS_POINTS - sum(floors.values())
    for key in sorted(raw, key=lambda item: (-(raw[item] - floors[item]), item))[:missing]:
        floors[key] += 1
    return floors


def build_closure(
    sidecars: Sequence[Mapping[str, Any]], *, plan_build_us: int | None = None,
) -> dict[str, Any]:
    """One closure over the timing sidecars of one plan's batches.

    Everything is integer micro-seconds, like the sidecars, so the result is
    canonical JSON. `allocated_us` is the disjoint node work; the Family and
    domain shares are basis points of it and sum to exactly 10 000. Overhead is
    split into the phases that were MEASURED and the `unmeasured_us` rest of
    the invocation (interpreter start, provenance, shell probe, exit) -- it is
    never estimated.
    """
    if not sidecars:
        raise ContractError("a closure needs at least one timing sidecar")
    batches = []
    families: dict[str, int] = {}
    family_domain: dict[str, str] = {}
    ordered = sorted(
        sidecars,
        key=lambda value: (str(value.get("batch_started_utc") or ""), str(value.get("batch_id"))),
    )
    for item in ordered:
        phases = [
            {"phase": str(phase["phase"]), "start_us": int(phase["start_us"]),
             "us": int(phase["us"])}
            for phase in item.get("phases", [])
        ]
        wall = int(item.get("wall_us") or 0)
        gate_us = item.get("gate_us")
        measured = sum(phase["us"] for phase in phases)
        batches.append({
            "actual_us": wall,
            "batch_id": item.get("batch_id"),
            "finished_utc": item.get("finished_utc") or None,
            "gate_us": gate_us,
            "node_us": item.get("node_seconds_us"),
            "outcome": item.get("outcome"),
            "phases": phases,
            "plan_us": item.get("plan_us"),
            "provider": item.get("provider"),
            "started_utc": item.get("started_utc") or None,
            "unmeasured_us": None if gate_us is None else max(0, int(gate_us) - measured),
            "workers": item.get("workers"),
        })
        for family in item.get("families", []):
            allocated = family.get("allocated_us")
            if allocated is None:
                continue
            key = str(family["family_id"])
            families[key] = families.get(key, 0) + int(allocated)
            family_domain[key] = str(family.get("domain") or "unknown")
    domains: dict[str, int] = {}
    for key, value in families.items():
        domains[family_domain[key]] = domains.get(family_domain[key], 0) + value
    family_shares = _shares(families)
    domain_shares = _shares(domains)
    starts = [item["started_utc"] for item in batches if item["started_utc"]]
    finishes = [item["finished_utc"] for item in batches if item["finished_utc"]]
    gate_values = [item["gate_us"] for item in batches]
    return {
        "batches": batches,
        "domains": [
            {"allocated_us": domains[key], "domain": key, "share_bp": domain_shares[key]}
            for key in sorted(domains, key=lambda item: (-domains[item], item))
        ],
        "families": [
            {"allocated_us": families[key], "domain": family_domain[key],
             "family_id": key, "share_bp": family_shares[key]}
            for key in sorted(families, key=lambda item: (-families[item], item))
        ],
        "first_start_utc": min(starts) if starts else None,
        "last_finish_utc": max(finishes) if finishes else None,
        "plan_build_us": plan_build_us,
        "plan_digests": sorted({str(item.get("plan_digest", "")) for item in sidecars}),
        "schema": CLOSURE_SCHEMA,
        "totals": {
            "actual_us": sum(item["actual_us"] for item in batches),
            "allocated_us": sum(families.values()),
            "gate_us": (None if any(value is None for value in gate_values)
                        else sum(int(value) for value in gate_values)),
        },
    }


def _seconds_text(value: Any) -> str:
    return "-" if value is None else f"{int(value) / 1_000_000:.1f}"


def render_closure(closure: Mapping[str, Any], *, top: int = 8) -> str:
    """The plain-text closure block printed at gate close. ANSI-free, and no
    line of it is a bare verdict word."""
    totals = closure["totals"]
    lines = [
        f"[*] closure  batches {len(closure['batches'])}"
        f"  actual {_seconds_text(totals['actual_us'])} s"
        f"  gate {_seconds_text(totals['gate_us'])} s"
        f"  node work {_seconds_text(totals['allocated_us'])} s",
        "    batch                       provider          plan s  actual s   gate s  unmeasured s",
    ]
    for item in closure["batches"]:
        lines.append(
            f"    {str(item['batch_id']):<27} {str(item['provider']):<17}"
            f"{_seconds_text(item['plan_us']):>7} {_seconds_text(item['actual_us']):>9}"
            f" {_seconds_text(item['gate_us']):>8} {_seconds_text(item['unmeasured_us']):>13}"
        )
        if item["phases"]:
            lines.append("      phases " + "  ".join(
                f"{phase['phase']} {_seconds_text(phase['us'])}" for phase in item["phases"]
            ))
    if closure["domains"]:
        lines.append("    domains " + "  ".join(
            f"{item['domain']} {item['share_bp'] / 100:.2f} %" for item in closure["domains"]
        ))
    for item in closure["families"][:top]:
        lines.append(
            f"      {item['family_id']:<44} {item['share_bp'] / 100:6.2f} %"
            f"  {_seconds_text(item['allocated_us'])} s"
        )
    if len(closure["families"]) > top:
        lines.append(f"      ... {len(closure['families']) - top} more Families (see the sidecar)")
    return "\n".join(lines)


def load_sidecar(path: Path) -> dict[str, Any]:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict) or value.get("schema") not in SIDECAR_SCHEMAS:
        raise ContractError(f"{path} is not a gate timing sidecar")
    return value


def _write_json_atomic(path: Path, payload: Mapping[str, Any]) -> None:
    from .identity import canonical_json

    target = Path(path)
    temporary = target.with_name(target.name + f".{os.getpid()}.tmp")
    try:
        temporary.write_bytes(canonical_json(dict(payload)) + b"\n")
        os.replace(temporary, target)
    finally:
        if temporary.exists():
            temporary.unlink()


def close_sidecar(sidecar: Path, seconds: float) -> dict[str, Any]:
    """Add the gate total to one batch's timing sidecar, write that batch's
    closure beside its receipt, and return it (PL R3: "written as a sidecar
    beside the receipt and printed at gate close")."""
    payload = load_sidecar(sidecar)
    payload["gate_us"] = int(round(float(seconds) * 1_000_000))
    payload["finished_utc"] = _utc_now()
    _write_json_atomic(sidecar, payload)
    closure = build_closure([payload])
    receipt = Path(str(sidecar).removesuffix(".timing.json") + ".json")
    _write_json_atomic(closure_path(receipt), closure)
    return closure


# --- CLI ------------------------------------------------------------------


def _cli(argv: Sequence[str] | None = None) -> int:
    """`--close` is called by the wrapper from inside its own exit path, so it
    reports failure by exit code and never by an exception."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--close", action="store_true")
    parser.add_argument("--run-id")
    parser.add_argument("--seconds", type=float)
    parser.add_argument("--report", action="store_true")
    parser.add_argument("--db", type=Path)
    # BL-206 AP-A3: the store is resolved from this root (`store_root`); `--db`
    # names a store file directly and wins. Neither: the store is blocked.
    parser.add_argument("--product-root", type=Path)
    # BL-147 AP-5 (PL R3): the batch's timing sidecar, given at gate close.
    parser.add_argument("--sidecar", type=Path, action="append", default=[])
    parser.add_argument("--closure", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--plan-build-seconds", type=float)
    # E1: a parent (lane-exec, dev-lanes) asks for the one timeout decision of
    # the batch invocation it is about to bound.
    parser.add_argument("--timeout-for", action="store_true")
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--batch")
    parser.add_argument("--gate")
    arguments = parser.parse_args(argv)
    if arguments.close:
        if not arguments.run_id or arguments.seconds is None:
            print("--close needs --run-id and --seconds", file=sys.stderr)
            return 2
        closed = close_run(arguments.run_id, arguments.seconds, path=arguments.db,
                           product_root=arguments.product_root)
        for sidecar in arguments.sidecar:
            # Diagnostic, like the store: a sidecar that cannot be closed is
            # reported by exit code and one line, never by an exception.
            try:
                print(render_closure(close_sidecar(sidecar, arguments.seconds)))
            except Exception as error:  # noqa: BLE001
                print(f"[!] closure not written: {type(error).__name__}: {error}")
                closed = False
        return 0 if closed else 1
    if arguments.closure:
        if not arguments.sidecar:
            print("--closure needs at least one --sidecar", file=sys.stderr)
            return 2
        closure = build_closure(
            [load_sidecar(item) for item in arguments.sidecar],
            plan_build_us=(None if arguments.plan_build_seconds is None
                           else int(round(arguments.plan_build_seconds * 1_000_000))),
        )
        if arguments.output is not None:
            _write_json_atomic(arguments.output, closure)
        print(render_closure(closure, top=12))
        return 0
    if arguments.timeout_for:
        if not (arguments.plan and arguments.batch and arguments.gate):
            print("--timeout-for needs --plan, --batch and --gate", file=sys.stderr)
            return 2
        # One line on stdout, or a refusal: a parent must never run a batch on a
        # bound nobody decided, so there is no fallback answer here.
        from .contracts import EvidencePlan
        from .execution import _strict_json_file, decide_batch_timeout
        from .identity import ContractError

        try:
            plan = EvidencePlan.from_dict(_strict_json_file(arguments.plan))
            decision = decide_batch_timeout(plan, arguments.batch, arguments.gate, path=arguments.db,
                                            product_root=arguments.product_root)
        except (ContractError, OSError, ValueError) as error:
            print(f"TIMEOUT_DECISION_REFUSED: {error}", file=sys.stderr)
            return 2
        print("TIMEOUT_DECISION=" + decision.to_text())
        return 0
    if arguments.report:
        payload: dict[str, Any] = {"schema": SCHEMA_ID, "path": str(arguments.db or "")}
        try:
            # Inside the guard: an unresolvable location (BL-206 AP-A3) is this
            # command's one-line error, like any other unopenable store.
            target = _target(arguments.db, arguments.product_root)
            payload["path"] = str(target)
            connection = _open_or_rebuild(target)
        except Exception as error:  # noqa: BLE001
            payload["error"] = f"{type(error).__name__}: {error}"
            print(json.dumps(payload, sort_keys=True))
            return 1
        try:
            payload["batches"] = [
                # `strict` is not decoration: the key tuple and the SELECT
                # below are two hand-kept lists of the same five columns, and
                # a silent `zip` would answer a widened SELECT by dropping
                # the extra column from every row of a diagnostic report
                # nobody re-derives. Refusing is the cheaper failure.
                dict(zip(
                    ("basis", "gate", "provider", "wall_seconds", "workers"),
                    row,
                    strict=True,
                ))
                for row in connection.execute(
                    "SELECT basis, gate, provider, wall_seconds, workers FROM batch_run"
                    " ORDER BY batch_run_id DESC LIMIT 30"
                )
            ]
        finally:
            connection.close()
        print(json.dumps(payload, sort_keys=True))
        return 0
    parser.print_usage(sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(_cli())
