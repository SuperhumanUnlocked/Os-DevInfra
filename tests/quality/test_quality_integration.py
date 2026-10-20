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

import gepetto_devinfra.quality.integration as integration_module
from gepetto_devinfra.quality import (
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
    integration_identity,
    plan_development,
    plan_integration,
    validate_integration_bundle,
    validate_integration_plan,
)
from gepetto_devinfra.quality import execution as execution_module
from gepetto_devinfra.quality.catalog import FULL_PYTEST_PROVIDER, PYTEST_PROVIDER
from gepetto_devinfra.quality.catalog_shared import POWERSHELL_SMOKE_PROVIDER
from gepetto_devinfra.quality.execution import ExecutionReceipt, execute_plan_batch
from gepetto_devinfra.quality.member_coverage import write_covering_trace_from_argv
from gepetto_devinfra.quality.worlds import (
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
            "pytest:Gepetto/E3/quality/tests/test_quality_contracts.py",
        ),
        family(
            "bounded.powershell",
            "powershell.py",
            "powershell:Gepetto/smoke_test.ps1",
            provider=POWERSHELL_SMOKE_PROVIDER,
        ),
        family(
            "optional.diagnostic",
            "diagnostic.py",
            "powershell:Gepetto/smoke_test.ps1",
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
        runner=runner,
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
        "pytest:Gepetto/E3/tests/test_cli_evidence.py",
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
    monkeypatch.setattr(
        integration_module, "candidate_fingerprint", lambda root: CANDIDATE
    )
    assert integration_module._cli([
        "fingerprint", "--repo-root", str(tmp_path),
    ]) == 0
    captured = capsys.readouterr()
    assert captured.out == CANDIDATE + "\n"
    assert captured.err == ""


class TestProductionBundleCLI:
    @staticmethod
    def prepare(tmp_path, monkeypatch, policy=IntegrationPolicy.OFF):
        root = tmp_path / "candidate"
        evidence = root / "Gepetto" / "E3" / "tests" / "test_cli_evidence.py"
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
        self, tmp_path, monkeypatch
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
        receipt_value = ExecutionReceipt.from_dict(
            json.loads(receipt_path.read_text(encoding="utf-8"))
        )
        assert receipt_value.batch_id == batch.id
        assert receipt_value.provider_result.outcome is ProviderOutcome.PASS
        assert receipt_value.execution_context == batch.required_context
        from gepetto_devinfra.quality.member_coverage import node_trace_path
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
        assert "Gepetto" in full
        assert ("-m", "not live") == tuple(full[full.index("Gepetto") + 1:][:2])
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
            lambda argv, cwd: SimpleNamespace(returncode=0, stdout="ok", stderr=""),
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
        state["phase"] = "VERIFIED"
        with pytest.raises(ContractError, match="does not authorize"):
            integration_module._require_locked_plan(
                root, plan, CANDIDATE, IntegrationPolicy.OFF
            )

    @pytest.mark.parametrize(
        "kind", ["sync", "retire"], ids=["sync", "retire"]
    )
    def test_a_foreign_operation_kind_never_authorizes_a_t3_batch(
        self, tmp_path, monkeypatch, kind
    ):
        """The discriminator is load-bearing, not decoration.

        Other run kinds also pause with an open index. None of them
        authorizes T3 evidence, and reading the payload off the wrong kind must
        be a refusal rather than a KeyError or, worse, a pass.
        """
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
            "operation_kind": kind,
            "phase": "INTEGRATING",
            kind: {"branch": "Lane1_Feature_BL999_Whatever"},
        }
        monkeypatch.setattr(integration_module, "_json_object", lambda path: state)
        with pytest.raises(ContractError, match="operation_kind"):
            integration_module._require_locked_plan(
                root, plan, CANDIDATE, IntegrationPolicy.OFF
            )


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
        "absent", "corrupt", "schema", "wrong_kind", "closed", "verified",
        "no_candidate", "wrong_candidate", "wrong_run", "no_run",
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
        elif fault == "verified": state["phase"] = "VERIFIED"
        elif fault == "no_candidate": payload["candidate"] = None
        elif fault == "wrong_candidate": payload["candidate"] = FOREIGN_CANDIDATE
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
        if fault == "no_run": assert "RESULT=BLOCKED" in captured.out
        assert not called, "T3 plan constructor was reached without authority"
        assert not output.parent.exists(), "refusal produced a T3 artifact"

    def test_exact_prepared_run_allows_plan_only(self, tmp_path, monkeypatch):
        _, _, args, output, _ = self.setup(tmp_path, monkeypatch)
        assert integration_module._cli(args) == 0
        plan = integration_module.EvidencePlan.from_dict(json.loads(output.read_text()))
        assert plan.requested_gate is GateLevel.T3
        assert plan.lifecycle is PlanLifecycle.INTEGRATION
        assert list(output.parent.iterdir()) == [output]

    @pytest.mark.parametrize("drift", ["closed", "run", "candidate", "metadata"])
    def test_authority_drift_during_planning_blocks_write(
        self, tmp_path, monkeypatch, capsys, drift,
    ):
        state, path, args, output, _ = self.setup(tmp_path, monkeypatch)
        original = integration_module.plan_integration

        def changing_plan(*a, **kw):
            plan = original(*a, **kw)
            if drift == "closed": state["phase"] = "ABORTED"
            elif drift == "run": state["run_id"] = "other-run"
            elif drift == "candidate": state["integrate"]["candidate"] = FOREIGN_CANDIDATE
            else: state["timestamps"] = {"updated": "changed"}
            path.write_text(json.dumps(state), encoding="utf-8")
            return plan

        monkeypatch.setattr(integration_module, "plan_integration", changing_plan)
        assert integration_module._cli(args) == 2
        assert "[BLOCKED]" in capsys.readouterr().err
        assert not output.parent.exists()


class TestCandidateMessagePrecision:
    """Concept 2.7 (a). Both faults produced the same dead-end message
    before: an operator who pasted the wrong 64-hex value and one who pasted a
    12-hex abbreviation were told the same thing and could not tell which had
    happened."""

    LIVE = "b" * 64

    def test_wrong_full_length_value_prints_supplied_against_live(
        self, tmp_path, monkeypatch, capsys
    ):
        # Replay (1): CANDIDATE_IDENTITY pasted where the fingerprint belongs.
        # Both are 64 hex, so only printing them apart identifies the fault.
        monkeypatch.setattr(
            integration_module, "candidate_fingerprint", lambda root: self.LIVE
        )
        code = integration_module._cli([
            "plan", *cli_base(tmp_path), "--master-ref", "master",
            "--output", str(tmp_path / "plan.json"),
        ])
        captured = capsys.readouterr()
        assert code == 2
        assert "prepared candidate fingerprint changed before T3 operation" in captured.err
        assert f"supplied (--candidate): {CANDIDATE}" in captured.err
        assert f"live (recomputed):      {self.LIVE}" in captured.err
        assert "CANDIDATE_IDENTITY" in captured.err
        # The shape complaint must NOT appear: this value is perfectly well formed.
        assert "must be 64 lowercase hex characters" not in captured.err

    def test_a_twelve_hex_abbreviation_takes_the_shape_path_instead(
        self, tmp_path, monkeypatch, capsys
    ):
        # Replay (2): the abbreviated sha an operator reads off a git log.
        monkeypatch.setattr(
            integration_module, "candidate_fingerprint", lambda root: self.LIVE
        )
        code = integration_module._cli([
            "plan",
            "--repo-root", str(tmp_path),
            "--candidate", "abc123def456",
            "--execution-owner", "PL/Operator",
            "--policy", "off",
            "--master-ref", "master",
            "--output", str(tmp_path / "plan.json"),
        ])
        captured = capsys.readouterr()
        assert code == 2
        assert "candidate fingerprint must be 64 lowercase hex characters" in captured.err
        assert "length:   12 (expected 64)" in captured.err
        assert "'abc123def456'" in captured.err
        # Distinct from the staleness path: nothing was compared against live.
        assert "changed before T3 operation" not in captured.err

    def test_both_faults_end_in_a_blocked_result_block(
        self, tmp_path, monkeypatch, capsys
    ):
        monkeypatch.setattr(
            integration_module, "candidate_fingerprint", lambda root: self.LIVE
        )
        assert integration_module._cli([
            "plan", *cli_base(tmp_path), "--master-ref", "master",
            "--output", str(tmp_path / "plan.json"),
        ]) == 2
        out = capsys.readouterr().out
        assert "RESULT=BLOCKED" in out
        assert "EXIT_CODE=2" in out
        assert "RECEIPT_PATH=" in out


class TestIntegrationResultBlock:
    """D8 on the T3 paths. RECEIPT_DIGEST/OUTCOME are untouched -- the block is
    added alongside them, because existing T3 consumers already parse those."""

    def test_a_successful_execute_keeps_its_old_lines_and_gains_the_block(
        self, tmp_path, monkeypatch, capsys
    ):
        root, catalog, plan, plan_path = TestProductionBundleCLI.prepare(
            tmp_path, monkeypatch
        )
        receipt_path = tmp_path / "receipt.json"
        code = integration_module._cli([
            "execute", *cli_base(root), "--plan", str(plan_path),
            "--batch", plan.batches[0].id, "--powershell", sys.executable,
            "--output", str(receipt_path),
        ])
        out = capsys.readouterr().out
        assert code == 0
        assert "RECEIPT_DIGEST=" in out
        assert "OUTCOME=PASS" in out
        assert "RESULT=PASS" in out
        assert "EXIT_CODE=0" in out
        assert f"RECEIPT_PATH={receipt_path}" in out

    def test_the_fingerprint_query_stays_blockless(self, tmp_path, monkeypatch, capsys):
        """dev-lanes.ps1's Get-CandidateFingerprint requires stdout to be exactly
        one 64-hex line, so this subcommand must never gain a block."""
        monkeypatch.setattr(
            integration_module, "candidate_fingerprint", lambda root: CANDIDATE
        )
        assert integration_module._cli(["fingerprint", "--repo-root", str(tmp_path)]) == 0
        captured = capsys.readouterr()
        assert captured.out == CANDIDATE + "\n"
        assert "RESULT=" not in captured.out

    def test_an_unexpected_exception_is_error_with_its_traceback(
        self, tmp_path, monkeypatch, capsys
    ):
        def boom(root):
            raise RuntimeError("fingerprint probe defect")

        monkeypatch.setattr(integration_module, "candidate_fingerprint", boom)
        code = integration_module._cli([
            "plan", *cli_base(tmp_path), "--master-ref", "master",
            "--output", str(tmp_path / "plan.json"),
        ])
        captured = capsys.readouterr()
        assert code == 3
        assert "RESULT=ERROR" in captured.out
        assert "EXIT_CODE=3" in captured.out
        assert "RuntimeError: fingerprint probe defect" in captured.err
        assert "Traceback (most recent call last)" in captured.err


class TestIntegrationPlanning:
    def test_prepared_candidate_gets_fresh_integration_t3_plan(self, catalog):
        plan = t3(catalog)
        assert plan.lifecycle is PlanLifecycle.INTEGRATION
        assert plan.requested_gate is GateLevel.T3
        assert plan.source_identity == integration_identity(CANDIDATE, catalog.digest)

    def test_bounded_t3_has_no_intrinsic_full_pytest(self, catalog):
        plan = t3(catalog)
        assert plan.family_ids == ("bounded.pytest",)
        assert {batch.provider for batch in plan.batches} == {PYTEST_PROVIDER}
        validate_integration_plan(
            plan, catalog, CANDIDATE, policy=IntegrationPolicy.OFF
        )

    def test_policy_on_requires_candidate_bound_full_pytest(self, catalog):
        bounded = t3(catalog)
        with pytest.raises(ContractError, match="requires Full pytest"):
            validate_integration_plan(
                bounded, catalog, CANDIDATE,
                policy=IntegrationPolicy.REQUIRE_FULL_PYTEST,
            )
        policy_plan = t3(
            catalog, policy=IntegrationPolicy.REQUIRE_FULL_PYTEST
        )
        # BL-147 AP-1b: the policy's root run plus its world counterpart.
        assert {batch.provider for batch in policy_plan.batches} == {
            FULL_PYTEST_PROVIDER, ASSESSMENT_PYTEST_PROVIDER,
        }
        validate_integration_plan(
            policy_plan, catalog, CANDIDATE,
            policy=IntegrationPolicy.REQUIRE_FULL_PYTEST,
        )

    def test_policy_off_does_not_redefine_t3(self, catalog):
        bounded = t3(catalog)
        validate_integration_plan(
            bounded, catalog, CANDIDATE, policy=IntegrationPolicy.OFF
        )

    def test_t3_pytest_provider_keeps_explicit_xdist(self, catalog):
        plan = t3(catalog)
        calls = []
        execute_integration_batch(
            plan=plan,
            catalog=catalog,
            candidate_fingerprint=CANDIDATE,
            policy=IntegrationPolicy.OFF,
            batch_id=plan.batches[0].id,
            actual_context=plan.batches[0].required_context,
            lane_root=Path(r"D:\integration"),
            canonical_python=Path(r"D:\python.exe"),
            powershell_path=Path("pwsh.exe"),
            candidate_probe=lambda: CANDIDATE,
            runner=lambda argv, cwd: (
                calls.append(argv)
                or write_covering_trace_from_argv(argv, plan.batches[0])
                or SimpleNamespace(returncode=0, stdout="ok", stderr="")
            ),
        )
        assert any(item.startswith("--basetemp=") for item in calls[0])
        assert plan.plan_digest[-16:] in next(
            item for item in calls[0] if item.startswith("--basetemp=")
        )
        assert calls[0][-3:] == ("-q", "-n", "auto")

    def test_diagnostic_only_family_has_no_batch_and_does_not_block(self, catalog):
        plan = t3(catalog, "diagnostic.py")
        assert plan.family_ids == ("optional.diagnostic",)
        assert plan.batches == ()
        bundle = IntegrationBundle.create(
            plan=plan, policy=IntegrationPolicy.OFF, receipts=()
        )
        assert validate_integration_bundle(
            plan=plan,
            catalog=catalog,
            candidate_fingerprint=CANDIDATE,
            policy=IntegrationPolicy.OFF,
            bundle=bundle,
        ) == ()

    def test_identical_corrected_inputs_have_stable_plan_identity(self, catalog):
        assert t3(catalog).plan_digest == t3(catalog).plan_digest


    @pytest.mark.parametrize("path", ["bounded.py", "powershell.py"])
    def test_t3_reuses_trace_progress_without_changing_receipt(self, catalog, tmp_path, path):
        import io
        import json
        import time

        from gepetto_devinfra.quality.member_coverage import node_trace_path, progress_path

        plan = t3(catalog, path)
        batch = plan.batches[0]
        stream = io.StringIO()
        def run(timing):
            def runner(argv, cwd):
                if path == "bounded.py":
                    trace = node_trace_path(plan, batch)
                    progress_path(trace).write_text(json.dumps({
                        "schema": "gepetto-node-progress-v2", "reported": 2,
                        "completed": 1, "collected": 2, "elapsed": 0.1,
                        "first_report_epoch": time.time(), "in_flight": [],
                        "in_flight_count": 0,
                    }), encoding="utf-8")
                    if timing:
                        deadline = time.monotonic() + 8
                        while " 1/2 " not in stream.getvalue() and time.monotonic() < deadline:
                            time.sleep(.02)
                        assert "[*] T3 | " in stream.getvalue() and " | 1/2 | " in stream.getvalue()
                    write_covering_trace_from_argv(argv, batch)
                return SimpleNamespace(returncode=0, stdout="ok", stderr="")
            return execute_integration_batch(
                plan=plan, catalog=catalog, candidate_fingerprint=CANDIDATE,
                policy=IntegrationPolicy.OFF, batch_id=batch.id,
                actual_context=batch.required_context, lane_root=tmp_path,
                canonical_python=Path(sys.executable), powershell_path=Path("pwsh.exe"),
                candidate_probe=lambda: CANDIDATE, runner=runner,
                timing=timing, timing_stream=stream, timing_db=tmp_path / "timing.sqlite3",
            )
        quiet = run(False)
        assert stream.getvalue() == ""
        loud = run(True)
        # Phases are measurements (BL-147 AP-5); everything else is identical.
        assert {k: v for k, v in quiet.to_dict().items() if k not in ("phases", "receipt_digest")} == {
            k: v for k, v in loud.to_dict().items() if k not in ("phases", "receipt_digest")
        }
        assert "\r" not in stream.getvalue() and "\x1b" not in stream.getvalue()
        if path == "bounded.py":
            assert "[*] node " in stream.getvalue()
        else:
            assert "%" not in stream.getvalue() and "nodes reported" not in stream.getvalue()


class TestBundleValidation:
    def test_exact_complete_bundle_passes(self, catalog):
        plan = t3(catalog)
        bundle = complete_bundle(plan, catalog)
        accepted = validate_integration_bundle(
            plan=plan,
            catalog=catalog,
            candidate_fingerprint=CANDIDATE,
            policy=IntegrationPolicy.OFF,
            bundle=bundle,
        )
        assert len(accepted) == 1
        assert accepted[0].outcome is ProviderOutcome.PASS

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
        with pytest.raises(ContractError, match="stale or foreign"):
            validate_integration_bundle(
                plan=plan, catalog=catalog,
                candidate_fingerprint=FOREIGN_CANDIDATE,
                policy=IntegrationPolicy.OFF, bundle=bundle,
            )
        states = iter((CANDIDATE, FOREIGN_CANDIDATE))
        mutated = receipt(
            plan, catalog, plan.batches[0], probe=lambda: next(states)
        )
        assert mutated.provider_result.outcome is ProviderOutcome.EXECUTION_ERROR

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

    @pytest.mark.parametrize("code", (1, 3))
    def test_fail_or_error_outcome_blocks(self, catalog, code):
        plan = t3(catalog)
        failed = receipt(plan, catalog, plan.batches[0], code=code)
        bundle = IntegrationBundle.create(
            plan=plan, policy=IntegrationPolicy.OFF, receipts=(failed,)
        )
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
            "Gepetto/E3/devtools/tests/test_dev_lanes.py",
            "pytest:Gepetto/E3/devtools/tests/test_dev_lanes.py::TestAbort",
            deselected_markers=("process",),
        )
        extended = fixture_catalog(
            1,
            catalog.families + (heavy,),
            catalog.provider_contexts,
            catalog.owner_boundaries,
        )
        plan = plan_integration(
            changeset(extended, "Gepetto/E3/devtools/tests/test_dev_lanes.py"),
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
        assert argv[argv.index("Gepetto") + 1:argv.index("Gepetto") + 3] == ["-m", "not live"]

    def test_a_member_the_integration_run_would_drop_cannot_be_bound_to_it(self, catalog):
        """The `live` half, which the integration run does still deselect. No
        real member declares it -- the catalog test forbids live evidence
        outright -- so the refusal is proven against a catalog that does."""
        dropped = family(
            "bounded.live",
            "Gepetto/Epoptis/dependency_reporting/live_tests/test_live_smoke.py",
            "pytest:Gepetto/Epoptis/dependency_reporting/live_tests/test_live_smoke.py",
            deselected_markers=("live",),
        )
        extended = fixture_catalog(
            1,
            catalog.families + (dropped,),
            catalog.provider_contexts,
            catalog.owner_boundaries,
        )
        plan = plan_integration(
            changeset(extended, "Gepetto/Epoptis/dependency_reporting/live_tests/test_live_smoke.py"),
            extended, CANDIDATE, policy=IntegrationPolicy.REQUIRE_FULL_PYTEST,
        )
        with pytest.raises(ContractError, match="cannot attest member"):
            validate_integration_plan(
                plan, extended, CANDIDATE, policy=IntegrationPolicy.REQUIRE_FULL_PYTEST,
            )

    def test_an_untriggered_process_family_is_not_claimed_at_t3_either(self, catalog):
        """Provenance applies identically at T3. A candidate diff that touches no
        tooling leaves the matrix unclaimed -- the policy batch still executes it
        as part of the complete catalog, but the plan does not oblige itself to
        prove evidence nothing pointed at."""
        heavy = family(
            "bounded.process",
            "Gepetto/E3/devtools/tests/test_dev_lanes.py",
            "pytest:Gepetto/E3/devtools/tests/test_dev_lanes.py::TestAbort",
            deselected_markers=("process",),
        )
        extended = fixture_catalog(
            1,
            catalog.families + (heavy,),
            catalog.provider_contexts,
            catalog.owner_boundaries,
        )
        plan = plan_integration(
            changeset(extended, "unmapped.py"), extended, CANDIDATE,
            policy=IntegrationPolicy.REQUIRE_FULL_PYTEST,
        )
        assert "bounded.process" in plan.family_ids
        assert "bounded.process" not in plan.triggered_family_ids
        validate_integration_plan(
            plan, extended, CANDIDATE, policy=IntegrationPolicy.REQUIRE_FULL_PYTEST,
        )



class TestT3UsesTheSharedHelpers:
    """BL-147 AP-5 (PL R6): one runner, one receipt assembly, one timing block."""

    def test_the_t3_batch_runs_through_the_execution_helpers(self, catalog, tmp_path, monkeypatch):
        from gepetto_devinfra.quality import execution as execution_module

        plan = t3(catalog)
        batch = plan.batches[0]
        called: dict[str, int] = {}

        def spy(name):
            original = getattr(integration_module, name)

            def wrapper(*args, **kwargs):
                called[name] = called.get(name, 0) + 1
                return original(*args, **kwargs)
            monkeypatch.setattr(integration_module, name, wrapper)
            assert original is getattr(execution_module, name), f"{name} is not the shared one"

        for name in ("provider_launch", "assemble_receipt", "record_timing", "provider_timeout"):
            spy(name)
        output = tmp_path / "t3-receipt.json"

        def runner(argv, cwd):
            write_covering_trace_from_argv(argv, batch)
            return SimpleNamespace(returncode=0, stdout="t3 ok", stderr="")

        value = execute_integration_batch(
            plan=plan, catalog=catalog, candidate_fingerprint=CANDIDATE,
            policy=IntegrationPolicy.OFF, batch_id=batch.id,
            actual_context=batch.required_context, lane_root=tmp_path / "lane",
            canonical_python=Path(sys.executable), powershell_path=Path("pwsh.exe"),
            candidate_probe=lambda: CANDIDATE, runner=runner,
            timing_db=tmp_path / "timing.sqlite3", receipt_output=output,
        )
        assert called == {
            "provider_launch": 1, "assemble_receipt": 1, "record_timing": 1,
            "provider_timeout": 1,
        }
        assert value.provider_result.outcome is ProviderOutcome.PASS
        assert "full_output=" in value.provider_result.detail
        assert "t3 ok" in output.with_suffix(".output.txt").read_text(encoding="utf-8")
        assert output.with_suffix(".timing.json").is_file(), "T3 now writes its sidecar too"
        assert [name for name, _s, _us in value.phases][0] == "validate"

    def test_the_default_t3_runner_is_the_bounded_one(self):
        import inspect

        source = inspect.getsource(integration_module._default_runner)
        assert "run_bounded(" in source and "subprocess.run(" not in source

    def test_a_t3_timeout_is_blocked_exit_two(self, tmp_path, monkeypatch):
        from gepetto_devinfra.quality import execution as execution_module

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
