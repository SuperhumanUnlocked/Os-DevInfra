"""Compatibility check (BL-206 AP-B2, AC13): can DevInfra revision R plan these candidates?

The command runs as the PL runs it: the launcher builds the export of the
session's fixture DevInfra revision in scratch and runs the check from there,
against disposable, test-owned Product lanes with real collection. Revisions
that fail are clones of the fixture source with one committed change.
"""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from os_devinfra import revisions
from os_devinfra.quality import ContractError, catalog, compat_check, proof_slots
from os_devinfra.quality.consumer_nodes import source_identity
from os_devinfra.quality.contracts import ExecutionContext, PrivilegeLevel
from tests import process_support
from tests.process_support import fixture_git_env, install_fixture_interpreters
from tests.quality.test_cohort_mode import C1_UNIVERSE
from tests.quality.test_slot_delta import LOCK_LINE_ENDINGS, fingerprint, hold_locks
from tests.test_revisions import git, init

UNKNOWN = "os_organism/config/tests/test_unknown.py"


def _write(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _untagged(text):
    return "\n".join(line for line in text.split("\n")
                     if "os_organism_proof(" not in line and "@os-organism-proof" not in line)


@pytest.fixture
def lane(tmp_path):
    """A lane whose first commit carries no proof tag and whose second carries them all."""
    root = tmp_path / "lane"
    init(root)
    _write(root, {name: _untagged(text) for name, text in C1_UNIVERSE.items()})
    python = install_fixture_interpreters(root)
    git(root, "add", ".")
    git(root, "commit", "-m", "untagged")
    untagged = git(root, "rev-parse", "HEAD")
    _write(root, C1_UNIVERSE)
    git(root, "add", ".")
    git(root, "commit", "-m", "tagged")
    return root, python, untagged


def _bytes(root):
    """Every file under the lane, `.git` included: what any write would move."""
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(path.relative_to(root).as_posix().encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()


def _run(tmp_path, capsys, candidates, *, source=None, revision=None):
    out, scratch = tmp_path / "compat.json", tmp_path / "scratch"
    scratch.mkdir(exist_ok=True)
    argv = ["--devinfra-root", str(source or process_support._FIXTURE_SOURCE),
            "--revision", revision or process_support._FIXTURE_SHA, "--json", str(out), "--scratch", str(scratch)]
    for spec, python in candidates:
        argv += ["--candidate", spec, "--python", str(python)]
    code = compat_check.main(argv)
    captured = capsys.readouterr()
    assert list(scratch.iterdir()) == []
    document = json.loads(out.read_text(encoding="utf-8"))
    assert document["exit_code"] == code and document["scratch_removed"] is True
    assert document["launcher"]["note"] == compat_check.LAUNCHER_NOTE
    assert captured.out.startswith("launcher revision=") and f"({compat_check.LAUNCHER_NOTE})" in captured.out
    return code, document, captured.out


def _revision(tmp_path, change):
    """A clone of the fixture DevInfra source with one committed `change`; (source, revision)."""
    env = fixture_git_env(tmp_path / "git-config")
    source = tmp_path / "devinfra"
    subprocess.run(["git", "clone", "-q", str(process_support._FIXTURE_SOURCE), str(source)],
                   env=env, check=True, capture_output=True)
    change(source / compat_check.CHECK_PATH)
    for args in (["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@example.invalid",
                                 "-c", "core.hooksPath=NUL", "commit", "-q", "-m", "changed check"]):
        subprocess.run(["git", "-C", str(source), *args], env=env, check=True, capture_output=True)
    return source, git(source, "rev-parse", "HEAD")


def test_a_working_and_a_commit_candidate_get_their_own_verdicts_and_the_lane_is_untouched(
        lane, tmp_path, capsys):
    root, python, untagged = lane
    (root / "notes.txt").write_text("uncommitted\n", encoding="utf-8")
    before = (fingerprint(root), _bytes(root))
    code, document, out = _run(tmp_path, capsys, [(str(root), python), (f"{root} at {untagged[:12]}", python)])
    assert (fingerprint(root), _bytes(root)) == before
    expected = revisions.build_export(process_support._FIXTURE_SOURCE, process_support._FIXTURE_SHA,
                                      tmp_path / "expected").identity
    assert document["produced_by"] == "child"
    assert document["devinfra"]["proof"] == {"start": "verified", "end": "verified"}
    assert (document["devinfra"]["revision"], document["devinfra"]["export_identity"],
            document["devinfra"]["source_root"]) == (
        process_support._FIXTURE_SHA, expected, str(Path(process_support._FIXTURE_SOURCE).resolve()))
    working, committed = document["candidates"]
    assert (working["verdict"], working["mode"], working["identity"], working["cause"]) == (
        "COMPATIBLE", "working", {"source": source_identity(root), "uncommitted": True}, None)
    assert (committed["verdict"], committed["mode"], committed["identity"]) == (
        "INCOMPATIBLE", "commit", {"commit": untagged})
    assert committed["cause"]["code"] == "SLOT_EMPTY"
    assert committed["cause"]["slots_without_carrier"] == sorted(s.id for s in proof_slots.C1_SLOTS)
    assert all((r["devinfra_revision"], r["export_identity"]) == (process_support._FIXTURE_SHA, expected)
               for r in document["candidates"])
    assert code == 1 and out.rstrip().endswith("exit 1")
    assert f"COMPATIBLE {root} mode=working source={working['identity']['source']} uncommitted=yes" in out
    assert f"INCOMPATIBLE {root} mode=commit commit={untagged}" in out
    assert "  cause SLOT_EMPTY: slots without carrier: " + ", ".join(sorted(s.id for s in proof_slots.C1_SLOTS)) in out
    assert ((committed["cause"]["complete"], committed["cause"]["note"]) == (False, compat_check.FIRST_REFUSAL_NOTE)
            and f"  note: {compat_check.FIRST_REFUSAL_NOTE}\n" in out and out.count("  note: ") == 1)


def test_an_unknown_tag_is_incompatible_and_a_not_checked_candidate_does_not_hide_it(lane, tmp_path, capsys):
    root, python, _untagged_commit = lane
    # A commit whose world lock differs from the lane's interpreter world; the worktree keeps the lane's lock.
    lock = (root / "uv.lock").read_bytes()
    (root / "uv.lock").write_bytes(lock + b"# moved\n")
    git(root, "commit", "-qam", "lock moved")
    (root / "uv.lock").write_bytes(lock)
    _write(root, {UNKNOWN: 'import pytest\n\n@pytest.mark.os_organism_proof("zz.unknown.slot")\ndef test_u():\n    pass\n'})
    code, document, out = _run(tmp_path, capsys, [(str(root), python), (f"{root} at {'0' * 40}", python),
                                                  (f"{root} at HEAD", python)])
    unknown, missing, moved = document["candidates"]
    assert (moved["verdict"], moved["cause"]["code"]) == ("NOT_CHECKED", "WORLD_LOCK_MISMATCH")
    assert unknown["verdict"] == "INCOMPATIBLE"
    assert (unknown["cause"]["code"], unknown["cause"]["unknown_tags"]) == (
        "CONSUMER_INVENTORY_SLOT_UNKNOWN", ["zz.unknown.slot"])
    assert (missing["verdict"], missing["cause"]["code"], missing["identity"]) == ("NOT_CHECKED", "SLOT_DELTA_GIT", None)
    assert code == 2 and "  cause CONSUMER_INVENTORY_SLOT_UNKNOWN: unknown tags: zz.unknown.slot" in out
    # A refusal code may end the text with no colon after it; it is still the innermost cause.
    assert compat_check.classify(ContractError("CONSUMER_COLLECTION_UNAVAILABLE: CONSUMER_COLLECTION_SOURCE_CHANGED")) == (
        "NOT_CHECKED", {"code": "CONSUMER_COLLECTION_SOURCE_CHANGED", "wrapped_by": ["CONSUMER_COLLECTION_UNAVAILABLE"],
                        "detail": "CONSUMER_COLLECTION_UNAVAILABLE: CONSUMER_COLLECTION_SOURCE_CHANGED"})


@pytest.mark.parametrize("autocrlf, worktree, _written, answers",
                         [case for case in LOCK_LINE_ENDINGS if case.id != "mixed worktree gets no adaptation"])
def test_a_commit_candidate_answers_whatever_line_ending_the_lane_holds_its_locks_in(
        lane, tmp_path, capsys, autocrlf, worktree, _written, answers):
    root, python, _untagged_commit = lane
    commit, _committed = hold_locks(root, autocrlf, worktree)
    before = (fingerprint(root), _bytes(root))
    code, document, _out = _run(tmp_path, capsys, [(f"{root} at HEAD", python)])
    (row,) = document["candidates"]
    assert row["identity"] == {"commit": commit}
    if answers:
        assert (row["verdict"], row["cause"], code) == ("COMPATIBLE", None, 0)
    else:
        assert (row["verdict"], row["cause"]["code"], code) == ("NOT_CHECKED", "WORLD_LOCK_MISMATCH", 2)
    assert (fingerprint(root), _bytes(root)) == before


def test_a_refusal_after_the_working_source_moved_is_not_checked(lane, tmp_path, monkeypatch):
    root, python, _untagged_commit = lane
    real = catalog.candidate_catalog

    def moving(context, tree, interpreter):
        # The source moves while the collection runs, and the moved source refuses a tag.
        _write(tree, {UNKNOWN: 'import pytest\n\n@pytest.mark.os_organism_proof("zz.unknown.slot")\ndef test_u():\n    pass\n'})
        return real(context, tree, interpreter)
    monkeypatch.setattr(catalog, "candidate_catalog", moving)
    version = sys.version_info
    context = ExecutionContext(lane_id=None, worktree_identity=None, privilege=PrivilegeLevel.STANDARD,
                               interpreter_identity=f"{sys.executable}|{version.major}.{version.minor}",
                               execution_owner="compat_check", serialized=False)
    before = source_identity(root)
    row = compat_check.check_candidate(str(root), python, tmp_path, context)
    assert row["identity"]["source"] == before != source_identity(root)
    assert (row["verdict"], row["cause"]["code"]) == ("NOT_CHECKED", "CONSUMER_COLLECTION_SOURCE_CHANGED")
    assert row["cause"]["withdrawn_refusal"] == "CONSUMER_INVENTORY_SLOT_UNKNOWN"
    assert "complete" not in row["cause"]


def test_an_unreadable_file_is_not_checked_and_a_missing_literal_is_incompatible():
    wrapper = "CONSUMER_COLLECTION_UNAVAILABLE: CONSUMER_INVENTORY_SLOT_NOT_LITERAL: "
    unreadable = compat_check.classify(ContractError(wrapper + "unreadable os_organism/config/tests/test_a.py"))
    missing = compat_check.classify(ContractError(wrapper + "os_organism/config/tests/test_a.py::test_a 'c1.slot'"))
    assert (unreadable[0], unreadable[1]["code"], "complete" in unreadable[1]) == (
        "NOT_CHECKED", "CONSUMER_INVENTORY_SLOT_NOT_LITERAL", False)
    assert (missing[0], missing[1]["code"], missing[1]["complete"]) == (
        "INCOMPATIBLE", "CONSUMER_INVENTORY_SLOT_NOT_LITERAL", False)


def _crash(path):
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("def child_main(argv):\n", "def child_main(argv):\n"
                                 "    (Path(argv[argv.index('--scratch') + 1]) / 'left.txt').write_text('x')\n"
                                 "    os._exit(3)\n", 1), encoding="utf-8")


def _hang(path):
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("def child_main(argv):\n", "def child_main(argv):\n"
                                 "    (Path(argv[argv.index('--scratch') + 1]) / 'left.txt').write_text('x')\n"
                                 "    time.sleep(300)\n", 1), encoding="utf-8")


@pytest.mark.parametrize("change", [_crash, _hang], ids=["failed", "killed"])
def test_a_failed_or_killed_child_is_not_checked_and_leaves_no_scratch(tmp_path, capsys, change):
    source, revision = _revision(tmp_path, change)
    spec = str(tmp_path / "never-read")
    if change is _crash:
        code, document, out = _run(tmp_path, capsys, [(spec, "python.exe")], source=source, revision=revision)
        reason = ("CHILD_FAILED", "child exit 3")
    else:
        scratch = tmp_path / "scratch"
        scratch.mkdir()
        document, out, removed = compat_check.launch(source, revision, [(spec, "python.exe")],
                                                     scratch=scratch, child_timeout=20)
        assert removed and list(scratch.iterdir()) == []
        code, reason = document["exit_code"], ("CHILD_TIMEOUT", "was killed")
    (row,) = document["candidates"]
    assert (row["verdict"], row["cause"]["code"], row["identity"]) == ("NOT_CHECKED", reason[0], None)
    assert reason[1] in row["cause"]["detail"]
    assert document["produced_by"] == "launcher (no child result)" and document["devinfra"]["export_identity"] is None
    assert code == 2 and "no child result: " + reason[0] in out


def _invalid_result(path):
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("def child_main(argv):\n", "def child_main(argv):\n"
                                 "    Path(argv[argv.index('--result') + 1]).write_text("
                                 "'{\"schema\": \"not-the-schema\"}', encoding='utf-8')\n"
                                 "    os._exit(0)\n", 1), encoding="utf-8")


def _assert_not_checked(code, document, out, code_name, detail):
    (row,) = document["candidates"]
    assert (code, row["verdict"], row["cause"]["code"]) == (2, "NOT_CHECKED", code_name)
    assert detail in row["cause"]["detail"] and document["not_checked_reason"]["code"] == code_name
    assert document["produced_by"] == "launcher (no child result)"
    assert "no child result: " + code_name in out


def test_a_child_result_of_another_shape_is_not_checked(tmp_path, capsys):
    """A child that exits 0 with a result of the wrong shape is no verdict."""
    source, revision = _revision(tmp_path, _invalid_result)
    code, document, out = _run(tmp_path, capsys, [(str(tmp_path / "never-read"), "python.exe")],
                               source=source, revision=revision)
    _assert_not_checked(code, document, out, "CHILD_RESULT_INVALID", "child exit 0")


def test_an_export_that_cannot_be_built_is_not_checked(tmp_path, capsys, monkeypatch):
    def fail(*_args, **_kwargs):
        raise RuntimeError("export defect")

    monkeypatch.setattr(revisions, "build_export", fail)
    code, document, out = _run(tmp_path, capsys, [(str(tmp_path / "never-read"), "python.exe")])
    _assert_not_checked(code, document, out, "EXPORT_BUILD_FAILED", "RuntimeError: export defect")


def test_a_launcher_failure_is_not_checked_and_leaves_no_scratch(tmp_path, capsys, monkeypatch):
    def fail(*_args, **_kwargs):
        raise RuntimeError("launcher defect")

    monkeypatch.setattr(compat_check, "_launch", fail)
    code, document, out = _run(tmp_path, capsys, [(str(tmp_path / "never-read"), "python.exe")])
    _assert_not_checked(code, document, out, "LAUNCHER_FAILED", "RuntimeError: launcher defect")


@pytest.mark.parametrize("case", ["not a commit", "lacks the check"])
def test_a_revision_the_source_cannot_give_or_without_the_check_is_not_checked(tmp_path, capsys, case):
    if case == "not a commit":
        source, revision, code_name = process_support._FIXTURE_SOURCE, "no-such-revision", "REVISION_NOT_COMMIT"
    else:
        source, revision = _revision(tmp_path, Path.unlink)
        code_name = "REVISION_LACKS_CHECK"
    code, document, out = _run(tmp_path, capsys, [(str(tmp_path / "never-read"), "python.exe")],
                               source=source, revision=revision)
    (row,) = document["candidates"]
    assert (code, row["verdict"], row["cause"]["code"]) == (2, "NOT_CHECKED", code_name)
    assert str(Path(source).resolve()) in row["cause"]["detail"]
    assert document["devinfra"]["source_root"] == str(Path(source).resolve())
    assert f"source={Path(source).resolve()}" in out


@pytest.mark.parametrize("when", ["start", "end"])
def test_a_child_that_cannot_prove_its_export_checks_nothing(tmp_path, capsys, monkeypatch, when):
    export = revisions.build_export(process_support._FIXTURE_SOURCE, process_support._FIXTURE_SHA, tmp_path / "common")
    if when == "end":
        proofs = iter([export, ContractError("COMPAT_MODULE_ORIGIN: late")])

        def prove(*_args):
            outcome = next(proofs)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        monkeypatch.setattr(compat_check, "prove_export", prove)
        monkeypatch.setattr(compat_check, "check_candidate",
                            lambda spec, python, _scratch, _context: compat_check._row(spec, python, verdict="COMPATIBLE"))
    # At start: this process runs the working tree's module, never the export's.
    result = tmp_path / "result.json"
    code = compat_check.main(["--child", "--export", str(export.path), "--devinfra-root",
                              str(process_support._FIXTURE_SOURCE), "--revision", process_support._FIXTURE_SHA,
                              "--result", str(result), "--scratch", str(tmp_path),
                              "--candidate", "a", "--python", "p", "--candidate", "b", "--python", "q"])
    document = json.loads(result.read_text(encoding="utf-8"))
    assert code == document["exit_code"] == 2
    assert document["devinfra"]["proof"][when] == "failed"
    assert [(r["verdict"], r["cause"]["code"]) for r in document["candidates"]] == [("NOT_CHECKED", "EXPORT_PROOF_FAILED")] * 2
    detail = document["candidates"][0]["cause"]["detail"]
    if when == "start":
        assert "COMPAT_EXPORT_MISMATCH" in detail
    else:
        assert "COMPAT_MODULE_ORIGIN: late" in detail
        assert [r["withdrawn_verdict"] for r in document["candidates"]] == ["COMPATIBLE"] * 2
    assert "EXPORT_PROOF_FAILED" in capsys.readouterr().out
