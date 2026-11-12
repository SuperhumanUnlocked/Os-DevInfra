"""The mechanics under `execution.StateBracket` (BL-147 AP-3).

Moved here from `Gepetto/E3/tests/test_write_boundary.py` with the snapshot code
itself: the database-observation proofs are BL-050 AP-3 WO-3-B2b's and the
temp-root proof BL-138 AP-X-3-FIX's, unchanged in what they assert. The two
oracles that the bracket really decides a batch stay in that file.
"""

from __future__ import annotations

import hashlib
import sys
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from gepetto_devinfra.quality import ContractError, execution
from gepetto_devinfra.quality.execution import (
    STATE_TEMP_ROOTS,
    ExecutionReceipt,
    StateBracket,
    logical_db_state,
    state_data_directories,
    state_difference,
    state_snapshot,
    state_temp_entries,
)

#: Non-vacuity: the in-tree data directory shapes the bracket must find. Built
#: on `tmp_path`, never read off the lane: since BL-162 live state sits under
#: the state root, so on a clean worktree these directories do not exist, and
#: where they do they are host residue, not a property of the code.
KNOWN_DATA_DIRS = (
    "Gepetto/EC/file_service/data",
    "Gepetto/var/data",
    "Gepetto/MK/governance/data",
)


def _db(path: Path, rows: int = 1) -> None:
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE IF NOT EXISTS t (id INTEGER PRIMARY KEY, v TEXT)")
        for i in range(rows):
            conn.execute("INSERT INTO t (v) VALUES (?)", (f"row-{i}",))
        conn.commit()


class TestDiscovery:
    def test_the_known_live_data_directories_are_discovered(self, tmp_path, real_state_roots):
        for relative in KNOWN_DATA_DIRS:
            (tmp_path / relative).mkdir(parents=True)
        found = {p.relative_to(tmp_path).as_posix() for p in state_data_directories(tmp_path)}
        assert found == set(KNOWN_DATA_DIRS), f"data directories not discovered: {found}"

    def test_dependency_environments_are_not_state(self, tmp_path, real_state_roots):
        (tmp_path / "Gepetto" / "x" / ".venv" / "data").mkdir(parents=True)
        (tmp_path / "Gepetto" / "x" / "data").mkdir(parents=True)
        assert state_data_directories(tmp_path) == (tmp_path / "Gepetto" / "x" / "data",)


class TestDatabaseObservation:
    def test_a_row_write_is_detected(self, tmp_path):
        db = tmp_path / "live.db"
        _db(db)
        before = logical_db_state(db)
        assert before.startswith("logical:")
        with closing(sqlite3.connect(db)) as conn:
            conn.execute("INSERT INTO t (v) VALUES ('written by a test')")
            conn.commit()
        assert logical_db_state(db) != before

    def test_a_row_left_in_the_wal_is_detected(self, tmp_path):
        db = tmp_path / "live.db"
        _db(db)
        before = logical_db_state(db)
        with closing(sqlite3.connect(db)) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("INSERT INTO t (v) VALUES ('still in the wal')")
            conn.commit()
            assert (db.parent / f"{db.name}-wal").exists()
            after = logical_db_state(db)
        assert after != before

    def test_a_checkpoint_only_change_is_not_drift(self, tmp_path):
        db = tmp_path / "live.db"
        _db(db, rows=5)
        with closing(sqlite3.connect(db)) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            for i in range(50):
                conn.execute("INSERT INTO t (v) VALUES (?)", (f"wal-{i}",))
            conn.commit()
            before_logical = logical_db_state(db)
            before_bytes = hashlib.sha256(db.read_bytes()).hexdigest()
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            assert hashlib.sha256(db.read_bytes()).hexdigest() != before_bytes
            assert logical_db_state(db) == before_logical

    def test_an_unreadable_database_is_reported_not_skipped(self, tmp_path):
        broken = tmp_path / "broken.db"
        broken.write_bytes(b"this is not a database")
        assert logical_db_state(broken).startswith("logical-unreadable:")

    def test_the_projection_does_not_write(self, tmp_path):
        db = tmp_path / "live.db"
        _db(db, rows=3)
        with closing(sqlite3.connect(db)) as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        before = hashlib.sha256(db.read_bytes()).hexdigest()
        logical_db_state(db)
        assert hashlib.sha256(db.read_bytes()).hexdigest() == before


class TestSnapshotShape:
    def test_a_stray_wal_without_its_database_is_reported(self, tmp_path):
        data = tmp_path / "Gepetto" / "orphan" / "data"
        data.mkdir(parents=True)
        (data / "gone.db-wal").write_bytes(b"orphaned log")
        taken = state_snapshot(tmp_path, (data,))
        assert list(taken) == ["Gepetto/orphan/data/gone.db-wal"]
        assert not taken["Gepetto/orphan/data/gone.db-wal"].startswith("logical")

    def test_a_sidecar_beside_its_database_is_not_double_counted(self, tmp_path):
        data = tmp_path / "Gepetto" / "live" / "data"
        data.mkdir(parents=True)
        _db(data / "live.db", rows=5)
        (data / "live.db-shm").touch()
        (data / "live.db-wal").touch()
        taken = state_snapshot(tmp_path, (data,))
        assert list(taken) == ["Gepetto/live/data/live.db"]
        assert taken["Gepetto/live/data/live.db"].startswith("logical:")

    def test_the_difference_names_every_kind_of_change(self):
        before = {"a": "1", "b": "2"}
        assert state_difference(before, {"a": "1", "b": "2"}) == []
        assert state_difference(before, {"a": "1", "b": "9"}) == ["rewritten: b"]
        assert state_difference(before, {"a": "1"}) == ["removed:   b"]
        assert state_difference(before, {"a": "1", "b": "2", "c": "3"}) == ["created:   c"]


class TestTheBracket:
    def _roots(self, tmp_path: Path) -> tuple[Path, Path]:
        lane = tmp_path / "lane"
        (lane / "Gepetto" / "c" / "data").mkdir(parents=True)
        temp = tmp_path / "systemp"
        for name in STATE_TEMP_ROOTS:
            (temp / name).mkdir(parents=True)
        return lane, temp

    def test_temp_roots_are_observed_in_both_directions(self, tmp_path, real_state_roots):
        lane, temp = self._roots(tmp_path)
        (temp / "gepetto-gate-timing" / "old").touch()
        bracket = StateBracket(lane, temp, ("abc-def.nodeids",))
        bracket.open()
        (temp / "gepetto-t3" / "new").mkdir()
        (temp / "gepetto-gate-timing" / "old").unlink()
        assert bracket.close() == (
            "created:   %TEMP%/gepetto-t3/new",
            "removed:   %TEMP%/gepetto-gate-timing/old",
        )

    def test_only_this_batchs_own_trace_is_excluded(self, tmp_path, real_state_roots):
        lane, temp = self._roots(tmp_path)
        bracket = StateBracket(lane, temp, ("abc-def.nodeids",))
        bracket.open()
        for name in ("abc-def.nodeids", "abc-def.nodeids.progress",
                     "abc-def.nodeids.shard.gw0", "zzz-yyy.nodeids"):
            (temp / "gepetto-node-trace" / name).touch()
        # Another batch's trace is somebody else's write.
        assert bracket.close() == ("created:   %TEMP%/gepetto-node-trace/zzz-yyy.nodeids",)

    def test_a_snapshot_that_cannot_be_taken_is_drift(self, tmp_path, monkeypatch):
        lane, temp = self._roots(tmp_path)

        def broken(lane_root, directories=None):
            raise OSError("unreadable root")

        monkeypatch.setattr(execution, "state_snapshot", broken)
        bracket = StateBracket(lane, temp, ())
        bracket.open()
        drift = bracket.close()
        assert len(drift) == 1 and "snapshot failed before the batch" in drift[0]

    def test_temp_entries_are_names_under_the_three_roots(self, tmp_path):
        _lane, temp = self._roots(tmp_path)
        (temp / "unrelated.tmp").touch()
        (temp / "gepetto-node-trace" / "x").touch()
        assert state_temp_entries(temp) == frozenset({"gepetto-node-trace/x"})


class TestReceiptContract:
    """`ExecutionReceipt.state_drift` validation, checked without executing."""

    def test_the_field_exists_and_is_validated(self):
        from dataclasses import fields

        assert "state_drift" in {f.name for f in fields(ExecutionReceipt)}
        with pytest.raises(ContractError, match="state_drift must be"):
            ExecutionReceipt.__post_init__(_Receipt(("",)))  # type: ignore[arg-type]

    def test_drift_can_never_sit_beside_a_pass(self):
        with pytest.raises(ContractError, match="cannot record PASS"):
            ExecutionReceipt.__post_init__(_Receipt(("created:   x",)))  # type: ignore[arg-type]


class _Receipt:
    """Just enough of a PASS receipt to reach the `state_drift` checks."""

    def __init__(self, state_drift: tuple[str, ...]) -> None:
        from gepetto_devinfra.quality import (
            ExecutionContext,
            PrivilegeLevel,
            ProviderOutcome,
            ProviderResult,
        )
        from gepetto_devinfra.quality.contracts import SCHEMA_VERSION

        digest = "sha256:" + "0" * 64
        from gepetto_devinfra.quality.execution import RECEIPT_SCHEMA_VERSION
        self.schema_version = RECEIPT_SCHEMA_VERSION
        self.tool_revision = "0" * 40
        self.export_content_identity = digest
        self.plan_digest = self.catalog_digest = self.source_identity = digest
        self.batch_id = self.provider = "x"
        self.invocation_identity = digest
        self.execution_context = ExecutionContext(
            lane_id="1", worktree_identity="wt", privilege=PrivilegeLevel.STANDARD,
            interpreter_identity="py", execution_owner="EX1", serialized=False,
        )
        self.provider_result = ProviderResult(
            SCHEMA_VERSION, "x", "x", digest, ProviderOutcome.PASS, "ok",
        )
        self.attestations = ()
        self.state_drift = state_drift
        self.receipt_digest = digest


# --- BL-147 AP-4 R1: the T3 executor adopts the same bracket -----------------

from types import SimpleNamespace  # noqa: E402

from gepetto_devinfra.quality import integration  # noqa: E402
from gepetto_devinfra.quality.catalog import FULL_PYTEST_PROVIDER, PYTEST_PROVIDER  # noqa: E402
from gepetto_devinfra.quality.catalog_shared import POWERSHELL_SMOKE_PROVIDER  # noqa: E402
from gepetto_devinfra.quality.contracts import ProviderOutcome  # noqa: E402
from gepetto_devinfra.quality.integration import (  # noqa: E402
    IntegrationBundle,
    IntegrationPolicy,
    execute_integration_batch,
    validate_integration_bundle,
)
from gepetto_devinfra.quality.member_coverage import write_covering_trace_from_argv  # noqa: E402

# The class is aliased: a `Test*` name in this namespace is collected again here.
from tests.quality.test_quality_integration import (  # noqa: E402
    CANDIDATE,
    cli_base,
    synthetic_catalog,
    t3,
)
from tests.quality.test_quality_integration import (  # noqa: E402
    TestProductionBundleCLI as _ProductionBundleCLI,
)


@pytest.fixture
def catalog():
    return synthetic_catalog()


def _t3_receipt(plan, catalog, batch, lane: Path, write, *, policy=IntegrationPolicy.OFF):
    """One T3 batch through `execute_integration_batch`, no real provider.

    `write(lane, temp, basetemp)` is what the "provider" does besides passing.
    The temp roots are the (per-test, redirected) `tempfile.gettempdir()` the
    executor derives its own basetemp and node trace from, so the batch's own
    entries really are the ones it wrote.
    """
    import tempfile

    temp = Path(tempfile.gettempdir())
    # BL-147 AP-4 WO-4-D: under this lane's subtree of the T3 root.
    basetemp = integration.t3_basetemp(plan, batch)

    def runner(argv, cwd):
        write_covering_trace_from_argv(argv, batch)
        write(lane, temp, basetemp)
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")

    return execute_integration_batch(
        plan=plan, catalog=catalog, candidate_fingerprint=CANDIDATE, policy=policy,
        batch_id=batch.id, actual_context=batch.required_context,
        lane_root=Path(r"D:\integration"), canonical_python=Path(r"D:\python.exe"),
        powershell_path=Path("pwsh.exe"), candidate_probe=lambda: CANDIDATE,
        runner=runner, timing=False, state_lane_root=lane,
    )


def basetemp_lane(batch) -> str:
    from gepetto_devinfra.quality.member_coverage import lane_key

    return lane_key(batch.required_context)


def _lane(tmp_path: Path) -> Path:
    lane = tmp_path / "lane"
    (lane / "Gepetto" / "c" / "data").mkdir(parents=True)
    return lane


def _nothing(lane, temp, basetemp):
    return None


def _live_write(lane, temp, basetemp):
    (lane / "Gepetto" / "c" / "data" / "live.txt").write_text("written by a test")


class TestTheT3PathIsBracketed:
    def test_there_is_one_implementation(self):
        """R1: no second bracket. Both executors call the same two functions."""
        import inspect

        assert integration.run_bracketed_batch is execution.run_bracketed_batch
        assert integration.block_on_state_drift is execution.block_on_state_drift
        source = inspect.getsource(integration)
        assert "StateBracket(" not in source and "state_snapshot(" not in source
        assert integration.T3_TEMP_ROOT in STATE_TEMP_ROOTS

    def test_a_clean_t3_batch_passes_with_empty_drift(self, catalog, tmp_path, real_state_roots):
        plan = t3(catalog)
        batch = next(b for b in plan.batches if b.provider == PYTEST_PROVIDER)
        receipt = _t3_receipt(plan, catalog, batch, _lane(tmp_path), _nothing)
        assert receipt.provider_result.outcome is ProviderOutcome.PASS
        assert receipt.state_drift == ()

    @pytest.mark.parametrize(("path", "policy", "provider"), (
        ("bounded.py", IntegrationPolicy.OFF, PYTEST_PROVIDER),
        ("powershell.py", IntegrationPolicy.OFF, POWERSHELL_SMOKE_PROVIDER),
        ("bounded.py", IntegrationPolicy.REQUIRE_FULL_PYTEST, FULL_PYTEST_PROVIDER),
        ("bounded.py", IntegrationPolicy.REQUIRE_FULL_PYTEST, "pytest_assessment"),
    ))
    def test_a_live_write_blocks_every_provider(
        self, catalog, tmp_path, real_state_roots, path, policy, provider
    ):
        plan = t3(catalog, path, policy)
        batch = next(b for b in plan.batches if b.provider == provider)
        receipt = _t3_receipt(plan, catalog, batch, _lane(tmp_path), _live_write, policy=policy)
        assert receipt.provider_result.outcome is ProviderOutcome.EXECUTION_ERROR
        assert receipt.state_drift == ("created:   Gepetto/c/data/live.txt",)
        assert "state bracket: 1 entry changed outside" in receipt.provider_result.detail
        # ...and a drifted receipt can never enter a bundle.
        bundle = IntegrationBundle.create(plan=plan, policy=policy, receipts=(receipt,))
        with pytest.raises(ContractError):
            validate_integration_bundle(
                plan=plan, catalog=catalog, candidate_fingerprint=CANDIDATE,
                policy=policy, bundle=bundle,
            )

    def test_the_batchs_own_basetemp_is_its_own_and_a_siblings_is_not(
        self, catalog, tmp_path, real_state_roots
    ):
        plan = t3(catalog)
        batch = next(b for b in plan.batches if b.provider == PYTEST_PROVIDER)

        def own(lane, temp, basetemp):
            (basetemp / "tmp").mkdir(parents=True)

        assert _t3_receipt(plan, catalog, batch, _lane(tmp_path), own).state_drift == ()

        def sibling(lane, temp, basetemp):
            (basetemp.parent / "0000000000000000-foreign").mkdir(parents=True)

        drift = _t3_receipt(plan, catalog, batch, _lane(tmp_path / "2"), sibling).state_drift
        # A sibling inside THIS lane's subtree is still somebody else's write.
        assert drift == (
            f"created:   %TEMP%/gepetto-t3/{basetemp_lane(batch)}/0000000000000000-foreign",
        )

    def test_a_snapshot_that_cannot_be_taken_blocks_the_t3_batch(
        self, catalog, tmp_path, monkeypatch
    ):
        def broken(lane_root, directories=None):
            raise OSError("unreadable root")

        monkeypatch.setattr(execution, "state_snapshot", broken)
        plan = t3(catalog)
        batch = next(b for b in plan.batches if b.provider == PYTEST_PROVIDER)
        receipt = _t3_receipt(plan, catalog, batch, _lane(tmp_path), _nothing)
        assert receipt.provider_result.outcome is ProviderOutcome.EXECUTION_ERROR
        assert len(receipt.state_drift) == 1
        assert "snapshot failed before the batch" in receipt.state_drift[0]

    def test_the_t3_cli_reports_drift_as_blocked_with_a_receipt(
        self, tmp_path, monkeypatch, capsys, real_state_roots
    ):
        import json

        root, _catalog, plan, plan_path = _ProductionBundleCLI.prepare(tmp_path, monkeypatch)
        batch = plan.batches[0]
        (root / "Gepetto" / "c" / "data").mkdir(parents=True)

        def drifting(argv, cwd):
            write_covering_trace_from_argv(argv, batch)
            (root / "Gepetto" / "c" / "data" / "live.txt").write_text("x")
            return SimpleNamespace(returncode=0, stdout="ok", stderr="")

        monkeypatch.setattr(integration, "_default_runner", drifting)
        output = tmp_path / "receipt.json"
        assert integration._cli([
            "execute", *cli_base(root), "--plan", str(plan_path),
            "--batch", batch.id, "--powershell", sys.executable,
            "--output", str(output),
        ]) == 2
        receipt = ExecutionReceipt.from_dict(json.loads(output.read_text(encoding="utf-8")))
        assert receipt.state_drift == ("created:   Gepetto/c/data/live.txt",)
        assert "[BLOCKED] state bracket drift:" in capsys.readouterr().err
