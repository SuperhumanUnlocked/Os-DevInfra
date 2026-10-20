"""BL-147 AP-1: the untracked half of the development snapshot, pinned.

Decision KEEP. `collect_development_changeset` takes every untracked file Git
does not ignore (`source.py`, `ls-files --others --exclude-standard`). That is
the fail-closed contract, not a defect: an untracked file is part of what a
plan attests, and a planner that dropped it would let an unreviewed file sit
outside the identity the evidence is bound to. The cost BL-161 measured -- nine
build bundles, nine `INCOMPLETE_EDGE` reasons -- is paid by whoever left the
bundles unignored; the remedy is `.gitignore`, never a planner exemption.

The ownership ratchet (F084 intent) sees an untracked `test_*.py` twice over:
the planner's `**/test_*.py` trigger selects `dev.ownership_ratchet` for it,
and the ratchet's oracle collects from the filesystem, not from a Git listing.
No code change was needed for either; this module is what keeps it so.
"""

from __future__ import annotations

from tests.product_reference import reference

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

from gepetto_devinfra.quality import (
    ChangeKind,
    ExecutionContext,
    PrivilegeLevel,
    SnapshotArea,
    plan_development,
    representative_catalog,
    trigger_matches,
)
from gepetto_devinfra.quality.source import collect_development_changeset

REPO_ROOT = reference().root
RATCHET_TESTS = Path(__file__).resolve().parents[2] / "tests/devtools/test_ownership_ratchet.py"

UNTRACKED_TEST = "Gepetto/M2/tests/test_untracked_probe.py"
UNTRACKED_BUNDLE = "Gepetto/EC/device_agents/dist/agent-bundle.bin"
IGNORED = "build/artifact.bin"


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=True
    ).stdout


@pytest.fixture
def catalog():
    return representative_catalog(ExecutionContext(
        lane_id="1",
        worktree_identity=r"D:\Gepetto_Os",
        privilege=PrivilegeLevel.STANDARD,
        interpreter_identity=r"D:\Gepetto_Os\.venv\Scripts\python.exe|3.14",
        execution_owner="EX1/ClaudeCode",
        serialized=False,
    ))


@pytest.fixture
def repository(tmp_path) -> Path:
    """One commit on `master`, then two untracked files and one ignored one."""
    root = tmp_path / "snapshot"
    root.mkdir()
    _git(root, "init", "-b", "master")
    _git(root, "config", "user.email", "snapshot@example.invalid")
    _git(root, "config", "user.name", "Disposable Test")
    (root / ".gitignore").write_text("build/\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "seed")
    for relative, content in (
        (UNTRACKED_TEST, "def test_probe():\n    assert True\n"),
        (UNTRACKED_BUNDLE, "bundle\n"),
        (IGNORED, "ignored\n"),
    ):
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return root


class TestUntrackedStaysInTheChangeset:
    def test_untracked_non_ignored_files_are_entries_and_ignored_ones_are_not(
        self, catalog, repository
    ):
        changeset = collect_development_changeset(repository, catalog.digest)
        untracked = {
            entry.path for entry in changeset.entries
            if entry.area is SnapshotArea.UNTRACKED
            and entry.kind is ChangeKind.UNTRACKED
        }
        assert untracked == {UNTRACKED_TEST, UNTRACKED_BUNDLE}
        assert IGNORED not in {entry.path for entry in changeset.entries}

    def test_every_untracked_entry_is_planned_never_dropped(self, catalog, repository):
        """Each untracked path either names a reason or is matched by a selected
        Family's trigger. Neither an exemption nor a silent skip exists."""
        changeset = collect_development_changeset(repository, catalog.digest)
        plan = plan_development(changeset, catalog, product_root=reference().root)
        surfaces = {reason.affected_surface for reason in plan.reasons}
        for path in (UNTRACKED_TEST, UNTRACKED_BUNDLE):
            assert path in surfaces or any(
                trigger_matches(trigger, path)
                for family_id in plan.family_ids
                for trigger in catalog.family(family_id).triggers
            ), path


class TestTheRatchetSeesUntrackedTests:
    def test_an_untracked_test_module_triggers_the_ratchet(self, catalog, repository):
        changeset = collect_development_changeset(repository, catalog.digest)
        plan = plan_development(changeset, catalog, product_root=reference().root)
        assert "dev.ownership_ratchet" in plan.family_ids
        assert "dev.ownership_ratchet" in plan.triggered_family_ids

    def test_collection_finds_a_file_git_does_not_track(self, repository):
        """The mechanism the ratchet's oracle relies on, measured: pytest
        collection reads the filesystem, so an untracked test is a node."""
        assert UNTRACKED_TEST not in _git(repository, "ls-files")
        # The wrapper's owned basetemp is an ancestor of this repository, which
        # pytest refuses; a collect-only child needs no basetemp and no workers.
        env = {
            key: value for key, value in os.environ.items()
            if key != "PYTEST_ADDOPTS" and not key.startswith("PYTEST_XDIST")
        }
        completed = subprocess.run(
            [sys.executable, "-m", "pytest", "--collect-only", "-q",
             "-p", "no:cacheprovider", UNTRACKED_TEST],
            cwd=repository, capture_output=True, text=True, check=False,
            env={**env, "PYTHONDONTWRITEBYTECODE": "1"},
        )
        assert f"{UNTRACKED_TEST}::test_probe" in completed.stdout.replace("\\", "/"), (
            completed.stdout[-2000:] + completed.stderr[-2000:]
        )

    def test_the_ratchet_oracle_collects_and_never_lists(self):
        """Static half: the ratchet's collection is a real `--collect-only`, and
        nothing in the module narrows it to Git's tracked set."""
        tree = ast.parse(RATCHET_TESTS.read_text(encoding="utf-8"))
        literals = {
            node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
        }
        assert "--collect-only" in literals
        assert not {"ls-files", "--cached", "--exclude-standard"} & literals
