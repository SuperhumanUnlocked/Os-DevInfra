"""Candidate-bound integration planning and evidence acceptance proofs."""

from __future__ import annotations
from tests.catalog_fixture import fixture_catalog

from tests.product_reference import reference

import json
import sys
from tests.catalog_fixture import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

import os_devinfra.quality.integration as integration_module
from os_devinfra.quality import (
    ChangeKind,
    ChangeSet,
    ContractError,
    EdgeQuality,
    EvidenceCatalog,
    EvidenceCategory,
    EvidenceFamily,
    EvidenceMember,
    ExecutionContext,
    GateLevel,
    IntegrationBundle,
    IntegrationPolicy,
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
    digest_content,
    execute_integration_batch,
    plan_development,
    plan_integration,
    validate_integration_bundle,
    validate_integration_plan,
)
from os_devinfra.quality import execution as execution_module
from os_devinfra.quality.catalog import FULL_PYTEST_PROVIDER, PYTEST_PROVIDER
from os_devinfra.quality.catalog_shared import POWERSHELL_SMOKE_PROVIDER
from os_devinfra.quality.execution import ExecutionReceipt, execute_plan_batch
from os_devinfra.quality.member_coverage import write_covering_trace_from_argv
from os_devinfra.quality.worlds import (
    ASSESSMENT_PYTEST_PROVIDER,
    WORLD_ROOTS,
    world_interpreter_identity,
)

CANDIDATE = "a" * 64
FOREIGN_CANDIDATE = "b" * 64


def context():
    return ExecutionContext(
        lane_id="integration",
        worktree_identity=r"D:\integration",
        privilege=PrivilegeLevel.STANDARD,
        interpreter_identity=r"D:\python.exe|3.14",
        execution_owner="PL/Operator",
        serialized=True,
    )


def family(
    family_id,
    trigger,
    member_id,
    *,
    provider=PYTEST_PROVIDER,
    role=MemberRole.ORACLE,
    required=True,
    deselected_markers=(),
):
    return EvidenceFamily(
        1,
        family_id,
        f"property:{family_id}",
        "E3",
        EvidenceCategory.DEVINFRA,
        ObservationScope.BOUNDED,
        (trigger,),
        # D26: marker-exempt evidence is legal only on a complete edge, because
        # provenance gates it on this Family's own triggers.
        EdgeQuality.DERIVABLE_COMPLETE if deselected_markers else EdgeQuality.EXPLICIT,
        "GLOBAL",
        role is not MemberRole.DIAGNOSTIC,
        False,
        (EvidenceMember(
            member_id, provider, role, MemberDerivation.INDEPENDENT, required,
            deselected_markers=deselected_markers,
        ),),
    )


@pytest.fixture
def catalog():
    return synthetic_catalog()


def synthetic_catalog():
    standard = context()
    families = (
        family(
            "bounded.pytest",
            "bounded.py",
            "pytest:os_organism/E3/quality/tests/test_quality_contracts.py",
        ),
        family(
            "bounded.powershell",
            "powershell.py",
            "powershell:os_organism/smoke_test.ps1",
            provider=POWERSHELL_SMOKE_PROVIDER,
        ),
        family(
            "optional.diagnostic",
            "diagnostic.py",
            "powershell:os_organism/smoke_test.ps1",
            provider=POWERSHELL_SMOKE_PROVIDER,
            role=MemberRole.DIAGNOSTIC,
            required=False,
        ),
        world_family(),
    )
    return fixture_catalog(
        1,
        families,
        (
            ProviderContext(PYTEST_PROVIDER, standard),
            ProviderContext(FULL_PYTEST_PROVIDER, standard),
            ProviderContext(POWERSHELL_SMOKE_PROVIDER, standard),
            world_context(standard),
        ),
        (OwnerBoundary(
            "E3",
            ("owned/",),
            ("bounded.powershell", "bounded.pytest", "world.assessment"),
            (),
            False,
        ),),
    )


def world_family():
    """BL-147 AP-1b. Every real catalog carries the Assessment world's evidence;
    a Full-pytest plan without it is refused (PL R2), so these catalogs carry it."""
    return family(
        "world.assessment",
        "assessment.py",
        f"pytest-assessment:{WORLD_ROOTS['assessment']}",
        provider=ASSESSMENT_PYTEST_PROVIDER,
    )


def world_context(standard):
    return ProviderContext(ASSESSMENT_PYTEST_PROVIDER, replace(
        standard,
        interpreter_identity=world_interpreter_identity(
            standard.interpreter_identity, "assessment",
        ),
    ))


def changeset(catalog, path="bounded.py"):
    return ChangeSet.create(
        base_identity="base:integration",
        head_identity="head:integration",
        entries=(SnapshotEntry(
            path,
            SnapshotArea.INDEX,
            ChangeKind.MODIFIED,
            digest_content(path.encode()),
            "100644",
        ),),
        catalog_digest=catalog.digest,
    )


def t3(catalog, path="bounded.py", policy=IntegrationPolicy.OFF):
    return plan_integration(
        changeset(catalog, path), catalog, CANDIDATE, policy=policy
    )


def receipt(plan, catalog, batch, *, policy=IntegrationPolicy.OFF, code=0, probe=None):
    def runner(argv, cwd):
        if code == 0:
            write_covering_trace_from_argv(argv, batch)
        return SimpleNamespace(returncode=code, stdout="ok", stderr="")

    return execute_integration_batch(
        plan=plan,
        catalog=catalog,
        candidate_fingerprint=CANDIDATE,
        policy=policy,
        batch_id=batch.id,
        actual_context=batch.required_context,
        lane_root=Path(r"D:\integration"),
        canonical_python=Path(r"D:\python.exe"),
        powershell_path=Path("pwsh.exe"),
        candidate_probe=probe or (lambda: CANDIDATE),
        runner=runner, timing=False,
    )


def complete_bundle(plan, catalog, policy=IntegrationPolicy.OFF):
    receipts = tuple(
        receipt(plan, catalog, batch, policy=policy) for batch in plan.batches
    )
    return IntegrationBundle.create(plan=plan, policy=policy, receipts=receipts)


def production_catalog(
    root: Path, execution_owner: str = "PL/Operator"
) -> EvidenceCatalog:
    canonical = Path(sys.executable).resolve()
    standard = ExecutionContext(
        lane_id="integration",
        worktree_identity=str(root.resolve()),
        privilege=PrivilegeLevel.STANDARD,
        interpreter_identity=f"{canonical}|{sys.version_info.major}.{sys.version_info.minor}",
        execution_owner=execution_owner,
        serialized=True,
    )
    evidence = family(
        "bounded.pytest",
        "bounded.py",
        "pytest:os_organism/E3/tests/test_cli_evidence.py",
    )
    world = world_family()
    return fixture_catalog(
        1,
        (evidence, world),
        (
            ProviderContext(PYTEST_PROVIDER, standard),
            ProviderContext(FULL_PYTEST_PROVIDER, standard),
            world_context(standard),
        ),
        (OwnerBoundary("E3", ("owned/",), (evidence.id, world.id), (), False),),
    )


def write_plan(path: Path, plan) -> None:
    path.write_text(
        json.dumps(plan.to_dict(), sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )


def cli_base(root: Path, policy=IntegrationPolicy.OFF) -> list[str]:
    return [
        "--repo-root", str(root),
        "--candidate", CANDIDATE,
        "--execution-owner", "PL/Operator",
        "--policy", policy.value,
    ]


def test_fingerprint_cli_prints_only_canonical_identity(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(integration_module, "candidate_fingerprint", lambda root: CANDIDATE)
    args = ["fingerprint", "--repo-root", str(tmp_path)]
    assert integration_module._cli(args) == 0
    captured = capsys.readouterr()
    assert captured.out == CANDIDATE + "\n" and captured.err == ""

    def broken_probe(root):
        raise RuntimeError("fingerprint probe defect")

    monkeypatch.setattr(integration_module, "candidate_fingerprint", broken_probe)
    assert integration_module._cli(args) == 3
    captured = capsys.readouterr()
    assert "RESULT=ERROR" in captured.out and "EXIT_CODE=3" in captured.out
    assert "RuntimeError: fingerprint probe defect" in captured.err


class TestProductionBundleCLI:
    @staticmethod
    def prepare(tmp_path, monkeypatch, policy=IntegrationPolicy.OFF):
        root = tmp_path / "candidate"
        evidence = root / "os_organism" / "E3" / "tests" / "test_cli_evidence.py"
        evidence.parent.mkdir(parents=True)
        evidence.write_text("def test_cli_evidence():\n    assert True\n", encoding="utf-8")
        (root / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
        from tests.process_support import seed_product, install_fixture_interpreters
        seed_product(root)
        canonical = install_fixture_interpreters(root)
        for relative in ("", *WORLD_ROOTS.values()):
            location = root / relative
            (location / "pyproject.toml").write_text("[project]\nname='synthetic'\n", encoding="utf-8")
            (location / "uv.lock").write_text("package=[]\nversion=1\n", encoding="utf-8")
        # Model the canonical executor process without changing the test runner's venv.
        monkeypatch.setattr(sys, "executable", str(canonical))
        catalog = production_catalog(root)
        plan = plan_integration(
            changeset(catalog), catalog, CANDIDATE, policy=policy
        )
        plan_path = tmp_path / "plan.json"
        write_plan(plan_path, plan)
        monkeypatch.setattr(
            integration_module,
            "_catalog",
            lambda current_root, owner: production_catalog(current_root, owner),
        )
        monkeypatch.setattr(
            integration_module, "_actual_privilege",
            lambda: PrivilegeLevel.STANDARD,
        )
        monkeypatch.setattr(
            integration_module, "candidate_fingerprint", lambda current_root: CANDIDATE
        )
        monkeypatch.setattr(
            integration_module, "_require_locked_plan",
            lambda root, plan, candidate, policy: None,
        )
        return root, catalog, plan, plan_path

    def test_real_cli_executes_assembles_and_independently_validates(
        self, tmp_path, monkeypatch, capsys
    ):
        root, catalog, plan, plan_path = self.prepare(tmp_path, monkeypatch)
        receipt_path = tmp_path / "receipt.json"
        bundle_path = tmp_path / "bundle.json"
        batch = plan.batches[0]
        execute_args = [
            "execute", *cli_base(root), "--plan", str(plan_path),
            "--batch", batch.id, "--powershell", sys.executable,
            "--output", str(receipt_path),
        ]
        assert integration_module._cli(execute_args) == 0
        out = capsys.readouterr().out
        for field in ("RECEIPT_DIGEST=", "OUTCOME=PASS", "RESULT=PASS", "EXIT_CODE=0",
                      f"RECEIPT_PATH={receipt_path}"):
            assert field in out
        assert receipt_path.with_suffix(".timing.json").is_file()
        assert "passed" in receipt_path.with_suffix(".output.txt").read_text(encoding="utf-8")
        receipt_value = ExecutionReceipt.from_dict(
            json.loads(receipt_path.read_text(encoding="utf-8"))
        )
        assert receipt_value.batch_id == batch.id
        assert receipt_value.provider_result.outcome is ProviderOutcome.PASS
        assert receipt_value.execution_context == batch.required_context
        from os_devinfra.quality.member_coverage import node_trace_path
        assert not node_trace_path(plan, batch).exists()
        assert "validated_members=" in receipt_value.provider_result.detail

        assemble_args = [
            "assemble", *cli_base(root), "--plan", str(plan_path),
            "--receipt", str(receipt_path), "--output", str(bundle_path),
        ]
        assert integration_module._cli(assemble_args) == 0
        produced = IntegrationBundle.from_dict(
            json.loads(bundle_path.read_text(encoding="utf-8"))
        )
        assert validate_integration_bundle(
            plan=plan, catalog=catalog, candidate_fingerprint=CANDIDATE,
            policy=IntegrationPolicy.OFF, bundle=produced,
        )
        assert integration_module._cli([
            "validate", *cli_base(root), "--plan", str(plan_path),
            "--bundle", str(bundle_path),
        ]) == 0

    def test_missing_or_failed_receipt_cannot_produce_bundle(
        self, tmp_path, monkeypatch
    ):
        root, _, plan, plan_path = self.prepare(tmp_path, monkeypatch)
        bundle_path = tmp_path / "bundle.json"
        assert integration_module._cli([
            "assemble", *cli_base(root), "--plan", str(plan_path),
            "--output", str(bundle_path),
        ]) == 2
        assert not bundle_path.exists()

        monkeypatch.setattr(
            integration_module, "_default_runner",
            lambda argv, cwd: SimpleNamespace(returncode=1, stdout="", stderr="failed"),
        )
        receipt_path = tmp_path / "failed-receipt.json"
        assert integration_module._cli([
            "execute", *cli_base(root), "--plan", str(plan_path),
            "--batch", plan.batches[0].id, "--powershell", sys.executable,
            "--output", str(receipt_path),
        ]) == 1
        assert ExecutionReceipt.from_dict(
            json.loads(receipt_path.read_text(encoding="utf-8"))
        ).provider_result.outcome is ProviderOutcome.FAIL
        assert integration_module._cli([
            "assemble", *cli_base(root), "--plan", str(plan_path),
            "--receipt", str(receipt_path), "--output", str(bundle_path),
        ]) == 2
        assert not bundle_path.exists()

    def test_wrong_batch_context_candidate_and_catalog_are_refused(
        self, tmp_path, monkeypatch
    ):
        root, _, plan, plan_path = self.prepare(tmp_path, monkeypatch)
        def forbidden(argv, cwd):
            pytest.fail("unauthorized provider execution")
        monkeypatch.setattr(integration_module, "_default_runner", forbidden)
        output = tmp_path / "receipt.json"
        common = [
            "--plan", str(plan_path), "--powershell", sys.executable,
            "--output", str(output),
        ]
        assert integration_module._cli([
            "execute", *cli_base(root), *common, "--batch", "batch:foreign",
        ]) == 2
        monkeypatch.setattr(
            integration_module, "_actual_privilege",
            lambda: PrivilegeLevel.ELEVATED,
        )
        assert integration_module._cli([
            "execute", *cli_base(root), "--plan", str(plan_path),
            "--batch", plan.batches[0].id, "--powershell", sys.executable,
            "--output", str(output),
        ]) == 2
        monkeypatch.setattr(
            integration_module, "_actual_privilege",
            lambda: PrivilegeLevel.STANDARD,
        )
        foreign = cli_base(root)
        foreign[foreign.index(CANDIDATE)] = FOREIGN_CANDIDATE
        assert integration_module._cli([
            "execute", *foreign, *common, "--batch", plan.batches[0].id,
        ]) == 2
        wrong_owner = cli_base(root)
        wrong_owner[wrong_owner.index("PL/Operator")] = "foreign-owner"
        assert integration_module._cli([
            "execute", *wrong_owner, *common, "--batch", plan.batches[0].id,
        ]) == 2
        assert not output.exists()

    def test_policy_full_pytest_uses_same_execute_and_assemble_path(
        self, tmp_path, monkeypatch
    ):
        root, catalog, plan, plan_path = self.prepare(
            tmp_path, monkeypatch, IntegrationPolicy.REQUIRE_FULL_PYTEST
        )
        # BL-147 AP-1b. The policy plan is the root Full-pytest batch plus the
        # Assessment world's policy batch (PL R2). The world interpreter is
        # measured by `execution.measure_world_identity`; that measurement is
        # its own test, so here it answers with the catalog-derived identity.
        world = catalog.provider_context(ASSESSMENT_PYTEST_PROVIDER)
        monkeypatch.setattr(
            execution_module, "measure_world_identity",
            lambda root_python, provider: world.interpreter_identity,
        )
        assert sorted(batch.provider for batch in plan.batches) == [
            FULL_PYTEST_PROVIDER, ASSESSMENT_PYTEST_PROVIDER,
        ]
        calls = {}
        current = {}
        monkeypatch.setattr(
            integration_module, "_default_runner",
            lambda argv, cwd: (
                calls.__setitem__(current["batch"].provider, argv)
                or write_covering_trace_from_argv(argv, current["batch"])
                or SimpleNamespace(returncode=0, stdout="ok", stderr="")
            ),
        )
        bundle_path = tmp_path / "full-bundle.json"
        policy_args = cli_base(root, IntegrationPolicy.REQUIRE_FULL_PYTEST)
        receipts = []
        for batch in plan.batches:
            current["batch"] = batch
            receipt_path = tmp_path / f"receipt-{batch.provider}.json"
            assert integration_module._cli([
                "execute", *policy_args, "--plan", str(plan_path),
                "--batch", batch.id, "--powershell", sys.executable,
                "--output", str(receipt_path),
            ]) == 0
            receipts += ["--receipt", str(receipt_path)]
        full = calls[FULL_PYTEST_PROVIDER]
        # D21: package-wide scope, with the live marker deselected. The T3 path
        # builds its argv through the same helper, so the exclusion is not
        # something a policy can opt out of.
        assert "os_organism" in full
        assert ("-m", "not live") == tuple(full[full.index("os_organism") + 1:][:2])
        assert f"--ignore={WORLD_ROOTS['assessment']}" in full
        assert full[-3:] == ("-q", "-n", "auto")
        # ...and the ignored tree runs under the world's own interpreter.
        assessment = calls[ASSESSMENT_PYTEST_PROVIDER]
        assert assessment[0] == world.interpreter_identity.rsplit("|", 1)[0]
        assert WORLD_ROOTS["assessment"] in assessment
        assert integration_module._cli([
            "assemble", *policy_args, "--plan", str(plan_path),
            *receipts, "--output", str(bundle_path),
        ]) == 0
        assert {
            item.provider for item in IntegrationBundle.from_dict(
                json.loads(bundle_path.read_text(encoding="utf-8"))
            ).receipts
        } == {FULL_PYTEST_PROVIDER, ASSESSMENT_PYTEST_PROVIDER}

    def test_candidate_mutation_during_execution_blocks_bundle(
        self, tmp_path, monkeypatch
    ):
        root, _, plan, plan_path = self.prepare(tmp_path, monkeypatch)
        states = iter((CANDIDATE, CANDIDATE, FOREIGN_CANDIDATE))
        monkeypatch.setattr(
            integration_module, "candidate_fingerprint", lambda current_root: next(states)
        )
        monkeypatch.setattr(
            integration_module, "_default_runner",
            lambda argv, cwd: (
                write_covering_trace_from_argv(argv, plan.batches[0])
                or SimpleNamespace(returncode=0, stdout="ok", stderr="")
            ),
        )
        receipt_path = tmp_path / "mutated-receipt.json"
        assert integration_module._cli([
            "execute", *cli_base(root), "--plan", str(plan_path),
            "--batch", plan.batches[0].id, "--powershell", sys.executable,
            "--output", str(receipt_path),
        ]) == 2
        receipt_value = ExecutionReceipt.from_dict(
            json.loads(receipt_path.read_text(encoding="utf-8"))
        )
        assert receipt_value.provider_result.outcome is ProviderOutcome.EXECUTION_ERROR
        assert "prepared candidate changed during provider execution" in receipt_value.provider_result.detail
        monkeypatch.setattr(integration_module, "candidate_fingerprint", lambda root: CANDIDATE)
        bundle_path = tmp_path / "blocked-bundle.json"
        assert integration_module._cli([
            "assemble", *cli_base(root), "--plan", str(plan_path),
            "--receipt", str(receipt_path), "--output", str(bundle_path),
        ]) == 2
        assert not bundle_path.exists()

    def test_execution_requires_exact_integrating_dev_lanes_run_state(
        self, tmp_path, monkeypatch
    ):
        root = tmp_path / "candidate"
        root.mkdir()
        catalog = production_catalog(root)
        plan = plan_integration(changeset(catalog), catalog, CANDIDATE)
        monkeypatch.setattr(
            integration_module.subprocess,
            "run",
            lambda *args, **kwargs: SimpleNamespace(
                returncode=0, stdout=".git\n", stderr=""
            ),
        )
        state = {
            "schema_version": 1,
            "devinfra": {"source_root": str(root), "revision": "1" * 40, "export_identity": "sha256:" + "2" * 64},
            "operation_kind": "integrate",
            "phase": "INTEGRATING",
            "integrate": {
                "candidate": CANDIDATE,
                "plan": {
                    "plan_digest": plan.plan_digest,
                    "catalog_digest": plan.catalog_digest,
                },
                "policy": IntegrationPolicy.OFF.value,
            },
        }
        monkeypatch.setattr(integration_module, "_json_object", lambda path: state)
        integration_module._require_locked_plan(
            root, plan, CANDIDATE, IntegrationPolicy.OFF
        )
        original = json.dumps(state)
        for section, field, value, message in (
            (None, "phase", "VERIFIED", "does not authorize"),
            (None, "operation_kind", "sync", "operation_kind"),
            ("devinfra", "revision", "3" * 40, "RUN_BINDING_MISMATCH"),
            ("devinfra", "export_identity", "sha256:" + "4" * 64, "RUN_BINDING_MISMATCH"),
            ("plan", "plan_digest", "sha256:" + "5" * 64, "plan_digest"),
            ("plan", "catalog_digest", "sha256:" + "6" * 64, "catalog_digest"),
        ):
            state.clear()
            state.update(json.loads(original))
            target = state["integrate"]["plan"] if section == "plan" else state[section] if section else state
            target[field] = value
            with pytest.raises(ContractError, match=message):
                integration_module._require_locked_plan(root, plan, CANDIDATE, IntegrationPolicy.OFF)


class TestPrePlanAdmission:
    """Refusals must happen before construction, not just before execution."""

    @staticmethod
    def setup(tmp_path, monkeypatch):
        root = tmp_path / "candidate"
        common = root / ".git"
        common.mkdir(parents=True)
        state_path = common / integration_module.CONTROL_STATE_FILENAME
        state = {
            "schema_version": 1,
            "devinfra": {"source_root": str(root), "revision": "1" * 40, "export_identity": "sha256:" + "2" * 64}, "run_id": "prepared-run",
            "operation_kind": "integrate", "phase": "INTEGRATING",
            "state_hashes": {
                "head": "1" * 40, "target_tip": "2" * 40,
                "return_tip": "2" * 40, "origin_master": "1" * 40,
                "index_state": "MERGING",
            },
            "integrate": {
                "candidate": CANDIDATE, "lane": str(root),
                "branch": "target", "return_branch": "target",
                "execution_owner": "PL/Operator", "plan": None,
                "policy": "require_full_pytest",
            },
        }
        refs = {
            "HEAD": "1" * 40, "master": "1" * 40,
            "refs/heads/target": "2" * 40, "MERGE_HEAD": "2" * 40,
        }

        def git(argv, **kwargs):
            if argv[-1] == "--git-common-dir":
                out = str(common)
            elif argv[-1] == "--unmerged":
                out = ""
            else:
                out = refs.get(argv[-1], "")
            return SimpleNamespace(returncode=0, stdout=out, stderr="")

        monkeypatch.setattr(integration_module.subprocess, "run", git)
        monkeypatch.setattr(integration_module, "candidate_fingerprint", lambda root: CANDIDATE)
        monkeypatch.setattr(integration_module, "_catalog", production_catalog)
        monkeypatch.setattr(
            integration_module, "collect_development_changeset",
            lambda root, digest, **kwargs: changeset(production_catalog(root)),
        )
        output = tmp_path / "evidence" / "plan.json"
        args = [
            "--run-id", "prepared-run", "plan",
            *cli_base(root, IntegrationPolicy.REQUIRE_FULL_PYTEST),
            "--master-ref", "master", "--output", str(output),
        ]
        state_path.write_text(json.dumps(state), encoding="utf-8")
        return state, state_path, args, output, refs

    @pytest.mark.parametrize("fault", [
        "absent", "corrupt", "schema", "wrong_kind", "closed",
        "wrong_candidate", "malformed_candidate", "wrong_run", "no_run",
        "wrong_owner", "wrong_lane", "policy_off", "missing_policy",
        "locked_plan", "missing_hashes", "stale_head", "stale_target",
        "stale_return", "wrong_base", "closed_merge", "wrong_merge",
    ])
    def test_blocked_before_plan_or_artifact(self, tmp_path, monkeypatch, capsys, fault):
        state, path, args, output, refs = self.setup(tmp_path, monkeypatch)
        payload = state["integrate"]
        if fault == "schema": state["schema_version"] = 999
        elif fault == "wrong_kind": state["operation_kind"] = "sync"
        elif fault == "closed": state["phase"] = "ABORTED"
        elif fault == "wrong_candidate": payload["candidate"] = FOREIGN_CANDIDATE
        elif fault == "malformed_candidate": args[args.index(CANDIDATE)] = "abc123def456"
        elif fault == "wrong_run": state["run_id"] = "other-run"
        elif fault == "no_run": args = args[2:]
        elif fault == "wrong_owner": payload["execution_owner"] = "other-owner"
        elif fault == "wrong_lane": payload["lane"] = str(tmp_path / "other-lane")
        elif fault == "policy_off":
            payload["policy"] = "off"
            args[args.index("require_full_pytest")] = "off"
        elif fault == "missing_policy": payload["policy"] = None
        elif fault == "locked_plan": payload["plan"] = {"plan_digest": "old"}
        elif fault == "missing_hashes": state["state_hashes"] = None
        elif fault.startswith("stale_"):
            field = {"stale_head": "head", "stale_target": "target_tip", "stale_return": "return_tip"}[fault]
            state["state_hashes"][field] = "3" * 40
        elif fault == "wrong_base": refs["master"] = "3" * 40
        elif fault == "closed_merge": refs.pop("MERGE_HEAD")
        elif fault == "wrong_merge": refs["MERGE_HEAD"] = "3" * 40
        path.write_text(json.dumps(state), encoding="utf-8")
        if fault == "absent": path.unlink()
        elif fault == "corrupt": path.write_text("{", encoding="utf-8")
        called = []
        monkeypatch.setattr(integration_module, "plan_integration", lambda *a, **kw: called.append(True))
        assert integration_module._cli(args) == 2
        captured = capsys.readouterr()
        assert "[BLOCKED]" in captured.err
        if fault == "no_run":
            assert "RESULT=BLOCKED" in captured.out and "EXIT_CODE=2" in captured.out
            assert "RECEIPT_PATH=" in captured.out
        assert not called, "T3 plan constructor was reached without authority"
        assert not output.parent.exists(), "refusal produced a T3 artifact"

    def test_exact_prepared_run_allows_plan_only(self, tmp_path, monkeypatch):
        _, _, args, output, _ = self.setup(tmp_path, monkeypatch)
        assert integration_module._cli(args) == 0
        plan = integration_module.EvidencePlan.from_dict(json.loads(output.read_text()))
        assert plan.requested_gate is GateLevel.T3
        assert plan.lifecycle is PlanLifecycle.INTEGRATION
        assert list(output.parent.iterdir()) == [output]

    @pytest.mark.parametrize("drift", ["run", "metadata"])
    def test_authority_drift_during_planning_blocks_write(
        self, tmp_path, monkeypatch, capsys, drift,
    ):
        state, path, args, output, _ = self.setup(tmp_path, monkeypatch)
        original = integration_module.plan_integration

        def changing_plan(*a, **kw):
            plan = original(*a, **kw)
            if drift == "run": state["run_id"] = "other-run"
            else: state["timestamps"] = {"updated": "changed"}
            path.write_text(json.dumps(state), encoding="utf-8")
            return plan

        monkeypatch.setattr(integration_module, "plan_integration", changing_plan)
        assert integration_module._cli(args) == 2
        assert "[BLOCKED]" in capsys.readouterr().err
        assert not output.parent.exists()


class TestIntegrationPlanning:


    def test_policy_on_requires_candidate_bound_full_pytest(self, catalog):
        bounded = t3(catalog)
        assert bounded.family_ids == ("bounded.pytest",)
        assert {batch.provider for batch in bounded.batches} == {PYTEST_PROVIDER}
        validate_integration_plan(bounded, catalog, CANDIDATE, policy=IntegrationPolicy.OFF)
        with pytest.raises(ContractError, match="requires Full pytest"):
            validate_integration_plan(
                bounded, catalog, CANDIDATE, policy=IntegrationPolicy.REQUIRE_FULL_PYTEST,
            )


class TestBundleValidation:

    def test_development_receipt_cannot_satisfy_t3(self, catalog):
        development = plan_development(changeset(catalog), catalog, product_root=reference().root)
        dev_batch = development.batches[0]
        dev_receipt = execute_plan_batch(
            plan=development,
            catalog=catalog,
            invocation_gate=development.requested_gate,
            batch_id=dev_batch.id,
            actual_context=dev_batch.required_context,
            lane_root=Path(r"D:\integration"),
            canonical_python=Path(r"D:\python.exe"),
            powershell_path=Path("pwsh.exe"),
            source_probe=lambda: development.source_identity,
            pytest_basetemp=Path(r"D:\Temp\pytest-exec-lane-1"),
            runner=lambda argv, cwd: (
                write_covering_trace_from_argv(argv, dev_batch)
                or SimpleNamespace(returncode=0, stdout="ok", stderr="")
            ),
        )
        plan = t3(catalog)
        bundle = IntegrationBundle.create(
            plan=plan, policy=IntegrationPolicy.OFF, receipts=(dev_receipt,)
        )
        with pytest.raises(ContractError, match="foreign binding"):
            validate_integration_bundle(
                plan=plan, catalog=catalog, candidate_fingerprint=CANDIDATE,
                policy=IntegrationPolicy.OFF, bundle=bundle,
            )

    def test_foreign_or_mutated_candidate_fails(self, catalog):
        plan = t3(catalog)
        bundle = complete_bundle(plan, catalog)
        foreign_plan = plan_integration(changeset(catalog), catalog, FOREIGN_CANDIDATE)
        foreign_bundle = IntegrationBundle.create(
            plan=foreign_plan, policy=IntegrationPolicy.OFF, receipts=bundle.receipts,
        )
        for candidate, evidence in ((FOREIGN_CANDIDATE, bundle), (CANDIDATE, foreign_bundle)):
            with pytest.raises(ContractError, match="stale or foreign"):
                validate_integration_bundle(
                    plan=plan, catalog=catalog, candidate_fingerprint=candidate,
                    policy=IntegrationPolicy.OFF, bundle=evidence,
                )

    def test_catalog_mutation_invalidates_plan_and_bundle(self, catalog):
        plan = t3(catalog)
        bundle = complete_bundle(plan, catalog)
        changed = fixture_catalog(
            1,
            (replace(catalog.families[0], property="mutated"), *catalog.families[1:]),
            catalog.provider_contexts,
            catalog.owner_boundaries,
        )
        with pytest.raises(ContractError, match="catalog digest"):
            validate_integration_bundle(
                plan=plan, catalog=changed, candidate_fingerprint=CANDIDATE,
                policy=IntegrationPolicy.OFF, bundle=bundle,
            )

    def test_fail_or_error_outcome_blocks(self, catalog):
        plan = t3(catalog)
        batch = plan.batches[0]
        states = iter((CANDIDATE, FOREIGN_CANDIDATE))
        for value, outcome in (
            (receipt(plan, catalog, batch, code=1), ProviderOutcome.FAIL),
            (receipt(plan, catalog, batch, probe=lambda: next(states)), ProviderOutcome.EXECUTION_ERROR),
        ):
            assert value.provider_result.outcome is outcome
            bundle = IntegrationBundle.create(plan=plan, policy=IntegrationPolicy.OFF, receipts=(value,))
            with pytest.raises(ContractError, match="did not PASS"):
                validate_integration_bundle(
                    plan=plan, catalog=catalog, candidate_fingerprint=CANDIDATE,
                    policy=IntegrationPolicy.OFF, bundle=bundle,
                )

    def test_missing_and_wrong_context_evidence_blocks(self, catalog):
        plan = t3(catalog)
        missing = IntegrationBundle.create(
            plan=plan, policy=IntegrationPolicy.OFF, receipts=()
        )
        with pytest.raises(ContractError, match="coverage mismatch"):
            validate_integration_bundle(
                plan=plan, catalog=catalog, candidate_fingerprint=CANDIDATE,
                policy=IntegrationPolicy.OFF, bundle=missing,
            )
        with pytest.raises(ContractError, match="actual execution context"):
            execute_integration_batch(
                plan=plan, catalog=catalog, candidate_fingerprint=CANDIDATE,
                policy=IntegrationPolicy.OFF, batch_id=plan.batches[0].id,
                actual_context=replace(context(), execution_owner="foreign"),
                lane_root=Path("."), canonical_python=Path("python"),
                powershell_path=Path("pwsh"), candidate_probe=lambda: CANDIDATE,
                runner=lambda *args: pytest.fail("unauthorized provider execution"),
            )

    def test_required_nonpytest_stays_separate_from_full_policy(self, catalog):
        plan = t3(
            catalog, "unmapped.py",
            policy=IntegrationPolicy.REQUIRE_FULL_PYTEST,
        )
        assert {batch.provider for batch in plan.batches} == {
            FULL_PYTEST_PROVIDER, POWERSHELL_SMOKE_PROVIDER, ASSESSMENT_PYTEST_PROVIDER,
        }

    def test_unsupported_bundle_schema_fails_closed(self, catalog):
        plan = t3(catalog)
        raw = complete_bundle(plan, catalog).to_dict()
        raw["bundle_digest"] = "sha256:" + "0" * 64
        with pytest.raises(ContractError, match="bundle_digest"):
            IntegrationBundle.from_dict(raw)
        raw["schema_version"] = 2
        with pytest.raises(ContractError, match="unsupported"):
            IntegrationBundle.from_dict(raw)


class TestIntegrationMarkerDeselection:
    """D24 at the integration gate.

    T3's policy batch binds the complete catalog to one Full-pytest run, so that
    run deselects only `live` -- the `process` matrix is expensive, not unwanted,
    and candidate acceptance is exactly the occasion to pay for it. What the
    integration run still drops it still cannot attest, and that is proven here
    rather than assumed from the argv.
    """

    def test_the_policy_batch_binds_the_process_matrix_it_will_execute(self, catalog):
        heavy = family(
            "bounded.process",
            "os_organism/E3/devtools/tests/test_dev_lanes.py",
            "pytest:os_organism/E3/devtools/tests/test_dev_lanes.py::TestAbort",
            deselected_markers=("process",),
        )
        extended = fixture_catalog(
            1,
            catalog.families + (heavy,),
            catalog.provider_contexts,
            catalog.owner_boundaries,
        )
        plan = plan_integration(
            changeset(extended, "os_organism/E3/devtools/tests/test_dev_lanes.py"),
            extended, CANDIDATE, policy=IntegrationPolicy.REQUIRE_FULL_PYTEST,
        )
        assert "bounded.process" in plan.triggered_family_ids
        full = next(
            batch for batch in plan.batches if batch.provider == FULL_PYTEST_PROVIDER
        )
        assert ("bounded.process", heavy.members[0].id) in {
            (reference.family_id, reference.member_id) for reference in full.members
        }
        validate_integration_plan(
            plan, extended, CANDIDATE, policy=IntegrationPolicy.REQUIRE_FULL_PYTEST,
        )
        # And the command it will run really does keep the matrix in.
        argv = list(integration_module.build_provider_invocation(catalog=extended, 
            plan=plan, batch=full, actual_context=full.required_context,
            lane_root=Path("."), canonical_python=Path("python"),
            powershell_path=Path("pwsh"),
        ).argv)
        assert argv[argv.index("os_organism") + 1:argv.index("os_organism") + 3] == ["-m", "not live"]

    def test_a_member_the_integration_run_would_drop_cannot_be_bound_to_it(self, catalog):
        """The `live` half, which the integration run does still deselect. No
        real member declares it -- the catalog test forbids live evidence
        outright -- so the refusal is proven against a catalog that does."""
        dropped = family(
            "bounded.live",
            "os_organism/Epoptis/dependency_reporting/live_tests/test_live_smoke.py",
            "pytest:os_organism/Epoptis/dependency_reporting/live_tests/test_live_smoke.py",
            deselected_markers=("live",),
        )
        extended = fixture_catalog(
            1,
            catalog.families + (dropped,),
            catalog.provider_contexts,
            catalog.owner_boundaries,
        )
        plan = plan_integration(
            changeset(extended, "os_organism/Epoptis/dependency_reporting/live_tests/test_live_smoke.py"),
            extended, CANDIDATE, policy=IntegrationPolicy.REQUIRE_FULL_PYTEST,
        )
        with pytest.raises(ContractError, match="cannot attest member"):
            validate_integration_plan(
                plan, extended, CANDIDATE, policy=IntegrationPolicy.REQUIRE_FULL_PYTEST,
            )


class TestT3UsesTheSharedHelpers:
    """Timeouts must block the integration CLI and preserve partial output."""


    def test_a_t3_timeout_is_blocked_exit_two(self, tmp_path, monkeypatch):
        from os_devinfra.quality import execution as execution_module

        root, _catalog, plan, plan_path = TestProductionBundleCLI.prepare(tmp_path, monkeypatch)
        script = tmp_path / "slow.py"
        script.write_text("print('partial', flush=True)\nimport time\ntime.sleep(60)\n",
                          encoding="utf-8")
        monkeypatch.setattr(
            integration_module, "_default_runner",
            lambda argv, cwd: execution_module.run_bounded(
                [sys.executable, str(script)], tmp_path, env=None,
                timeout=execution_module.TimeoutDecision(2.0, "test floor"),
            ),
        )
        output = tmp_path / "timeout-receipt.json"
        assert integration_module._cli([
            "execute", *cli_base(root), "--plan", str(plan_path),
            "--batch", plan.batches[0].id, "--powershell", sys.executable,
            "--output", str(output),
        ]) == 2
        receipt_value = ExecutionReceipt.from_dict(json.loads(output.read_text(encoding="utf-8")))
        assert receipt_value.provider_result.outcome is ProviderOutcome.EXECUTION_ERROR
        assert "provider timeout after 2 s" in receipt_value.provider_result.detail
        assert "partial" in output.with_suffix(".output.txt").read_text(encoding="utf-8")

    @staticmethod
    def _seed_t3_history(plan, batch, wall_seconds, database):
        from os_devinfra.quality import execution as execution_module
        from os_devinfra.quality.gate_timing import BatchTiming, record_batch_unguarded

        record_batch_unguarded(BatchTiming(
            run_id="run:history", gate="T3", lane_id="1", privilege="standard",
            serialized=False, batch_id=batch.id, provider=batch.provider,
            basis=execution_module._batch_basis(plan, batch), plan_digest=plan.plan_digest,
            catalog_digest=plan.catalog_digest, invocation_identity="history",
            receipt_digest="history", outcome="PASS", wall_seconds=wall_seconds,
        ), path=database)

    def test_a_t3_batch_is_bounded_by_the_callers_decision_not_by_later_history(
        self, tmp_path, monkeypatch, capsys,
    ):
        """E1: the controller decides once and bounds its child with the decision;
        history recorded between that decision and the launch must not move the
        provider bound inside the child away from it."""
        from os_devinfra.quality import execution as execution_module

        root, _catalog, plan, plan_path = TestProductionBundleCLI.prepare(tmp_path, monkeypatch)
        batch = plan.batches[0]
        database = tmp_path / "gate-timing.sqlite3"
        decision = execution_module.decide_batch_timeout(plan, batch.id, "T3", path=database)
        assert (decision.provider_seconds, decision.child_seconds) == (3600, 4500)
        self._seed_t3_history(plan, batch, 2000.0, database)
        later = execution_module.decide_batch_timeout(plan, batch.id, "T3", path=database)
        assert (later.provider_seconds, later.child_seconds) == (6000, 6900)
        # The parent's query boundary answers the same >5400 s decision, unclamped.
        from os_devinfra.quality import gate_timing as gate_timing_module

        assert gate_timing_module._cli([
            "--timeout-for", "--plan", str(plan_path), "--batch", batch.id, "--gate", "T3",
            "--db", str(database),
        ]) == 0
        assert capsys.readouterr().out == "TIMEOUT_DECISION=" + later.to_text() + "\n"
        seen = []
        real_launch = integration_module.provider_launch

        def launch(*args, **kwargs):
            seen.append(kwargs["timeout"].seconds)
            return real_launch(*args, **kwargs)

        monkeypatch.setattr(integration_module, "provider_launch", launch)
        output = tmp_path / "receipt.json"
        assert integration_module._cli([
            "execute", *cli_base(root), "--plan", str(plan_path),
            "--batch", batch.id, "--powershell", sys.executable,
            "--output", str(output), "--timeout-decision", decision.to_text(),
        ]) == 0
        assert seen == [3600.0]

    @pytest.mark.parametrize("case", [
        "not-json", "foreign-batch", "other-gate", "below-floor", "child-not-provider-plus-allowance",
        "extra-field",
    ])
    def test_an_invalid_timeout_decision_is_refused_before_anything_runs(
        self, tmp_path, monkeypatch, capsys, case,
    ):
        from os_devinfra.quality import execution as execution_module

        root, _catalog, plan, plan_path = TestProductionBundleCLI.prepare(tmp_path, monkeypatch)
        batch = plan.batches[0]
        value = json.loads(execution_module.decide_batch_timeout(plan, batch.id, "T3").to_text())
        if case == "foreign-batch":
            value["batch"] = "batch:" + "0" * 20
        elif case == "other-gate":
            value["gate"] = "T2"
        elif case == "below-floor":
            value.update(provider_seconds=60, child_seconds=60 + execution_module.child_overhead_seconds())
        elif case == "child-not-provider-plus-allowance":
            value["child_seconds"] = value["provider_seconds"] + 1
        elif case == "extra-field":
            value["fallback"] = True
        text = "{" if case == "not-json" else json.dumps(value)

        def never(*_args, **_kwargs):
            raise AssertionError("a provider was launched on a refused decision")

        monkeypatch.setattr(integration_module, "provider_launch", never)
        output = tmp_path / "receipt.json"
        assert integration_module._cli([
            "execute", *cli_base(root), "--plan", str(plan_path),
            "--batch", batch.id, "--powershell", sys.executable,
            "--output", str(output), "--timeout-decision", text,
        ]) == 2
        assert not output.exists()
        assert "TIMEOUT_DECISION_INVALID" in capsys.readouterr().err
