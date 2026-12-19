"""Slot delta diagnostic (BL-182 AP-10): membership changes inside proof slots.

`compare` is pure, so each kind of change is one synthetic inventory pair. The
command itself runs once per case against a disposable, test-owned Product
universe with real collection on both sides. Those cases also check that the
base is materialized without touching the Product repository, and that a
report is exit 0 whatever it contains while no report is exit 2.
"""
import json
import os
import subprocess

import pytest

from os_devinfra.quality import slot_delta
from os_devinfra.quality.consumer_nodes import (
    CandidateInventory,
    InventoryNode,
    NodeTestFile,
)
from os_devinfra.quality.proof_slots import (
    ROOT_SLOT,
    SLOTS,
    TAG_SLOT,
)
from tests.process_support import install_fixture_interpreters
from tests.test_revisions import git, init

_BY_ID = {s.id: s for s in SLOTS}
TAG = _BY_ID["ec_ui.ledger.wiring"]
OTHER = _BY_ID["ec_ui.router_launch.wiring"]
NODE = _BY_ID["ec_ui.behavior.oracle"]
ROOT = _BY_ID["config.runtime_configuration_contract.oracle"]
# A tag slot of another cohort than the C1 ones above.
SECOND_TAG = _BY_ID["dev.release_tooling.oracle.refusal"]
POLICY = (TAG, OTHER, NODE, ROOT, SECOND_TAG)


def inventory(*python, node=()):
    return CandidateInventory("source", (), tuple(InventoryNode(*n) for n in python),
                              tuple(NodeTestFile(*f) for f in node))


def delta(base, candidate):
    return slot_delta.compare(base, candidate, POLICY)


def changed(result):
    return {s["slot"]: (s["removed"], s["added"], s["flags"]) for s in result["slots"]}


A = ("root", "os_organism/ui/tests/test_a.py::test_a", (TAG.id,), False)
B = ("root", "os_organism/ui/tests/test_a.py::test_b", (TAG.id,), False)


def test_an_unchanged_candidate_is_an_empty_delta():
    same = inventory(A, B, ("root", "os_organism/config/tests/test_c.py::test_c", (), False),
                     node=[("os_organism/EC/ui/js/a.test.js", (NODE.id,))])
    assert delta(same, same) == {"slots": [], "nodes_lost_all_tags": [], "nodes_gained_first_tag": [],
                                 "undefined_slots": {"base": {}, "candidate": {}}}


def test_an_added_and_a_deleted_node_are_listed_by_node_id():
    c = ("root", "os_organism/ui/tests/test_a.py::test_c", (TAG.id,), False)
    assert changed(delta(inventory(A, B), inventory(A, c))) == {
        TAG.id: (["root:" + B[1]], ["root:" + c[1]], [])}


def test_a_rename_is_one_removal_plus_one_addition():
    moved = ("root", "os_organism/ui/tests/test_moved.py::test_a", (TAG.id,), False)
    result = delta(inventory(A, B), inventory(moved, B))
    assert changed(result) == {TAG.id: (["root:" + A[1]], ["root:" + moved[1]], [])}
    # Neither side of a rename is "the same node", so no tag gain or loss is claimed.
    assert result["nodes_lost_all_tags"] == result["nodes_gained_first_tag"] == []


def test_a_retag_leaves_one_slot_and_joins_the_other():
    other = ("root", A[1], (OTHER.id,), False)
    assert changed(delta(inventory(A, B), inventory(other, B))) == {
        TAG.id: (["root:" + A[1]], [], []), OTHER.id: ([], ["root:" + A[1]], ["became_non_empty"])}


def test_removing_the_last_node_of_a_slot_makes_it_empty():
    result = delta(inventory(A), inventory())
    assert changed(result) == {TAG.id: (["root:" + A[1]], [], ["became_empty"])}
    assert result["slots"][0]["base"] == {"nodes": 1, "state": "runnable"}
    assert result["slots"][0]["candidate"] == {"nodes": 0, "state": "empty"}


@pytest.mark.parametrize(("before", "after", "states"), [
    (False, True, ("runnable", "tier_b_only")),
    (True, False, ("tier_b_only", "runnable")),
])
def test_a_slot_crossing_wholly_tier_b_is_a_tier_change(before, after, states):
    base = inventory(A[:3] + (before,), B[:3] + (before,))
    candidate = inventory(A[:3] + (after,), B[:3] + (after,))
    (entry,) = delta(base, candidate)["slots"]
    assert (entry["flags"], entry["removed"], entry["added"]) == (["tier_changed"], [], [])
    assert (entry["base"]["state"], entry["candidate"]["state"]) == states


def test_one_node_turning_tier_b_in_a_runnable_slot_is_no_tier_change():
    assert delta(inventory(A, B), inventory(A[:3] + (True,), B)) == delta(inventory(A), inventory(A))


def test_a_node_kept_on_both_sides_that_loses_or_gains_all_tags_is_listed():
    plain = ("root", "os_organism/ui/tests/test_a.py::test_p", (), False)
    result = delta(inventory(A, plain), inventory(A[:2] + ((), False), plain[:2] + ((SECOND_TAG.id,), False)))
    assert result["nodes_lost_all_tags"] == ["root:" + A[1]]
    assert result["nodes_gained_first_tag"] == ["root:" + plain[1]]
    assert changed(result)[SECOND_TAG.id] == ([], ["root:" + plain[1]], ["became_non_empty"])


def test_undefined_slot_ids_are_reported_per_side_and_never_as_slots():
    odd = ("root", A[1], (TAG.id, "zz.undefined.one"), False)
    gone = ("root", B[1], ("zz.undefined.two",), False)
    result = delta(inventory(A, gone), inventory(odd, B))
    assert result["undefined_slots"] == {"base": {"zz.undefined.two": ["root:" + B[1]]},
                                         "candidate": {"zz.undefined.one": ["root:" + A[1]]}}
    assert {s["slot"] for s in result["slots"]} == {TAG.id}


def test_a_root_slot_holds_every_node_of_its_world_under_its_root_untagged():
    inside = ("root", "os_organism/config/tests/test_c.py::test_c", (), False)
    other_world = ("assessment", "os_organism/config/tests/test_c.py::test_c", (), False)
    beside = ("root", "os_organism/configuration/tests/test_c.py::test_c", (), False)
    (entry,) = delta(inventory(), inventory(inside, other_world, beside))["slots"]
    assert (entry["slot"], entry["added"], entry["kind"]) == (ROOT.id, ["root:" + inside[1]], ROOT_SLOT)


def test_node_test_files_are_members_by_their_header():
    result = delta(inventory(node=[("os_organism/EC/ui/js/a.test.js", (NODE.id,))]),
                   inventory(node=[("os_organism/EC/ui/js/a.test.js", ())]))
    assert changed(result) == {NODE.id: (["node:os_organism/EC/ui/js/a.test.js"], [], ["became_empty"])}
    assert result["nodes_lost_all_tags"] == ["node:os_organism/EC/ui/js/a.test.js"]


def test_every_defined_slot_is_covered():
    nodes = [("root", f"os_organism/x/tests/test_{i}.py::test", (s.id,), False)
             for i, s in enumerate(SLOTS) if s.kind == TAG_SLOT]
    result = slot_delta.compare(inventory(), inventory(*nodes), SLOTS)
    assert {s["slot"] for s in result["slots"]} == {s.id for s in SLOTS if s.kind == TAG_SLOT}


def test_the_delta_is_ordered_whatever_the_inventory_order():
    nodes = [A, B, ("root", "os_organism/ui/tests/test_0.py::test", (OTHER.id, TAG.id), False)]
    forward = delta(inventory(), inventory(*nodes))
    assert forward == delta(inventory(), inventory(*reversed(nodes)))
    assert [s["slot"] for s in forward["slots"]] == sorted(s["slot"] for s in forward["slots"])
    assert all(s["added"] == sorted(s["added"]) for s in forward["slots"])


# -- The command on a disposable Product universe --------------------------------

LEDGER = "os_organism/ui/tests/test_ledger.py"
CONFIG = "os_organism/config/tests/test_config.py"
UI_NODE = "os_organism/EC/ui/js/panels/a.test.js"
UNIVERSE = {
    "os_organism/__init__.py": "",
    "pytest.ini": ("[pytest]\nstrict_markers = true\nmarkers =\n"
                   "    tier_b: T3 only\n    os_organism_proof(slot_id): proof slot membership\n"),
    "pyproject.toml": '[project]\nname="slot-delta-disposable"\nversion="0"\n',
    "uv.lock": '[[package]]\nname="pytest"\nversion="' + pytest.__version__ + '"\n',
    "os_organism/E3/assessment/pyproject.toml": '[project]\nname="slot-delta-world"\nversion="0"\n',
    "os_organism/E3/assessment/uv.lock": '[[package]]\nname="pytest"\nversion="' + pytest.__version__ + '"\n',
    "os_organism/E3/assessment/tests/test_world.py": "def test_w(): pass\n",
    ".gitignore": ".venv/\n__pycache__/\n*.pyc\n",
    LEDGER: ('import pytest\npytestmark = pytest.mark.os_organism_proof("ec_ui.ledger.wiring")\n'
             "def test_kept(): pass\ndef test_renamed(): pass\n"),
    CONFIG: "def test_c(): pass\n",
    UI_NODE: "// @os-organism-proof ec_ui.behavior.oracle\n'use strict';\n",
}


@pytest.fixture
def product(tmp_path):
    root = tmp_path / "product"
    init(root)
    for name, text in UNIVERSE.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    python = install_fixture_interpreters(root)
    git(root, "add", ".")
    git(root, "commit", "-m", "base")
    return root, python, git(root, "rev-parse", "HEAD")


def fingerprint(root):
    """HEAD, every ref, index bytes, status, object store: what a mutation would move."""
    status = subprocess.run(["git", "-C", str(root), "status", "--porcelain"], capture_output=True, text=True,
                            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"}, check=True).stdout
    return (git(root, "rev-parse", "HEAD"), git(root, "for-each-ref"), (root / ".git/index").read_bytes(),
            status, git(root, "count-objects", "-v"), sorted(p.name for p in (root / ".git").iterdir()))


def run(root, python, base, tmp_path, capsys):
    out, scratch = tmp_path / "delta.json", tmp_path / "scratch"
    scratch.mkdir(exist_ok=True)
    code = slot_delta.main(["--product-root", str(root), "--python", str(python), "--base", base,
                            "--json", str(out), "--scratch", str(scratch)])
    captured = capsys.readouterr()
    assert list(scratch.iterdir()) == []
    return code, (json.loads(out.read_text(encoding="utf-8")) if out.exists() else None), captured


def test_the_command_reports_a_staged_candidate_against_its_base_without_touching_the_repository(
        product, tmp_path, capsys):
    root, python, base = product
    text = (root / LEDGER).read_text(encoding="utf-8")
    (root / LEDGER).write_text(text.replace("test_renamed", "test_renamed_now") + "def test_added(): pass\n",
                               encoding="utf-8")
    (root / CONFIG).write_text("import pytest\n@pytest.mark.tier_b\ndef test_c(): pass\n"
                               '@pytest.mark.os_organism_proof("zz.undefined.slot")\ndef test_d(): pass\n',
                               encoding="utf-8")
    (root / UI_NODE).unlink()
    git(root, "add", "-A")
    before = fingerprint(root)
    code, document, captured = run(root, python, base, tmp_path, capsys)
    assert code == 0 and fingerprint(root) == before
    assert document["base_commit"] == base and document["defined_slots"] == len(SLOTS)
    assert changed(document) == {
        "config.runtime_configuration_contract.oracle": ([], ["root:" + CONFIG + "::test_d"], []),
        "ec_ui.behavior.oracle": (["node:" + UI_NODE], [], ["became_empty"]),
        "ec_ui.ledger.wiring": (["root:" + LEDGER + "::test_renamed"],
                                ["root:" + LEDGER + "::test_added", "root:" + LEDGER + "::test_renamed_now"], []),
    }
    assert document["undefined_slots"] == {"base": {}, "candidate": {"zz.undefined.slot": ["root:" + CONFIG + "::test_d"]}}
    assert "ec_ui.behavior.oracle (C1 DYNAMIC): 1 runnable -> 0 empty [became_empty]" in captured.out
    assert captured.err == ""


def test_an_unchanged_candidate_is_an_empty_report_and_the_same_bytes_twice(product, tmp_path, capsys):
    root, python, base = product
    code, document, captured = run(root, python, "HEAD", tmp_path, capsys)
    first = (tmp_path / "delta.json").read_bytes()
    assert code == 0 and document["base_commit"] == base and document["slots"] == []
    assert "  no membership change\n" in captured.out
    assert run(root, python, "HEAD", tmp_path, capsys)[0] == 0
    assert (tmp_path / "delta.json").read_bytes() == first


@pytest.mark.parametrize("case", ["unknown base", "base lock differs"])
def test_no_report_is_exit_2_with_the_reason_and_no_json(product, tmp_path, capsys, case):
    root, python, base = product
    if case == "unknown base":
        base = "0" * 40
        reason = "SLOT_DELTA_GIT"
    else:
        # Both sides collect in the candidate's worlds; a base with another lock cannot.
        (root / "uv.lock").write_text((root / "uv.lock").read_text(encoding="utf-8") + "# moved\n", encoding="utf-8")
        git(root, "add", "-A")
        git(root, "commit", "-m", "lock moved")
        reason = "canonical world lock differs"
    code, document, captured = run(root, python, base, tmp_path, capsys)
    assert (code, document, captured.out) == (2, None, "")
    assert captured.err.startswith("slot_delta: no report: ") and reason in captured.err


WORLD_LOCKS = ("uv.lock", "os_organism/E3/assessment/uv.lock")


def hold_locks(root, autocrlf, worktree):
    """Commit the world locks in LF under `core.autocrlf=<autocrlf>`, then hold them in the
    worktree as `worktree`: "lf" (what `uv lock` writes), "crlf", "mixed" (one CRLF line among
    LF ones) or "edited" (LF with an unstaged content change). Returns (commit, committed bytes)."""
    git(root, "config", "--local", "core.autocrlf", autocrlf)
    committed = {}
    for lock in WORLD_LOCKS:
        committed[lock] = (root / lock).read_bytes().replace(b"\r\n", b"\n")
        (root / lock).write_bytes(committed[lock])
    git(root, "add", "-A")
    git(root, "commit", "--allow-empty", "-m", "locks in LF")
    held = {"lf": lambda b: b, "crlf": lambda b: b.replace(b"\n", b"\r\n"),
            "mixed": lambda b: b.replace(b"\n", b"\r\n", 1), "edited": lambda b: b + b"# unstaged\n"}[worktree]
    for lock in WORLD_LOCKS:
        (root / lock).write_bytes(held(committed[lock]))
    return git(root, "rev-parse", "HEAD"), committed


# (core.autocrlf, worktree lock, line ending the base checkout writes, the report answers)
LOCK_LINE_ENDINGS = [
    pytest.param("true", "lf", "lf", True, id="lf worktree, crlf checkout"),
    pytest.param("input", "crlf", "crlf", True, id="crlf worktree, lf checkout"),
    pytest.param("true", "mixed", "crlf", False, id="mixed worktree gets no adaptation"),
    pytest.param("true", "edited", "lf", False, id="unstaged content change"),
]


@pytest.mark.parametrize("autocrlf, worktree, written, answers", LOCK_LINE_ENDINGS)
def test_the_base_takes_the_lanes_lock_line_ending_and_only_the_commits_content(
        product, tmp_path, capsys, autocrlf, worktree, written, answers):
    root, python, _first = product
    base, committed = hold_locks(root, autocrlf, worktree)
    before = (fingerprint(root), {lock: (root / lock).read_bytes() for lock in WORLD_LOCKS})
    tree = slot_delta.materialize_base(root, base, tmp_path / "tree")
    for lock in WORLD_LOCKS:
        expected = committed[lock] if written == "lf" else committed[lock].replace(b"\n", b"\r\n")
        assert (tree / lock).read_bytes() == expected
    code, document, captured = run(root, python, base, tmp_path, capsys)
    if answers:
        assert (code, document["base_commit"], captured.err) == (0, base, "")
    else:
        assert (code, document) == (2, None) and "canonical world lock differs" in captured.err
    assert (fingerprint(root), {lock: (root / lock).read_bytes() for lock in WORLD_LOCKS}) == before
