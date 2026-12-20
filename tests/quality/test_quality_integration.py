"""Candidate-bound integration planning and evidence acceptance proofs."""

from __future__ import annotations
from tests.catalog_fixture import fixture_catalog

from tests.product_reference import reference

import json
import os
import sys
from tests.catalog_fixture import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

import os_devinfra.quality.integration as integration_module
from os_devinfra.quality.temp_root import pinned_t3_run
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
#: The controller run every T3 path in these tests belongs to (BL-206 AP-A3).
T3_RUN = "run:" + "c" * 32
#: `--run-id` is the integration CLI's own option: it precedes the subcommand.
T3_RUN_ARGS = ("--run-id", T3_RUN)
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
        runner=runner, timing=False, run_id=T3_RUN,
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
        from tests.process_support import accept_world_environment
        accept_world_environment(monkeypatch)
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
        # The authority stand-in: the run a real control state would name, and
        # the common dir its producers register in (BL-206 AP-A3).
        monkeypatch.setattr(
            integration_module, "_require_locked_plan",
            lambda root, plan, candidate, policy, run_id: {"run_id": run_id},
        )
        monkeypatch.setattr(
            integration_module, "_control_directory", lambda root: tmp_path / "common",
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
            *T3_RUN_ARGS, "execute", *cli_base(root), "--plan", str(plan_path),
            "--batch", batch.id, "--powershell", sys.executable,
            "--output", str(receipt_path),
        ]
        assert integration_module._cli(execute_args) == 0
        out = capsys.readouterr().out
        for field in ("RECEIPT_DIGEST=", "OUTCOME=PASS"):
            assert field in out
        # BL-206 AP-A3: execute requires --run-id, so a wrapper always composes
        # the run and speaks last; the D8 block is the wrapper's, never this CLI's.
        assert "RESULT=" not in out and "EXIT_CODE=" not in out
        assert receipt_path.with_suffix(".timing.json").is_file()
        assert "passed" in receipt_path.with_suffix(".output.txt").read_text(encoding="utf-8")
        receipt_value = ExecutionReceipt.from_dict(
            json.loads(receipt_path.read_text(encoding="utf-8"))
        )
        assert receipt_value.batch_id == batch.id
        assert receipt_value.provider_result.outcome is ProviderOutcome.PASS
        assert receipt_value.execution_context == batch.required_context
        from os_devinfra.quality.member_coverage import node_trace_path
        with pinned_t3_run(T3_RUN):  # the CLI ran under this run's binding
            assert not node_trace_path(plan, batch).exists()
        assert "validated_members=" in receipt_value.provider_result.detail

        assemble_args = [
            *T3_RUN_ARGS, "assemble", *cli_base(root), "--plan", str(plan_path),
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
            *T3_RUN_ARGS, "assemble", *cli_base(root), "--plan", str(plan_path),
            "--output", str(bundle_path),
        ]) == 2
        assert not bundle_path.exists()

        monkeypatch.setattr(
            integration_module, "_default_runner",
            lambda argv, cwd: SimpleNamespace(returncode=1, stdout="", stderr="failed"),
        )
        receipt_path = tmp_path / "failed-receipt.json"
        assert integration_module._cli([
            *T3_RUN_ARGS, "execute", *cli_base(root), "--plan", str(plan_path),
            "--batch", plan.batches[0].id, "--powershell", sys.executable,
            "--output", str(receipt_path),
        ]) == 1
        assert ExecutionReceipt.from_dict(
            json.loads(receipt_path.read_text(encoding="utf-8"))
        ).provider_result.outcome is ProviderOutcome.FAIL
        assert integration_module._cli([
            *T3_RUN_ARGS, "assemble", *cli_base(root), "--plan", str(plan_path),
            "--receipt", str(receipt_path), "--output", str(bundle_path),
        ]) == 2
        assert not bundle_path.exists()

    @pytest.mark.parametrize("packaged", ["none", "--powershell", "path"])
    def test_a_packaged_pwsh_is_warned_per_batch_never_refused(
        self, tmp_path, monkeypatch, capsys, packaged, attempt_job_only_in_children
    ):
        """BL-206 AP-A3 (PL ruling on WO-206-A3b4, residual (iii)): Windows
        starts a packaged (WindowsApps) pwsh outside the attempt job. `execute`
        names that per batch -- run, batch, which pwsh -- and still produces;
        an ordinary pwsh draws no line."""
        import os

        root, _, plan, plan_path = self.prepare(tmp_path, monkeypatch)
        apps = tmp_path / "Program Files" / "WindowsApps" / "Microsoft.PowerShell_7.7.1.0_x64__8w"
        plain = tmp_path / "PowerShell" / "7"
        for directory in (apps, plain):
            directory.mkdir(parents=True)
            (directory / "pwsh.exe").write_bytes(b"")
        first = apps if packaged == "path" else plain
        monkeypatch.setenv("PATH", os.pathsep.join([str(first), os.environ["PATH"]]))
        powershell = apps / "pwsh.exe" if packaged == "--powershell" else Path(sys.executable)
        receipt_path = tmp_path / "receipt.json"
        batch = plan.batches[0].id
        assert integration_module._cli([
            *T3_RUN_ARGS, "execute", *cli_base(root), "--plan", str(plan_path),
            "--batch", batch, "--powershell", str(powershell), "--output", str(receipt_path),
        ]) == 0
        assert receipt_path.is_file()
        assert attempt_job_only_in_children == ["contain_attempt"]  # before any claim or spawn
        warned = [line for line in capsys.readouterr().err.splitlines()
                  if "T3_PACKAGED_POWERSHELL" in line]
        if packaged == "none":
            assert warned == []
        else:
            source = "--powershell" if packaged == "--powershell" else "pwsh on the providers' PATH"
            assert warned == [
                f"[WARN] T3_PACKAGED_POWERSHELL run={T3_RUN} batch={batch}: {source} is a "
                "packaged (WindowsApps) pwsh; processes started through a packaged pwsh are "
                "not ended with the attempt"]

    @pytest.mark.parametrize("foreign", ["unregistered-copy", "another-run"])
    def test_assemble_reads_only_receipts_registered_to_its_run(
        self, tmp_path, monkeypatch, capsys, foreign
    ):
        """BL-206 AP-A3: a receipt this run's producer did
        not register for a batch of the locked plan never enters a bundle --
        neither a byte-identical copy elsewhere nor the right file under another
        run's id."""
        root, _, plan, plan_path = self.prepare(tmp_path, monkeypatch)
        receipt_path = tmp_path / "receipt.json"
        assert integration_module._cli([
            *T3_RUN_ARGS, "execute", *cli_base(root), "--plan", str(plan_path),
            "--batch", plan.batches[0].id, "--powershell", sys.executable,
            "--output", str(receipt_path),
        ]) == 0
        capsys.readouterr()
        given, run_args = receipt_path, T3_RUN_ARGS
        if foreign == "unregistered-copy":
            given = tmp_path / "elsewhere" / "receipt.json"
            given.parent.mkdir()
            given.write_bytes(receipt_path.read_bytes())
        else:
            run_args = ("--run-id", TestRunSpecificT3Paths.RUN_B)
        bundle_path = tmp_path / "bundle.json"
        assert integration_module._cli([
            *run_args, "assemble", *cli_base(root), "--plan", str(plan_path),
            "--receipt", str(given), "--output", str(bundle_path),
        ]) == 2
        assert "is not registered to run" in capsys.readouterr().err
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
            *T3_RUN_ARGS, "execute", *cli_base(root), *common, "--batch", "batch:foreign",
        ]) == 2
        monkeypatch.setattr(
            integration_module, "_actual_privilege",
            lambda: PrivilegeLevel.ELEVATED,
        )
        assert integration_module._cli([
            *T3_RUN_ARGS, "execute", *cli_base(root), "--plan", str(plan_path),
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
            *T3_RUN_ARGS, "execute", *foreign, *common, "--batch", plan.batches[0].id,
        ]) == 2
        wrong_owner = cli_base(root)
        wrong_owner[wrong_owner.index("PL/Operator")] = "foreign-owner"
        assert integration_module._cli([
            *T3_RUN_ARGS, "execute", *wrong_owner, *common, "--batch", plan.batches[0].id,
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
                *T3_RUN_ARGS, "execute", *policy_args, "--plan", str(plan_path),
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
            *T3_RUN_ARGS, "assemble", *policy_args, "--plan", str(plan_path),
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
            *T3_RUN_ARGS, "execute", *cli_base(root), "--plan", str(plan_path),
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
            *T3_RUN_ARGS, "assemble", *cli_base(root), "--plan", str(plan_path),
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
        # BL-206 AP-A3: the one common-directory resolver, stood in; the subject
        # here is the locked-plan comparison, not resolution.
        monkeypatch.setattr(integration_module, "_control_directory", lambda root: root / ".git")
        state = {
            "schema_version": 1,
            "devinfra": {"source_root": str(root), "revision": "1" * 40, "export_identity": "sha256:" + "2" * 64},
            "operation_kind": "integrate",
            "phase": "INTEGRATING",
            "run_id": T3_RUN,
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
            root, plan, CANDIDATE, IntegrationPolicy.OFF, T3_RUN
        )
        # BL-206 AP-A3: the state must be the invocation's own run, never merely
        # a run that locked the same plan.
        for invoked in ("run:" + "d" * 32, ""):
            with pytest.raises(ContractError, match="RUN_BINDING_MISMATCH: this T3 command belongs"):
                integration_module._require_locked_plan(
                    root, plan, CANDIDATE, IntegrationPolicy.OFF, invoked)
        original = json.dumps(state)
        for section, field, value, message in (
            (None, "phase", "VERIFIED", "does not authorize"),
            (None, "operation_kind", "sync", "operation_kind"),
            (None, "run_id", "run:" + "e" * 32, "RUN_BINDING_MISMATCH: this T3 command belongs"),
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
                integration_module._require_locked_plan(
                    root, plan, CANDIDATE, IntegrationPolicy.OFF, T3_RUN)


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
        monkeypatch.setattr(integration_module, "_control_directory", lambda root: common)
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
        claim = output.with_name(output.name + ".t3claim")  # BL-206 AP-A3: the plan's claim
        owned = claim.with_name(claim.name + ".owned")  # and its confirmed ownership (A3b5)
        assert sorted(output.parent.iterdir()) == [output, claim, owned]
        assert json.loads(claim.read_text(encoding="utf-8"))["run_id"] == "prepared-run"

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
                run_id=T3_RUN,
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
        with pinned_t3_run(T3_RUN):  # BL-206 AP-A3: the trace argv names a run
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
            *T3_RUN_ARGS, "execute", *cli_base(root), "--plan", str(plan_path),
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
            *T3_RUN_ARGS, "execute", *cli_base(root), "--plan", str(plan_path),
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
            *T3_RUN_ARGS, "execute", *cli_base(root), "--plan", str(plan_path),
            "--batch", batch.id, "--powershell", sys.executable,
            "--output", str(output), "--timeout-decision", text,
        ]) == 2
        assert not output.exists()
        assert "TIMEOUT_DECISION_INVALID" in capsys.readouterr().err


class TestRunSpecificT3Paths:
    """BL-206 AP-A3: every T3 path is one run's own."""

    RUN_B = "run:" + "d" * 32

    @staticmethod
    def development_twin(plan):
        """The same batches under a DEVELOPMENT plan, lane id `integration` included."""
        from os_devinfra.quality.contracts import EvidencePlan

        return EvidencePlan.create(
            requested_gate=GateLevel.T1, lifecycle=PlanLifecycle.DEVELOPMENT,
            source_identity=plan.source_identity, catalog_digest=plan.catalog_digest,
            family_ids=plan.family_ids, triggered_family_ids=plan.triggered_family_ids,
            reasons=plan.reasons, batches=plan.batches,
        )

    def test_a_t3_path_without_a_bound_run_is_refused(self):
        from os_devinfra.quality.member_coverage import (
            node_trace_path,
            prepare_node_trace,
        )

        plan = t3(synthetic_catalog())
        batch = plan.batches[0]
        for derive in (integration_module.t3_basetemp, node_trace_path, prepare_node_trace):
            with pytest.raises(ContractError, match="T3_RUN_BINDING_REQUIRED"):
                derive(plan, batch)

    def test_two_runs_derive_disjoint_paths_of_the_earlier_length(self):
        from os_devinfra.quality.member_coverage import node_trace_path
        from os_devinfra.quality.temp_root import resolve_temp_root

        plan = t3(synthetic_catalog())
        batch = plan.batches[0]
        derived = {}
        for run in (T3_RUN, self.RUN_B):
            with pinned_t3_run(run):
                derived[run] = (integration_module.t3_basetemp(plan, batch),
                                node_trace_path(plan, batch))
        (base_a, trace_a), (base_b, trace_b) = derived[T3_RUN], derived[self.RUN_B]
        assert base_a != base_b and trace_a != trace_b
        assert base_a.name.startswith("c" * 16 + "-") and base_b.name.startswith("d" * 16 + "-")
        # The trace lies beside its basetemp, under the T3 root.
        assert trace_a == base_a.with_name(base_a.name + ".nodeids")
        root = resolve_temp_root()
        assert base_a.relative_to(root).parts[0] == "gepetto-t3"
        # The earlier name was `<plan16>-<token20>`: the run token takes the plan
        # digest's place, so no basetemp grows and the trace is 8 characters
        # shorter (`gepetto-t3` for `gepetto-node-trace`).
        earlier = (root / "gepetto-t3" / base_a.parent.name
                   / f"{plan.plan_digest[-16:]}-{batch.id.partition(':')[2]}")
        assert len(str(base_a)) == len(str(earlier))
        assert len(str(trace_a)) == len(str(earlier.parent.parent.parent / "gepetto-node-trace"
                                             / base_a.parent.name / (earlier.name + ".nodeids"))) - 8

    def test_development_traces_stay_apart_whatever_the_lane_id(self):
        from os_devinfra.quality.member_coverage import lane_key, node_trace_path

        plan = t3(synthetic_catalog())
        development = self.development_twin(plan)
        batch = development.batches[0]
        assert lane_key(batch.required_context) == "lane-integration"
        unbound = node_trace_path(development, batch)
        with pinned_t3_run(T3_RUN):
            assert node_trace_path(development, batch) == unbound
            t3_trace = node_trace_path(plan, plan.batches[0])
        assert unbound.parent.parent.name == "gepetto-node-trace"
        assert unbound.name.startswith(development.plan_digest[-16:] + "-")
        assert t3_trace.parent.parent.name == "gepetto-t3"

    def test_a_binding_admits_only_one_controller_run(self):
        for bad in ("", "prepared-run", "run:" + "C" * 32, "run:" + "c" * 31):
            with pytest.raises(ContractError, match="T3_RUN_BINDING_REFUSED"):
                with pinned_t3_run(bad):
                    pass
        with pinned_t3_run(T3_RUN):
            with pinned_t3_run(T3_RUN):
                pass
            with pytest.raises(ContractError, match="T3_RUN_BINDING_REFUSED"):
                with pinned_t3_run(self.RUN_B):
                    pass

    def test_the_executor_refuses_a_call_without_its_run_before_anything_runs(self):
        catalog = synthetic_catalog()
        plan = t3(catalog)
        batch = plan.batches[0]
        with pytest.raises(ContractError, match="T3_RUN_BINDING_REFUSED"):
            execute_integration_batch(
                plan=plan, catalog=catalog, candidate_fingerprint=CANDIDATE,
                policy=IntegrationPolicy.OFF, batch_id=batch.id,
                actual_context=batch.required_context, lane_root=Path("."),
                canonical_python=Path("python"), powershell_path=Path("pwsh"),
                candidate_probe=lambda: CANDIDATE,
                runner=lambda *args: pytest.fail("a provider ran without a run"),
            )

    @pytest.mark.parametrize("command", ["plan", "execute", "assemble"])
    def test_a_t3_producer_without_run_id_is_refused(self, tmp_path, capsys, command):
        output = tmp_path / "out" / "artifact.json"
        extra = {
            "plan": ["--master-ref", "master"],
            "execute": ["--plan", str(tmp_path / "plan.json"), "--batch", "batch:x",
                        "--powershell", sys.executable],
            "assemble": ["--plan", str(tmp_path / "plan.json")],
        }[command]
        assert integration_module._cli(
            [command, *cli_base(tmp_path), *extra, "--output", str(output)]) == 2
        captured = capsys.readouterr()
        assert f"T3 {command} requires --run-id" in captured.err
        assert "RESULT=BLOCKED" in captured.out
        assert not output.parent.exists()

    def test_a_missing_timing_is_named_by_run_and_batch(self):
        from os_devinfra.quality.gate_timing import (
            NO_BASELINE,
            STORE_BLOCKED,
            BatchReport,
        )

        def report(status, reason):
            return BatchReport(status, 1.0, None, None, (), False, reason, ())

        warn = integration_module.t3_timing_warning
        assert warn(None, T3_RUN, "batch:a") == (
            f"[WARN] T3_TIMING_NOT_CAPTURED run={T3_RUN} batch=batch:a: no timing "
            "observation was produced (see the line above); nothing was stored")
        for blocked in (report(STORE_BLOCKED, "database is locked"),
                        report(NO_BASELINE, "store unavailable")):
            assert warn(blocked, T3_RUN, "batch:a") == (
                f"[WARN] T3_TIMING_STORE_UNAVAILABLE run={T3_RUN} batch=batch:a: "
                f"{blocked.reason}; this batch's timing was not stored")
        for stored in (report(NO_BASELINE, "no stored run"), report(NO_BASELINE, "store unreadable")):
            assert warn(stored, T3_RUN, "batch:a") == ""


class TestRunSpecificClaims:
    """BL-206 AP-A3: no producer takes a path from another run."""

    @staticmethod
    def produce(tmp_path, anchor, run, kind=None):
        from os_devinfra.quality import t3_cleanup

        return t3_cleanup.produce(tmp_path, kind or t3_cleanup.KIND_PLAN, anchor, lambda: run,
                                  common=tmp_path / "common", wait=0)

    def test_another_runs_claim_is_refused_and_left_as_it_was(self, tmp_path):
        anchor = tmp_path / "payload" / "evidence-plan.json"
        with self.produce(tmp_path, anchor, T3_RUN):
            anchor.write_text("{}", encoding="utf-8")
        claim = anchor.with_name(anchor.name + ".t3claim")
        held = claim.read_bytes()
        with pytest.raises(ContractError, match=f"claimed by run {T3_RUN}; a T3 path is never shared"):
            with self.produce(tmp_path, anchor, TestRunSpecificT3Paths.RUN_B):
                pytest.fail("produced under another run's claim")
        assert claim.read_bytes() == held and anchor.read_text(encoding="utf-8") == "{}"
        # WO-206-A3b5: the note is written first and taken back on refusal; the
        # run's bare registration stays for that run's own cleanup.
        refused = tmp_path / "common" / "gepetto-devinfra" / "t3-cleanup" / "run-dddddddddddddddddddddddddddddddd"
        assert sorted(path.name for path in refused.iterdir()) == ["run.json"]
        with self.produce(tmp_path, anchor, T3_RUN):  # the run itself may produce again
            pass

    def test_files_without_a_claim_are_refused_and_nothing_is_left(self, tmp_path):
        from os_devinfra.quality import t3_cleanup

        anchor = tmp_path / "payload" / "receipt-batch-x.json"
        anchor.parent.mkdir()
        anchor.with_suffix(".timing.json").write_text("{}", encoding="utf-8")
        with pytest.raises(ContractError, match="holds 1 file\\(s\\) that no claim gives to a run"):
            with self.produce(tmp_path, anchor, T3_RUN, t3_cleanup.KIND_RECEIPT):
                pytest.fail("adopted unclaimed files")
        assert sorted(path.name for path in anchor.parent.iterdir()) == ["receipt-batch-x.timing.json"]


# --- BL-206 AP-A3 (WO-206-A3b4): claims, earlier writers and settled cleanup ---

_REPO_ROOT = Path(__file__).resolve().parents[2]
_BATCH_TOKEN = "f" * 20
_BATCH = "batch:" + _BATCH_TOKEN

#: A producer that dies (exit 9) at a named point of its claim's life. Run
#: under the base interpreter: the venv launcher keeps its own kill-on-close
#: job, which would end orphans and hide a missing attempt job.
_PRODUCER = """
import os, sys, time
from pathlib import Path
from os_devinfra.quality import t3_cleanup as c
point, kind, anchor, common, run, batch = sys.argv[1:7]
def die(*args, **kwargs):
    os._exit(9)
if point == "before-rename":
    c.os.rename = die
elif point == "before-lock":
    c._try_lock = die
elif point == "before-register":
    c._register = die
elif point == "before-marker":
    c._mark_attempt = die
with c.produce(Path(anchor), kind, Path(anchor), lambda: run, batch_id=batch, common=Path(common), wait=5):
    if kind == c.KIND_TEMP:
        Path(anchor).mkdir(parents=True, exist_ok=True)
    else:
        Path(anchor).write_text("partial" if point == "while-producing" else "{}")
    if point == "while-producing":
        os._exit(9)
if point == "linger":  # the attempt ended its production and still exists
    print("produced", flush=True)
    time.sleep(300)
"""

#: An executor that contains its attempt, produces a basetemp, leaves a
#: detached worker writing into it, releases its claim and stays alive.
_EXECUTOR = """
import json, os, subprocess, sys, time
from pathlib import Path
from os_devinfra.quality import t3_cleanup as c
anchor, common, run, batch, report = sys.argv[1:6]
c.contain_attempt()
worker_report = Path(report).with_suffix(".worker")
with c.produce(Path(anchor), c.KIND_TEMP, Path(anchor), lambda: run, batch_id=batch, common=Path(common)):
    Path(anchor).mkdir(parents=True, exist_ok=True)
    subprocess.Popen([sys.executable, "-B", "-c", (
        "import json, sys, time\\n"
        "from pathlib import Path\\n"
        "from os_devinfra.quality.t3_cleanup import process_identity\\n"
        # Heavy, as a real test worker is: Windows takes milliseconds to end it
        # (measured: up to 26 ms after the executor ended).
        "ballast = bytearray(600 * 1024 * 1024)\\n"
        "for i in range(0, len(ballast), 4096): ballast[i] = 1\\n"
        "Path(sys.argv[2]).write_text(json.dumps(process_identity()))\\n"
        "while True:\\n"
        "    (Path(sys.argv[1]) / 'written-by-worker.txt').write_text(str(time.time()))\\n"
        "    time.sleep(0.05)\\n"), anchor, str(worker_report)],
        creationflags=0x00000008, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL)
    while not worker_report.exists():
        time.sleep(0.05)
Path(report).write_text(json.dumps(c.process_identity()))
time.sleep(300)
"""


def _child(script, *args, wait=True):
    import os
    import site
    import subprocess

    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1",
               PYTHONPATH=os.pathsep.join([str(_REPO_ROOT), *site.getsitepackages()]))
    process = subprocess.Popen([getattr(sys, "_base_executable", sys.executable), "-B", "-c", script,
                                *map(str, args)], env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if wait:
        process.communicate(timeout=120)
    return process


class TestClaimHardening:
    """BL-206 AP-A3 (WO-206-A3b4). Ownership survives any interruption, cleanup
    reports only what it observed, and no earlier writer enters a run."""

    @staticmethod
    def produce(anchor, common, run=T3_RUN, kind=None, batch=_BATCH):
        from os_devinfra.quality import t3_cleanup

        return t3_cleanup.produce(anchor, kind or t3_cleanup.KIND_RECEIPT, anchor, lambda: run,
                                  batch_id=batch, common=common, wait=5)

    @staticmethod
    def released(common, run=T3_RUN, receipt=None, plan=None):
        """The run's archive, RELEASED: what cleanup binds a run's notes to."""
        from os_devinfra.quality import t3_cleanup

        archive = common / t3_cleanup.CONTROL_ARCHIVE_DIR / (t3_cleanup.safe_run(run) + ".json")
        archive.parent.mkdir(parents=True, exist_ok=True)
        archive.write_text(json.dumps({
            "run_id": run, "operation_kind": "integrate", "phase": "RELEASED",
            "integrate": {"plan": {"path": str(plan or common.parent / "payload" / "evidence-plan.json"),
                                   "plan_digest": "sha256:" + "0" * 64},
                          "batches": [{"id": _BATCH, "receipt": str(receipt) if receipt else ""}]},
        }), encoding="utf-8")

    @staticmethod
    def basetemp(tmp_path, run=T3_RUN):
        from os_devinfra.quality import t3_cleanup

        return (tmp_path / "temp" / t3_cleanup.T3_TEMP_ROOT / "lane-integration"
                / f"{t3_cleanup.run_token(run)}-{_BATCH_TOKEN}")

    @pytest.mark.parametrize(("earlier", "point"), [
        (None, "before-rename"), (None, "before-lock"), (None, "before-register"),
        (None, "while-producing"), ("complete", "before-marker"), ("complete", "while-producing"),
    ])
    def test_a_producer_killed_at_any_point_never_refuses_its_runs_retry(self, tmp_path, earlier, point):
        """Death during claim creation (first four) and during the
        re-acquisition of a retry (last two). The claim is absent or whole, the
        retry of the same run produces, and the original holder and time stay."""
        from os_devinfra.quality import t3_cleanup

        anchor, common = tmp_path / "payload" / "receipt-batch-x.json", tmp_path / "common"
        if earlier:
            assert _child(_PRODUCER, "none", t3_cleanup.KIND_RECEIPT, anchor, common, T3_RUN,
                          _BATCH).returncode == 0
        claim = t3_cleanup.claim_path(anchor)
        original = claim.read_bytes() if earlier else None
        assert _child(_PRODUCER, point, t3_cleanup.KIND_RECEIPT, anchor, common, T3_RUN,
                      _BATCH).returncode == 9
        if point == "before-rename":
            assert not claim.exists()  # absent, never half-written
        holder = claim.read_bytes() if claim.exists() else None
        if original is not None:
            assert holder == original  # a retry never rewrites the holder
        with self.produce(anchor, common):
            anchor.write_text("{}", encoding="utf-8")
        assert holder is None or claim.read_bytes() == holder
        assert json.loads(claim.read_text(encoding="utf-8"))["run_id"] == T3_RUN

    @pytest.mark.parametrize(("state", "content"), [("empty", b""), ("damaged", b'{"run_id": "run:')])
    def test_an_empty_or_damaged_claim_is_its_own_state(self, tmp_path, state, content):
        """Neither is read as a holder. Beside files of its group it
        refuses; over nothing it is replaced."""
        from os_devinfra.quality import t3_cleanup

        anchor, common = tmp_path / "payload" / "receipt-batch-x.json", tmp_path / "common"
        anchor.parent.mkdir()
        claim = t3_cleanup.claim_path(anchor)
        claim.write_bytes(content)
        anchor.write_text("{}", encoding="utf-8")
        with pytest.raises(ContractError, match=f"has an? {state} claim beside 1 file"):
            with self.produce(anchor, common):
                pytest.fail("produced beside files of unclear ownership")
        assert claim.read_bytes() == content and anchor.read_text(encoding="utf-8") == "{}"
        anchor.unlink()
        with self.produce(anchor, common):
            pass
        assert json.loads(claim.read_text(encoding="utf-8"))["run_id"] == T3_RUN

    def test_two_runs_sharing_a_token_never_share_a_path(self, tmp_path):
        """A run-token collision is refused, never taken over."""
        from os_devinfra.quality.temp_root import t3_run_token

        first, second = "run:" + "e" * 16 + "1" * 16, "run:" + "e" * 16 + "2" * 16
        tokens = []
        for run in (first, second):
            with pinned_t3_run(run):
                tokens.append(t3_run_token())
        assert tokens[0] == tokens[1]
        anchor = self.basetemp(tmp_path, first)
        assert anchor == self.basetemp(tmp_path, second)
        with self.produce(anchor, tmp_path / "common", first):
            anchor.mkdir(parents=True)
        with pytest.raises(ContractError, match=f"claimed by run {first}; a T3 path is never shared"):
            with self.produce(anchor, tmp_path / "common", second):
                pytest.fail("produced under a colliding run's claim")

    def test_a_surviving_worker_of_an_earlier_attempt_blocks_retry_and_cleanup(self, tmp_path):
        """PL ruling, Option A: a real earlier executor that still
        exists, with a detached worker writing into its basetemp, refuses the
        retry and the cleanup. Once the executor ends, its attempt job ends the
        worker; then both go ahead. The retry starts the moment
        the executor has ended and waits for nothing but its own settle time; the
        heavy worker is gone when it proceeds."""
        import subprocess
        import time

        from os_devinfra.quality import t3_cleanup

        anchor, common, report = self.basetemp(tmp_path), tmp_path / "common", tmp_path / "executor.json"
        self.released(common)
        executor = _child(_EXECUTOR, anchor, common, T3_RUN, _BATCH, report, wait=False)
        try:
            deadline = time.monotonic() + 120
            while not report.exists() and executor.poll() is None and time.monotonic() < deadline:
                time.sleep(0.05)
            assert report.exists(), executor.communicate(timeout=5)
            identity = json.loads(report.read_text(encoding="utf-8"))
            worker = json.loads(report.with_suffix(".worker").read_text(encoding="utf-8"))
            assert t3_cleanup.process_exists(worker["pid"], worker["created"])
            with pytest.raises(ContractError, match=f"process {identity['pid']} of an earlier attempt"):
                with self.produce(anchor, common, kind=t3_cleanup.KIND_TEMP):
                    pytest.fail("retried beside a live earlier attempt")
            kept = t3_cleanup.clean_run(common, T3_RUN, sweep_diagnostics=True)
            assert kept.result == t3_cleanup.INCOMPLETE
            assert kept.residue == [(str(anchor), f"process {identity['pid']} of an attempt of the run still exists")]
            assert (anchor / "written-by-worker.txt").exists()
        finally:
            executor.kill()
            executor.communicate(timeout=30)
        try:
            with self.produce(anchor, common, kind=t3_cleanup.KIND_TEMP):
                assert not t3_cleanup.process_exists(worker["pid"], worker["created"]), (
                    "the retry proceeded while a member of the earlier attempt lived")
        finally:
            if t3_cleanup.process_exists(worker["pid"], worker["created"]):
                subprocess.run(("taskkill", "/F", "/PID", str(worker["pid"])), capture_output=True,
                               check=False)
        done = t3_cleanup.clean_run(common, T3_RUN, sweep_diagnostics=True)
        assert done.result == t3_cleanup.COMPLETE, t3_cleanup.render([done])
        assert not anchor.exists()

    @pytest.mark.parametrize("found", ["absent", "empty", "damaged", "foreign"])
    def test_a_group_beside_an_unproven_claim_is_incomplete_on_every_sweep(self, tmp_path, found):
        """Cleanup settles a group only when it observes it gone. A
        group present beside an absent, empty, damaged or foreign claim is
        INCOMPLETE with its reason, untouched, and found again."""
        from os_devinfra.quality import t3_cleanup

        anchor, common = tmp_path / "payload" / "receipt-batch-x.json", tmp_path / "common"
        with self.produce(anchor, common):
            anchor.write_text("{}", encoding="utf-8")
        self.released(common, receipt=anchor)
        claim = t3_cleanup.claim_path(anchor)
        if found == "absent":
            claim.unlink()
        elif found == "empty":
            claim.write_bytes(b"")
        elif found == "damaged":
            claim.write_bytes(b"{")
        else:
            holder = json.loads(claim.read_text(encoding="utf-8"))
            claim.write_text(json.dumps({**holder, "run_id": TestRunSpecificT3Paths.RUN_B}), encoding="utf-8")
        why = {"absent": "the claim is absent", "empty": "the claim is empty",
               "damaged": "the claim is damaged",
               "foreign": f"the claim names run {TestRunSpecificT3Paths.RUN_B}"}[found]
        for _ in range(2):
            outcome = t3_cleanup.clean_run(common, T3_RUN, sweep_diagnostics=True)
            assert outcome.result == t3_cleanup.INCOMPLETE
            assert outcome.residue == [(str(anchor), f"{why}; nothing of the group was deleted")]
            assert anchor.read_text(encoding="utf-8") == "{}"

    @pytest.mark.parametrize("damage", ["note", "registration"])
    def test_an_unreadable_note_or_registration_is_incomplete_on_every_sweep(
            self, tmp_path, monkeypatch, damage):
        """What cannot be read is never settled; the next T3's sweep
        reports it again each time."""
        from os_devinfra.quality import t3_cleanup

        anchor, common = tmp_path / "payload" / "receipt-batch-x.json", tmp_path / "common"
        with self.produce(anchor, common):
            anchor.write_text("{}", encoding="utf-8")
        self.released(common, receipt=anchor)
        registry = t3_cleanup.run_registry(common, T3_RUN)
        damaged = (registry / t3_cleanup.REGISTRATION_FILE if damage == "registration"
                   else next(path for path in registry.iterdir() if path.name.startswith("receipt-")))
        damaged.write_text("{", encoding="utf-8")
        monkeypatch.setattr(t3_cleanup, "common_directory", lambda root: common)
        for _ in range(2):
            outcomes = t3_cleanup.run(tmp_path, run_id=None)
            assert [item.result for item in outcomes] == [t3_cleanup.INCOMPLETE], t3_cleanup.render(outcomes)
            assert [path for path, _ in outcomes[0].residue] == [str(damaged)]
            assert damaged.read_text(encoding="utf-8") == "{"
        assert anchor.exists()

    @pytest.mark.parametrize("kind", ["receipt", "temp"])
    def test_an_unexpected_type_at_a_members_path_is_kept(self, tmp_path, kind):
        """Only the run's own basetemp is removed recursively; a
        directory where a file is expected, or a file where the basetemp is
        expected, is kept and reported."""
        from os_devinfra.quality import t3_cleanup

        common = tmp_path / "common"
        if kind == "receipt":
            anchor = tmp_path / "payload" / "receipt-batch-x.json"
            with self.produce(anchor, common):
                anchor.mkdir()
                (anchor / "inside.txt").write_text("kept", encoding="utf-8")
            self.released(common, receipt=anchor)
            why = "is a directory or other non-file where a file is expected; left as found"
        else:
            anchor = self.basetemp(tmp_path)
            with self.produce(anchor, common, kind=t3_cleanup.KIND_TEMP):
                anchor.write_text("not a basetemp", encoding="utf-8")
            self.released(common)
            why = "is not a directory where the run's basetemp is expected; left as found"
        outcome = t3_cleanup.clean_run(common, T3_RUN, sweep_diagnostics=True)
        assert outcome.result == t3_cleanup.INCOMPLETE
        assert (str(anchor), why) in outcome.residue
        assert anchor.exists()

    def test_a_partial_write_is_judged_by_the_claim_files_time(self, tmp_path):
        """F206-27: the file system stamps times from a coarser clock than the
        claim's `acquired_ns`, so a partial write made just after the claim can
        carry a time before it. Ownership compares file-system times only: a
        partial write not older than the claim file is the run's and goes; one
        older than the claim file is not the run's and stays."""
        from os_devinfra.quality import t3_cleanup

        common = tmp_path / "common"
        anchor = self.basetemp(tmp_path)
        trace = anchor.name + ".nodeids"
        own = anchor.with_name(trace + ".31.tmp")
        older = anchor.with_name(trace + ".32.tmp")
        with self.produce(anchor, common, kind=t3_cleanup.KIND_TEMP):
            anchor.mkdir()
            for path in (anchor.with_name(trace), own, older):
                path.write_text("tests/test_x.py::test_x\n", encoding="utf-8")
        self.released(common)
        claim = t3_cleanup.claim_path(anchor)
        acquired = json.loads(claim.read_text(encoding="utf-8"))["acquired_ns"]
        claimed = acquired - 10_000_000_000
        for path, stamp in ((claim, claimed), (own, acquired - 5_000_000_000),
                            (older, claimed - 5_000_000_000)):
            os.utime(path, ns=(stamp, stamp))
        outcome = t3_cleanup.clean_run(common, T3_RUN, sweep_diagnostics=True)
        assert outcome.result == t3_cleanup.COMPLETE, t3_cleanup.render([outcome])
        assert str(own) in outcome.removed and not os.path.lexists(own)
        assert str(older) not in outcome.removed and older.exists()
        assert not os.path.lexists(anchor) and not os.path.lexists(anchor.with_name(trace))

    def test_an_attempt_job_that_cannot_be_set_up_refuses_the_attempt(self, monkeypatch):
        """The executor's kill-on-close job is a condition of the attempt: when
        Windows cannot create it, the attempt is refused and nothing counts as
        contained. The API is replaced, so the test process joins no job."""
        from os_devinfra.quality import t3_cleanup

        class NoJob:
            @staticmethod
            def CreateJobObjectW(*_args):  # noqa: N802 - the Windows API's name
                return 0

        monkeypatch.setattr(t3_cleanup, "_CONTAINED", False)
        monkeypatch.setattr(t3_cleanup, "_process_api", lambda: NoJob())
        with pytest.raises(ContractError, match=r"^T3_ATTEMPT_JOB_REFUSED: .*CreateJobObject failed.*"
                                                r"nothing was produced$"):
            t3_cleanup.contain_attempt()
        assert t3_cleanup._CONTAINED is False

    def test_a_set_aside_of_a_receipt_not_registered_to_the_run_is_refused(self, tmp_path, capsys):
        """The watchdog's set-aside moves only a receipt the run registered; any
        other is refused with exit 2 and stays where it is."""
        from os_devinfra.quality import t3_cleanup
        from tests.test_revisions import init

        repo = tmp_path / "repo"
        init(repo)
        receipt = tmp_path / "payload" / "receipt-batch-x.json"
        receipt.parent.mkdir()
        receipt.write_text("{}", encoding="utf-8")
        code = t3_cleanup._cli(["set-aside", "--repo-root", str(repo), "--run-id", T3_RUN,
                                "--receipt", str(receipt)])
        out = capsys.readouterr().out
        assert code == 2 and out.startswith("T3_SET_ASIDE_REFUSED=CleanupError: "), out
        assert "nothing was moved" in out and "T3_SET_ASIDE=" not in out.replace("T3_SET_ASIDE_REFUSED=", "")
        assert receipt.read_text(encoding="utf-8") == "{}"
        assert [path.name for path in receipt.parent.iterdir()] == [receipt.name]

    def test_a_cleanup_that_cannot_resolve_its_repository_reports_an_error(self, tmp_path, capsys):
        """No Git common directory: the cleanup reaches no result, prints
        `T3_CLEANUP_ERROR=` and exits 2; it never prints a result line."""
        from os_devinfra.quality import t3_cleanup

        code = t3_cleanup._cli(["run", "--repo-root", str(tmp_path / "absent"), "--pending"])
        out = capsys.readouterr().out
        assert code == 2 and out.startswith("T3_CLEANUP_ERROR=CleanupError: no Git common directory"), out
        assert "T3_CLEANUP=" not in out

    def test_the_watchdog_set_aside_runs_under_the_receipts_claim(self, tmp_path):
        """Refused while the claim is held and while the attempt that
        holds it still exists; then the receipt moves to a name the run's
        cleanup recognizes."""
        from os_devinfra.quality import t3_cleanup

        anchor, common = tmp_path / "payload" / "receipt-batch-x.json", tmp_path / "common"
        with self.produce(anchor, common):
            anchor.write_text("{}", encoding="utf-8")
            with pytest.raises(t3_cleanup.CleanupError, match="is held; nothing was moved"):
                t3_cleanup.set_aside(common, T3_RUN, anchor)
        anchor.unlink()
        t3_cleanup.claim_path(anchor).unlink()
        for path in t3_cleanup.run_registry(common, T3_RUN).iterdir():
            path.unlink()
        lingering = _child(_PRODUCER, "linger", t3_cleanup.KIND_RECEIPT, anchor, common, T3_RUN,
                           _BATCH, wait=False)
        try:
            assert lingering.stdout.readline().strip() == "produced"
            with pytest.raises(t3_cleanup.CleanupError,
                               match=f"process {lingering.pid} of the killed attempt still exists"):
                t3_cleanup.set_aside(common, T3_RUN, anchor)
            assert anchor.exists()
        finally:
            lingering.kill()
            lingering.communicate(timeout=30)
        aside = t3_cleanup.set_aside(common, T3_RUN, anchor)  # the attempt has ended
        assert not anchor.exists() and aside.read_text(encoding="utf-8") == "{}"
        assert aside.name.startswith(anchor.name + ".watchdog-killed-")
        assert aside.name.endswith("-" + t3_cleanup.safe_run(T3_RUN))
        self.released(common, receipt=anchor)
        assert t3_cleanup.clean_run(common, T3_RUN, sweep_diagnostics=True).result == t3_cleanup.COMPLETE
        assert not aside.exists()

    @pytest.mark.parametrize("order", ["kept-first", "kept-last"])
    def test_a_settled_group_is_finished_whatever_residue_another_group_left(
            self, tmp_path, monkeypatch, order):
        """Residue is reported per group. A group observed gone loses its
        claim and note even when another group of the run, swept before it,
        stays -- the order of a run's notes never decides what is settled."""
        from os_devinfra.quality import t3_cleanup

        common = tmp_path / "common"
        kept, settled = (tmp_path / "payload" / f"receipt-batch-{name}.json" for name in ("k", "s"))
        with self.produce(kept, common):
            kept.mkdir()  # a directory where a file is expected: kept, residue
        with self.produce(settled, common):
            settled.write_text("{}", encoding="utf-8")
        self.released(common, receipt=settled)
        archive = common / t3_cleanup.CONTROL_ARCHIVE_DIR / (t3_cleanup.safe_run(T3_RUN) + ".json")
        record = json.loads(archive.read_text(encoding="utf-8"))
        record["integrate"]["batches"] = [{"id": _BATCH, "receipt": str(path)} for path in (kept, settled)]
        archive.write_text(json.dumps(record), encoding="utf-8")
        notes = t3_cleanup._notes

        def ordered(registry):
            found = sorted(notes(registry), key=lambda path: json.loads(
                path.read_text(encoding="utf-8"))["anchor"] != str(kept))
            return found if order == "kept-first" else found[::-1]

        monkeypatch.setattr(t3_cleanup, "_notes", ordered)
        outcome = t3_cleanup.clean_run(common, T3_RUN, sweep_diagnostics=True)
        assert outcome.result == t3_cleanup.INCOMPLETE
        assert [path for path, _ in outcome.residue] == [str(kept)]
        assert not settled.exists() and not t3_cleanup.claim_path(settled).exists()
        assert kept.is_dir() and t3_cleanup.claim_path(kept).exists()


# --- BL-206 AP-A3 (WO-206-A3b5): closing corrections --------------------------

#: A producer that dies (exit 9) inside claim creation ("before-rename": its
#: private claim file written, never renamed) or right after it, under the claim
#: and before the occupancy check ("under-claim": the re-authorization).
_DIES_AT = """
import os, sys
from pathlib import Path
from os_devinfra.quality import t3_cleanup as c
point, kind, anchor, common, run, batch = sys.argv[1:7]
calls = []
def authorize():
    calls.append(1)
    if point == "under-claim" and len(calls) == 2:
        os._exit(9)
    return run
if point == "before-rename":
    c.os.rename = lambda *args, **kwargs: os._exit(9)
with c.produce(Path(anchor), kind, Path(anchor), authorize, batch_id=batch, common=Path(common), wait=5):
    os._exit(8)
"""


class TestClosingCorrections:
    """WO-206-A3b5: the rare interruption cases keep ownership, residue and
    process state exactly as reliable as the normal path."""

    produce = staticmethod(TestClaimHardening.produce)
    released = staticmethod(TestClaimHardening.released)

    @pytest.mark.parametrize("point", ["before-rename", "under-claim"])
    def test_a_producer_dying_in_claim_creation_never_gives_the_run_what_lies_there(
            self, tmp_path, point):
        """A file at the exact target that no claim gives to the run.
        The producer dies while creating its claim, or holding it before the
        occupancy check. The retry checks again and is refused; the sweep finds
        the attempt and reports the file instead of deleting it; nothing foreign
        is overwritten, and once the file is gone nothing of the attempt stays."""
        from os_devinfra.quality import t3_cleanup

        anchor, common = tmp_path / "payload" / "receipt-batch-x.json", tmp_path / "common"
        anchor.parent.mkdir()
        anchor.write_text("foreign", encoding="utf-8")
        assert _child(_DIES_AT, point, t3_cleanup.KIND_RECEIPT, anchor, common, T3_RUN,
                      _BATCH).returncode == 9
        with pytest.raises(ContractError, match="holds 1 file\\(s\\) that no claim gives to a run"):
            with self.produce(anchor, common):
                pytest.fail("the retry took a path whose ownership was never confirmed")
        assert anchor.read_text(encoding="utf-8") == "foreign"
        self.released(common, receipt=anchor)
        found = t3_cleanup.clean_run(common, T3_RUN, sweep_diagnostics=True)
        assert found.result == t3_cleanup.INCOMPLETE, t3_cleanup.render([found])
        assert [path for path, _ in found.residue] == [str(anchor)]
        assert anchor.read_text(encoding="utf-8") == "foreign"
        anchor.unlink()  # its owner removes it
        settled = t3_cleanup.clean_run(common, T3_RUN, sweep_diagnostics=True)
        assert settled.result == t3_cleanup.COMPLETE, t3_cleanup.render([settled])
        assert sorted(anchor.parent.iterdir()) == []
        assert not t3_cleanup.run_registry(common, T3_RUN).exists()

    @pytest.mark.parametrize("claim_state", ["absent", "empty", "damaged"])
    def test_a_note_stays_while_anything_of_its_claim_is_left(self, tmp_path, claim_state):
        """A private claim file that cannot be removed (a directory where
        a file is expected) keeps the note, in every branch, so every later
        sweep finds it again."""
        from os_devinfra.quality import t3_cleanup

        anchor, common = tmp_path / "payload" / "receipt-batch-x.json", tmp_path / "common"
        with self.produce(anchor, common):
            pass  # nothing of the group is written
        self.released(common, receipt=anchor)
        claim = t3_cleanup.claim_path(anchor)
        if claim_state == "absent":
            claim.unlink()
        else:
            claim.write_bytes(b"" if claim_state == "empty" else b"{")
        stuck = claim.with_name(claim.name + ".4242.tmp")
        stuck.mkdir()
        (stuck / "inside").write_text("kept", encoding="utf-8")
        for _ in range(2):
            outcome = t3_cleanup.clean_run(common, T3_RUN, sweep_diagnostics=True)
            assert outcome.result == t3_cleanup.INCOMPLETE, t3_cleanup.render([outcome])
            assert str(stuck) in [path for path, _ in outcome.residue]
            assert stuck.is_dir()

    def test_a_differently_cased_foreign_file_is_the_same_path(self, tmp_path):
        """Windows matches names case-insensitively, so a file named in
        other case lies at the target itself; it is occupancy, never the run's."""
        if os.name != "nt":
            pytest.skip("case-insensitive names are the Windows file system's rule")
        anchor, common = tmp_path / "payload" / "receipt-batch-x.json", tmp_path / "common"
        anchor.parent.mkdir()
        foreign = anchor.with_name("RECEIPT-BATCH-X.JSON")
        foreign.write_text("foreign", encoding="utf-8")
        with pytest.raises(ContractError, match="holds 1 file\\(s\\) that no claim gives to a run"):
            with self.produce(anchor, common):
                anchor.write_text("overwritten", encoding="utf-8")
        assert [path.name for path in anchor.parent.iterdir()] == ["RECEIPT-BATCH-X.JSON"]
        assert foreign.read_text(encoding="utf-8") == "foreign"

    def test_a_pid_reused_by_a_process_the_caller_cannot_open_is_not_the_recorded_one(self):
        """Pid reuse: a recorded process has ended when its pid now
        names a process this caller cannot open -- here the real SYSTEM service
        services.exe -- with another creation time; the same pid with its own
        creation time is alive."""
        import ctypes
        import subprocess

        from os_devinfra.quality import t3_cleanup

        listed = subprocess.run(("tasklist", "/FI", "IMAGENAME eq services.exe", "/FO", "CSV", "/NH"),
                                capture_output=True, text=True, timeout=60, check=True).stdout
        pid = int(listed.strip().splitlines()[0].split('","')[1])
        api = t3_cleanup._process_api()
        handle = api.OpenProcess(0x1000 | 0x100000, False, pid)
        if handle:
            api.CloseHandle(handle)
            pytest.skip("services.exe can be opened here (an elevated session)")
        assert ctypes.get_last_error() == 5  # cannot be inspected
        assert t3_cleanup.process_exists(pid, 12345) is False  # 1601: never its creation time
        created = t3_cleanup._system_processes()[pid]
        assert t3_cleanup.process_exists(pid, created) is True


class TestOwnershipCorrections:
    """WO-206-A3b6: ownership of a path is proven by data that belong to the
    present claim and to the artifact being produced, never by a leftover file
    or a claim of another kind."""

    produce = staticmethod(TestClaimHardening.produce)
    released = staticmethod(TestClaimHardening.released)

    def test_a_confirmation_left_by_an_earlier_claim_confirms_nothing(self, tmp_path):
        """The producer died under its claim before confirming it, and a
        confirmation of an earlier claim lies beside it. It counts as absent: the
        retry checks occupancy and is refused, cleanup deletes nothing of the
        foreign file, and the stray confirmation goes with the claim."""
        from os_devinfra.quality import t3_cleanup

        anchor, common = tmp_path / "payload" / "receipt-batch-x.json", tmp_path / "common"
        anchor.parent.mkdir()
        assert _child(_DIES_AT, "under-claim", t3_cleanup.KIND_RECEIPT, anchor, common, T3_RUN,
                      _BATCH).returncode == 9
        claim = t3_cleanup.claim_path(anchor)
        stray = claim.with_name(claim.name + t3_cleanup.CONFIRMED_SUFFIX)
        stray.write_text(json.dumps(t3_cleanup._confirmation_of(b"an earlier claim\n")), encoding="utf-8")
        anchor.write_text("foreign", encoding="utf-8")
        with pytest.raises(ContractError, match="holds 1 file\\(s\\) that no claim gives to a run"):
            with self.produce(anchor, common):
                anchor.write_text("overwritten", encoding="utf-8")
        assert anchor.read_text(encoding="utf-8") == "foreign"
        self.released(common, receipt=anchor)
        found = t3_cleanup.clean_run(common, T3_RUN, sweep_diagnostics=True)
        assert found.result == t3_cleanup.INCOMPLETE, t3_cleanup.render([found])
        assert [path for path, _ in found.residue] == [str(anchor)]
        assert anchor.read_text(encoding="utf-8") == "foreign"
        anchor.unlink()  # its owner removes it
        settled = t3_cleanup.clean_run(common, T3_RUN, sweep_diagnostics=True)
        assert settled.result == t3_cleanup.COMPLETE, t3_cleanup.render([settled])
        assert sorted(anchor.parent.iterdir()) == []

    def test_a_note_stays_while_a_claim_the_producer_created_is_left(self, tmp_path, monkeypatch):
        """The producer creates its claim and then cannot hold it, so
        taking the claim fails. Its claim is still at the path, so its note
        stays, and cleanup removes the claim through it instead of reporting
        COMPLETE beside it."""
        from os_devinfra.quality import t3_cleanup

        anchor, common = tmp_path / "payload" / "receipt-batch-x.json", tmp_path / "common"
        with monkeypatch.context() as patched:
            patched.setattr(t3_cleanup, "_try_lock", lambda fd: False)
            with pytest.raises(ContractError, match="is in use by another process"):
                with t3_cleanup.produce(anchor, t3_cleanup.KIND_RECEIPT, anchor, lambda: T3_RUN,
                                        batch_id=_BATCH, common=common, wait=0.2):
                    pytest.fail("produced without holding its claim")
        claim = t3_cleanup.claim_path(anchor)
        assert claim.is_file()
        self.released(common, receipt=anchor)
        settled = t3_cleanup.clean_run(common, T3_RUN, sweep_diagnostics=True)
        assert settled.result == t3_cleanup.COMPLETE, t3_cleanup.render([settled])
        assert not claim.exists()
        assert not t3_cleanup.run_registry(common, T3_RUN).exists()

    def test_a_claim_is_reused_only_for_its_own_kind_and_batch(self, tmp_path):
        """A bundle produced at the plan's path is refused and the plan
        and its claim stay as they were; set-aside refuses, and cleanup keeps and
        reports, a group whose claim names another batch than its note."""
        from os_devinfra.quality import t3_cleanup

        common = tmp_path / "common"
        plan = tmp_path / "payload" / "evidence-plan.json"
        with self.produce(plan, common, kind=t3_cleanup.KIND_PLAN, batch=None):
            plan.write_text("plan", encoding="utf-8")
        claim = t3_cleanup.claim_path(plan)
        held = claim.read_bytes()
        with pytest.raises(ContractError, match="is claimed for plan of batch None, not bundle"):
            with self.produce(plan, common, kind=t3_cleanup.KIND_BUNDLE, batch=None):
                plan.write_text("bundle", encoding="utf-8")
        assert plan.read_text(encoding="utf-8") == "plan" and claim.read_bytes() == held
        with pytest.raises(t3_cleanup.CleanupError, match="is not registered to run .* as a receipt"):
            t3_cleanup.set_aside(common, T3_RUN, plan)  # a plan's claim never sets a file aside
        assert plan.read_text(encoding="utf-8") == "plan"

        receipt = tmp_path / "payload" / "receipt-batch-x.json"
        with self.produce(receipt, common, batch="batch:" + "e" * 20):
            receipt.write_text("receipt", encoding="utf-8")
        note = t3_cleanup._note_file(t3_cleanup.run_registry(common, T3_RUN), t3_cleanup.KIND_RECEIPT,
                                     receipt)
        value = json.loads(note.read_text(encoding="utf-8"))
        note.write_text(json.dumps({**value, "batch_id": _BATCH}), encoding="utf-8")
        # Set-aside (PL ruling on the A3b6 escalation, option A) compares the
        # claim's kind and batch with the run's note, as cleanup and assemble do.
        with pytest.raises(t3_cleanup.CleanupError, match=(
                f"is for receipt of batch {'batch:' + 'e' * 20!r}, not the note's receipt of batch "
                f"{_BATCH!r}; nothing was moved")):
            t3_cleanup.set_aside(common, T3_RUN, receipt)
        assert receipt.read_text(encoding="utf-8") == "receipt"
        self.released(common, receipt=receipt, plan=plan)
        found = t3_cleanup.clean_run(common, T3_RUN, sweep_diagnostics=True)
        assert found.result == t3_cleanup.INCOMPLETE, t3_cleanup.render([found])
        assert (str(receipt), f"the claim is for receipt of batch {'batch:' + 'e' * 20!r}, not this "
                f"note's receipt of batch {_BATCH!r}; nothing of the group was deleted") in found.residue
        assert receipt.read_text(encoding="utf-8") == "receipt"
