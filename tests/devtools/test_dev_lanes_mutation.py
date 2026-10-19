"""Mutation-sentinel matrix against disposable git repositories."""

import shutil

import pytest

from tests.devtools.dev_lanes_harness import (
    _PWSH,
    _TOOL,
    EXIT_BLOCKED,
    EXIT_OK,
    _git,
)

pytestmark = [
    pytest.mark.process,
    pytest.mark.skipif(_PWSH is None, reason="PowerShell 7 (pwsh) not available"),
    pytest.mark.skipif(shutil.which("git") is None, reason="git not available"),
    pytest.mark.skipif(not _TOOL.is_file(), reason="tools/dev-lanes.ps1 missing"),
]


class TestVerifyGuards:
    def test_fingerprint_tamper_fails_verify(self, lanes):
        lanes.run("prepare")
        (lanes.repo / "smuggled.txt").write_text("snuck in\n", encoding="utf-8")
        _git(lanes.repo, "add", "smuggled.txt")
        r = lanes.run("verify")
        assert r.returncode == EXIT_BLOCKED
        assert "candidate fingerprint changed" in r.stdout
        assert lanes.phase() == "INTEGRATING"

class TestCanonicalCandidateFingerprint:
    def test_lock_matches_repeatable_python_cli_and_index_mutation_changes_it(
        self, fingerprint_lanes
    ):
        prepared, plan_path = fingerprint_lanes.prepare_evidence()
        assert prepared.returncode == EXIT_OK, prepared.stdout + prepared.stderr
        assert plan_path.is_file()
        locked = fingerprint_lanes.payload()["candidate"]
        assert len(locked) == 64
        assert all(character in "0123456789abcdef" for character in locked)
        assert fingerprint_lanes.canonical_candidate_fingerprint() == locked
        assert fingerprint_lanes.canonical_candidate_fingerprint() == locked

        fingerprint_lanes.write("aardvark/new-index-entry.txt", "mutation\n")
        _git(fingerprint_lanes.repo, "add", "aardvark/new-index-entry.txt")
        assert fingerprint_lanes.canonical_candidate_fingerprint() != locked

    def test_missing_canonical_python_blocks_without_identity(self, fingerprint_lanes):
        plan_path, _ = fingerprint_lanes.evidence_paths()
        missing = fingerprint_lanes.repo.parent / "missing-python.exe"
        result = fingerprint_lanes.raw_run(
            "prepare",
            "-Branch", fingerprint_lanes.branch,
            "-CanonicalPython", str(missing),
            "-EvidencePlanPath", str(plan_path),
            "-ExecutionOwner", "PL/Operator",
        )
        assert result.returncode == EXIT_BLOCKED
        assert "canonical python not found" in result.stdout
        assert fingerprint_lanes.state() is None
        assert not plan_path.exists()
        assert fingerprint_lanes.current_branch() == fingerprint_lanes.branch

    def test_failing_fingerprint_cli_blocks_without_identity(self, fingerprint_lanes):
        plan_path, _ = fingerprint_lanes.evidence_paths()
        result = fingerprint_lanes.raw_run(
            "prepare",
            "-Branch", fingerprint_lanes.branch,
            "-CanonicalPython", str(
                fingerprint_lanes.failing_fingerprint_python()
            ),
            "-EvidencePlanPath", str(plan_path),
            "-ExecutionOwner", "PL/Operator",
        )
        assert result.returncode == EXIT_BLOCKED, result.stdout + result.stderr
        assert "canonical candidate fingerprint production failed" in result.stdout
        assert fingerprint_lanes.state() is None
        assert not plan_path.exists()
        assert fingerprint_lanes.current_branch() == fingerprint_lanes.branch

class TestVerifyGuardsContinued:
    def test_unstaged_tracked_change_fails_verify(self, lanes):
        lanes.run("prepare")
        (lanes.repo / "seed.txt").write_text("edited after prepare\n", encoding="utf-8")
        r = lanes.run("verify")
        assert r.returncode == EXIT_BLOCKED
        assert "unstaged changes" in r.stdout

    def test_new_untracked_file_fails_verify(self, lanes):
        lanes.run("prepare")
        (lanes.repo / "stray.txt").write_text("stray\n", encoding="utf-8")
        r = lanes.run("verify")
        assert r.returncode == EXIT_BLOCKED
        assert "untracked" in r.stdout

    def test_origin_master_moving_fails_verify(self, lanes):
        lanes.run("prepare")
        lanes.commit_on_master("other-lane.txt", "raced\n", "another lane released first")
        r = lanes.run("verify")
        assert r.returncode == EXIT_BLOCKED
        assert "state-hash binding broken" in r.stdout
        assert "origin/master moved since the run recorded it" in r.stdout
        assert lanes.phase() == "INTEGRATING"
