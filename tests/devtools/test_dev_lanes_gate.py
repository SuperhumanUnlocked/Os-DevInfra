from tests.process_support import verified_product_pythonpath
"""Gate-evidence matrix against disposable git repositories."""

import json
import os
import shutil
import subprocess
import sys

import pytest

from tests.devtools.dev_lanes_harness import (
    _ELEVATED,
    _PWSH,
    _TOOL,
    EXIT_BLOCKED,
    EXIT_ILLEGAL,
    EXIT_OK,
)
from gepetto_devinfra.quality import EvidencePlan, PrivilegeLevel

pytestmark = [
    pytest.mark.process,
    pytest.mark.skipif(_PWSH is None, reason="PowerShell 7 (pwsh) not available"),
    pytest.mark.skipif(shutil.which("git") is None, reason="git not available"),
    pytest.mark.skipif(not _TOOL.is_file(), reason="tools/dev-lanes.ps1 missing"),
]


class TestHappyPath:
    def test_verify_promotes_to_verified(self, lanes):
        lanes.run("prepare")
        r = lanes.run("verify")
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        assert lanes.phase() == "VERIFIED"

class TestIllegalPhase:
    def test_verify_without_prepare(self, lanes):
        r = lanes.raw_run("verify")
        assert r.returncode == EXIT_ILLEGAL
        assert "illegal phase" in r.stdout

class TestCandidateBoundT3:
    def test_prepare_records_fresh_t3_plan_and_stage5_policy(self, lanes):
        result, plan_path = lanes.prepare_evidence()
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert "BATCH=" in result.stdout
        assert "integration 'assemble' command" in result.stdout
        state = lanes.state()
        payload = lanes.payload()
        plan = EvidencePlan.from_dict(json.loads(plan_path.read_text(encoding="utf-8")))
        assert state["phase"] == "INTEGRATING"
        assert payload["plan"]["path"] == str(plan_path)
        assert payload["plan"]["plan_digest"] == plan.plan_digest
        assert payload["plan"]["catalog_digest"] == plan.catalog_digest
        assert payload["policy"] == "require_full_pytest"
        assert [batch["id"] for batch in payload["batches"]] == [
            batch.id for batch in plan.batches
        ]
        assert plan.requested_gate.value == "T3"
        assert plan.lifecycle.value == "integration"

    def test_prepare_without_evidence_contract_is_refused(self, lanes):
        result = lanes.raw_run("prepare")
        assert result.returncode == EXIT_ILLEGAL
        assert "requires -EvidencePlanPath and -ExecutionOwner" in result.stdout
        assert lanes.phase() == "IDLE"

    def test_policy_off_is_not_a_production_dev_lanes_option(self, lanes):
        plan_path, _ = lanes.evidence_paths()
        result = lanes.raw_run(
            "prepare",
            "-CanonicalPython", str(lanes.canonical_python),
            "-EvidencePlanPath", str(plan_path),
            "-ExecutionOwner", "PL/Operator",
            "-EvidencePolicy", "Off",
        )
        assert result.returncode != EXIT_OK
        assert lanes.phase() == "IDLE"

    def test_verify_without_bundle_cannot_reach_verified(self, lanes):
        result, _ = lanes.prepare_evidence()
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        verify = lanes.raw_run("verify")
        assert verify.returncode == EXIT_ILLEGAL
        assert "verify requires -EvidenceBundlePath" in verify.stdout
        assert lanes.phase() == "INTEGRATING"

class TestCandidateValidationAndProductionWorkflow:
    def test_prepare_execute_assemble_verify_reaches_verified(self, tmp_path):
        from tests.devtools.dev_lanes_harness import Lanes
        production_lanes = Lanes(tmp_path, _PWSH).build(bounded_candidate=True, orchestration=True)
        prepared, plan_path = production_lanes.prepare_evidence()
        assert prepared.returncode == EXIT_OK, prepared.stdout + prepared.stderr
        plan = EvidencePlan.from_dict(
            json.loads(plan_path.read_text(encoding="utf-8"))
        )
        assert plan.requested_gate.value == "T3"
        assert production_lanes.payload()["policy"] == "require_full_pytest"
        assert any(batch.provider == "full_pytest" for batch in plan.batches)

        env = dict(os.environ)
        env["PYTHONPATH"] = verified_product_pythonpath(production_lanes.repo, require_run=True)
        entry = "gepetto_devinfra.quality.integration"
        common = [
            "--repo-root", str(production_lanes.repo),
            "--candidate", production_lanes.payload()["candidate"],
            "--execution-owner", "PL/Operator",
            "--policy", "require_full_pytest",
        ]
        if _ELEVATED:
            batch = next(
                item for item in plan.batches
                if item.required_context.privilege is PrivilegeLevel.STANDARD
                # a root-world batch: the refusal under test is privilege, not a
                # world interpreter (BL-147 AP-1b)
                and item.provider != "pytest_assessment"
            )
            receipt = production_lanes.repo.parent / "refused-receipt.json"
            refused = subprocess.run(
                [
                    str(production_lanes.canonical_python), "-m", entry, "execute", *common,
                    "--plan", str(plan_path), "--batch", batch.id,
                    "--powershell", production_lanes.shell.path,
                    "--output", str(receipt),
                ],
                capture_output=True, text=True, cwd=production_lanes.repo,
                env=env, timeout=120,
            )
            assert refused.returncode == EXIT_ILLEGAL, refused.stdout + refused.stderr
            assert "actual execution context does not match T3 batch context" in refused.stderr
            assert "found in sys.modules" not in refused.stderr
            assert not receipt.exists()

            bundle_path = production_lanes.repo.parent / "t3-bundle.json"
            assembled = subprocess.run(
                [
                    str(production_lanes.canonical_python), "-m", entry, "assemble", *common,
                    "--plan", str(plan_path), "--output", str(bundle_path),
                ],
                capture_output=True, text=True, cwd=production_lanes.repo,
                env=env, timeout=120,
            )
            assert assembled.returncode == EXIT_ILLEGAL
            assert "found in sys.modules" not in assembled.stderr
            assert not bundle_path.exists()

            verified = production_lanes.raw_run(
                "verify",
                "-CanonicalPython", str(production_lanes.canonical_python),
                "-EvidencePlanPath", str(plan_path),
                "-EvidenceBundlePath", str(bundle_path),
                "-ExecutionOwner", "PL/Operator",
            )
            assert verified.returncode == EXIT_BLOCKED
            assert production_lanes.phase() == "INTEGRATING"
            return

        receipts = []
        for index, batch in enumerate(plan.batches):
            receipt = production_lanes.repo.parent / f"receipt-{index}.json"
            executed = subprocess.run(
                [
                    str(production_lanes.canonical_python), "-m", entry, "execute", *common,
                    "--plan", str(plan_path), "--batch", batch.id,
                    "--powershell", production_lanes.shell.path,
                    "--output", str(receipt),
                ],
                capture_output=True, text=True, cwd=production_lanes.repo,
                env=env, timeout=300,
            )
            assert executed.returncode == EXIT_OK, executed.stdout + executed.stderr
            assert "found in sys.modules" not in executed.stderr
            receipts.append(receipt)

        bundle_path = production_lanes.repo.parent / "t3-bundle.json"
        assemble = [
            str(production_lanes.canonical_python), "-m", entry, "assemble", *common,
            "--plan", str(plan_path),
        ]
        for receipt in receipts:
            assemble += ["--receipt", str(receipt)]
        assemble += ["--output", str(bundle_path)]
        assembled = subprocess.run(
            assemble, capture_output=True, text=True, cwd=production_lanes.repo,
            env=env, timeout=120,
        )
        assert assembled.returncode == EXIT_OK, assembled.stdout + assembled.stderr
        assert "found in sys.modules" not in assembled.stderr

        verified = production_lanes.raw_run(
            "verify",
            "-CanonicalPython", str(production_lanes.canonical_python),
            "-EvidencePlanPath", str(plan_path),
            "-EvidenceBundlePath", str(bundle_path),
            "-ExecutionOwner", "PL/Operator",
        )
        assert verified.returncode == EXIT_OK, verified.stdout + verified.stderr
        assert "candidate-bound T3 evidence bundle PASS" in verified.stdout
        assert production_lanes.phase() == "VERIFIED"

    def test_complete_candidate_bound_bundle_promotes_verified(self, lanes):
        result, plan_path = lanes.prepare_evidence()
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        bundle_path = lanes.write_passing_bundle(plan_path)
        verify = lanes.run(
            "verify",
            "-CanonicalPython", str(lanes.canonical_python),
            "-EvidencePlanPath", str(plan_path),
            "-EvidenceBundlePath", str(bundle_path),
            "-ExecutionOwner", "PL/Operator",
        )
        assert verify.returncode == EXIT_OK, verify.stdout + verify.stderr
        assert "candidate-bound T3 evidence bundle PASS" in verify.stdout
        assert lanes.phase() == "VERIFIED"

    def test_foreign_plan_cannot_substitute_for_locked_plan(self, lanes):
        result, plan_path = lanes.prepare_evidence()
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        bundle_path = lanes.write_passing_bundle(plan_path)
        raw = json.loads(plan_path.read_text(encoding="utf-8"))
        raw["plan_digest"] = "sha256:" + "0" * 64
        plan_path.write_text(json.dumps(raw), encoding="utf-8")
        verify = lanes.run(
            "verify",
            "-CanonicalPython", str(lanes.canonical_python),
            "-EvidencePlanPath", str(plan_path),
            "-EvidenceBundlePath", str(bundle_path),
            "-ExecutionOwner", "PL/Operator",
        )
        assert verify.returncode == EXIT_BLOCKED
        assert "does not match the plan recorded at prepare" in verify.stdout
        assert lanes.phase() == "INTEGRATING"

    def test_policy_on_cannot_verify_without_full_pytest_receipt(self, lanes):
        result, plan_path = lanes.prepare_evidence()
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        bundle_path = lanes.write_passing_bundle(
            plan_path, omit_provider="full_pytest"
        )
        verify = lanes.run(
            "verify",
            "-CanonicalPython", str(lanes.canonical_python),
            "-EvidencePlanPath", str(plan_path),
            "-EvidenceBundlePath", str(bundle_path),
            "-ExecutionOwner", "PL/Operator",
        )
        assert verify.returncode == EXIT_BLOCKED
        assert "bundle validation failed" in verify.stdout
        assert lanes.phase() == "INTEGRATING"

    def test_repository_mutation_still_blocks_before_evidence(self, lanes):
        result, plan_path = lanes.prepare_evidence()
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        bundle_path = lanes.write_passing_bundle(plan_path)
        (lanes.repo / "seed.txt").write_text("mutated\n", encoding="utf-8")
        verify = lanes.run(
            "verify",
            "-CanonicalPython", str(lanes.canonical_python),
            "-EvidencePlanPath", str(plan_path),
            "-EvidenceBundlePath", str(bundle_path),
            "-ExecutionOwner", "PL/Operator",
        )
        assert verify.returncode == EXIT_BLOCKED
        assert "unstaged changes to tracked files" in verify.stdout
        assert "validate candidate-bound T3 evidence bundle" not in verify.stdout
        assert lanes.phase() == "INTEGRATING"
