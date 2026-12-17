"""Proofs for pytest-family member coverage against reported node ids."""

from __future__ import annotations
from tests.catalog_fixture import fixture_catalog

from tests.product_reference import reference

import json
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

import pytest

from os_devinfra.quality import (
    ChangeKind,
    ChangeSet,
    ContractError,
    EdgeQuality,
    EvidenceCategory,
    EvidenceFamily,
    EvidenceMember,
    ExecutionContext,
    IntegrationPolicy,
    MemberDerivation,
    MemberRole,
    ObservationScope,
    OwnerBoundary,
    PrivilegeLevel,
    ProviderContext,
    SnapshotArea,
    SnapshotEntry,
    digest_content,
    execute_integration_batch,
    execute_plan_batch,
    plan_development,
    plan_integration,
)
from os_devinfra.quality.catalog import FULL_PYTEST_PROVIDER, PYTEST_PROVIDER
from os_devinfra.quality.member_coverage import (
    PLUGIN_MODULE,
    SKIPPED,
    TRACE_OPTION,
    TRACE_SCHEMA,
    NodeRecord,
    NodeTrace,
    TraceSession,
    load_node_trace,
    member_coverage_refusals,
    load_reported_durations,
    load_reported_nodeids,
    load_reported_nodes,
    node_trace_path,
    prepare_node_trace,
    provider_environment,
    selector_matches_nodeid,
    write_covering_trace_from_argv,
)


def valid_trace(nodes: dict, session: dict | None = None) -> dict:
    """A v4 payload, so a malformed-node case fails on the node and not the session."""
    return {
        "deselected": {},
        "nodes": nodes,
        "schema": TRACE_SCHEMA,
        "session": session if session is not None else {"wall": 1.5, "workers": 0},
        "unrun": [],
    }

CANDIDATE = "c" * 64
_PRESENT = "def test_present() -> None:\n    assert True\n"
_GHOST = "# no tests\n"
_IDENTITY = """\
import pytest

def test_pass() -> None:
    assert True

@pytest.mark.skip(reason="coverage identity")
def test_skip() -> None:
    assert False

@pytest.mark.xfail(reason="coverage identity", strict=False)
def test_xfail() -> None:
    assert False
"""
_MANY = "\n".join(f"def test_item_{index}() -> None:\n    assert True\n" for index in range(8))

# BL-138. A member every one of whose nodes skipped ran nothing, and pytest still
# exits 0 -- so before trace v2 it was attested PASS. `_ALL_SKIPPED` is that
# member; `_ONE_LIVE_ONE_SKIPPED` is the shape the rule must NOT refuse, because
# it is `TestEvidencePlanCutover`: two cases skip by design to protect the live
# session's basetemp while the rest really run.
_ALL_SKIPPED = """\
import pytest

@pytest.mark.skip(reason="mapped basetemp is this session's own")
def test_first() -> None:
    assert False

@pytest.mark.skip(reason="mapped basetemp is this session's own")
def test_second() -> None:
    assert False
"""
_ONE_LIVE_ONE_SKIPPED = """\
import pytest

def test_live() -> None:
    assert True

@pytest.mark.skip(reason="mapped basetemp is this session's own")
def test_guarded() -> None:
    assert False
"""
_TEARDOWN_FAILS = """\
import pytest

@pytest.fixture
def breaks_on_teardown():
    yield
    raise AssertionError("teardown")

def test_body_passes(breaks_on_teardown) -> None:
    assert True
"""

# BL-138 AP-6. Three measurable spans in the three phases of ONE node. The v3
# duration is their sum, which is what `junit_duration_report=total` means and
# what a family aggregate has to be built from -- a call-only number would
# under-report every fixture-heavy member in the catalog.
_PHASE_SLEEP = 0.15
_PHASED = """\
import time
import pytest

@pytest.fixture
def sleeps_around():
    time.sleep(%(sleep)r)
    yield
    time.sleep(%(sleep)r)

def test_phased(sleeps_around) -> None:
    time.sleep(%(sleep)r)
""" % {"sleep": _PHASE_SLEEP}

# Eight nodes that each cost a measurable, IDENTICAL amount, so a merge that
# loses a shard shows up as a zero and a merge that double-counts the
# controller's echo shows up as 2x. Both were real: the echo defect was found
# during this WO.
_XDIST_SLEEP = 0.20
_MANY_SLOW = "import time\n" + "\n".join(
    "def test_item_%d() -> None:\n    time.sleep(%r)\n" % (index, _XDIST_SLEEP)
    for index in range(8)
)

# Eleven ordinary nodes and then one that reads the progress file the plugin has
# been writing WHILE this session runs. 11 nodes is 33 phase reports, which
# crosses the 25-report bound, so at least one write has happened by then --
# proving the counter advances during the run rather than only at the end.
_PROGRESS_NODES = 11
_PROGRESS_PROBE = "import json\n\n" + "\n".join(
    "def test_item_%02d() -> None:\n    assert True\n" % index
    for index in range(_PROGRESS_NODES)
) + """
def test_zz_probe(request) -> None:
    trace = request.config.getoption("os_node_trace")
    with open(trace + ".progress", encoding="utf-8") as handle:
        seen = json.load(handle)
    with open(trace + ".probe", "w", encoding="utf-8") as handle:
        json.dump(seen, handle)
"""


def context():
    return ExecutionContext(
        lane_id="1",
        worktree_identity=r"D:\Gepetto_Os",
        privilege=PrivilegeLevel.STANDARD,
        interpreter_identity=f"{sys.executable}|{sys.version_info.major}.{sys.version_info.minor}",
        execution_owner="EX3/Grok",
        serialized=False,
    )


def two_member_catalog():
    family = EvidenceFamily(
        1,
        "bounded.pair",
        "pair coverage",
        "E3",
        EvidenceCategory.DEVINFRA,
        ObservationScope.BOUNDED,
        ("pair.py",),
        EdgeQuality.EXPLICIT,
        "GLOBAL",
        True,
        False,
        (
            EvidenceMember(
                "pytest:present.py", PYTEST_PROVIDER,
                MemberRole.ORACLE, MemberDerivation.INDEPENDENT,
            ),
            EvidenceMember(
                "pytest:ghost.py", PYTEST_PROVIDER,
                MemberRole.ORACLE, MemberDerivation.INDEPENDENT,
            ),
        ),
    )
    standard = context()
    return fixture_catalog(
        1,
        (family,),
        (
            ProviderContext(PYTEST_PROVIDER, standard),
            ProviderContext(FULL_PYTEST_PROVIDER, standard),
        ),
        (OwnerBoundary("E3", ("owned/",), ("bounded.pair",), (), False),),
    )


def pair_plan(catalog, token: bytes = b"pair"):
    """A bounded plan for the pair catalog.

    `token` varies the changeset content, and therefore the plan digest, and
    therefore `node_trace_path` -- which is a MACHINE-GLOBAL path under the
    system temp root. A case that unlinks that path (`prepare_node_trace`) must
    not share it with a case running concurrently on another xdist worker, or
    it deletes the other one's trace. Callers that only read their own trace can
    keep the default.
    """
    return plan_development(
        ChangeSet.create(
            base_identity="base:coverage",
            head_identity="head:coverage",
            entries=(SnapshotEntry(
                "pair.py", SnapshotArea.WORKTREE, ChangeKind.MODIFIED,
                digest_content(token), "100644",
            ),),
            catalog_digest=catalog.digest,
        ),
        catalog,
         product_root=reference().root,
     )


def write_pair(root: Path) -> None:
    (root / "present.py").write_text(_PRESENT, encoding="utf-8")
    (root / "ghost.py").write_text(_GHOST, encoding="utf-8")


def write_pair_with(root: Path, ghost_source: str) -> None:
    """`write_pair`, but the second member really reports nodes."""
    (root / "present.py").write_text(_PRESENT, encoding="utf-8")
    (root / "ghost.py").write_text(ghost_source, encoding="utf-8")


def run_pair_batch(catalog, plan, batch, tmp_path):
    return execute_plan_batch(
        plan=plan,
        catalog=catalog,
        invocation_gate=plan.requested_gate,
        batch_id=batch.id,
        actual_context=batch.required_context,
        lane_root=tmp_path,
        canonical_python=Path(sys.executable),
        powershell_path=Path("pwsh"),
        source_probe=lambda: plan.source_identity,
        pytest_basetemp=tmp_path / "basetemp",
        runner=_repo_pythonpath_runner,
    )


def _repo_pythonpath_runner(argv, cwd):
    return subprocess.run(
        [*argv, "--rootdir", str(cwd)],
        cwd=cwd,
        capture_output=True,
        text=True,
        env=provider_environment(Path(cwd), inherit_addopts=False),
        check=False,
    )


def _run_plugin(tmp_path: Path, source: str, extra: tuple[str, ...] = ()) -> tuple[int, Path, str]:
    tests = tmp_path / "suite.py"
    tests.write_text(source, encoding="utf-8")
    trace = tmp_path / "reported.nodeids"
    env = provider_environment(tmp_path, inherit_addopts=False)
    completed = subprocess.run(
        [
            sys.executable, "-m", "pytest",
            "--rootdir", str(tmp_path),
            "-p", PLUGIN_MODULE,
            f"{TRACE_OPTION}={trace}",
            str(tests),
            "-q",
            f"--basetemp={tmp_path / 'inner-basetemp'}",
            *extra,
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    return completed.returncode, trace, completed.stdout + completed.stderr


class TestSelectorMatching:
    def test_four_shapes_and_no_prefix_swallow(self):
        assert selector_matches_nodeid("a.py", "a.py::test_ok")
        assert selector_matches_nodeid("a.py::TestA", "a.py::TestA::test_ok")
        assert selector_matches_nodeid("a.py::test_ok", "a.py::test_ok[1]")
        assert selector_matches_nodeid("dir", "dir/a.py::test_ok")
        assert not selector_matches_nodeid("TestX", "a.py::TestXY::test_ok")
        assert not selector_matches_nodeid("os_organism/E3/tests", "os_organism/E3/testsuite/a.py")


class TestZeroReportedMember:
    def test_sibling_pass_with_unreported_bound_selector_blocks_development(self, tmp_path):
        catalog = two_member_catalog()
        plan = pair_plan(catalog)
        batch = plan.batches[0]
        write_pair(tmp_path)
        with pytest.raises(ContractError, match="reported no pytest node"):
            execute_plan_batch(
                plan=plan,
                catalog=catalog,
                invocation_gate=plan.requested_gate,
                batch_id=batch.id,
                actual_context=batch.required_context,
                lane_root=tmp_path,
                canonical_python=Path(sys.executable),
                powershell_path=Path("pwsh"),
                source_probe=lambda: plan.source_identity,
                pytest_basetemp=tmp_path / "basetemp",
                runner=_repo_pythonpath_runner,
            )

    def test_sibling_pass_with_unreported_bound_selector_blocks_t3(self, tmp_path):
        catalog = two_member_catalog()
        development = pair_plan(catalog)
        plan = plan_integration(
            ChangeSet.create(
                base_identity="base:coverage",
                head_identity="head:coverage",
                entries=(SnapshotEntry(
                    "pair.py", SnapshotArea.INDEX, ChangeKind.MODIFIED,
                    digest_content(b"pair"), "100644",
                ),),
                catalog_digest=catalog.digest,
            ),
            catalog,
            CANDIDATE,
            policy=IntegrationPolicy.OFF,
        )
        batch = next(item for item in plan.batches if item.provider == PYTEST_PROVIDER)
        write_pair(tmp_path)
        with pytest.raises(ContractError, match="reported no pytest node"):
            execute_integration_batch(
                plan=plan,
                catalog=catalog,
                candidate_fingerprint=CANDIDATE,
                policy=IntegrationPolicy.OFF,
                batch_id=batch.id,
                actual_context=batch.required_context,
                lane_root=tmp_path,
                canonical_python=Path(sys.executable),
                powershell_path=Path("pwsh"),
                candidate_probe=lambda: CANDIDATE,
                runner=_repo_pythonpath_runner,
                run_id=_T3_RUN,
            )
        assert development.requested_gate is not None


class TestTraceFailureClosed:
    def test_missing_trace_blocks_pass(self, tmp_path):
        catalog = two_member_catalog()
        plan = pair_plan(catalog)
        batch = plan.batches[0]
        with pytest.raises(ContractError, match="node trace is missing"):
            execute_plan_batch(
                plan=plan,
                catalog=catalog,
                invocation_gate=plan.requested_gate,
                batch_id=batch.id,
                actual_context=batch.required_context,
                lane_root=tmp_path,
                canonical_python=Path(sys.executable),
                powershell_path=Path("pwsh"),
                source_probe=lambda: plan.source_identity,
                pytest_basetemp=tmp_path / "basetemp",
                runner=lambda argv, cwd: type(
                    "Result", (), {"returncode": 0, "stdout": "ok", "stderr": ""}
                )(),
            )

    def test_malformed_trace_blocks_pass(self, tmp_path):
        catalog = two_member_catalog()
        plan = pair_plan(catalog)
        batch = plan.batches[0]

        def runner(argv, cwd):
            path = node_trace_path(plan, batch)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{not-json", encoding="utf-8")
            return type("Result", (), {"returncode": 0, "stdout": "ok", "stderr": ""})()

        with pytest.raises(ContractError, match="unreadable|malformed"):
            execute_plan_batch(
                plan=plan,
                catalog=catalog,
                invocation_gate=plan.requested_gate,
                batch_id=batch.id,
                actual_context=batch.required_context,
                lane_root=tmp_path,
                canonical_python=Path(sys.executable),
                powershell_path=Path("pwsh"),
                source_probe=lambda: plan.source_identity,
                pytest_basetemp=tmp_path / "basetemp",
                runner=runner,
            )

    def test_wrong_schema_is_malformed(self, tmp_path):
        path = tmp_path / "trace.nodeids"
        path.write_text(json.dumps({"schema": "other", "nodeids": ["a.py::test"]}), encoding="utf-8")
        with pytest.raises(ContractError, match="malformed"):
            load_reported_nodeids(path)

    @pytest.mark.parametrize("schema,nodes", [
        # v1 carried no outcome; v2 carried no duration. Accepting either would
        # restore exactly the blindness the next version removes -- a v1 node
        # would read as evidence, and a v2 node would report a MEASURED zero
        # into the timing store, indistinguishable from a test that really cost
        # nothing. `prepare_node_trace` unlinks a stale trace before each
        # invocation, so an older file can only arrive by accident.
        ("gepetto-node-trace-v1", None),
        ("gepetto-node-trace-v2", {"a.py::test": "passed"}),
        # v3 cannot say which collected or deselected tests never ran (E4).
        ("gepetto-node-trace-v3", {"a.py::test": {"outcome": "passed", "seconds": 1.0}}),
    ])
    def test_an_older_trace_is_malformed_to_a_current_reader(self, tmp_path, schema, nodes):
        path = tmp_path / "trace.nodeids"
        payload = {"schema": schema}
        payload.update({"nodeids": ["a.py::test"]} if nodes is None else {"nodes": nodes})
        path.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ContractError, match="malformed"):
            load_reported_nodes(path)

    def test_an_undeclarable_outcome_is_malformed(self, tmp_path):
        path = tmp_path / "trace.nodeids"
        path.write_text(
            json.dumps(valid_trace({"a.py::test": {"outcome": "errored", "seconds": 1.0}})),
            encoding="utf-8",
        )
        with pytest.raises(ContractError, match="nodes are malformed"):
            load_reported_nodes(path)

    @pytest.mark.parametrize("seconds", [-1.0, "1.0", None, float("nan")])
    def test_an_unusable_duration_is_malformed(self, tmp_path, seconds):
        # A negative, a string or a NaN would each survive into a family
        # aggregate and poison every Δ computed from it. Refused at the reader.
        path = tmp_path / "trace.nodeids"
        path.write_text(
            json.dumps(
                valid_trace({"a.py::test": {"outcome": "passed", "seconds": seconds}}),
                allow_nan=True,
            ),
            encoding="utf-8",
        )
        with pytest.raises(ContractError, match="nodes are malformed"):
            load_reported_nodes(path)

    @pytest.mark.parametrize("session", [
        None,
        {"workers": 0},
        {"wall": 1.0},
        {"wall": 1.0, "workers": -1},
        {"wall": -1.0, "workers": 0},
        {"wall": 1.0, "workers": 0, "extra": 1},
    ])
    def test_a_malformed_session_is_refused(self, tmp_path, session):
        path = tmp_path / "trace.nodeids"
        payload = valid_trace({"a.py::test": {"outcome": "passed", "seconds": 1.0}})
        if session is None:
            del payload["session"]
        else:
            payload["session"] = session
        path.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ContractError, match="session is malformed"):
            load_reported_nodes(path)


class TestReportedIdentity:
    def test_skip_and_xfail_establish_execution_identity(self, tmp_path):
        code, trace, output = _run_plugin(tmp_path, _IDENTITY)
        assert code == 0, output
        nodeids = load_reported_nodeids(trace)
        names = {item.rpartition("::")[2] for item in nodeids}
        assert names == {"test_pass", "test_skip", "test_xfail"}

    def test_xdist_trace_is_one_complete_set(self, tmp_path):
        code, trace, output = _run_plugin(tmp_path, _MANY, extra=("-n", "auto"))
        assert code == 0, output
        nodeids = load_reported_nodeids(trace)
        names = {item.rpartition("::")[2] for item in nodeids}
        assert names == {f"test_item_{index}" for index in range(8)}
        assert not list(trace.parent.glob(trace.name + ".shard.*"))
        # AP-6. The completeness claim now covers the durations too: a shard
        # whose numbers were dropped would leave its nodes at zero.
        assert set(load_reported_durations(trace)) == set(nodeids)

    def test_trace_records_an_outcome_for_every_reported_node(self, tmp_path):
        # MUST 1. The identity set is unchanged from v1 -- what is new is that
        # each node now says whether it actually ran.
        code, trace, output = _run_plugin(tmp_path, _IDENTITY)
        assert code == 0, output
        outcomes = {
            node.rpartition("::")[2]: outcome
            for node, outcome in load_reported_nodes(trace).items()
        }
        assert outcomes == {
            "test_pass": "passed",
            "test_skip": "skipped",
            # An xfail arrives as `skipped` and is counted as such: it produced
            # no evidence either.
            "test_xfail": "skipped",
        }
        # BL-206 AP-A2: each skip with its own reason, in the provider output.
        assert "SKIPPED suite.py::test_skip :: coverage identity" in output
        assert "SKIPPED suite.py::test_xfail :: xfail: coverage identity" in output

    def test_a_failing_teardown_outranks_a_passing_body(self, tmp_path):
        # Worst-wins across setup/call/teardown. A node whose teardown failed
        # did not pass, however green its body was.
        code, trace, output = _run_plugin(tmp_path, _TEARDOWN_FAILS)
        assert code != 0, output
        assert load_reported_nodes(trace) == {
            "suite.py::test_body_passes": "failed",
        }

    def test_xdist_merge_keeps_the_outcome_of_every_shard(self, tmp_path):
        code, trace, output = _run_plugin(tmp_path, _ONE_LIVE_ONE_SKIPPED, extra=("-n", "auto"))
        assert code == 0, output
        outcomes = {
            node.rpartition("::")[2]: outcome
            for node, outcome in load_reported_nodes(trace).items()
        }
        assert outcomes == {"test_live": "passed", "test_guarded": "skipped"}
        assert not list(trace.parent.glob(trace.name + ".shard.*"))
        # BL-206 AP-A2: the controller names the skip a worker relayed.
        assert "SKIPPED suite.py::test_guarded :: mapped basetemp is this session's own" in output
        # AP-6. Merging is no longer only about outcomes, so the same case
        # states what happened to the numbers: both shards contributed one, and
        # a duration never survives as a negative or a NaN.
        durations = load_reported_durations(trace)
        assert {node.rpartition("::")[2] for node in durations} == set(outcomes)
        assert all(value >= 0.0 for value in durations.values())

    def test_xdist_merge_keeps_the_duration_of_every_shard(self, tmp_path):
        """MUST 4. Every node's measured cost survives the merge, exactly once.

        The lower bound catches a shard whose numbers were dropped; the upper
        bound catches the defect this WO found -- xdist forwards every worker
        report to the controller, so the controller's own accumulation is a
        complete echo of the shards and SUMMING the two reported every node at
        twice its cost. Both bounds are needed; either alone passes the other's
        bug.
        """
        started = time.monotonic()
        code, trace, output = _run_plugin(tmp_path, _MANY_SLOW, extra=("-n", "4"))
        measured = time.monotonic() - started
        assert code == 0, output
        trace_record = load_node_trace(trace)
        durations = {
            node.rpartition("::")[2]: record.seconds
            for node, record in trace_record.nodes.items()
        }
        assert set(durations) == {f"test_item_{index}" for index in range(8)}
        for name, seconds in durations.items():
            assert seconds >= _XDIST_SLEEP, (name, seconds, output)
            assert seconds < 2 * _XDIST_SLEEP, ("double counted", name, seconds)
        # Four workers really ran, and `wall` is the CONTROLLER's own span: it
        # cannot exceed the lifetime of the process that wrote it. Four
        # overlapping workers' spans added together would.
        assert trace_record.session.workers == 4
        assert trace_record.session.wall >= _XDIST_SLEEP
        assert trace_record.session.wall <= measured, (trace_record.session, measured)

    def test_a_serial_session_reports_zero_workers(self, tmp_path):
        # R18: the number is recorded, never judged. 0 means "no xdist", and
        # nothing in this module treats it as an error.
        code, trace, output = _run_plugin(tmp_path, _MANY)
        assert code == 0, output
        assert load_node_trace(trace).session.workers == 0

    def test_duration_is_summed_across_setup_call_and_teardown(self, tmp_path):
        # MUST 1. A call-only number would under-report every fixture-heavy
        # member, so the three phases of one node add up.
        code, trace, output = _run_plugin(tmp_path, _PHASED)
        assert code == 0, output
        durations = load_reported_durations(trace)
        assert set(durations) == {"suite.py::test_phased"}
        seconds = durations["suite.py::test_phased"]
        assert seconds >= 3 * _PHASE_SLEEP, (seconds, output)
        assert seconds < 6 * _PHASE_SLEEP, (seconds, output)

    def test_progress_advances_during_the_run_and_closes_complete(self, tmp_path):
        # MUST 3. The probe node reads the progress file from inside the very
        # session that is writing it, so the partial count is observed live and
        # not inferred from the finished file.
        code, trace, output = _run_plugin(tmp_path, _PROGRESS_PROBE)
        assert code == 0, output
        total = _PROGRESS_NODES + 1

        mid = json.loads(trace.with_name(trace.name + ".probe").read_text(encoding="utf-8"))
        assert mid["schema"] == "gepetto-node-progress-v2"
        assert mid["collected"] == total
        assert 0 < mid["reported"] < total, mid
        # BL-147 AP-5 (PL R2): completed never runs ahead of reported.
        assert 0 < mid["completed"] <= mid["reported"], mid
        assert mid["elapsed"] >= 0.0
        assert mid["first_report_epoch"] is not None

        final = json.loads(trace.with_name(trace.name + ".progress").read_text(encoding="utf-8"))
        assert (final["reported"], final["collected"]) == (total, total), final
        assert (final["completed"], final["in_flight_count"]) == (total, 0), final
        assert final["reported"] > mid["reported"]
        # The collected markers are merge inputs, like the shards, and do not
        # outlive the session that wrote them.
        assert not list(trace.parent.glob(trace.name + ".collected.*"))

    def test_preparing_a_trace_clears_the_previous_runs_progress(self, tmp_path):
        # A leftover 100% would be read as this invocation's, and a stale
        # denominator displays worse than no denominator at all.
        catalog = two_member_catalog()
        # A plan of its own: `node_trace_path` is machine-global, and this case
        # UNLINKS it, so sharing the default plan would delete the trace of a
        # case running on another xdist worker.
        plan = pair_plan(catalog, token=b"prepare-node-trace-cleanup")
        batch = plan.batches[0]
        trace = node_trace_path(plan, batch)
        trace.parent.mkdir(parents=True, exist_ok=True)
        stale = [
            trace.with_name(trace.name + ".progress"),
            trace.with_name(trace.name + ".collected.gw0"),
            trace.with_name(trace.name + ".shard.gw0"),
        ]
        for path in stale:
            path.write_text("{}", encoding="utf-8")

        assert prepare_node_trace(plan, batch) == trace
        assert [path for path in stale if path.exists()] == []

    def test_deselected_test_is_not_reported(self, tmp_path):
        source = (
            "import pytest\n"
            "def test_keep() -> None:\n    assert True\n"
            "@pytest.mark.skipme\n"
            "def test_drop() -> None:\n    assert True\n"
        )
        code, trace, output = _run_plugin(
            tmp_path, source, extra=("-m", "not skipme"),
        )
        assert code == 0, output
        names = {item.rpartition("::")[2] for item in load_reported_nodeids(trace)}
        assert names == {"test_keep"}
        # E4: not reported, but no longer unseen -- recorded with its marker.
        record = load_node_trace(trace)
        assert dict(record.deselected) == {"suite.py::test_drop": ("skipme",)}
        assert record.unrun == ()

    def test_a_stopped_session_records_what_it_collected_and_never_ran(self, tmp_path):
        # E4, the plugin half of PARTIAL RUN: `-x` stops after the first failure,
        # so the collected tail never reports. It has to be listed, not vanish.
        source = "def test_a_fails() -> None:\n    assert False\n" + "".join(
            f"def test_b_{index}() -> None:\n    assert True\n" for index in range(3)
        )
        code, trace, output = _run_plugin(tmp_path, source, extra=("-x",))
        assert code != 0, output
        record = load_node_trace(trace)
        assert set(record.nodes) == {"suite.py::test_a_fails"}
        assert record.unrun == tuple(f"suite.py::test_b_{index}" for index in range(3))

    def test_xdist_merges_every_workers_collection(self, tmp_path):
        # Workers collect, the controller does not: the deselection a worker
        # saw reaches the merged trace, and a completed run leaves nothing unrun.
        source = "import pytest\n" + "".join(
            f"def test_keep_{index}() -> None:\n    assert True\n" for index in range(4)
        ) + "@pytest.mark.skipme\ndef test_drop() -> None:\n    assert True\n"
        code, trace, output = _run_plugin(tmp_path, source, extra=("-n", "2", "-m", "not skipme"))
        assert code == 0, output
        record = load_node_trace(trace)
        assert len(record.nodes) == 4 and record.unrun == ()
        assert dict(record.deselected) == {"suite.py::test_drop": ("skipme",)}


class TestAllSkippedMember:
    """BL-138. Reporting a node is not the same as running one."""

    def test_a_member_whose_every_node_skipped_refuses_pass(self, tmp_path):
        # MUST 2. pytest exits 0 on a suite of skips, so nothing else in the
        # chain objects; this refusal is the only thing between a skipped
        # member and a PASS attestation.
        catalog = two_member_catalog()
        plan = pair_plan(catalog)
        write_pair_with(tmp_path, _ALL_SKIPPED)
        with pytest.raises(ContractError, match="only SKIPPED"):
            run_pair_batch(catalog, plan, plan.batches[0], tmp_path)

    def test_one_live_node_is_enough_to_satisfy_the_member(self, tmp_path):
        # MUST 2, the coarse half, asserted so the coarseness is a decision and
        # not an accident. This is `TestEvidencePlanCutover`'s shape: two of its
        # seven nodes skip by design to protect the live session's basetemp.
        # Refusing on `any` skipped node would block a green gate for the wrong
        # reason; narrowing it further needs plan-time applicability.
        catalog = two_member_catalog()
        plan = pair_plan(catalog)
        write_pair_with(tmp_path, _ONE_LIVE_ONE_SKIPPED)
        receipt = run_pair_batch(catalog, plan, plan.batches[0], tmp_path)
        assert receipt.provider_result.passed

    def test_the_refusal_names_the_member_it_refused(self, tmp_path):
        catalog = two_member_catalog()
        plan = pair_plan(catalog)
        write_pair_with(tmp_path, _ALL_SKIPPED)
        with pytest.raises(ContractError) as raised:
            run_pair_batch(catalog, plan, plan.batches[0], tmp_path)
        assert "pytest:ghost.py" in str(raised.value)
        assert "pytest:present.py" not in str(raised.value)


def _trace(nodes, *, skipped=(), unrun=(), deselected=None):
    return NodeTrace(
        TraceSession(0, 0.0),
        {node: NodeRecord(SKIPPED if node in skipped else "passed", 0.0) for node in nodes},
        tuple(unrun), dict(deselected or {}),
    )


def marked_catalog(markers=("live",)):
    """`two_member_catalog`, but `present.py` declares the markers it may lose."""
    family = EvidenceFamily(
        1, "bounded.pair", "pair coverage", "E3", EvidenceCategory.DEVINFRA,
        ObservationScope.BOUNDED, ("pair.py", "present.py"), EdgeQuality.DERIVABLE_COMPLETE, None,
        True, False,
        (
            EvidenceMember("pytest:present.py", PYTEST_PROVIDER, MemberRole.ORACLE,
                           MemberDerivation.INDEPENDENT, True, markers),
            EvidenceMember("pytest:ghost.py", PYTEST_PROVIDER, MemberRole.ORACLE,
                           MemberDerivation.INDEPENDENT),
        ),
    )
    standard = context()
    return fixture_catalog(
        1, (family,),
        (ProviderContext(PYTEST_PROVIDER, standard), ProviderContext(FULL_PYTEST_PROVIDER, standard)),
        (OwnerBoundary("E3", ("owned/",), ("bounded.pair",), (), False),),
    )


_BOTH = ("present.py::test_a", "ghost.py::test_g")


class TestDeclaredNodesRan:
    """E4 (BL-163 AP-4). One receipt rule over the trace: a member's declared
    tests ran -- all of them. Each case is a fixture trace and its negative
    probe; nothing here runs pytest."""

    def batch(self, catalog=None):
        catalog = catalog or two_member_catalog()
        return catalog, pair_plan(catalog).batches[0]

    def test_a_member_with_no_reported_node_is_refused(self):
        _catalog, batch = self.batch()
        assert member_coverage_refusals(_trace(_BOTH), batch) == []
        refusals = member_coverage_refusals(_trace(("present.py::test_a",)), batch)
        assert len(refusals) == 1 and "reported no pytest node: pytest:ghost.py" in refusals[0]

    def test_a_member_whose_nodes_all_skipped_is_refused(self):
        _catalog, batch = self.batch()
        assert member_coverage_refusals(_trace(_BOTH, skipped=("present.py::test_b",)), batch) == []
        refusals = member_coverage_refusals(_trace(_BOTH, skipped=("ghost.py::test_g",)), batch)
        assert len(refusals) == 1 and "only SKIPPED" in refusals[0] and "pytest:ghost.py" in refusals[0]

    def test_a_partially_run_member_is_refused(self):
        # The receipt would credit `present.py` with a test that was collected and
        # never reported. The member that fully ran is not named.
        _catalog, batch = self.batch()
        refusals = member_coverage_refusals(_trace(_BOTH, unrun=("present.py::test_b",)), batch)
        assert len(refusals) == 1 and refusals[0].startswith("MEMBER_PARTIALLY_RUN")
        assert "pytest:present.py" in refusals[0] and "pytest:ghost.py" not in refusals[0]
        # An unrun node outside every bound member is not this batch's evidence.
        assert member_coverage_refusals(_trace(_BOTH, unrun=("other.py::test_x",)), batch) == []

    def test_an_undeclared_deselection_is_refused_and_a_declared_one_admitted(self):
        # The live/process case: a filter dropped part of a member. Refused unless
        # the member declares the marker or the plan declares the deselection.
        dropped = {"present.py::test_live": ("live",)}
        catalog, batch = self.batch()
        refusals = member_coverage_refusals(_trace(_BOTH, deselected=dropped), batch, catalog=catalog)
        assert len(refusals) == 1 and refusals[0].startswith("MEMBER_SILENTLY_DESELECTED")
        assert "present.py::test_live" in refusals[0]
        planned = replace(batch, deselected_selectors=("present.py::test_live",))
        assert member_coverage_refusals(_trace(_BOTH, deselected=dropped), planned, catalog=catalog) == []
        catalog, batch = self.batch(marked_catalog(("live",)))
        assert member_coverage_refusals(_trace(_BOTH, deselected=dropped), batch, catalog=catalog) == []
        # Declaring `live` does not cover a `process` drop.
        other = {"present.py::test_slow": ("process",)}
        refusals = member_coverage_refusals(_trace(_BOTH, deselected=other), batch, catalog=catalog)
        assert len(refusals) == 1 and "present.py::test_slow" in refusals[0]


class TestCoveringMockStillPass:
    def test_development_pass_when_every_bound_member_is_reported(self, tmp_path):
        catalog = two_member_catalog()
        plan = pair_plan(catalog)
        batch = plan.batches[0]
        receipt = execute_plan_batch(
            plan=plan,
            catalog=catalog,
            invocation_gate=plan.requested_gate,
            batch_id=batch.id,
            actual_context=batch.required_context,
            lane_root=tmp_path,
            canonical_python=Path(sys.executable),
            powershell_path=Path("pwsh"),
            source_probe=lambda: plan.source_identity,
            pytest_basetemp=tmp_path / "basetemp",
            runner=lambda argv, cwd: (
                write_covering_trace_from_argv(argv, batch)
                or type("Result", (), {"returncode": 0, "stdout": "ok", "stderr": ""})()
            ),
        )
        assert receipt.provider_result.passed


class TestD26Preservation:
    def test_pytest_family_invocation_loads_plugin_explicitly(self):
        catalog = two_member_catalog()
        plan = pair_plan(catalog)
        from os_devinfra.quality.execution import build_provider_invocation
        batch = plan.batches[0]
        invocation = build_provider_invocation(catalog=catalog,
            plan=plan, batch=batch, actual_context=batch.required_context,
            lane_root=Path("."), canonical_python=Path("python"),
            powershell_path=Path("pwsh"),
        )
        argv = list(invocation.argv)
        assert argv[1:5] == ["-m", "pytest", "-p", PLUGIN_MODULE]
        assert any(item.startswith(TRACE_OPTION + "=") for item in argv)



class TestCompletionIsNotSetup:
    """BL-147 AP-5 (PL R2): completed at call/teardown, never at setup."""

    def report(self, nodeid, when, outcome="passed"):
        from types import SimpleNamespace

        return SimpleNamespace(nodeid=nodeid, when=when, outcome=outcome, duration=0.01)

    def test_setup_puts_a_node_in_flight_and_call_completes_it(self, tmp_path):
        from os_devinfra.quality.os_node_trace import _NodeTracePlugin

        plugin = _NodeTracePlugin(tmp_path / "t.nodeids", None, 0)
        plugin.pytest_runtest_logreport(self.report("a.py::test_a", "setup"))
        assert (len(plugin.nodes), len(plugin.completed)) == (1, 0), "reported, not completed"
        assert set(plugin.in_flight) == {"a.py::test_a"}
        plugin.pytest_runtest_logreport(self.report("a.py::test_a", "call"))
        assert plugin.completed == {"a.py::test_a"} and not plugin.in_flight
        plugin.pytest_runtest_logreport(self.report("a.py::test_a", "teardown"))
        assert len(plugin.completed) == 1, "teardown after call does not count twice"

    def test_a_node_without_a_call_completes_at_teardown(self, tmp_path):
        from os_devinfra.quality.os_node_trace import _NodeTracePlugin

        plugin = _NodeTracePlugin(tmp_path / "t.nodeids", None, 0)
        plugin.pytest_runtest_logreport(self.report("b.py::test_b", "setup", "skipped"))
        assert not plugin.completed
        plugin.pytest_runtest_logreport(self.report("b.py::test_b", "teardown"))
        assert plugin.completed == {"b.py::test_b"}

    def test_the_progress_file_carries_completed_and_the_oldest_in_flight(self, tmp_path):
        from os_devinfra.quality.member_coverage import load_live_progress
        from os_devinfra.quality.os_node_trace import _NodeTracePlugin

        trace = tmp_path / "t.nodeids"
        plugin = _NodeTracePlugin(trace, None, 0)
        for index in range(5):
            plugin.pytest_runtest_logreport(self.report(f"c.py::test_{index}", "setup"))
        plugin.pytest_runtest_logreport(self.report("c.py::test_0", "call"))
        plugin._write_progress()
        live = load_live_progress(trace)
        assert (live.reported, live.completed, live.in_flight_count) == (5, 1, 4)
        assert [nodeid for nodeid, _started in live.in_flight] == [
            "c.py::test_1", "c.py::test_2", "c.py::test_3",
        ]
        assert live.first_report_epoch is not None


# BL-147 AP-5a F1: the probe reads the progress file from INSIDE a long setup.
# Nothing reports while that setup runs, so only the clock-driven write and the
# logstart hook can put the node in flight.
_LONG_SETUP = """\
import json, time
import pytest

@pytest.fixture
def long_setup(request):
    time.sleep(4.0)
    trace = request.config.getoption("os_node_trace")
    with open(trace + ".progress", encoding="utf-8") as handle:
        seen = json.load(handle)
    with open(trace + ".probe", "w", encoding="utf-8") as handle:
        json.dump(seen, handle)
    yield

def test_aa_quick() -> None:
    assert True

def test_zz_slow(long_setup) -> None:
    assert True
"""


class TestLongSetupIsInFlight:
    def test_a_node_in_a_long_setup_is_in_flight_before_it_reports(self, tmp_path):
        code, trace, output = _run_plugin(tmp_path, _LONG_SETUP)
        assert code == 0, output
        mid = json.loads(trace.with_name(trace.name + ".probe").read_text(encoding="utf-8"))
        assert [nodeid for nodeid, _started in mid["in_flight"]] == ["suite.py::test_zz_slow"], mid
        assert mid["completed"] == 1, mid
        final = json.loads(trace.with_name(trace.name + ".progress").read_text(encoding="utf-8"))
        assert (final["completed"], final["in_flight_count"]) == (2, 0), final

    def test_logstart_puts_a_node_in_flight_without_any_report(self, tmp_path):
        from os_devinfra.quality.member_coverage import load_live_progress
        from os_devinfra.quality.os_node_trace import _NodeTracePlugin

        trace = tmp_path / "t.nodeids"
        plugin = _NodeTracePlugin(trace, None, 0)
        plugin.pytest_runtest_logstart("a.py::test_a", ("a.py", 1, "test_a"))
        plugin._write_progress()
        live = load_live_progress(trace)
        assert [nodeid for nodeid, _started in live.in_flight] == ["a.py::test_a"]
        assert live.first_report_epoch is None, "the collect/run split is unchanged"


# BL-206 AP-A3: a T3 path is derived only under a bound run; these cases bind
# the one the integration tests use, as the integration CLI binds the
# invocation's own run.
from tests.quality.test_quality_integration import T3_RUN as _T3_RUN  # noqa: E402


@pytest.fixture(autouse=True)
def _bound_t3_run():
    from os_devinfra.quality.temp_root import pinned_t3_run

    with pinned_t3_run(_T3_RUN):
        yield _T3_RUN
