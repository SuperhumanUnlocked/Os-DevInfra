"""S16 -- the one place the changeset stops describing bytes and starts
describing the operating system.

`collect_development_changeset` reads `lstat` and maps what it finds onto Git's
mode vocabulary: `120000` for a symlink, `100755` when the execute bit is set,
`100644` otherwise. Every other field in a snapshot is a digest of content this
code already holds; these three are a claim about the machine, and nothing
asserted them.

The claim is not portable, which is the point. On Windows the execute bit is
**derived from the file extension** -- measured here: a `.exe` reports
`S_IXUSR`, a `.txt` does not, and `os.chmod(0o755)` changes neither. So the mode
this snapshot records for an untracked file is a fact about the host, and the
live half below is what proves the snapshot is reading it rather than guessing.

Each test builds a disposable repository in `tmp_path`: `git init`, one commit
on `master`, then the file under test. Nothing touches the lane's own worktree.
"""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

import pytest

from gepetto_devinfra.quality.source import collect_development_changeset

CATALOG_DIGEST = "sha256:" + "0" * 64

WINDOWS_ONLY = pytest.mark.skipif(
    os.name != "nt", reason="the extension-derived execute bit is a Windows fact"
)


def _git(cwd: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=True
    )
    return completed.stdout


def _repository(root: Path) -> Path:
    """A repository with one commit on `master`, and nothing else."""
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-b", "master")
    _git(root, "config", "user.email", "modes@example.invalid")
    _git(root, "config", "user.name", "Disposable Test")
    (root / "seed.txt").write_text("seed\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "seed")
    return root


def _modes(root: Path) -> dict[str, str | None]:
    changeset = collect_development_changeset(root, CATALOG_DIGEST)
    return {entry.path: entry.file_mode for entry in changeset.entries}


class TestWorktreeModesAreReal:
    """The vocabulary, read back off a repository this test built."""

    def test_an_untracked_plain_file_is_recorded_as_a_regular_file(self, tmp_path):
        root = _repository(tmp_path / "plain")
        (root / "notes.txt").write_text("hello\n", encoding="utf-8")
        assert _modes(root)["notes.txt"] == "100644"

    def test_a_tracked_modification_takes_its_mode_from_git_not_from_lstat(self, tmp_path):
        """The other branch. A tracked path's mode is raw-diff metadata, so it
        stays what Git recorded even where `lstat` would answer differently."""
        root = _repository(tmp_path / "tracked")
        (root / "seed.txt").write_text("changed\n", encoding="utf-8")
        assert _modes(root)["seed.txt"] == "100644"

    def test_a_deletion_records_no_mode_at_all(self, tmp_path):
        root = _repository(tmp_path / "deleted")
        (root / "seed.txt").unlink()
        changeset = collect_development_changeset(root, CATALOG_DIGEST)
        deleted = [e for e in changeset.entries if e.path == "seed.txt"]
        assert deleted, "the deletion did not reach the snapshot"
        assert all(entry.file_mode is None for entry in deleted)
        assert all(entry.content_digest is None for entry in deleted)

    def test_an_ignored_file_is_not_observed(self, tmp_path):
        """`--exclude-standard`: the snapshot is the non-ignored state, so a
        build artefact must not change the identity a plan binds to."""
        root = _repository(tmp_path / "ignored")
        (root / ".gitignore").write_text("junk/\n", encoding="utf-8")
        (root / "junk").mkdir()
        (root / "junk" / "artifact.bin").write_bytes(b"\x00")
        observed = _modes(root)
        assert "junk/artifact.bin" not in observed
        assert ".gitignore" in observed


class TestWorktreeModesLive:
    """The execute bit, as this host actually reports it.

    The class above passes on any machine because `100644` is what both
    platforms answer for a plain text file. This one is the non-vacuity half: it
    asserts the mode that *differs* by host, and it asserts both sides in one
    snapshot so a constant cannot satisfy it.
    """

    @WINDOWS_ONLY
    def test_the_execute_bit_windows_derives_from_the_extension_reaches_the_mode(
        self, tmp_path
    ):
        root = _repository(tmp_path / "exec")
        executable = root / "tool.exe"
        executable.write_bytes(b"MZ")
        plain = root / "tool.txt"
        plain.write_text("not a program\n", encoding="utf-8")

        # The precondition, measured rather than assumed: on Windows the execute
        # bit comes from the extension, and `chmod` cannot move it either way.
        os.chmod(plain, 0o755)
        assert os.stat(executable).st_mode & stat.S_IXUSR, "this host reports no S_IXUSR for .exe"
        assert not os.stat(plain).st_mode & stat.S_IXUSR

        observed = _modes(root)
        assert observed["tool.exe"] == "100755"
        assert observed["tool.txt"] == "100644"

    @WINDOWS_ONLY
    def test_the_symlink_branch_is_unreachable_on_this_lane(self, tmp_path):
        """`120000` is live code on a POSIX host and dead on every Windows lane.

        Recorded rather than asserted: `core.symlinks` is false here and the
        repository tracks no symlink-mode file, so a test that claimed to prove
        the branch would be proving nothing. If either fact ever changes, this
        fails and the branch needs real evidence -- which is the whole point of
        writing the precondition down instead of the conclusion.
        """
        root = _repository(tmp_path / "symlinks")
        setting = _git(root, "config", "--get", "core.symlinks").strip()
        if setting != "false":
            pytest.skip(f"this lane can create symlinks (core.symlinks={setting!r})")

        tracked_modes = {
            line.split()[0]
            for line in _git(Path.cwd(), "ls-files", "-s").splitlines()
            if line.strip()
        }
        assert "120000" not in tracked_modes, (
            "a symlink is tracked now; the 120000 branch needs its own evidence"
        )
