"""BL-182 OD5 -- committed work planned straight from git (range base B -> tip T).

Every test builds its own disposable repository in `tmp_path`; nothing reads or
writes the lane's worktree. The repositories pin `core.autocrlf`, `core.filemode`
and `core.symlinks` off, so a mode change and a symlink are committed through the
index and the checked-out tree stays clean on every host.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from os_devinfra.quality.contracts import (
    ChangeKind,
    CommittedChangeSet,
    committed_range_identity,
)
from os_devinfra.quality.identity import ContractError, digest_content
from os_devinfra.quality.source import (
    collect_committed_changeset,
    committed_source_identity,
)

CATALOG = "sha256:" + "0" * 64
OTHER_CATALOG = "sha256:" + "1" * 64


def _git(root: Path, *args: str, stdin: bytes | None = None) -> str:
    completed = subprocess.run(
        ["git", "-C", str(root), *args], input=stdin, capture_output=True, check=True,
    )
    return completed.stdout.decode("utf-8").strip()


def _commit(root: Path, message: str) -> str:
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "--allow-empty", "-m", message)
    return _git(root, "rev-parse", "HEAD")


def _repository(root: Path) -> tuple[Path, str]:
    """A repository whose first commit holds the files the range then changes."""
    root.mkdir(parents=True)
    _git(root, "init", "-q", "-b", "master")
    for key, value in (("user.email", "range@example.invalid"), ("user.name", "Disposable"),
                       ("core.autocrlf", "false"), ("core.filemode", "false"),
                       ("core.symlinks", "false")):
        _git(root, "config", key, value)
    (root / ".gitignore").write_text("ignored/\n", encoding="utf-8")
    (root / "keep.py").write_bytes(b"VALUE = 1\n")
    (root / "gone.txt").write_bytes(b"deleted in the range\n")
    (root / "old_name.txt").write_bytes(b"a file that is only renamed\n" * 4)
    (root / "tool.sh").write_bytes(b"echo tool\n")
    return root, _commit(root, "base")


def _symlink(root: Path, path: str, target: bytes) -> None:
    blob = _git(root, "hash-object", "-w", "--stdin", stdin=target)
    _git(root, "update-index", "--add", "--cacheinfo", f"120000,{blob},{path}")
    _git(root, "commit", "-q", "-m", "symlink")
    _git(root, "checkout", "--", path)


def _range(tmp_path: Path) -> tuple[Path, str, str]:
    """B -> T: one add, one modify, one delete, one rename, one mode change, one symlink."""
    root, base = _repository(tmp_path / "repo")
    (root / "added.py").write_bytes(b"NEW = 1\n")
    (root / "keep.py").write_bytes(b"VALUE = 2\n")
    (root / "gone.txt").unlink()
    _git(root, "mv", "old_name.txt", "new_name.txt")
    _commit(root, "edits")
    _git(root, "update-index", "--chmod=+x", "tool.sh")
    _git(root, "commit", "-q", "-m", "mode")
    _symlink(root, "link", b"keep.py")
    return root, base, _git(root, "rev-parse", "HEAD")


def test_the_range_is_gits_tree_diff_read_from_the_tip_commit(tmp_path):
    root, base, tip = _range(tmp_path)
    changeset = collect_committed_changeset(root, CATALOG, base=base, tip=tip)
    assert (changeset.base_commit, changeset.tip_commit) == (base, tip)
    assert {(e.path, e.kind, e.file_mode, e.old_path) for e in changeset.entries} == {
        ("added.py", ChangeKind.ADDED, "100644", None),
        ("keep.py", ChangeKind.MODIFIED, "100644", None),
        ("gone.txt", ChangeKind.DELETED, None, None),
        ("new_name.txt", ChangeKind.RENAMED, "100644", "old_name.txt"),
        ("tool.sh", ChangeKind.MODIFIED, "100755", None),
        ("link", ChangeKind.ADDED, "120000", None),
    }
    digests = {e.path: e.content_digest for e in changeset.entries}
    assert digests["keep.py"] == digest_content(b"VALUE = 2\n")
    assert digests["link"] == digest_content(b"keep.py")
    assert changeset.development_identity == committed_source_identity(root, CATALOG, base=base, tip=tip)


def _tip_is_short(root, base, tip):
    return base, tip[:12]


def _head_moved(root, base, tip):
    (root / "later.txt").write_text("after the tip\n", encoding="utf-8")
    _commit(root, "after")
    return base, tip


def _base_unknown(root, base, tip):
    return "no-such-branch", tip


def _base_not_ancestor(root, base, tip):
    _git(root, "checkout", "-q", "-b", "side", base)
    (root / "side.txt").write_text("side\n", encoding="utf-8")
    side = _commit(root, "side")
    _git(root, "checkout", "-q", "master")
    return side, tip


def _staged(root, base, tip):
    (root / "keep.py").write_bytes(b"VALUE = 3\n")
    _git(root, "add", "keep.py")
    return base, tip


def _unstaged(root, base, tip):
    (root / "keep.py").write_bytes(b"VALUE = 3\n")
    return base, tip


def _untracked(root, base, tip):
    (root / "stray.txt").write_text("stray\n", encoding="utf-8")
    return base, tip


def _empty(root, base, tip):
    return tip, tip


def _net_zero(root, base, tip):
    (root / "keep.py").write_bytes(b"VALUE = 9\n")
    _commit(root, "change")
    (root / "keep.py").write_bytes(b"VALUE = 2\n")
    head = _commit(root, "revert")
    return tip, head


@pytest.mark.parametrize(("arrange", "code"), [
    (_tip_is_short, "COMMITTED_RANGE_TIP_INVALID"),
    (_head_moved, "COMMITTED_RANGE_HEAD_NOT_TIP"),
    (_base_unknown, "COMMITTED_RANGE_BASE_UNRESOLVED"),
    (_base_not_ancestor, "COMMITTED_RANGE_BASE_NOT_ANCESTOR"),
    (_staged, "COMMITTED_RANGE_NOT_CLEAN"),
    (_unstaged, "COMMITTED_RANGE_NOT_CLEAN"),
    (_untracked, "COMMITTED_RANGE_NOT_CLEAN"),
    (_empty, "COMMITTED_RANGE_EMPTY"),
    (_net_zero, "COMMITTED_RANGE_EMPTY"),
], ids=lambda item: getattr(item, "__name__", item))
def test_an_invalid_range_refuses_with_its_named_reason(tmp_path, arrange, code):
    """R5, for the collector planning uses and the probe execution and acceptance use."""
    root, base, tip = _range(tmp_path)
    (root / "ignored").mkdir()
    (root / "ignored" / "artifact.bin").write_bytes(b"\0")  # ignored state never refuses
    base, tip = arrange(root, base, tip)
    for collect in (collect_committed_changeset, committed_source_identity):
        with pytest.raises(ContractError, match=code):
            collect(root, CATALOG, base=base, tip=tip)


def test_the_identity_moves_with_base_tip_and_catalog_only(tmp_path):
    root, base, tip = _range(tmp_path)
    middle = _git(root, "rev-parse", "HEAD~2")
    reference = committed_source_identity(root, CATALOG, base=base, tip=tip)
    assert committed_source_identity(root, CATALOG, base="master~3", tip=tip) == reference
    assert reference == committed_range_identity(base, tip, CATALOG)
    variants = {
        "base": committed_source_identity(root, CATALOG, base=middle, tip=tip),
        "catalog": committed_source_identity(root, OTHER_CATALOG, base=base, tip=tip),
    }
    (root / "keep.py").write_bytes(b"VALUE = 4\n")
    variants["tip"] = committed_source_identity(root, CATALOG, base=base, tip=_commit(root, "next"))
    assert len({reference, *variants.values()}) == 4, variants
    entries = collect_committed_changeset(root, CATALOG, base=base, tip=_git(root, "rev-parse", "HEAD")).entries
    with pytest.raises(ContractError, match="identity does not match"):
        CommittedChangeSet(base, tip, entries, CATALOG, variants["catalog"], root)


def test_deltas_and_comment_only_are_computed_over_the_range_base(tmp_path, monkeypatch):
    """R6: a lock moved in an earlier commit of the range is still a lock move, and
    an earlier code change is not hidden by a later comment-only commit."""
    from os_devinfra.quality import planner, worlds

    root, base = _repository(tmp_path / "repo")
    (root / "uv.lock").write_bytes(b'version = 1\n\n[[package]]\nname = "alpha"\nversion = "1.0"\n')
    (root / "doc.py").write_bytes(b"VALUE = 1\n")
    base = _commit(root, "lock")
    (root / "uv.lock").write_bytes(b'version = 1\n\n[[package]]\nname = "alpha"\nversion = "2.0"\n')
    (root / "doc.py").write_bytes(b"# commentary only\nVALUE = 1\n")
    (root / "keep.py").write_bytes(b"VALUE = 5\n")
    _commit(root, "lock move, comment, code")
    (root / "keep.py").write_bytes(b"# commentary only\nVALUE = 5\n")
    tip = _commit(root, "comment on the code change")

    seen = {}
    real_deltas, real_map = worlds.production_dependency_deltas, planner.production_consumer_map_delta

    def deltas(root_, *, base="HEAD"):
        seen["lock"] = base
        return real_deltas(root_, base=base)

    def map_delta(root_, *, base="HEAD"):
        seen["map"] = base
        return real_map(root_, base=base)

    def capture(changeset, catalog, **kwargs):
        seen["plan"] = (changeset, kwargs)
        return "planned"

    monkeypatch.setattr(worlds, "production_dependency_deltas", deltas)
    monkeypatch.setattr(planner, "production_consumer_map_delta", map_delta)
    monkeypatch.setattr(planner, "plan_development", capture)
    catalog = type("Catalog", (), {"digest": CATALOG})()
    assert planner.plan_committed_range(root, catalog, base=base, tip=tip) == "planned"
    changeset, kwargs = seen["plan"]
    assert (seen["lock"], seen["map"]) == (base, base)
    assert kwargs["lock_deltas"].describe() == ("uv.lock#alpha=1.0->2.0",)
    assert planner.comment_only_paths(changeset, root) == {"doc.py"}


def test_the_world_notes_list_reaches_the_plan_made_over_the_range(tmp_path, monkeypatch):
    """BL-206 AP-B5 (PL E38): the caller's notes list is the one the plan is made
    with, so the AC16 clauses come from the range's own deltas."""
    from os_devinfra.quality import planner

    root, base = _repository(tmp_path / "repo")
    (root / "keep.py").write_bytes(b"VALUE = 5\n")
    tip = _commit(root, "code")
    seen = {}

    def capture(changeset, catalog, **kwargs):
        seen.update(kwargs)
        return "planned"

    monkeypatch.setattr(planner, "plan_development", capture)
    catalog = type("Catalog", (), {"digest": CATALOG})()
    notes: list[str] = []
    assert planner.plan_committed_range(root, catalog, base=base, tip=tip, notes=notes) == "planned"
    assert seen["notes"] is notes


def test_a_committed_test_module_change_plans_like_the_same_dirty_change(tmp_path):
    """BL-182 R1 (a changed test module plans the Families that execute it) holds
    for the module's committed change exactly as for its dirty one."""
    from os_devinfra.quality import plan_development
    from tests.product_reference import reference
    from tests.quality.test_quality_planner import (
        _incomplete_only,
        _pick,
        _r1_inputs,
        _r1_plan,
        snapshot_entry,
    )

    path = _pick(_incomplete_only)
    catalog, _view, _consumers = _r1_inputs()
    root, _ = _repository(tmp_path / "repo")
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    (root / path).write_bytes(b"def test_case():\n    assert True\n")
    base = _commit(root, "module")
    (root / path).write_bytes(b"def test_case():\n    assert 1\n")
    tip = _commit(root, "module change")
    committed = plan_development(
        collect_committed_changeset(root, catalog.digest, base=base, tip=tip),
        catalog, product_root=reference().root,
    )
    dirty = _r1_plan(snapshot_entry(path))
    assert committed.source_identity == committed_range_identity(base, tip, catalog.digest)
    def shape(plan):
        return (plan.requested_gate, plan.reasons, plan.family_ids, plan.triggered_family_ids,
                sorted(((batch.provider, batch.members) for batch in plan.batches), key=repr))
    assert shape(committed) == shape(dirty)


def test_the_executor_refuses_half_a_committed_range(capsys):
    from os_devinfra.quality.execution import _cli

    code = _cli(["--plan", "p.json", "--gate", "T1", "--batch", "b", "--lane-root", ".",
                 "--lane", "1", "--canonical-python", "python", "--powershell", "pwsh",
                 "--privilege", "standard", "--execution-owner", "EX", "--serialized", "false",
                 "--output", "r.json", "--committed-base", "master"])
    assert code == 2
    assert "COMMITTED_RANGE_ARGUMENTS" in capsys.readouterr().err
