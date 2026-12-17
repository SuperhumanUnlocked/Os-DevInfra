"""AC11 (BL-147 AP-4 WO-4-D, PL R3/R4/R5).

The roots under test are the ones the quality machinery itself produces under
`tempfile.gettempdir()` -- redirected per test by `conftest.isolated_temp_root`,
so the real `%TEMP%` is never touched:

* `gepetto-node-trace/lane-<id>[-elevated]/` -- T1/T2 node traces, TRANSIENT on
  PASS (retired at receipt publication), RETAINED_ON_FAIL, newest
  `RETAINED_FAIL_TRACES` per lane;
* `gepetto-t3/lane-<id>[-elevated]/` -- a T3 batch's basetemp and node trace,
  both named by the bound run (BL-206 AP-A3): TRANSIENT on PASS, otherwise the
  run's until its terminal cleanup (`t3_cleanup`); no T3 batch prunes;
* the timing store is DECLARED_PERSISTENT and lives under the Product Git common
  directory (BL-206 AP-A3), outside every root the bracket observes.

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

from os_devinfra.quality import gate_timing, integration
from os_devinfra.quality.contracts import ProviderOutcome
from os_devinfra.quality.execution import (
    STATE_TEMP_ROOTS,
    StateBracket,
    _publish_receipt,
    state_temp_entries,
)
from os_devinfra.quality.integration import (
    IntegrationPolicy,
    execute_integration_batch,
    retire_t3_basetemp,
    t3_basetemp,
)
from os_devinfra.quality.member_coverage import (
    RETAINED_FAIL_TRACES,
    lane_key,
    node_trace_path,
    write_covering_trace_from_argv,
)
from os_devinfra.quality.temp_root import pinned_t3_run
from tests.quality.test_quality_execution import execute, plan_for
from tests.quality.test_quality_integration import (
    CANDIDATE,
    synthetic_catalog,
    t3,
)

PYTEST = "pytest"
RUN = "run:" + "a" * 32


@pytest.fixture(autouse=True)
def bound_run():
    """Every T3 path here is the run's, as the CLI binds it (BL-206 AP-A3)."""
    with pinned_t3_run(RUN):
        yield RUN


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
    (lane / "os_organism").mkdir(parents=True, exist_ok=True)
    receipt = execute_integration_batch(
        plan=plan, catalog=catalog, candidate_fingerprint=CANDIDATE,
        policy=IntegrationPolicy.OFF, batch_id=batch.id,
        actual_context=batch.required_context, lane_root=Path(r"D:\integration"),
        canonical_python=Path(r"D:\python.exe"), powershell_path=Path("pwsh.exe"),
        candidate_probe=lambda: CANDIDATE, runner=runner, timing=False,
        state_lane_root=lane, run_id=RUN,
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
                f"gepetto-t3/{lane_key(batch.required_context)}/{trace.name}"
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
    def test_a_t3_batch_touches_no_other_runs_basetemp_or_trace(self, catalog, tmp_path):
        """BL-206 AP-A3: T3 paths are the run's own, so a T3 batch prunes nothing;
        what other runs (and the earlier name format) left is theirs."""
        plan = t3(catalog)
        batch = pytest_batch(plan)
        lane_dir = t3_basetemp(plan, batch).parent
        assert node_trace_path(plan, batch).parent == lane_dir
        others = []
        for index in range(5):
            path = lane_dir / (f"{index:016x}-" + "0" * 20)
            path.mkdir(parents=True)
            (lane_dir / (path.name + ".nodeids")).write_text("{}")
            _age(path, 1000 - index)
            others.append(path)
        run_t3(plan, catalog, batch, tmp_path, code=1)
        assert all(p.is_dir() and (lane_dir / (p.name + ".nodeids")).is_file() for p in others)
        assert t3_basetemp(plan, batch).name.startswith("a" * 16 + "-")

    def test_development_node_traces_keep_the_newest_n_per_lane(self, catalog, tmp_path):
        plan = plan_for(catalog)
        batch = plan.batches[0]
        lane_dir = node_trace_path(plan, batch).parent
        assert lane_dir.parent.name == "gepetto-node-trace"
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
        execute(plan, catalog, batch, basetemp=tmp_path / "bt", timing=False)
        assert sorted(p for p in old if p.exists()) == old[-RETAINED_FAIL_TRACES:]
        assert all(
            (lane_dir / (p.name + ".progress")).exists() == p.exists() for p in old
        )
        assert stranger.is_file()

    def test_quarantined_timing_stores_are_declared_persistent(self, tmp_path):
        """`gate_timing.quarantine` renames a corrupt store aside ON PURPOSE -- it
        is the only evidence of what corrupted it -- so the copies are
        DECLARED_PERSISTENT (owner: `gate_timing`) and never pruned by a gate."""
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

    def test_lane_keys_separate_lanes_and_privilege(self):
        from os_devinfra.quality import ContractError, ExecutionContext, PrivilegeLevel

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
