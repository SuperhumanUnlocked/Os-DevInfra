"""Adversarial proofs for plan-bound DEVELOPMENT evidence execution."""

from __future__ import annotations
from tests.catalog_fixture import fixture_catalog

from tests.catalog_support import offline_catalog
from tests.process_support import accept_world_environment
from tests.product_reference import reference

import io
import json
import sys
import tempfile
import time
from tests.catalog_fixture import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from os_devinfra.quality import (
    ChangeKind,
    ChangeSet,
    ContractError,
    EdgeQuality,
    EvidenceCatalog,
    EvidenceCategory,
    EvidenceFamily,
    EvidenceMember,
    EvidencePlan,
    ExecutionContext,
    ExecutionReceipt,
    GateLevel,
    MemberDerivation,
    MemberRole,
    ObservationScope,
    OwnerBoundary,
    PlanLifecycle,
    PrivilegeLevel,
    ProviderContext,
    ProviderOutcome,
    SnapshotArea,
    SnapshotEntry,
    build_provider_invocation,
    digest_content,
    execute_plan_batch,
    parse_raw_diff,
    plan_development,
    validate_development_plan,
    validate_plan_satisfaction,
)
from os_devinfra.quality import execution as execution_module
from os_devinfra.quality.catalog import FULL_PYTEST_PROVIDER, PYTEST_PROVIDER
from os_devinfra.quality.catalog_devinfra import ELEVATED_PYTEST_PROVIDER
from os_devinfra.quality.catalog_shared import POWERSHELL_SMOKE_PROVIDER
from os_devinfra.quality.execution import require_world_coverage
from os_devinfra.quality.identity import canonical_json
from os_devinfra.quality.member_coverage import (
    PLUGIN_MODULE,
    write_covering_trace_from_argv,
)
from os_devinfra.quality.worlds import (
    ASSESSMENT_PYTEST_PROVIDER,
    WORLD_PROVIDERS,
    WORLD_ROOTS,
    world_interpreter_identity,
)


def context(*, privilege=PrivilegeLevel.STANDARD):
    return ExecutionContext(
        lane_id="2",
        worktree_identity=r"D:\Gepetto_Os_Worktrees\lane-2",
        privilege=privilege,
        interpreter_identity=r"D:\Gepetto_Os\.venv\Scripts\python.exe|3.14",
        execution_owner="EX2/Codex",
        serialized=False,
    )


def family(family_id, trigger, member_id, provider=PYTEST_PROVIDER, *, semantic=True):
    role = MemberRole.ORACLE if semantic else MemberRole.DIAGNOSTIC
    return EvidenceFamily(
        schema_version=1,
        id=family_id,
        property=f"property:{family_id}",
        owner="E3",
        evidence_category=EvidenceCategory.DEVINFRA,
        observation_scope=ObservationScope.BOUNDED,
        triggers=(trigger,),
        edge_quality=EdgeQuality.EXPLICIT,
        fallback="GLOBAL",
        semantic_proof_required=semantic,
        non_vacuity_required=False,
        members=(EvidenceMember(
            member_id, provider, role, MemberDerivation.INDEPENDENT,
            required=semantic,
        ),),
    )


@pytest.fixture
def catalog():
    standard = context()
    return fixture_catalog(
        1,
        (
            family(
                "test.pytest", "bounded.py",
                "pytest:os_organism/E3/quality/tests/test_quality_contracts.py",
            ),
            family(
                "test.elevated", "elevated.py",
                "pytest-elevated:os_organism/E3/devtools/tests/test_lane_exec.py::TestBasetempOwnership",
                ELEVATED_PYTEST_PROVIDER,
            ),
            family(
                "test.smoke", "smoke.py",
                "powershell:os_organism/smoke_test.ps1",
                POWERSHELL_SMOKE_PROVIDER,
                semantic=False,
            ),
            family(
                "test.powershell", "powershell.py",
                "powershell:os_organism/smoke_test.ps1",
                POWERSHELL_SMOKE_PROVIDER,
            ),
            # BL-147 AP-1b. Every real catalog carries the Assessment world's
            # evidence, and PL R2 refuses a Full-pytest plan without it, so the
            # synthetic catalog carries it too.
            family(
                "test.assessment", "assessment.py",
                f"pytest-assessment:{WORLD_ROOTS['assessment']}",
                ASSESSMENT_PYTEST_PROVIDER,
            ),
        ),
        (
            ProviderContext(PYTEST_PROVIDER, standard),
            ProviderContext(FULL_PYTEST_PROVIDER, standard),
            ProviderContext(ELEVATED_PYTEST_PROVIDER, context(privilege=PrivilegeLevel.ELEVATED)),
            ProviderContext(POWERSHELL_SMOKE_PROVIDER, standard),
            ProviderContext(ASSESSMENT_PYTEST_PROVIDER, replace(
                standard,
                interpreter_identity=world_interpreter_identity(
                    standard.interpreter_identity, "assessment",
                ),
            )),
        ),
        (OwnerBoundary("E3", ("owned/",), (
            "test.assessment", "test.elevated", "test.powershell", "test.pytest",
        ), (), False),),
    )


def changeset(catalog, path):
    entry = SnapshotEntry(
        path, SnapshotArea.WORKTREE, ChangeKind.MODIFIED,
        digest_content(path.encode()), "100644",
    )
    return ChangeSet.create(
        base_identity="base:test",
        head_identity="head:test",
        entries=(entry,),
        catalog_digest=catalog.digest,
    )


def plan_for(catalog, path="bounded.py"):
    return plan_development(changeset(catalog, path), catalog, product_root=reference().root)


def passing(returncode=0, stdout="ok", stderr=""):
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def without_phases(receipt):
    """A receipt's canonical bytes minus its measured phases (BL-147 AP-5).

    Phases are measurements, so two runs of one batch differ there and nowhere
    else; every byte-identity proof compares the rest.
    """
    payload = receipt.to_dict()
    payload.pop("phases", None)
    payload.pop("receipt_digest")
    return canonical_json(payload)


def covering_pass(batch, returncode=0, stdout="ok", stderr=""):
    def runner(argv, cwd):
        if returncode == 0:
            write_covering_trace_from_argv(argv, batch)
        return passing(returncode, stdout, stderr)
    return runner


# Every test here supplies its own basetemp rather than borrowing whatever the
# surrounding pytest run happens to export. That is the point of the isolation
# contract under test: these cases must decide the same way whether they are
# launched through tools/lane-exec.ps1 or bare.
OWNED_BASETEMP = Path(r"D:\Temp\pytest-exec-lane-2")


def execute(
    plan, catalog, batch=None, *, actual=None, probe=None, runner=None, gate=None,
    basetemp=OWNED_BASETEMP, **timing_kwargs,
):
    selected = batch or plan.batches[0]
    return execute_plan_batch(
        plan=plan,
        catalog=catalog,
        invocation_gate=gate or plan.requested_gate,
        batch_id=selected.id,
        actual_context=actual or selected.required_context,
        lane_root=Path(r"D:\Gepetto_Os_Worktrees\lane-2"),
        canonical_python=Path(r"D:\Gepetto_Os\.venv\Scripts\python.exe"),
        powershell_path=Path("pwsh.exe"),
        source_probe=probe or (lambda: plan.source_identity),
        runner=runner or covering_pass(selected),
        pytest_basetemp=basetemp,
        **timing_kwargs,
    )


class TestAuthorizationAndProviders:
    def test_t1_executes_only_authorized_batch_and_derives_selector(self, catalog):
        plan = plan_for(catalog)
        calls = []
        receipt = execute(
            plan, catalog,
            runner=lambda argv, cwd: (
                calls.append((argv, cwd))
                or write_covering_trace_from_argv(argv, plan.batches[0])
                or passing()
            ),
        )
        assert len(calls) == 1
        assert calls[0][0][1:3] == ("-m", "pytest")
        assert PLUGIN_MODULE in calls[0][0]
        assert "os_organism/E3/quality/tests/test_quality_contracts.py" in calls[0][0]
        assert receipt.provider_result.outcome is ProviderOutcome.PASS
        assert {(item.family_id, item.member_id) for item in receipt.attestations} == {
            ("test.pytest", "pytest:os_organism/E3/quality/tests/test_quality_contracts.py")
        }

    def test_wrong_gate_batch_and_context_fail_closed(self, catalog):
        plan = plan_for(catalog)
        def forbidden(*args):
            pytest.fail("unauthorized provider execution")
        with pytest.raises(ContractError, match="gate"):
            execute(plan, catalog, gate=GateLevel.T2, runner=forbidden)
        with pytest.raises(ContractError, match="not authorized"):
            execute_plan_batch(
                plan=plan, catalog=catalog, invocation_gate="T1", batch_id="batch:foreign",
                actual_context=context(), lane_root=Path("."), canonical_python=Path("python"),
                powershell_path=Path("pwsh"), source_probe=lambda: plan.source_identity,
                runner=forbidden,
            )
        with pytest.raises(ContractError, match="actual execution context"):
            execute(plan, catalog, actual=replace(context(), execution_owner="fabricated"),
                    runner=forbidden)

    def test_global_t2_keeps_distinct_contexts_and_nonpytest_batch(self, catalog):
        plan = plan_for(catalog, "unmapped.py")
        assert plan.requested_gate is GateLevel.T2
        by_provider = {batch.provider: batch for batch in plan.batches}
        assert set(by_provider) == {
            FULL_PYTEST_PROVIDER, ELEVATED_PYTEST_PROVIDER, POWERSHELL_SMOKE_PROVIDER,
            ASSESSMENT_PYTEST_PROVIDER,
        }
        assert (
            by_provider[ELEVATED_PYTEST_PROVIDER].required_context.privilege
            is PrivilegeLevel.ELEVATED
        )
        # BL-147 AP-1b: the world batch differs from the root ones in exactly one
        # field -- the interpreter -- and that interpreter is the derived one.
        world = by_provider[ASSESSMENT_PYTEST_PROVIDER].required_context
        root = by_provider[FULL_PYTEST_PROVIDER].required_context
        assert replace(world, interpreter_identity=root.interpreter_identity) == root
        assert world.interpreter_identity == (
            r"D:\Gepetto_Os\os_organism\E3\assessment\.venv\Scripts\python.exe|3.14"
        )
        assert by_provider[POWERSHELL_SMOKE_PROVIDER].members[0].member_id.startswith(
            "powershell:"
        )
        assert {
            member.family_id for member in by_provider[POWERSHELL_SMOKE_PROVIDER].members
        } == {"test.powershell"}

    def test_full_pytest_is_real_superset_and_preserves_original_refs(self, catalog):
        plan = plan_for(catalog, "unmapped.py")
        batch = next(item for item in plan.batches if item.provider == FULL_PYTEST_PROVIDER)
        invocation = build_provider_invocation(catalog=catalog,
            plan=plan, batch=batch, actual_context=batch.required_context,
            lane_root=Path("."), canonical_python=Path("python"), powershell_path=Path("pwsh"),
        )
        # D21: the scope is the package, not a list of trees that can go stale.
        assert "os_organism" in invocation.argv
        assert batch.members[0].member_id == (
            "pytest:os_organism/E3/quality/tests/test_quality_contracts.py"
        )
        assert POWERSHELL_SMOKE_PROVIDER not in invocation.argv

    def test_full_pytest_deselects_exactly_the_declared_markers(self, catalog):
        """D21/D24's declared exclusions, in the argv where they belong.

        Marker deselection rather than path surgery: a `live` or `process` test
        added anywhere under os_organism is excluded the day it lands, with no scope
        edit. A development run drops both; what it drops it must not attest, and
        the planner keeps those members on their own batch instead.
        """
        plan = plan_for(catalog, "unmapped.py")
        batch = next(item for item in plan.batches if item.provider == FULL_PYTEST_PROVIDER)
        invocation = build_provider_invocation(catalog=catalog,
            plan=plan, batch=batch, actual_context=batch.required_context,
            lane_root=Path("."), canonical_python=Path("python"), powershell_path=Path("pwsh"),
        )
        argv = list(invocation.argv)
        expression = "not live and not process and not tier_b"
        assert argv.count("-m") == 2, argv          # `-m pytest` and the marker expression
        assert argv[argv.index("os_organism") + 1:argv.index("os_organism") + 3] == ["-m", expression]
        # The deselection is a marker expression, never an omission by path: no
        # test file or node may be deselected by name. BL-147 AP-1b, PL R2: the
        # ONE path exclusion is a declared dependency-world root, and only as a
        # derived invariant -- the root interpreter cannot collect that tree, and
        # the same plan runs it in its own world batch (asserted below).
        assert not any(item.startswith("--deselect") for item in argv), argv
        ignored = [item.removeprefix("--ignore=") for item in argv if item.startswith("--ignore")]
        assert ignored == ["os_organism/E3/assessment"], argv
        for root in ignored:
            world = next(w for w, r in WORLD_ROOTS.items() if r == root)
            assert any(
                WORLD_PROVIDERS.get(other.provider) == world
                and any(ref.member_id.partition(":")[2] == root for ref in other.members)
                for other in plan.batches
            ), (root, [other.provider for other in plan.batches])

    def test_an_ignored_world_root_without_its_world_batch_is_refused(self, catalog):
        """PL R2, the red half: drop the world batch and the plan is invalid."""
        plan = plan_for(catalog, "unmapped.py")
        require_world_coverage(plan)  # the planner's own GLOBAL plan passes
        # An EvidencePlan re-derives its digest, so a forged batch set is modelled
        # on the one attribute the invariant reads.
        stripped = SimpleNamespace(batches=tuple(
            batch for batch in plan.batches if batch.provider not in WORLD_PROVIDERS
        ))
        with pytest.raises(ContractError, match="ignores world root"):
            require_world_coverage(stripped)

    def test_integration_full_pytest_keeps_the_process_matrix(self, catalog):
        """T3 buys candidate acceptance once and binds the complete catalog to
        one Full-pytest batch, so it cannot afford to drop what it must attest.
        The `live` exclusion survives -- it names host contact, not cost."""
        development = plan_for(catalog, "unmapped.py")
        batch = next(
            item for item in development.batches if item.provider == FULL_PYTEST_PROVIDER
        )
        integration = EvidencePlan.create(
            requested_gate=GateLevel.T3,
            lifecycle=PlanLifecycle.INTEGRATION,
            source_identity=development.source_identity,
            catalog_digest=development.catalog_digest,
            family_ids=development.family_ids,
            triggered_family_ids=development.triggered_family_ids,
            reasons=development.reasons,
            batches=development.batches,
        )
        from os_devinfra.quality.temp_root import pinned_t3_run

        with pinned_t3_run("run:" + "c" * 32):  # BL-206 AP-A3: a T3 trace is a run's
            argv = list(build_provider_invocation(catalog=catalog,
                plan=integration, batch=batch, actual_context=batch.required_context,
                lane_root=Path("."), canonical_python=Path("python"), powershell_path=Path("pwsh"),
            ).argv)
        assert argv[argv.index("os_organism") + 1:argv.index("os_organism") + 3] == ["-m", "not live"]


    def test_development_invocation_defers_xdist_to_lane_wrapper(self, catalog):
        plan = plan_for(catalog)
        batch = plan.batches[0]
        invocation = build_provider_invocation(catalog=catalog,
            plan=plan, batch=batch, actual_context=batch.required_context,
            lane_root=Path("."), canonical_python=Path("python"),
            powershell_path=Path("pwsh"),
        )
        assert "-n" not in invocation.argv
        assert "--numprocesses" not in invocation.argv


class TestSourceAndCatalogBinding:
    def test_stale_source_blocks_before_provider(self, catalog):
        plan = plan_for(catalog)
        called = False

        def runner(argv, cwd):
            nonlocal called
            called = True
            return passing()

        with pytest.raises(ContractError, match="stale before"):
            execute(plan, catalog, probe=lambda: "sha256:" + "0" * 64, runner=runner)
        assert not called

    def test_post_execution_mutation_becomes_execution_error(self, catalog):
        plan = plan_for(catalog)
        states = iter((plan.source_identity, "sha256:" + "1" * 64))
        receipt = execute(plan, catalog, probe=lambda: next(states))
        assert receipt.provider_result.outcome is ProviderOutcome.EXECUTION_ERROR
        assert all(item.outcome is ProviderOutcome.EXECUTION_ERROR for item in receipt.attestations)
        with pytest.raises(ContractError, match="did not PASS"):
            validate_plan_satisfaction(
                plan=plan, catalog=catalog, receipts=(receipt,),
                fresh_source_identity=plan.source_identity,
            )

    def test_catalog_mutation_invalidates_plan(self, catalog):
        plan = plan_for(catalog)
        mutated_family = replace(catalog.families[0], property="mutated property")
        mutated = fixture_catalog(
            1, (mutated_family, *catalog.families[1:]),
            catalog.provider_contexts, catalog.owner_boundaries,
        )
        with pytest.raises(ContractError, match="catalog digest"):
            validate_development_plan(plan, mutated)

    def test_raw_snapshot_parser_represents_add_delete_and_rename(self):
        raw = (
            b":000000 100644 " + b"0" * 40 + b" " + b"1" * 40 + b" A\0added.py\0"
            b":100644 000000 " + b"1" * 40 + b" " + b"0" * 40 + b" D\0deleted.py\0"
            b":100644 100644 " + b"1" * 40 + b" " + b"1" * 40
            + b" R100\0old.py\0new.py\0"
        )
        assert parse_raw_diff(raw) == (
            ("A", "100644", "added.py", None),
            ("D", "000000", "deleted.py", None),
            ("R100", "100644", "new.py", "old.py"),
        )


class TestOutcomeAndSatisfaction:
    def test_forged_identity_and_corrupt_receipts_cannot_satisfy_plan(self, catalog):
        plan = plan_for(catalog)
        receipt = execute(plan, catalog, timing=False)
        for field, value in (
            ("plan_digest", "sha256:" + "a" * 64),
            ("source_identity", "sha256:" + "b" * 64),
            ("execution_context", replace(context(), execution_owner="EX9").to_dict()),
            ("member_id", "pytest:foreign.py::test_forged"),
        ):
            payload = receipt.to_dict()
            if field != "member_id":
                assert payload[field] != value
                payload[field] = value
            for attestation in payload["attestations"]:
                attestation[field] = value
                attestation.pop("attestation_digest")
                attestation["attestation_digest"] = execution_module.digest_payload(
                    "attestation-v1", attestation,
                )
            payload.pop("receipt_digest")
            payload["receipt_digest"] = execution_module.digest_payload(
                "execution-receipt-v2", payload,
            )
            forged = ExecutionReceipt.from_dict(payload)
            with pytest.raises(ContractError, match="receipt binding|fabricated or missing"):
                validate_plan_satisfaction(
                    plan=plan, catalog=catalog, receipts=(forged,),
                    fresh_source_identity=plan.source_identity,
                )
        corrupt = receipt.to_dict()
        corrupt["provider_result"]["detail"] = "corrupted after publication"
        with pytest.raises(ContractError, match="receipt_digest"):
            ExecutionReceipt.from_dict(corrupt)

    @pytest.mark.parametrize(
        "runner,outcome",
        [
            (lambda argv, cwd: passing(3), ProviderOutcome.FAIL),
            (lambda argv, cwd: (_ for _ in ()).throw(OSError("missing")), ProviderOutcome.EXECUTION_ERROR),
            (lambda argv, cwd: SimpleNamespace(stdout="", stderr=""), ProviderOutcome.EXECUTION_ERROR),
        ],
    )
    def test_fail_error_and_malformed_results_never_pass(self, catalog, runner, outcome):
        plan = plan_for(catalog)
        receipt = execute(plan, catalog, runner=runner)
        assert receipt.provider_result.outcome is outcome
        with pytest.raises(ContractError, match="did not PASS"):
            validate_plan_satisfaction(
                plan=plan, catalog=catalog, receipts=(receipt,),
                fresh_source_identity=plan.source_identity,
            )


    def test_missing_batch_receipt_blocks_whole_plan(self, catalog):
        plan = plan_for(catalog, "unmapped.py")
        batch = next(item for item in plan.batches if item.provider == FULL_PYTEST_PROVIDER)
        receipt = execute(plan, catalog, batch=batch)
        with pytest.raises(ContractError, match="missing provider batch"):
            validate_plan_satisfaction(
                plan=plan, catalog=catalog, receipts=(receipt,),
                fresh_source_identity=plan.source_identity,
            )

    def test_all_context_receipts_satisfy_exact_plan(self, catalog):
        plan = plan_for(catalog, "unmapped.py")
        assert "test.smoke" in plan.family_ids
        receipts = tuple(execute(plan, catalog, batch=batch) for batch in plan.batches)
        attestations = validate_plan_satisfaction(
            plan=plan, catalog=catalog, receipts=receipts,
            fresh_source_identity=plan.source_identity,
        )
        assert len(attestations) == sum(len(batch.members) for batch in plan.batches)
        assert not any(item.family_id == "test.smoke" for item in attestations)

    def test_unsupported_receipt_schema_fails_closed(self, catalog):
        receipt = execute(plan_for(catalog), catalog).to_dict()
        receipt["schema_version"] = 3
        with pytest.raises(ContractError, match="unsupported"):
            ExecutionReceipt.from_dict(receipt)


class TestMessagePrecision:
    """Concept 2.7. Each of these replays a real incident where the message
    named a symptom and sent the operator hunting for the wrong cause."""

    def owner_shifted(self, catalog, owner):
        """The same catalog as the fixture, built for a different -ExecutionOwner."""
        shifted = tuple(
            ProviderContext(
                item.provider, replace(item.required_context, execution_owner=owner)
            )
            for item in catalog.provider_contexts
        )
        return fixture_catalog(
            catalog.schema_version, catalog.families, shifted,
            catalog.owner_boundaries, catalog.irrelevant_surfaces,
        )

    def test_execution_owner_divergence_is_named_not_dressed_as_catalog_drift(self, catalog):
        # Replay (3): one wrong -ExecutionOwner moves the catalog digest, and the
        # message said the catalog no longer matched. It had not changed at all.
        plan = plan_for(catalog)
        with pytest.raises(ContractError) as raised:
            validate_development_plan(plan, self.owner_shifted(catalog, "EX1"))
        message = str(raised.value)
        assert "plan catalog digest does not match live catalog content" in message
        assert "execution_owner" in message
        assert "'EX2/Codex'" in message and "'EX1'" in message
        assert "--execution-owner" in message
        assert "an argument mismatch, not catalog drift" in message

    def test_unchanged_arguments_still_report_genuine_catalog_drift(self, catalog):
        # The other side of the same message: when nothing the caller supplied
        # differs, the catalog really did move, and the message must say so
        # rather than blaming an argument.
        plan = plan_for(catalog)
        drifted = fixture_catalog(
            catalog.schema_version,
            catalog.families[:1] + catalog.families[2:],
            catalog.provider_contexts,
            (OwnerBoundary("E3", ("owned/",), ("test.pytest",), (), False),),
            catalog.irrelevant_surfaces,
        )
        with pytest.raises(ContractError) as raised:
            validate_development_plan(plan, drifted)
        message = str(raised.value)
        assert "the catalog content itself changed" in message
        assert "--execution-owner" not in message


    def test_the_diff_reports_every_differing_field_not_just_the_first(self, catalog):
        plan = plan_for(catalog)
        batch = plan.batches[0]
        moved = replace(
            batch.required_context,
            privilege=PrivilegeLevel.ELEVATED,
            execution_owner="EX9/Other",
            serialized=True,
        )
        with pytest.raises(ContractError) as raised:
            execute(plan, catalog, actual=moved)
        message = str(raised.value)
        for field in ("privilege", "execution_owner", "serialized"):
            assert field in message, field
        assert "'standard'" in message and "'elevated'" in message
        assert "--privilege" in message


class TestResultBlock:
    """D8. Every terminal path of the module states what happened. It used to
    print nothing at all on PASS *or* FAIL, so exit 1 was entirely silent."""

    def cli_arguments(self, tmp_path, plan_path, output, *, run_id=None):
        """Arguments for a STANDALONE run unless a run id is supplied.

        A supplied --run-id means a wrapper is composing the run and owns the
        block, so these replays default to standalone: that is the case where
        this module must speak for itself.
        """
        lane_root = tmp_path / "lane"
        lane_root.mkdir(exist_ok=True)
        arguments = [
            "--plan", str(plan_path),
            "--gate", "T1",
            "--batch", "batch:whatever",
            "--lane-root", str(lane_root),
            "--lane", "1",
            "--canonical-python", sys.executable,
            "--powershell", "pwsh.exe",
            "--privilege", "standard",
            "--execution-owner", "EX1",
            "--serialized", "false",
            "--output", str(output),
        ]
        if run_id is not None:
            arguments += ["--run-id", run_id]
        return arguments

    def block(self, captured):
        fields = {}
        for line in captured.out.splitlines():
            for key in ("RESULT", "EXIT_CODE", "RUN_ID", "RECEIPT_PATH"):
                if line.startswith(key + "="):
                    fields[key] = line[len(key) + 1:]
        return fields

    def test_a_refusal_before_any_receipt_is_blocked_with_no_receipt_path(
        self, tmp_path, capsys
    ):
        # Replay (6). The plan file does not exist, so the run is refused long
        # before a provider could produce anything to point at.
        code = execution_module._cli(self.cli_arguments(
            tmp_path, tmp_path / "absent-plan.json", tmp_path / "receipt.json"
        ))
        fields = self.block(capsys.readouterr())
        assert code == 2
        assert fields["RESULT"] == "BLOCKED"
        assert fields["EXIT_CODE"] == "2"
        assert fields["RECEIPT_PATH"] == ""
        assert fields["RUN_ID"].startswith("run:")

    def test_a_failing_batch_is_visible_as_fail_and_still_names_its_receipt(
        self, catalog, tmp_path, monkeypatch, capsys
    ):
        # Replay (5). A red batch wrote its receipt and exited 1 in silence.
        plan = plan_for(catalog)
        plan_path = tmp_path / "plan.json"
        plan_path.write_text(json.dumps(plan.to_dict()), encoding="utf-8")
        output = tmp_path / "receipt.json"
        failed = SimpleNamespace(
            provider_result=SimpleNamespace(passed=False, detail="FAIL; diagnostic"),
            state_drift=(),
            to_dict=lambda: {"stub": "receipt"},
        )
        monkeypatch.setattr(
            execution_module, "execute_plan_batch", lambda **kwargs: failed
        )
        # BL-182: the CLI builds the candidate's catalog; this lane is not a product.
        monkeypatch.setattr(execution_module, "candidate_catalog", lambda context, *_candidate: offline_catalog(context))
        accept_world_environment(monkeypatch)  # a synthetic lane has no Verify
        code = execution_module._cli(self.cli_arguments(tmp_path, plan_path, output))
        fields = self.block(capsys.readouterr())
        assert code == 1
        assert fields["RESULT"] == "FAIL"
        assert fields["EXIT_CODE"] == "1"
        assert fields["RECEIPT_PATH"] == str(output)

    def test_an_unexpected_exception_is_error_with_its_traceback_preserved(
        self, tmp_path, monkeypatch, capsys
    ):
        # Replay (7). Only ContractError was handled; anything else escaped raw
        # and exited 1 -- indistinguishable from a failing batch.
        def boom(context, *_candidate):
            raise RuntimeError("catalog construction defect")

        monkeypatch.setattr(execution_module, "candidate_catalog", boom)
        code = execution_module._cli(self.cli_arguments(
            tmp_path, tmp_path / "plan.json", tmp_path / "receipt.json"
        ))
        captured = capsys.readouterr()
        fields = self.block(captured)
        assert code == execution_module.EXIT_ERROR == 3
        assert fields["RESULT"] == "ERROR"
        assert fields["EXIT_CODE"] == "3"
        assert fields["RECEIPT_PATH"] == ""
        assert "RuntimeError: catalog construction defect" in captured.err
        assert "Traceback (most recent call last)" in captured.err

    def test_a_usage_error_still_produces_a_block(self, capsys):
        code = execution_module._cli(["--gate", "T1"])
        fields = self.block(capsys.readouterr())
        assert code == 2
        assert fields["RESULT"] == "BLOCKED"
        assert fields["RUN_ID"].startswith("run:")

    def test_a_composed_run_stays_quiet_so_the_wrapper_speaks_once(
        self, tmp_path, capsys
    ):
        """One block per run reaches the operator.

        The wrapper emits last and therefore owns the block; two identical
        blocks back to back read as two runs. A supplied --run-id is the signal
        that a wrapper is composing this one - the exit code is unchanged.
        """
        code = execution_module._cli(self.cli_arguments(
            tmp_path, tmp_path / "absent-plan.json", tmp_path / "receipt.json",
            run_id="run:supplied-by-the-wrapper",
        ))
        captured = capsys.readouterr()
        assert code == 2
        assert self.block(captured) == {}
        # The cause is still reported; only the verdict line yields.
        assert "[BLOCKED]" in captured.err

    def test_a_run_without_a_supplied_id_mints_its_own(self):
        first, second = execution_module.mint_run_id(), execution_module.mint_run_id()
        assert first != second
        assert first.startswith("run:") and len(first) > len("run:")


def test_t3_only_notes_leave_plan_receipt_inputs_and_exit_unchanged(catalog, tmp_path, monkeypatch, capsys):
    """BL-206 AP-B2 MUST 6/7: the T3-only notes are print-only, so nothing else moves and no failure of them stops a batch.

    Failure mechanisms: a note routed into the batch (as the committed range's
    `source_note` is) would enter the receipt digest; a note that raises would
    stop the batch. The receipt is built from what `execute_plan_batch`
    receives, so with real notes, with a note or inventory read that raises
    (not a ContractError), and without notes it must receive the same plan bytes
    and inputs, and the exit code must not differ.
    """
    from tests.catalog_support import fixture_inventory
    plan = plan_for(catalog, "os_organism/EC/file_service/path_resolver.py")
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan.to_dict()), encoding="utf-8")
    plan_bytes = plan_path.read_bytes()
    monkeypatch.setattr(execution_module, "candidate_catalog", lambda context, *_candidate: catalog)
    seen = []

    def execute(**kwargs):
        seen.append((kwargs["plan"].to_dict(), kwargs["catalog"].digest, kwargs["batch_id"],
                     kwargs["invocation_gate"], kwargs["source_note"], kwargs["provider_timeout_override"]))
        return SimpleNamespace(provider_result=SimpleNamespace(passed=True, detail="PASS"), state_drift=(),
                               to_dict=lambda: {"stub": "receipt"})

    def raising(error):
        def fail(*_args):
            raise error
        return fail

    import os_devinfra.quality.planner as planner_module
    real_notes = planner_module.t3_evidence_notes
    variants = {
        "real": (lambda built: fixture_inventory(), real_notes),
        "notes raise": (lambda built: fixture_inventory(), raising(RuntimeError("note defect\nsecond line"))),
        "inventory raises": (raising(KeyError("inventory defect")), real_notes),
        "absent": (lambda built: None, lambda *args: ()),
    }
    monkeypatch.setattr(execution_module, "execute_plan_batch", execute)
    runs = {}
    for name, (inventory, notes) in variants.items():
        monkeypatch.setattr(execution_module, "candidate_inventory", inventory)
        monkeypatch.setattr(planner_module, "t3_evidence_notes", notes)
        accept_world_environment(monkeypatch)  # a synthetic lane has no Verify
        code = execution_module._cli(TestResultBlock().cli_arguments(tmp_path, plan_path, tmp_path / "r.json"))
        runs[name] = (code, [line for line in capsys.readouterr().err.splitlines() if "T3-only" in line])
    assert runs["real"][1] and all(line.startswith("[NOTE] T3-only ") for line in runs["real"][1])
    assert runs["notes raise"][1] == ["[NOTE] T3-only evidence unavailable: RuntimeError: note defect"]
    assert runs["inventory raises"][1] == ["[NOTE] T3-only evidence unavailable: KeyError: 'inventory defect'"]
    assert runs["absent"][1] == []
    assert {code for code, _lines in runs.values()} == {0}
    assert len(seen) == len(variants) and all(item == seen[0] for item in seen)
    assert seen[0][0]["plan_digest"] == plan.plan_digest
    assert plan_path.read_bytes() == plan_bytes


def test_the_ac16_note_leaves_other_notes_plan_receipt_inputs_and_exit_unchanged(
    catalog, tmp_path, monkeypatch, capsys,
):
    """BL-206 AP-B5 B5-06: the AC16 world note is isolated like the T3-only notes.

    With the note working, raising (not a ContractError) and absent, the batch
    command must hand `execute_plan_batch` the same plan bytes and inputs, print
    the same R3/R5 and T3-only notes, and exit the same; a raising note is one
    bounded line.
    """
    import os_devinfra.quality.planner as planner_module
    from tests.catalog_support import fixture_inventory

    plan = plan_for(catalog, "os_organism/EC/file_service/path_resolver.py")
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan.to_dict()), encoding="utf-8")
    plan_bytes = plan_path.read_bytes()
    monkeypatch.setattr(execution_module, "candidate_catalog", lambda context, *_candidate: catalog)
    monkeypatch.setattr(execution_module, "candidate_inventory", lambda built: fixture_inventory())
    seen = []

    def execute(**kwargs):
        seen.append((kwargs["plan"].to_dict(), kwargs["catalog"].digest, kwargs["batch_id"],
                     kwargs["invocation_gate"], kwargs["source_note"], kwargs["provider_timeout_override"]))
        return SimpleNamespace(provider_result=SimpleNamespace(passed=True, detail="PASS"), state_drift=(),
                               to_dict=lambda: {"stub": "receipt"})

    def raising(*_args):
        raise RuntimeError("note defect\nsecond line")

    real = planner_module.world_dependency_plan_notes
    variants = {
        "real": real,
        "speaks": lambda *_args: ("assessment dependency change bounded to the assessment world: stub",),
        "raises": raising,
        "absent": lambda *_args: (),
    }
    monkeypatch.setattr(execution_module, "execute_plan_batch", execute)
    runs = {}
    for name, notes in variants.items():
        monkeypatch.setattr(planner_module, "world_dependency_plan_notes", notes)
        accept_world_environment(monkeypatch)  # a synthetic lane has no Verify
        code = execution_module._cli(TestResultBlock().cli_arguments(tmp_path, plan_path, tmp_path / "r.json"))
        lines = [line for line in capsys.readouterr().err.splitlines() if line.startswith("[NOTE] ")]
        ac16 = [line for line in lines if "AC16" in line or line.startswith("[NOTE] assessment dependency")]
        runs[name] = (code, [line for line in lines if line not in ac16], ac16)
    assert real(plan) == ()
    assert runs["real"][2] == runs["absent"][2] == []
    assert runs["speaks"][2] == ["[NOTE] assessment dependency change bounded to the assessment world: stub"]
    assert runs["raises"][2] == ["[NOTE] AC16 world dependency note unavailable: RuntimeError: note defect"]
    assert runs["real"][1] and all(run[1] == runs["real"][1] for run in runs.values())
    assert {code for code, _other, _ac16 in runs.values()} == {0}
    assert len(seen) == len(variants) and all(item == seen[0] for item in seen)
    assert seen[0][0]["plan_digest"] == plan.plan_digest
    assert plan_path.read_bytes() == plan_bytes


class TestDevelopmentBasetempIsolation:
    """A planned run carries its own basetemp, or it does not run.

    The failure this closes is not a red test: it is a GREEN suite reported
    red. pytest's default basetemp root keeps a `pytest-current` symlink owned
    by whichever run wrote it last, so an elevated run leaves behind a link a
    standard run cannot replace, and teardown raises WinError 5 after every
    test has already passed. Whether that happened used to depend on the
    launcher -- `lane-exec.ps1` exported a basetemp, a bare pytest did not.

    These cases pin the decision to the code instead. They never read the
    ambient PYTEST_ADDOPTS: each one states the environment it is testing.
    """

    def basetemp_of(self, argv):
        prefix = "--basetemp="
        return [item[len(prefix):] for item in argv if item.startswith(prefix)]

    def argv_of(self, plan, catalog, monkeypatch, *, addopts=None, basetemp=None):
        if addopts is None:
            monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
        else:
            monkeypatch.setenv("PYTEST_ADDOPTS", addopts)
        calls = []
        execute(
            plan, catalog, basetemp=basetemp,
            runner=lambda argv, cwd: (
                calls.append(argv)
                or write_covering_trace_from_argv(argv, plan.batches[0])
                or passing()
            ),
        )
        return calls[0]

    def test_a_pytest_batch_without_any_owned_basetemp_is_refused(
        self, catalog, monkeypatch
    ):
        """The hole itself: no wrapper, no explicit value, no execution."""
        monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
        plan = plan_for(catalog)
        with pytest.raises(ContractError, match="no owned basetemp"):
            execute(plan, catalog, basetemp=None)

    def test_the_wrapper_basetemp_is_restated_on_the_command_line(
        self, catalog, monkeypatch
    ):
        """Inheritance is resolved, not trusted.

        The wrapper stays the owner of the NAME -- this asserts the same
        directory it exported, not one this module invented -- but the child no
        longer has to re-read the environment to land there.
        """
        plan = plan_for(catalog)
        argv = self.argv_of(
            plan, catalog, monkeypatch,
            addopts='--basetemp="D:\\Temp\\pytest-exec-lane-1" -n auto',
            basetemp=None,
        )
        assert self.basetemp_of(argv) == [str(Path(r"D:\Temp\pytest-exec-lane-1"))]

    def test_an_explicit_basetemp_overrides_a_foreign_inherited_one(
        self, catalog, monkeypatch
    ):
        """Standalone isolation does not negotiate with an ambient value."""
        plan = plan_for(catalog)
        argv = self.argv_of(
            plan, catalog, monkeypatch,
            addopts='--basetemp="D:\\Temp\\someone-elses-run"',
            basetemp=Path(r"D:\Temp\pytest-exec-lane-2"),
        )
        assert self.basetemp_of(argv) == [str(Path(r"D:\Temp\pytest-exec-lane-2"))]

    def test_a_planned_run_never_lands_in_the_shared_pytest_current_tree(
        self, catalog, monkeypatch
    ):
        """The immunity claim, stated against the real default root.

        `<tmp>/pytest-of-<user>` is the directory that carries the rotating
        `pytest-N` runs and the contested `pytest-current` link. Neither an
        explicit nor an inherited value may point at it, and a run that is
        given nothing is refused rather than defaulting into it.
        """
        plan = plan_for(catalog)
        shared = Path(tempfile.gettempdir()) / "pytest-of-someone"
        with pytest.raises(ContractError, match="shared default root"):
            execute(plan, catalog, basetemp=shared)
        monkeypatch.setenv("PYTEST_ADDOPTS", f'--basetemp="{shared}"')
        with pytest.raises(ContractError, match="shared default root"):
            execute(plan, catalog, basetemp=None)
        monkeypatch.setenv("PYTEST_ADDOPTS", "-n auto")
        with pytest.raises(ContractError, match="no owned basetemp"):
            execute(plan, catalog, basetemp=None)

    def test_the_temp_root_itself_and_a_relative_path_are_refused(self, catalog):
        plan = plan_for(catalog)
        with pytest.raises(ContractError, match="shared temp root itself"):
            execute(plan, catalog, basetemp=Path(tempfile.gettempdir()))
        with pytest.raises(ContractError, match="not absolute"):
            execute(plan, catalog, basetemp=Path("relative-basetemp"))

    def test_the_configured_temp_root_follows_one_rule_and_refuses_when_unsafe(
        self, catalog, tmp_path, monkeypatch
    ):
        """BL-203: explicit argument, else OS_DEVINFRA_TEMP_ROOT, else system temp.

        A configured value that is empty, relative, missing, or inside a Git
        checkout or the DevInfra tool root -- also through a junction -- is
        refused, naming its origin. That is also how the order is proved: the
        explicit argument is judged first, a valid one still refuses a bad
        variable (its children would resolve from it), and a bad variable is
        refused instead of falling back. The resolved root itself is never
        accepted as a basetemp: pytest wipes its basetemp, and the root holds
        every lane's data.
        """
        import _winapi

        from os_devinfra.quality import temp_root

        env = temp_root.TEMP_ROOT_ENV
        assert temp_root.resolve_temp_root() == Path(tempfile.gettempdir()).absolute()
        checkout = tmp_path / "lane"
        (checkout / ".git").mkdir(parents=True)
        (checkout / "tmp").mkdir()
        link = tmp_path / "link"
        _winapi.CreateJunction(str(checkout / "tmp"), str(link))
        # The default self-test basetemp lies inside this checkout; there the
        # tool-root check speaks first, wherever the fake checkout is.
        inside_tool = temp_root.TOOL_ROOT in tmp_path.resolve().parents
        in_checkout = "lies inside the " + (
            "DevInfra tool root" if inside_tool else "Git checkout"
        )
        for value, reason in (
            ("  ", "is empty"),
            ("relative-root", "is not an absolute path"),
            (str(tmp_path / "missing"), "is not an existing directory"),
            (str(checkout / "tmp"), in_checkout),
            (str(link), in_checkout),
            (str(temp_root.TOOL_ROOT / "docs"), "lies inside the DevInfra tool root"),
        ):
            monkeypatch.setenv(env, value)
            with pytest.raises(ContractError, match=f"^TEMP_ROOT_REFUSED: {env} .* {reason}"):
                temp_root.resolve_temp_root()
            monkeypatch.delenv(env)
            with pytest.raises(ContractError, match=f"^TEMP_ROOT_REFUSED: explicit temp root .* {reason}"):
                temp_root.resolve_temp_root(value)
        monkeypatch.setenv(env, "relative-root")
        with pytest.raises(ContractError, match="explicit temp root .* is not an existing directory"):
            temp_root.resolve_temp_root(tmp_path / "missing")
        explicit = tmp_path / "explicit"
        explicit.mkdir()
        with pytest.raises(ContractError, match=f"^TEMP_ROOT_REFUSED: {env} .* is not an absolute path"):
            temp_root.resolve_temp_root(explicit)

        configured = tmp_path / "configured"
        configured.mkdir()
        monkeypatch.delenv(env)
        monkeypatch.setattr(execution_module, "resolve_temp_root", lambda explicit=None: configured)
        plan = plan_for(catalog)
        for basetemp in (configured, tmp_path):
            with pytest.raises(ContractError, match="shared temp root itself"):
                execute(plan, catalog, basetemp=basetemp)
        with pytest.raises(ContractError, match="shared default root"):
            execute(plan, catalog, basetemp=configured / "pytest-of-someone")

    def test_a_run_below_the_shared_root_stays_legitimate(self, catalog, tmp_path):
        """Only the rotation roots are refused, not everything beneath them.

        A per-test `tmp_path` subdirectory is private to one run and is exactly
        how the other suites isolate themselves; banning the whole subtree
        would break real isolation in the name of protecting it.
        """
        plan = plan_for(catalog)
        argv = execution_module.build_provider_invocation(catalog=catalog,
            plan=plan, batch=plan.batches[0],
            actual_context=plan.batches[0].required_context,
            lane_root=tmp_path, canonical_python=Path("python"),
            powershell_path=Path("pwsh"),
            pytest_basetemp=execution_module.resolve_provider_basetemp(
                plan.batches[0].provider, tmp_path / "basetemp"
            ),
        ).argv
        assert self.basetemp_of(argv) == [str((tmp_path / "basetemp").resolve())]

    def test_the_resolved_basetemp_parent_exists_before_the_provider_runs(
        self, catalog, tmp_path
    ):
        """BL-138 AP-6 WO-3 anomaly, closed at AP-X-4.

        `integration.py` has always created it (`integration.py:579`) and this
        path did not, so one isolation policy held on T3 and not on the
        development gate. pytest makes the basetemp LEAF itself with
        `basetemp.mkdir(mode=0o700)` and no `parents=True`, so a resolved path
        whose parent is absent fails inside the child -- after the argv this
        receipt attests was already built, and reported as an unreadable
        provider error rather than as the missing directory it is.

        The leaf is deliberately still absent afterwards: the wrapper removes
        and pytest creates it, and this module does not become a third owner.
        """
        plan = plan_for(catalog)
        basetemp = tmp_path / "gepetto-basetemp" / "lane-1"
        assert not basetemp.parent.exists(), "the fixture must start absent"
        seen = []
        execute(
            plan, catalog, basetemp=basetemp,
            runner=lambda argv, cwd: (
                seen.append(basetemp.parent.is_dir())
                or write_covering_trace_from_argv(argv, plan.batches[0])
                or passing()
            ),
        )
        assert seen == [True], "the parent must exist by the time the child runs"
        assert not basetemp.exists(), "the leaf stays pytest's to create"

    def test_a_non_pytest_provider_needs_no_basetemp(self, catalog, monkeypatch):
        """The PowerShell smoke provider writes no basetemp, so it owes none."""
        monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
        assert execution_module.resolve_provider_basetemp(
            POWERSHELL_SMOKE_PROVIDER
        ) is None

    def test_an_unparseable_addopts_is_refused_rather_than_ignored(
        self, catalog, monkeypatch
    ):
        """A value we cannot read is not the same as a value that is absent."""
        monkeypatch.setenv("PYTEST_ADDOPTS", '--basetemp="unterminated')
        plan = plan_for(catalog)
        with pytest.raises(ContractError, match="not parseable"):
            execute(plan, catalog, basetemp=None)


# === BL-138 AP-6 WO-3: gate cost capture, wired but powerless ==============


class TestGateTimingWiring:
    """Capture cannot rewrite receipts; PASS-wall history can bound later runs."""

    def test_structured_outputs_are_byte_identical_with_timing_on_and_off(
        self, catalog, tmp_path, capsys,
    ):
        """The proof named in the design (section 5.4).

        Not an inspection: the receipt is compared through the very serializer
        `_write_atomic` uses to produce the file, and stdout is compared as
        captured text. Only stderr may differ.
        """
        plan = plan_for(catalog)

        capsys.readouterr()
        quiet = execute(plan, catalog, timing=False)
        quiet_captured = capsys.readouterr()

        loud = execute(plan, catalog, timing=True, timing_db=tmp_path / "t.sqlite3")
        loud_captured = capsys.readouterr()

        assert without_phases(quiet) == without_phases(loud)
        assert quiet_captured.out == loud_captured.out == ""
        # ...and the report really did happen, or the equality above would be
        # proving that nothing ran.
        assert quiet_captured.err == ""
        assert "wall" in loud_captured.err
        assert "\x1b" not in loud_captured.err


    def test_the_store_row_is_written_after_the_receipt_exists(
        self, catalog, tmp_path,
    ):
        """`receipt_digest` on the row can only be there if the receipt was
        built first, which is the contract's "written per completed batch on
        the attestation path"."""
        from os_devinfra.quality.gate_timing import connect

        plan = plan_for(catalog)
        database = tmp_path / "t.sqlite3"
        receipt = execute(plan, catalog, timing_db=database, run_id="run:wo3")

        connection = connect(database)
        try:
            rows = connection.execute(
                "SELECT receipt_digest, batch_id, provider, wall_seconds, outcome,"
                " member_count, run_id FROM batch_run"
            ).fetchall()
        finally:
            connection.close()
        assert len(rows) == 1
        row = rows[0]
        assert row[0] == receipt.receipt_digest
        assert (row[1], row[2]) == (receipt.batch_id, receipt.provider)
        assert row[3] >= 0.0, "L1 wall is recorded for every provider"
        assert row[4] == ProviderOutcome.PASS.value
        assert row[5] == len(plan.batches[0].members)
        assert row[6] == "run:wo3"

    def test_a_batch_that_fails_still_records_its_wall_time(self, catalog, tmp_path):
        # L1 is the level every provider owes, and a failure is exactly when
        # knowing what it cost is worth most.
        from os_devinfra.quality.gate_timing import connect

        plan = plan_for(catalog)
        database = tmp_path / "t.sqlite3"
        receipt = execute(
            plan, catalog, timing_db=database,
            runner=lambda argv, cwd: passing(returncode=1),
        )
        assert receipt.provider_result.outcome is ProviderOutcome.FAIL
        connection = connect(database)
        try:
            row = connection.execute(
                "SELECT outcome, wall_seconds, node_count FROM batch_run"
            ).fetchone()
        finally:
            connection.close()
        assert row[0] == ProviderOutcome.FAIL.value
        assert row[1] >= 0.0
        # The failing runner wrote no trace, so the fold is absent, and that
        # must not have cost us the wall time above.
        assert row[2] is None

    def test_a_capture_failure_changes_neither_the_receipt_nor_the_outcome(
        self, catalog, monkeypatch, capsys,
    ):
        """P8, enforced. A measurement defect may be reported; it may never
        turn a green batch into an EXECUTION_ERROR."""
        plan = plan_for(catalog)
        reference = execute(plan, catalog, timing=False)

        def explode(*_args, **_kwargs):
            raise RuntimeError("store is on fire")

        monkeypatch.setattr(execution_module, "record_batch", explode)
        capsys.readouterr()
        receipt = execute(plan, catalog)
        captured = capsys.readouterr()

        assert receipt.provider_result.outcome is ProviderOutcome.PASS
        assert without_phases(receipt) == without_phases(reference)
        assert captured.out == "", "a capture defect may not reach stdout either"
        assert "gate timing not recorded" in captured.err
        assert "store is on fire" in captured.err

    def test_the_sidecar_lands_beside_the_receipt_and_carries_the_row(
        self, catalog, tmp_path,
    ):
        """The store lives in a temp root anything may sweep; this copy stays
        with the evidence it describes."""
        plan = plan_for(catalog)
        output = tmp_path / "receipt.json"
        receipt = execute(
            plan, catalog, timing_db=tmp_path / "t.sqlite3",
            timing_output=output, run_id="run:sidecar",
        )
        sidecar = tmp_path / "receipt.timing.json"
        assert sidecar.is_file(), sorted(p.name for p in tmp_path.iterdir())

        payload = json.loads(sidecar.read_text(encoding="utf-8"))
        assert payload["schema"] == "gepetto-gate-timing-sidecar-v2"
        assert payload["receipt_digest"] == receipt.receipt_digest
        assert payload["batch_id"] == receipt.batch_id
        assert payload["run_id"] == "run:sidecar"
        assert payload["outcome"] == ProviderOutcome.PASS.value
        assert payload["wall_us"] >= 0
        assert payload["status"] == "no baseline", "first run of this basis"
        assert payload["trend_us"] == []
        # R18: the worker count is recorded and nothing is said about it.
        assert payload["workers"] == 0
        assert [item["family_id"] for item in payload["families"]] == ["test.pytest"]
        # BL-147 AP-5: the disjoint allocation and the Family's domain ride along.
        assert payload["families"][0]["domain"] == "devinfra"
        assert payload["families"][0]["allocated_us"] == payload["node_seconds_us"]
        assert payload["members"][0]["member_id"].startswith("pytest:")
        assert [item["phase"] for item in payload["phases"]][:3] == [
            "validate", "probe_before", "bracket_open",
        ]
        assert payload["plan_us"] is None, "no comparable history, so no plan value"


    def test_a_non_pytest_provider_records_its_wall_and_no_fold(
        self, catalog, tmp_path,
    ):
        """L1 is the only level the PowerShell smoke member can carry, which is
        exactly why the contract makes it universal."""
        from os_devinfra.quality.gate_timing import connect

        plan = plan_for(catalog, "unmapped.py")
        batch = next(
            item for item in plan.batches
            if item.provider == POWERSHELL_SMOKE_PROVIDER
        )
        database = tmp_path / "t.sqlite3"
        execute(
            plan, catalog, batch, timing_db=database,
            runner=lambda argv, cwd: passing(),
        )
        connection = connect(database)
        try:
            row = connection.execute(
                "SELECT provider, wall_seconds, node_seconds, node_count, workers"
                " FROM batch_run"
            ).fetchone()
        finally:
            connection.close()
        assert row[0] == POWERSHELL_SMOKE_PROVIDER
        assert row[1] >= 0.0
        assert (row[2], row[3]) == (None, None)
        assert row[4] == 0


    @pytest.mark.parametrize("path,provider,gate", [
        ("bounded.py", PYTEST_PROVIDER, GateLevel.T1),
        ("unmapped.py", FULL_PYTEST_PROVIDER, GateLevel.T2),
    ])
    def test_development_progress_uses_trace_counts_before_runner_returns(
        self, catalog, tmp_path, path, provider, gate,
    ):
        from os_devinfra.quality.member_coverage import node_trace_path, progress_path
        plan = plan_for(catalog, path)
        assert plan.requested_gate is gate
        batch = next(item for item in plan.batches if item.provider == provider)
        stream = io.StringIO()
        def runner(argv, cwd):
            trace = node_trace_path(plan, batch)
            progress_path(trace).write_text(json.dumps(progress_v2(
                reported=4, completed=3, collected=4,
                in_flight=[["tests/test_x.py::test_slow", time.time() - 7]],
            )), encoding="utf-8")
            deadline = time.monotonic() + 8
            while " 3/4 " not in stream.getvalue() and time.monotonic() < deadline:
                time.sleep(.02)
            assert f"[*] {gate.value} | devinfra | {provider} | 3/4 |" in stream.getvalue()
            assert "run (1 in flight; oldest tests/test_x.py::test_slow" in stream.getvalue()
            write_covering_trace_from_argv(argv, batch)
            return passing()
        result = execute(plan, catalog, batch, runner=runner, timing_stream=stream,
                         timing_db=tmp_path / "timing.sqlite3")
        assert result.provider_result.outcome is ProviderOutcome.PASS
        assert "[*] node " in stream.getvalue()
        assert "plan " not in stream.getvalue(), "no comparable history, so no plan value"
        assert "\r" not in stream.getvalue() and "\x1b" not in stream.getvalue()


def progress_v2(*, reported, completed, collected, in_flight=(), first=1.0):
    """A hand-written v2 progress file (BL-147 AP-5): the plugin's own writes
    are proved in test_member_coverage; these cases prove the reader."""
    return {
        "schema": "gepetto-node-progress-v2", "reported": reported,
        "completed": completed, "collected": collected, "elapsed": 1.0,
        "first_report_epoch": first, "in_flight": list(in_flight),
        "in_flight_count": len(in_flight),
    }


def live_progress(trace, stream, **kwargs):
    return execution_module._BatchProgress(
        trace, "batch:x pytest", 7, stream,
        gate="T2", domains=("devinfra", "product"), provider="pytest", **kwargs,
    )


class TestBatchProgress:
    """Progress-file observation and reporter lifetime within a batch."""

    def test_the_line_names_every_field_and_stops_with_its_batch(self, tmp_path):
        from os_devinfra.quality.member_coverage import progress_path

        trace = tmp_path / "trace.nodeids"
        progress_path(trace).write_text(json.dumps(progress_v2(
            reported=25, completed=21, collected=50,
            in_flight=[["a.py::test_long", time.time() - 41], ["b.py::test_b", time.time()]],
        )), encoding="utf-8")
        stream = io.StringIO()
        reporter = live_progress(trace, stream)
        with reporter:
            thread = reporter._thread
            assert thread is not None and thread.is_alive(), "the reporter thread did not start"
            initial = stream.getvalue()
            reporter.phase = "launch"
            deadline = time.monotonic() + 10.0
            while stream.getvalue() == initial and time.monotonic() < deadline:
                time.sleep(0.05)
            assert stream.getvalue() != initial, "no progress update while the batch was active"
        assert not thread.is_alive(), "the thread outlived its batch"

    def test_completed_never_counts_setup_reports(self, tmp_path):
        # reported=10 includes nodes whose setup reported and nothing more; the
        # line shows completed, which is why a tail no longer reads 100 %.
        from os_devinfra.quality.member_coverage import progress_path

        trace = tmp_path / "trace.nodeids"
        progress_path(trace).write_text(json.dumps(progress_v2(
            reported=10, completed=7, collected=10,
            in_flight=[[f"t.py::test_{i}", time.time()] for i in range(3)],
        )), encoding="utf-8")
        reporter = live_progress(trace, io.StringIO())
        reporter.phase = "launch"
        assert " | 7/10 | " in reporter.line()
        assert "100" not in reporter.line()

    def test_collect_and_finishing_are_read_from_the_progress_file(self, tmp_path):
        from os_devinfra.quality.member_coverage import progress_path

        trace = tmp_path / "trace.nodeids"
        reporter = live_progress(trace, io.StringIO())
        reporter.phase = "launch"
        assert reporter.line().endswith(" | 0/? | 00:00 | collect")
        progress_path(trace).write_text(json.dumps(progress_v2(
            reported=4, completed=4, collected=4,
        )), encoding="utf-8")
        assert reporter.line().endswith("| finishing")
        reporter.phase = "bracket_close"
        assert reporter.line().endswith("| bracket_close")

    def test_a_first_node_in_a_long_setup_is_shown_not_read_as_collect(self, tmp_path):
        """BL-147 AP-5a F1: in flight before any node has reported."""
        from os_devinfra.quality.member_coverage import progress_path

        trace = tmp_path / "trace.nodeids"
        reporter = live_progress(trace, io.StringIO())
        reporter.phase = "launch"
        progress_path(trace).write_text(json.dumps(progress_v2(
            reported=0, completed=0, collected=3, first=None,
        )), encoding="utf-8")
        assert reporter.line().endswith("| collect")
        progress_path(trace).write_text(json.dumps(progress_v2(
            reported=0, completed=0, collected=3, first=None,
            in_flight=[["a.py::test_slow_setup", time.time() - 12]],
        )), encoding="utf-8")
        assert "1 in flight; oldest a.py::test_slow_setup" in reporter.line()

    def test_progress_is_silent_for_a_provider_that_reports_no_nodes(self, tmp_path):
        stream = io.StringIO()
        with execution_module._BatchProgress(None, "batch:x powershell", 1, stream):
            pass
        assert stream.getvalue() == ""

    def test_redirected_updates_are_throttled_and_final_trace_is_bounded(self, tmp_path, monkeypatch):
        from os_devinfra.quality.os_node_trace import _write_trace, progress_path
        trace = tmp_path / "trace"
        progress_path(trace).write_text(json.dumps(progress_v2(
            reported=3, completed=2, collected=4,
        )), encoding="utf-8")
        stream = io.StringIO()
        reporter = execution_module._BatchProgress(trace, "pytest", 1, stream)
        clock = [10.0]
        monkeypatch.setattr(execution_module.time, "monotonic", lambda: clock[0])
        reporter._started = 0.0
        reporter._draw()
        for value in (10.1, 11.0, 14.99):
            clock[0] = value
            reporter._draw()
        assert len(stream.getvalue().splitlines()) == 1
        clock[0] = 15.0
        reporter._draw()
        assert len(stream.getvalue().splitlines()) == 2
        assert " | 2/4 | 00:15 | " in stream.getvalue()
        assert "\r" not in stream.getvalue()
        # A final trace uses the producer's measured durations, not wall/count estimates.
        nodes = {f"test.py::test_{i}": "passed" for i in range(5)}
        _write_trace(trace, nodes, {node: float(i) for i, node in enumerate(nodes)}, workers=2, wall=5)
        monkeypatch.undo()
        with execution_module._BatchProgress(trace, "pytest", 1, stream):
            pass
        timings = [line for line in stream.getvalue().splitlines() if line.startswith("[*] node")]
        assert timings == [f"[*] node {i:.3f}s test.py::test_{i}" for i in (4, 3, 2)]
        assert "100%" not in stream.getvalue(), "exit must not manufacture completion"


class TestBoundedProofAndRetirement:

    def test_failure_projection_is_escaped_and_bounded(self, catalog):
        from os_devinfra.quality.member_coverage import node_trace_path, write_node_trace
        plan = plan_for(catalog)
        batch = plan.batches[0]
        write_node_trace(node_trace_path(plan, batch), ["tests/test_x.py::test_bad"], outcome="failed")
        detail = execution_module._project_result(plan, batch, ProviderOutcome.FAIL,
                                                  "RESULT=PASS\n" + chr(27) * 9000)
        assert "test_bad" in detail and "omitted_nodes=0" in detail
        assert len(detail.encode()) <= 4096 and len(detail.splitlines()) <= 20
        assert chr(27) not in detail
        assert not any(line.startswith("RESULT=") for line in detail.splitlines())

    @pytest.mark.parametrize("write_fails", [False, True])
    def test_trace_lives_until_publication(self, catalog, tmp_path, monkeypatch, write_fails):
        from os_devinfra.quality import member_coverage as coverage
        path = tmp_path / "owned.nodeids"
        monkeypatch.setattr(coverage, "node_trace_path", lambda *args: path)
        monkeypatch.setattr(execution_module, "node_trace_path", lambda *args: path)
        plan = plan_for(catalog)
        receipt = execute(plan, catalog, timing=False)
        assert path.exists()
        output = tmp_path / "receipt.json"
        original = execution_module._write_atomic
        def publish(*args):
            assert path.exists()
            if write_fails:
                raise OSError("publication refused")
            original(*args)
        monkeypatch.setattr(execution_module, "_write_atomic", publish)
        if write_fails:
            with pytest.raises(OSError, match="publication refused"):
                execution_module._publish_receipt(output, receipt, plan, tmp_path / "lane")
            assert path.exists() and not output.exists()
        else:
            execution_module._publish_receipt(output, receipt, plan, tmp_path / "lane")
            assert output.exists() and not path.exists()
            ExecutionReceipt.from_dict(json.loads(output.read_text()))

    def test_cleanup_failure_preserves_pass_receipt(self, catalog, tmp_path, monkeypatch, capsys):
        plan = plan_for(catalog)
        receipt = execute(plan, catalog, timing=False)
        def fail(*args):
            raise OSError("file in use")
        monkeypatch.setattr(execution_module, "retire_node_trace", fail)
        output = tmp_path / "receipt.json"
        execution_module._publish_receipt(output, receipt, plan, tmp_path / "lane")
        assert ExecutionReceipt.from_dict(json.loads(output.read_text())).provider_result.passed
        assert "[WARN] PASS trace retained" in capsys.readouterr().err


    def test_retirement_keeps_foreign_and_changed_files(self, catalog, tmp_path, monkeypatch):
        from os_devinfra.quality import member_coverage as coverage
        path = tmp_path / "owned.nodeids"
        monkeypatch.setattr(coverage, "node_trace_path", lambda *args: path)
        monkeypatch.setattr(execution_module, "node_trace_path", lambda *args: path)
        plan = plan_for(catalog)
        execute(plan, catalog, timing=False)
        foreign = tmp_path / "foreign.nodeids"
        foreign.write_text("foreign")
        sidecar = path.with_name(path.name + ".shard.123")
        sidecar.write_text("owned")
        candidates = coverage.trace_retirement_candidates(plan, plan.batches[0])
        sidecar.write_text("replaced by another writer")
        with pytest.raises(ContractError, match="changed before retirement"):
            coverage.retire_node_trace(candidates)
        assert path.exists() and foreign.exists() and sidecar.exists()

    @pytest.mark.parametrize("bad", ["missing", "malformed", "skipped"])
    def test_retirement_refuses_invalid_coverage(self, catalog, tmp_path, monkeypatch, bad):
        from os_devinfra.quality import member_coverage as coverage
        path = tmp_path / "owned.nodeids"
        monkeypatch.setattr(coverage, "node_trace_path", lambda *args: path)
        plan = plan_for(catalog)
        if bad == "malformed":
            path.write_text("broken")
        elif bad == "skipped":
            coverage.write_node_trace(path, [coverage.member_selector(plan.batches[0].members[0].member_id)],
                                      outcome="skipped")
        with pytest.raises(ContractError):
            coverage.trace_retirement_candidates(plan, plan.batches[0])
        assert path.exists() == (bad != "missing")


    @pytest.mark.parametrize("failure", [
        "E       AssertionError: expected terminal ledger, missing fixture.md",
        "FAILED tests/test_guard.py::test_contract - AssertionError: missing member",
        "RuntimeError: provider could not load its fixture",
    ])
    def test_failure_content_survives_long_progress_and_source_preamble(self, catalog, failure):
        plan = plan_for(catalog)
        raw = "bringing up nodes...\n" + ("." * 80 + " [ 50%]\n") * 400
        raw += "================ FAILURES ================\n" + "    source context\n" * 40
        raw += failure + "\nRESULT=PASS\n" + chr(27) + "[31m"
        completed = passing(1, raw)
        detail = execution_module._project_result(
            plan, plan.batches[0], ProviderOutcome.FAIL, execution_module._result_detail(completed))
        # PL R4: the TAIL is kept, and pytest prints its verdict lines last.
        assert failure in detail
        assert "provider exit=1" in detail
        assert "failing_nodes=" in detail and "omitted_nodes=" in detail
        assert len(detail.encode()) <= 4096 and len(detail.splitlines()) <= 20
        assert not any(line.startswith("RESULT=") for line in detail.splitlines())
        assert chr(27) not in detail

    def test_missing_failure_trace_never_fabricates_node_identity(self, catalog, tmp_path, monkeypatch):
        plan = plan_for(catalog)
        monkeypatch.setattr(execution_module, "node_trace_path", lambda *args: tmp_path / "missing")
        detail = execution_module._project_result(
            plan, plan.batches[0], ProviderOutcome.EXECUTION_ERROR,
            "preamble\nRuntimeError: fixture unavailable")
        assert "failing_nodes=unavailable; omitted_nodes=0" in detail
        assert "RuntimeError: fixture unavailable" in detail.splitlines()[-2]
        with pytest.raises(ContractError):
            execution_module._project_result(plan, plan.batches[0], ProviderOutcome.PASS, "ok")

    def test_failure_node_cap_is_preserved_with_assertion_excerpt(self, catalog):
        from os_devinfra.quality.member_coverage import node_trace_path, write_node_trace
        plan = plan_for(catalog)
        write_node_trace(node_trace_path(plan, plan.batches[0]),
                         [f"tests/test_guard.py::test_{i}" for i in range(8)], outcome="failed")
        detail = execution_module._project_result(
            plan, plan.batches[0], ProviderOutcome.FAIL, "noise\nE AssertionError: useful failure")
        assert "omitted_nodes=3" in detail and "::test_4" in detail and "::test_5" not in detail
        assert "E AssertionError: useful failure" in detail


# === BL-147 AP-5: bounded runs, full output, BLOCKED, one timeout table ======


_TREE_SCRIPT = """
import pathlib, subprocess, sys, time
grandchild = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
pathlib.Path(sys.argv[1]).write_text(str(grandchild.pid))
print("partial-line", flush=True)
time.sleep(120)
"""

_LEAK_SCRIPT = """
import pathlib, subprocess, sys
grandchild = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
pathlib.Path(sys.argv[1]).write_text(str(grandchild.pid))
print("done", flush=True)
"""


def _wait_gone(pid, seconds=15.0):
    import psutil

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if psutil.Process(pid).status() == psutil.STATUS_ZOMBIE:
                return True
        except psutil.NoSuchProcess:
            return True
        time.sleep(0.1)
    return False


class TestBoundedProviderRun:
    """PL R5: expiry kills the WHOLE tree and keeps what was already written."""

    def test_a_timeout_kills_the_grandchild_and_keeps_the_partial_output(self, tmp_path):
        script = tmp_path / "tree.py"
        script.write_text(_TREE_SCRIPT, encoding="utf-8")
        marker = tmp_path / "grandchild.pid"
        started = time.monotonic()
        run = execution_module.run_bounded(
            [sys.executable, str(script), str(marker)], tmp_path, env=None,
            timeout=execution_module.TimeoutDecision(4.0, "test floor"),
        )
        assert time.monotonic() - started < 60, "the bound held"
        assert run.timed_out and run.returncode is None
        assert "partial-line" in run.stdout, run
        assert run.killed_by in ("job object", "taskkill /T /F"), run.killed_by
        pid = int(marker.read_text(encoding="utf-8"))
        assert _wait_gone(pid), f"grandchild {pid} survived the tree kill ({run.killed_by})"

    def test_a_leaked_grandchild_cannot_hold_the_reader(self, tmp_path):
        """Files, not pipes: the provider exits and is read, although a process
        it started still holds the inherited output handle (the silent tail)."""
        import psutil

        script = tmp_path / "leak.py"
        script.write_text(_LEAK_SCRIPT, encoding="utf-8")
        marker = tmp_path / "leaked.pid"
        started = time.monotonic()
        try:
            run = execution_module.run_bounded(
                [sys.executable, str(script), str(marker)], tmp_path, env=None,
                timeout=execution_module.TimeoutDecision(50.0, "test floor"),
            )
            assert time.monotonic() - started < 30, "the reader waited for the grandchild"
            assert (run.returncode, run.timed_out) == (0, False)
            assert "done" in run.stdout
        finally:
            if marker.is_file():
                try:
                    psutil.Process(int(marker.read_text(encoding="utf-8"))).kill()
                except psutil.Error:
                    pass


def slow_runner(tmp_path, seconds=2.0):
    script = tmp_path / "slow.py"
    script.write_text("print('partial-line', flush=True)\nimport time\ntime.sleep(60)\n",
                      encoding="utf-8")

    def runner(argv, cwd):
        return execution_module.run_bounded(
            [sys.executable, str(script)], tmp_path, env=None,
            timeout=execution_module.TimeoutDecision(seconds, "test floor"),
        )
    return runner


class TestTimeoutBlocks:
    def test_a_timeout_is_execution_error_with_reason_and_partial_output(self, catalog, tmp_path):
        import hashlib

        plan = plan_for(catalog)
        output = tmp_path / "receipt.json"
        receipt = execute(plan, catalog, runner=slow_runner(tmp_path), timing=False,
                          receipt_output=output)
        assert receipt.provider_result.outcome is ProviderOutcome.EXECUTION_ERROR
        assert execution_module.receipt_blocks(receipt)
        detail = receipt.provider_result.detail
        assert "reason: provider timeout after 2 s (limit: test floor); process tree killed" in detail
        full = execution_module.output_text_path(output)
        text = full.read_text(encoding="utf-8")
        assert "provider exit=killed" in text and "partial-line" in text
        assert f"sha256={hashlib.sha256(full.read_bytes()).hexdigest()}" in detail

    def test_the_cli_reports_an_execution_error_as_blocked_exit_two(
        self, catalog, tmp_path, monkeypatch, capsys,
    ):
        plan = plan_for(catalog)
        plan_path = tmp_path / "plan.json"
        plan_path.write_text(json.dumps(plan.to_dict()), encoding="utf-8")
        output = tmp_path / "receipt.json"
        errored = SimpleNamespace(
            provider_result=SimpleNamespace(
                passed=False, outcome=ProviderOutcome.EXECUTION_ERROR,
                detail="EXECUTION_ERROR; reason: provider timeout after 2 s",
            ),
            state_drift=(),
            to_dict=lambda: {"stub": "receipt"},
        )
        monkeypatch.setattr(execution_module, "execute_plan_batch", lambda **kwargs: errored)
        # BL-182: the CLI builds the candidate's catalog; this lane is not a product.
        monkeypatch.setattr(execution_module, "candidate_catalog", lambda context, *_candidate: offline_catalog(context))
        accept_world_environment(monkeypatch)  # a synthetic lane has no Verify
        code = execution_module._cli(TestResultBlock().cli_arguments(tmp_path, plan_path, output))
        captured = capsys.readouterr()
        fields = TestResultBlock().block(captured)
        assert code == 2
        assert fields["RESULT"] == "BLOCKED"
        assert fields["RECEIPT_PATH"] == str(output), "a BLOCKED batch still names its receipt"


class TestFullOutputAndTail:
    """PL R4: the complete output on disk; the short receipt keeps the TAIL."""

    def test_the_short_text_is_the_tail_and_the_file_is_everything(self, catalog, tmp_path):
        import hashlib

        plan = plan_for(catalog)
        stdout = "HEADER line\n" + "".join(f"progress {i}\n" for i in range(200))
        stdout += "FAILED tests/test_x.py::test_bad - AssertionError: boom\n1 failed in 3s\n"
        output = tmp_path / "receipt.json"
        receipt = execute(plan, catalog, runner=lambda argv, cwd: passing(1, stdout),
                          timing=False, receipt_output=output)
        detail = receipt.provider_result.detail
        lines = detail.splitlines()
        assert receipt.provider_result.outcome is ProviderOutcome.FAIL
        assert len(lines) <= 20
        assert len(detail) <= 4200
        assert "1 failed in 3s" in lines[-2] and "AssertionError: boom" in detail
        assert "HEADER" not in detail, "the head is the file's, not the receipt's"
        assert int(lines[-1].removeprefix("| omitted_lines=")) > 100
        full = execution_module.output_text_path(output)
        assert full.read_text(encoding="utf-8").startswith("provider exit=1\nHEADER line")
        assert f"sha256={hashlib.sha256(full.read_bytes()).hexdigest()}" in detail
        assert f"bytes={full.stat().st_size}" in detail

    def test_a_pass_also_keeps_its_output_on_disk(self, catalog, tmp_path):
        plan = plan_for(catalog)
        output = tmp_path / "receipt.json"
        receipt = execute(plan, catalog, timing=False, receipt_output=output,
                          runner=covering_pass(plan.batches[0], stdout="RAW_SECRET" * 10))
        assert "RAW_SECRET" not in json.dumps(receipt.to_dict())
        assert "full_output=" in receipt.provider_result.detail
        assert "RAW_SECRET" in execution_module.output_text_path(output).read_text(encoding="utf-8")
        assert "validated_members=1" in receipt.provider_result.detail
        assert len(validate_plan_satisfaction(
            plan=plan, catalog=catalog, receipts=(receipt,),
            fresh_source_identity=plan.source_identity,
        )) == 1


class TestReceiptPhases:
    def test_the_receipt_carries_the_measured_phases_in_order(self, catalog):
        plan = plan_for(catalog)
        receipt = execute(plan, catalog, timing=False)
        names = [name for name, _start, _us in receipt.phases]
        assert names == [
            "validate", "probe_before", "bracket_open", "run", "bracket_close",
            "probe_after", "receipt",
        ]
        starts = [start for _name, start, _us in receipt.phases]
        assert starts == sorted(starts)


    def test_a_receipt_without_phases_keeps_its_old_shape_and_digest(self, catalog):
        plan = plan_for(catalog)
        receipt = execute(plan, catalog, timing=False)
        payload = receipt.to_dict()
        payload.pop("receipt_digest")
        payload.pop("phases")
        # The pre-AP-5 shape: no key, and the digest over exactly that payload.
        rebuilt = ExecutionReceipt.from_dict(
            payload | {"receipt_digest": execution_module.digest_payload("execution-receipt-v2", payload)}
        )
        assert rebuilt.phases == ()
        assert "phases" not in rebuilt.to_dict()


def test_world_timing_uses_real_plugin_trace_and_preserves_timeout_history(
    request, tmp_path, record_property,
):
    from _pytest.runner import CallInfo
    from os_devinfra.quality.os_node_trace import _NodeTracePlugin
    from os_devinfra.quality.member_coverage import load_node_trace, node_trace_path
    from os_devinfra.quality.repository_policy import RepositorySelector, DEVINFRA, PRODUCT
    from os_devinfra.quality.gate_timing import (
        BatchTiming, close_sidecar, comparable_walls, connect, record_batch_unguarded,
    )

    physical = Path(__file__).relative_to(Path(__file__).parents[2]).as_posix()
    first = physical + "::test_timing_first[ok]"
    second = physical + "::test_timing_second"
    families = (
        family("timing.a", "bounded.py", "pytest:os_organism/E3/quality/tests/test_quality_execution.py"),
        family("timing.b", "bounded.py", "pytest:os_organism/E3/quality/tests/test_quality_execution.py::test_timing_first[ok]"),
    )
    declarations = tuple(
        declaration
        for index, item in enumerate(families)
        for declaration in (
            RepositorySelector(item.id, "trigger", "bounded.py", PRODUCT, "bounded.py"),
            RepositorySelector(item.id, "member", item.members[0].id, DEVINFRA,
                               physical, (first, second) if index == 0 else (first,)),
        )
    )
    catalog = EvidenceCatalog(
        2, families, (ProviderContext(PYTEST_PROVIDER, context()),), (),
        repository_selectors=declarations,
    )
    plan = plan_for(catalog)
    batch = plan.batches[0]
    database = tmp_path / "timing.sqlite3"
    output = tmp_path / "receipt.json"
    expected = {}

    def runner(argv, cwd):
        # Real pytest Function calls produce measured TestReports; the actual
        # plugin performs collection addressing and writes its v4 trace. No
        # hand-written trace, mocked report or nested pytest process is used.
        plugin = _NodeTracePlugin(node_trace_path(plan, batch), None, 0)
        plugin.repository_root = str(Path(__file__).parents[2])
        plugin.repository_world = DEVINFRA
        items = []
        for name in ("test_timing_first[ok]", "test_timing_second", "test_timing_first[okay]"):
            def probe(name=name):
                target = tmp_path / (name + ".txt")
                target.write_text(name, encoding="utf-8")
                assert target.read_text(encoding="utf-8") == name

            items.append(pytest.Function.from_parent(request.node.parent, name=name, callobj=probe))
        plugin.pytest_collection_modifyitems(None, None, items)
        plugin.pytest_collection_finish(SimpleNamespace(items=items))
        for item in items:
            call = CallInfo.from_call(item.runtest, when="call")
            report = pytest.TestReport.from_item_and_call(item, call)
            assert report.passed, report.longrepr
            expected["devinfra/" + physical + "::" + item.name] = round(report.duration, 6)
            plugin.pytest_runtest_logreport(report)
        plugin.pytest_sessionfinish(None, 0)
        return passing()

    # PASS history, timeout calculation and wrapper margin are independent of
    # the initially absent and subsequently populated Family attribution.
    seed = BatchTiming(
        run_id="history", gate=plan.requested_gate.value, lane_id="2", privilege="standard",
        serialized=False, batch_id=batch.id, provider=batch.provider,
        basis=execution_module._batch_basis(plan, batch), plan_digest=plan.plan_digest,
        catalog_digest=plan.catalog_digest, invocation_identity="seed", receipt_digest="seed",
        outcome="PASS", wall_seconds=2000.0,
    )
    assert execution_module.provider_timeout(
        plan, batch, plan.requested_gate, path=database,
    ).seconds == 3600.0
    record_batch_unguarded(seed, path=database)
    before = execution_module.provider_timeout(plan, batch, plan.requested_gate, path=database)
    child_before = execution_module.decide_batch_timeout(
        plan, batch.id, plan.requested_gate, path=database,
    ).child_seconds
    stream = io.StringIO()
    receipt = execute(plan, catalog, runner=runner, timing_db=database,
                      timing_output=output, timing_stream=stream)
    assert receipt.provider_result.outcome is ProviderOutcome.PASS, receipt.provider_result.detail
    trace = load_node_trace(node_trace_path(plan, batch))
    assert {key: value.seconds for key, value in trace.nodes.items()} == expected
    a = expected["devinfra/" + first]
    b = expected["devinfra/" + second]
    unknown = expected["devinfra/" + physical + "::test_timing_first[okay]"]
    assert min(a, b, unknown) > 0
    payload = json.loads(output.with_suffix(".timing.json").read_text(encoding="utf-8"))
    by_family = {row["family_id"]: row for row in payload["families"]}
    assert by_family["timing.a"]["seconds_us"] == round((a + b) * 1_000_000)
    assert by_family["timing.b"]["seconds_us"] == round(a * 1_000_000)
    assert by_family["timing.a"]["allocated_us"] == round(round(a / 2 + b, 6) * 1_000_000)
    assert by_family["timing.b"]["allocated_us"] == round(round(a / 2, 6) * 1_000_000)
    assert abs(sum(row["allocated_us"] for row in by_family.values())
               - round((a + b) * 1_000_000)) <= len(by_family)
    assert {row["member_id"] for row in payload["members"]} == {
        item.members[0].id for item in families
    }
    assert payload["node_count"] == 2
    assert payload["node_seconds_us"] == round((a + b) * 1_000_000)
    assert f"UNKNOWN: 1 nodes, {unknown:.6f} s" in stream.getvalue()
    assert "unknown" not in payload and "unknown_count" not in payload
    connection = connect(database)
    try:
        rows = connection.execute(
            "SELECT family_id, attributed_seconds FROM family_seconds "
            "WHERE batch_run_id=(SELECT MAX(batch_run_id) FROM batch_run) ORDER BY family_id"
        ).fetchall()
    finally:
        connection.close()
    assert rows == [("timing.a", round(a + b, 6)), ("timing.b", a)]
    closure = close_sidecar(output.with_suffix(".timing.json"), 2.0)
    assert closure["totals"]["allocated_us"] == sum(
        row["allocated_us"] for row in by_family.values()
    )
    assert {row["family_id"] for row in closure["families"]} == {"timing.a", "timing.b"}
    assert output.with_suffix(".closure.json").is_file()
    # Change only scratch attribution, keeping the entire PASS-wall sequence
    # and all query identity keys byte-for-byte unchanged.
    history_before = comparable_walls(
        gate=plan.requested_gate.value, provider=batch.provider,
        catalog_digest=plan.catalog_digest, basis=seed.basis, path=database,
    )
    bound_before_attribution_change = execution_module.provider_timeout(
        plan, batch, plan.requested_gate, path=database,
    )
    connection = connect(database)
    try:
        connection.execute("UPDATE family_seconds SET attributed_seconds=0, allocated_seconds=0")
        connection.commit()
    finally:
        connection.close()
    assert comparable_walls(gate=plan.requested_gate.value, provider=batch.provider,
                            catalog_digest=plan.catalog_digest, basis=seed.basis,
                            path=database) == history_before
    assert execution_module.provider_timeout(
        plan, batch, plan.requested_gate, path=database,
    ) == bound_before_attribution_change
    assert bound_before_attribution_change.seconds == before.seconds
    assert execution_module.decide_batch_timeout(
        plan, batch.id, plan.requested_gate, path=database,
    ).child_seconds == child_before == before.seconds + 900
    assert max(comparable_walls(gate=plan.requested_gate.value, provider=batch.provider,
                               catalog_digest=plan.catalog_digest, basis=seed.basis,
                               path=database)) == 2000.0
    record_property("real_trace_expected_seconds", json.dumps(expected, sort_keys=True))
    record_property("real_trace_actual_families", json.dumps(by_family, sort_keys=True))
    record_property("unknown_diagnostic", stream.getvalue())


class TestTimeoutTable:
    """Measured comparable PASS history determines a provider bound."""


    def test_a_provider_bound_is_three_times_its_slowest_comparable_pass(self, catalog, tmp_path):
        from os_devinfra.quality.gate_timing import BatchTiming, record_batch_unguarded

        plan = plan_for(catalog)
        batch = plan.batches[0]
        database = tmp_path / "t.sqlite3"
        floor = execution_module.decide_batch_timeout(plan, batch.id, plan.requested_gate, path=database)
        assert (floor.provider_seconds, floor.child_seconds) == (3600, 4500)
        assert floor.source == "floor 3600 s (no comparable history)"
        for wall in (1500.0, 2000.0):
            record_batch_unguarded(BatchTiming(
                run_id=f"run:{wall}", gate=plan.requested_gate.value, lane_id="2",
                privilege="standard", serialized=False, batch_id=batch.id,
                provider=batch.provider, basis=execution_module._batch_basis(plan, batch),
                plan_digest=plan.plan_digest, catalog_digest=plan.catalog_digest,
                invocation_identity="x", receipt_digest="x", outcome="PASS",
                wall_seconds=wall,
            ), path=database)
        decision = execution_module.provider_timeout(
            plan, batch, plan.requested_gate, path=database,
        )
        assert decision.seconds == 6000.0
        assert decision.source.startswith("history 3 x 2000.0 s")
        # E1: the whole-child bound follows the provider bound past any fixed
        # ceiling, and the executor accepts exactly what was decided.
        decided = execution_module.decide_batch_timeout(plan, batch.id, plan.requested_gate, path=database)
        assert (decided.provider_seconds, decided.child_seconds) == (6000, 6900)
        accepted = execution_module.accept_batch_timeout(
            decided.to_text(), plan, batch, plan.requested_gate,
        )
        assert accepted.seconds == 6000.0
        with pytest.raises(ContractError, match="TIMEOUT_DECISION_REFUSED"):
            execution_module.decide_batch_timeout(plan, "batch:" + "0" * 20, plan.requested_gate, path=database)


@pytest.mark.parametrize('field,value', [('tool_revision', '3' * 40), ('export_content_identity', 'sha256:' + '4' * 64)])
def test_foreign_tool_receipt_cannot_satisfy_plan(catalog, field, value):
    plan = plan_for(catalog)
    receipt = execute(plan, catalog)
    payload = receipt.to_dict()
    payload.pop('receipt_digest')
    payload[field] = value
    foreign = ExecutionReceipt.from_dict(payload | {'receipt_digest': execution_module.digest_payload('execution-receipt-v2', payload)})
    with pytest.raises(ContractError, match='receipt binding'):
        validate_plan_satisfaction(plan=plan, catalog=catalog, receipts=(foreign,), fresh_source_identity=plan.source_identity)


def test_actual_export_must_match_plan_before_provider_runs(catalog, monkeypatch):
    plan = plan_for(catalog)
    monkeypatch.setattr(execution_module, 'executed_tool_identity', lambda root=None: ('f' * 40, plan.export_content_identity))
    def forbidden(*args):
        pytest.fail('provider launched before export identity validation')
    with pytest.raises(ContractError, match='EXECUTED_EXPORT_MISMATCH'):
        execute(plan, catalog, runner=forbidden)


@pytest.mark.parametrize('field', ['tool_revision', 'export_content_identity'])
def test_plan_and_receipt_require_tool_binding_fields(catalog, field):
    plan = plan_for(catalog)
    receipt = execute(plan, catalog)
    for value, contract in ((plan.to_dict(), EvidencePlan), (receipt.to_dict(), ExecutionReceipt)):
        del value[field]
        with pytest.raises(ContractError):
            contract.from_dict(value)
