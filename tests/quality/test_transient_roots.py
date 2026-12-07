"""AC11 (BL-147 AP-4 WO-4-D, PL R3/R4/R5).

The roots under test are the ones the quality machinery itself produces under
`tempfile.gettempdir()` -- redirected per test by `conftest.isolated_temp_root`,
so the real `%TEMP%` is never touched:

* `gepetto-node-trace/lane-<id>[-elevated]/` -- TRANSIENT on PASS (retired at
  receipt publication), RETAINED_ON_FAIL, newest `RETAINED_FAIL_TRACES` per lane;
* `gepetto-t3/lane-<id>[-elevated]/` -- the T3 basetemp, TRANSIENT on PASS,
  RETAINED_ON_FAIL, newest `RETAINED_FAIL_BASETEMPS` per lane;
* `gepetto-gate-timing/` -- DECLARED_PERSISTENT, the store and its quarantined
  copies alike (owner `gate_timing`; excluded from the bracket by name).

"Byte-identical" is taken literally: the inventory below records every file's
bytes, not only its name.
"""

from __future__ import annotations

import hashlib
import os
import stat
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from gepetto_devinfra.quality import gate_timing, integration
from gepetto_devinfra.quality.contracts import ProviderOutcome
from gepetto_devinfra.quality.execution import (
    STATE_TEMP_ROOTS,
    StateBracket,
    _publish_receipt,
    state_temp_entries,
)
from gepetto_devinfra.quality.integration import (
    RETAINED_FAIL_BASETEMPS,
    IntegrationPolicy,
    execute_integration_batch,
    retire_t3_basetemp,
    t3_basetemp,
)
from gepetto_devinfra.quality.member_coverage import (
    RETAINED_FAIL_TRACES,
    lane_key,
    node_trace_path,
    write_covering_trace_from_argv,
)
from tests.quality.test_quality_execution import execute, plan_for
from tests.quality.test_quality_integration import (
    CANDIDATE,
    synthetic_catalog,
    t3,
)

PYTEST = "pytest"


def inventory() -> dict[str, str]:
    """Every file and directory under the three machinery roots, with its bytes."""
    base = Path(tempfile.gettempdir())
    out: dict[str, str] = {}
    for name in STATE_TEMP_ROOTS:
        root = base / name
        if not root.exists():
            continue
        for path in sorted(root.rglob("*")):
            key = path.relative_to(base).as_posix()
            out[key] = (
                "dir" if path.is_dir()
                else hashlib.sha256(path.read_bytes()).hexdigest()
            )
    return out


@pytest.fixture
def catalog():
    return synthetic_catalog()


def run_t3(plan, catalog, batch, tmp_path: Path, *, code: int):
    """One T3 batch the way the CLI runs it: execute, publish, retire."""

    def runner(argv, cwd):
        if code == 0:
            write_covering_trace_from_argv(argv, batch)
        (t3_basetemp(plan, batch) / "session").mkdir(parents=True, exist_ok=True)
        return SimpleNamespace(returncode=code, stdout="ok", stderr="")

    lane = tmp_path / "lane"
    (lane / "Gepetto").mkdir(parents=True, exist_ok=True)
    receipt = execute_integration_batch(
        plan=plan, catalog=catalog, candidate_fingerprint=CANDIDATE,
        policy=IntegrationPolicy.OFF, batch_id=batch.id,
        actual_context=batch.required_context, lane_root=Path(r"D:\integration"),
        canonical_python=Path(r"D:\python.exe"), powershell_path=Path("pwsh.exe"),
        candidate_probe=lambda: CANDIDATE, runner=runner, timing=False,
        state_lane_root=lane,
    )
    _publish_receipt(tmp_path / "out" / f"receipt-{code}.json", receipt, plan, lane)
    retire_t3_basetemp(plan, receipt)
    return receipt


def pytest_batch(plan):
    return next(batch for batch in plan.batches if batch.provider == PYTEST)


class TestAC11:
    def test_a_passing_t3_batch_leaves_every_root_as_it_found_it(self, catalog, tmp_path):
        plan = t3(catalog)
        before = inventory()
        receipt = run_t3(plan, catalog, pytest_batch(plan), tmp_path, code=0)
        assert receipt.provider_result.outcome is ProviderOutcome.PASS
        assert receipt.state_drift == ()
        after = inventory()
        # The lane subtrees the producer created may remain, empty; nothing in them.
        assert {k: v for k, v in after.items() if v != "dir"} == {
            k: v for k, v in before.items() if v != "dir"
        }

    def test_a_passing_t3_basetemp_with_read_only_files_is_removed(self, catalog, tmp_path):
        """BL-203: Git writes its loose objects read-only on Windows; rmtree
        alone left 76,501 of them behind in passing batches' basetemps."""
        plan = t3(catalog)
        batch = pytest_batch(plan)
        objects = t3_basetemp(plan, batch) / "gw0" / "repo" / ".git" / "objects" / "ab"
        objects.mkdir(parents=True)
        loose = objects / "cdef"
        loose.write_bytes(b"blob")
        loose.chmod(stat.S_IREAD)
        run_t3(plan, catalog, batch, tmp_path, code=0)
        assert not t3_basetemp(plan, batch).exists()

    def test_a_link_inside_the_basetemp_is_removed_without_touching_its_target(
        self, catalog, tmp_path,
    ):
        plan = t3(catalog)
        batch = pytest_batch(plan)
        outside = tmp_path / "outside"
        outside.mkdir()
        kept = outside / "kept"
        kept.write_bytes(b"not the basetemp's")
        kept.chmod(stat.S_IREAD)
        basetemp = t3_basetemp(plan, batch)
        basetemp.mkdir(parents=True)
        link = basetemp / "link"
        if os.name == "nt":
            import _winapi  # a junction needs no symlink privilege

            _winapi.CreateJunction(str(outside), str(link))
        else:
            link.symlink_to(outside, target_is_directory=True)
        run_t3(plan, catalog, batch, tmp_path, code=0)
        assert not basetemp.exists()
        assert kept.read_bytes() == b"not the basetemp's"
        assert not os.access(kept, os.W_OK), "the target's read-only bit is untouched"
        kept.chmod(stat.S_IWRITE)

    def test_a_failing_t3_batch_retains_exactly_its_declared_retention(self, catalog, tmp_path):
        plan = t3(catalog)
        batch = pytest_batch(plan)
        before = inventory()
        receipt = run_t3(plan, catalog, batch, tmp_path, code=1)
        assert receipt.provider_result.outcome is ProviderOutcome.FAIL
        added = set(inventory()) - set(before)
        trace = node_trace_path(plan, batch)
        basetemp = t3_basetemp(plan, batch)
        base = Path(tempfile.gettempdir())
        retained = {p.relative_to(base).as_posix() for p in (basetemp, basetemp / "session")}
        # The failing batch's own basetemp, and its own trace files -- nothing else.
        assert retained <= added
        assert all(
            entry in retained or entry.startswith(
                f"gepetto-node-trace/{lane_key(batch.required_context)}/{trace.name}"
            ) or entry.rsplit("/", 1)[-1].startswith("lane-")
            for entry in added
        ), sorted(added)

    def test_a_passing_development_batch_leaves_the_trace_root_as_it_found_it(self, catalog, tmp_path):
        plan = plan_for(catalog)
        batch = plan.batches[0]
        before = inventory()
        receipt = execute(plan, catalog, batch, basetemp=tmp_path / "bt", timing=False)
        assert receipt.provider_result.outcome is ProviderOutcome.PASS
        _publish_receipt(tmp_path / "out" / "receipt.json", receipt, plan, tmp_path / "lane")
        after = inventory()
        assert {k: v for k, v in after.items() if v != "dir"} == {
            k: v for k, v in before.items() if v != "dir"
        }


def _age(path: Path, seconds_ago: float) -> None:
    stamp = time.time() - seconds_ago
    os.utime(path, (stamp, stamp))
    if path.is_dir():
        for child in path.rglob("*"):
            os.utime(child, (stamp, stamp))


class TestRetentionIsBoundedByTheProducer:
    def test_t3_basetemps_keep_the_newest_n_per_lane(self, catalog, tmp_path):
        plan = t3(catalog)
        batch = pytest_batch(plan)
        lane_dir = t3_basetemp(plan, batch).parent
        old = []
        for index in range(RETAINED_FAIL_BASETEMPS + 2):
            path = lane_dir / (f"{index:016x}-" + "0" * 20)
            path.mkdir(parents=True)
            _age(path, 1000 - index)
            old.append(path)
        foreign = lane_dir / "not-a-batch"
        foreign.mkdir()
        other_lane = lane_dir.parent / "lane-2" / (("f" * 16) + "-" + "0" * 20)
        other_lane.mkdir(parents=True)
        run_t3(plan, catalog, batch, tmp_path, code=1)
        survivors = sorted(p for p in old if p.exists())
        assert survivors == old[-RETAINED_FAIL_BASETEMPS:]
        assert foreign.is_dir(), "a producer-less entry is never removed"
        assert other_lane.is_dir(), "another lane's subtree is never touched"

    def test_node_traces_keep_the_newest_n_per_lane(self, catalog, tmp_path):
        plan = t3(catalog)
        batch = pytest_batch(plan)
        lane_dir = node_trace_path(plan, batch).parent
        lane_dir.mkdir(parents=True)
        old = []
        for index in range(RETAINED_FAIL_TRACES + 2):
            trace = lane_dir / f"{index:016x}-old.nodeids"
            trace.write_text("{}")
            (lane_dir / (trace.name + ".progress")).write_text("{}")
            _age(trace, 1000 - index)
            _age(lane_dir / (trace.name + ".progress"), 1000 - index)
            old.append(trace)
        stranger = lane_dir / "notes.txt"
        stranger.write_text("not a trace")
        run_t3(plan, catalog, batch, tmp_path, code=0)
        assert sorted(p for p in old if p.exists()) == old[-RETAINED_FAIL_TRACES:]
        assert all(
            (lane_dir / (p.name + ".progress")).exists() == p.exists() for p in old
        )
        assert stranger.is_file()

    def test_quarantined_timing_stores_are_declared_persistent(self, tmp_path):
        """`gate_timing.quarantine` renames a corrupt store aside ON PURPOSE -- it
        is the only evidence of what corrupted it -- so the copies are
        DECLARED_PERSISTENT (owner: `gate_timing`), listed in the bracket's
        exclusions, and never pruned by a gate."""
        root = tmp_path / "timing"
        root.mkdir()
        store = root / "gate-timing.sqlite3"
        earlier = root / f"{store.name}.corrupt-2026-01-01T000000.000+0000"
        earlier.write_text("old")
        store.write_text("corrupt")
        target = gate_timing.quarantine(store)
        assert {earlier, target} <= set(root.glob(f"{store.name}.corrupt-*"))


class TestTheBracketRootsArePerLane:
    """PL R4 (WO-3-A E2): a concurrent gate on another lane is not drift."""

    def _temp(self, tmp_path: Path) -> tuple[Path, Path]:
        lane = tmp_path / "lane"
        lane.mkdir()
        temp = tmp_path / "systemp"
        for name in STATE_TEMP_ROOTS:
            (temp / name).mkdir(parents=True)
        return lane, temp

    def test_another_lanes_subtree_is_excluded_by_rule(self, tmp_path):
        lane, temp = self._temp(tmp_path)
        (temp / "gepetto-t3" / "lane-2").mkdir()
        bracket = StateBracket(lane, temp, (), lane="lane-1")
        bracket.open()
        (temp / "gepetto-t3" / "lane-2" / "their-basetemp").mkdir()
        (temp / "gepetto-node-trace" / "lane-2").mkdir()
        (temp / "gepetto-node-trace" / "lane-2" / "their.nodeids").write_text("x")
        assert bracket.close() == ()

    def test_this_lanes_subtree_and_the_top_level_stay_observed(self, tmp_path):
        lane, temp = self._temp(tmp_path)
        (temp / "gepetto-t3" / "lane-1").mkdir()
        bracket = StateBracket(lane, temp, (), lane="lane-1")
        bracket.open()
        (temp / "gepetto-t3" / "lane-1" / "leaked").mkdir()
        (temp / "gepetto-t3" / "leaked-top").mkdir()
        assert bracket.close() == (
            "created:   %TEMP%/gepetto-t3/lane-1/leaked",
            "created:   %TEMP%/gepetto-t3/leaked-top",
        )

    def test_the_shared_timing_store_is_declared_persistent(self, tmp_path):
        lane, temp = self._temp(tmp_path)
        bracket = StateBracket(lane, temp, (), lane="lane-1")
        bracket.open()
        root = temp / "gepetto-gate-timing"
        for name in ("gate-timing.sqlite3", "gate-timing.sqlite3-wal",
                     "gate-timing.sqlite3-shm", "gate-timing.sqlite3.corrupt-20260101T000000"):
            (root / name).write_text("another lane's write")
        (root / "stray.txt").write_text("not the store")
        assert bracket.close() == ("created:   %TEMP%/gepetto-gate-timing/stray.txt",)

    def test_lane_keys_separate_lanes_and_privilege(self):
        from gepetto_devinfra.quality import ContractError, ExecutionContext, PrivilegeLevel

        def ctx(lane, privilege=PrivilegeLevel.STANDARD):
            return ExecutionContext(
                lane_id=lane, worktree_identity="wt", privilege=privilege,
                interpreter_identity="py", execution_owner="EX1", serialized=False,
            )

        assert lane_key(ctx("1")) == "lane-1"
        assert lane_key(ctx("1", PrivilegeLevel.ELEVATED)) == "lane-1-elevated"
        assert state_temp_entries(Path("nowhere-at-all"), "lane-1") == frozenset()
        for bad in ("..", "a/b", "c:\\x", ""):
            with pytest.raises(ContractError):
                lane_key(ctx(bad))
