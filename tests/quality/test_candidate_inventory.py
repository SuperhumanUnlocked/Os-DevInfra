"""Candidate-node inventory: every node of both Python worlds plus Node test files, fail closed.

Real collection in disposable, test-owned product universes (`collect_inventory`);
payload faults the real collector cannot emit are driven through `_validate_inventory`.
One distinct failure mechanism per table row.
"""
import re
import sys
import time
from pathlib import Path

import pytest

from os_devinfra.quality import ContractError, consumer_nodes
from os_devinfra.quality.consumer_nodes import InventoryNode, NodeTestFile
from tests.process_support import install_fixture_interpreters
from tests.test_revisions import git, init

SLOTS = frozenset({"ui.alpha", "ui.beta", "ui.gamma", "assessment.delta"})
TAGGED = "os_organism/ui/tests/test_tagged.py"
UNTAGGED = "os_organism/core/tests/test_untagged.py"
WORLD_TEST = "os_organism/E3/assessment/tests/test_world.py"
NODE_TAGGED = "os_organism/EC/ui/js/panels/a.test.js"
NODE_PLAIN = "os_organism/EC/ui/js/panels/b.test.js"
UNIVERSE = {
    "os_organism/__init__.py": "",
    "pytest.ini": (
        "[pytest]\nstrict_markers = true\nmarkers =\n"
        "    tier_b: T3 only\n    os_organism_proof(slot_id): proof slot membership\n"
    ),
    "pyproject.toml": '[project]\nname="inventory-disposable"\nversion="0"\n',
    "uv.lock": '[[package]]\nname="pytest"\nversion="' + pytest.__version__ + '"\n',
    "os_organism/E3/assessment/pyproject.toml": '[project]\nname="inventory-world"\nversion="0"\n',
    "os_organism/E3/assessment/uv.lock": '[[package]]\nname="pytest"\nversion="' + pytest.__version__ + '"\n',
    ".gitignore": ".venv/\n__pycache__/\n*.pyc\n",
    TAGGED: (
        "import pytest\n"
        'pytestmark = pytest.mark.os_organism_proof("ui.alpha")\n'
        '@pytest.mark.os_organism_proof("ui.beta")\n'
        "@pytest.mark.tier_b\n"
        "class TestShape:\n"
        "    def test_a(self): pass\n"
        "    @pytest.mark.os_organism_proof('ui.gamma')\n"
        "    def test_b(self): pass\n"
        "def test_plain(): pass\n"
    ),
    UNTAGGED: "def test_u(): pass\n",
    WORLD_TEST: 'import pytest\n@pytest.mark.os_organism_proof("assessment.delta")\ndef test_w(): pass\n',
    NODE_TAGGED: "// @os-organism-proof ui.alpha\n// @os-organism-proof ui.beta\n'use strict';\n",
    NODE_PLAIN: "'use strict';\n",
    "os_organism/EC/ui/js/helper.js": "'use strict';\n",
}


@pytest.fixture
def universe(tmp_path):
    root = tmp_path / "candidate"
    init(root)
    for name, text in UNIVERSE.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    python = install_fixture_interpreters(root)
    git(root, "add", ".")
    git(root, "commit", "-m", "inventory universe")
    return root, python


def test_every_node_of_both_worlds_is_inventoried_with_literal_slots_and_tier(universe):
    root, python = universe
    inventory = consumer_nodes.collect_inventory(root, python, SLOTS)
    assert set(inventory.python) == {
        InventoryNode("root", TAGGED + "::TestShape::test_a", ("ui.alpha", "ui.beta"), True),
        InventoryNode("root", TAGGED + "::TestShape::test_b", ("ui.alpha", "ui.beta", "ui.gamma"), True),
        InventoryNode("root", TAGGED + "::test_plain", ("ui.alpha",), False),
        InventoryNode("root", UNTAGGED + "::test_u", (), False),
        InventoryNode("assessment", WORLD_TEST + "::test_w", ("assessment.delta",), False),
    }
    # helper.js is not a test file; an untagged test file is still inventoried.
    assert inventory.node == (NodeTestFile(NODE_TAGGED, ("ui.alpha", "ui.beta")), NodeTestFile(NODE_PLAIN, ()))
    assert [world for world, _identity in inventory.worlds] == ["root", "assessment"]
    assert inventory.source == consumer_nodes.source_identity(root)


#: case -> (files written into the committed universe, refusal the inventory must name)
REAL_FAULTS = {
    "non-literal-slot": ({TAGGED: 'import pytest\nSLOT = "ui.alpha"\n@pytest.mark.os_organism_proof(SLOT)\ndef test_x(): pass\n'},
                         "CONSUMER_INVENTORY_SLOT_NOT_LITERAL"),
    "non-string-slot": ({TAGGED: "import pytest\n@pytest.mark.os_organism_proof(7)\ndef test_x(): pass\n"},
                        "CONSUMER_INVENTORY_SLOT_MALFORMED"),
    "malformed-slot-grammar": ({TAGGED: 'import pytest\n@pytest.mark.os_organism_proof("UI Alpha")\ndef test_x(): pass\n'},
                               "CONSUMER_INVENTORY_SLOT_MALFORMED"),
    "slot-arity": ({TAGGED: 'import pytest\n@pytest.mark.os_organism_proof("ui.alpha", "ui.beta")\ndef test_x(): pass\n'},
                   "CONSUMER_INVENTORY_SLOT_MALFORMED"),
    "slot-keyword": ({TAGGED: 'import pytest\n@pytest.mark.os_organism_proof(slot_id="ui.alpha")\ndef test_x(): pass\n'},
                     "CONSUMER_INVENTORY_SLOT_MALFORMED"),
    "unknown-python-slot": ({TAGGED: 'import pytest\n@pytest.mark.os_organism_proof("ui.omega")\ndef test_x(): pass\n'},
                            "CONSUMER_INVENTORY_SLOT_UNKNOWN"),
    "node-header-malformed": ({NODE_TAGGED: "// @os-organism-proof ui.alpha ui.beta\n"},
                              "CONSUMER_INVENTORY_NODE_HEADER_MALFORMED"),
    "node-tag-after-header": ({NODE_TAGGED: "'use strict';\n// @os-organism-proof ui.alpha\n"},
                              "CONSUMER_INVENTORY_NODE_HEADER_MALFORMED"),
    "node-header-duplicate": ({NODE_TAGGED: "// @os-organism-proof ui.alpha\n// @os-organism-proof ui.alpha\n"},
                              "CONSUMER_INVENTORY_NODE_HEADER_DUPLICATE"),
    "unknown-node-slot": ({NODE_TAGGED: "// @os-organism-proof ui.omega\n"}, "CONSUMER_INVENTORY_SLOT_UNKNOWN"),
    "node-outside-trusted-root": ({"os_organism/EC/router/js/c.test.js": "// @os-organism-proof ui.alpha\n"},
                                  "CONSUMER_INVENTORY_OUTSIDE_ROOT"),
    "collection-error": ({UNTAGGED: "def test_u(:\n"}, "CONSUMER_COLLECTION_FAILED"),
    "undeclared-marker": ({UNTAGGED: "import pytest\n@pytest.mark.not_registered\ndef test_u(): pass\n"},
                          "CONSUMER_COLLECTION_FAILED"),
    "partial-collection": ({"conftest.py": "def pytest_collection_modifyitems(items):\n    del items[0]\n"},
                           "CONSUMER_INVENTORY_PARTIAL"),
    "source-change-during-collection": (
        {"conftest.py": "from pathlib import Path\ndef pytest_collection_finish(session):\n"
                        "    (Path(__file__).parent / 'drift.txt').write_text('changed')\n"},
        "CONSUMER_COLLECTION_SOURCE_CHANGED"),
    "world-change-during-collection": (
        {"conftest.py": "from pathlib import Path\ndef pytest_collection_finish(session):\n"
                        "    (Path(__file__).parent / '.venv/Lib/site-packages/zz-drift.pth').write_text('')\n"},
        "CONSUMER_COLLECTION_WORLD_CHANGED"),
}


@pytest.mark.parametrize("case", REAL_FAULTS)
def test_a_real_inventory_fault_refuses_by_name(universe, case):
    root, python = universe
    files, refusal = REAL_FAULTS[case]
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    with pytest.raises(ContractError, match=refusal):
        consumer_nodes.collect_inventory(root, python, SLOTS)


def test_a_collection_over_the_inventory_budget_is_killed_and_refuses(universe, monkeypatch):
    root, python = universe
    (root / "conftest.py").write_text("import time\ntime.sleep(5)\n", encoding="utf-8")
    monkeypatch.setattr(consumer_nodes, "INVENTORY_TIMEOUT", 1.5)
    with pytest.raises(ContractError, match="CONSUMER_COLLECTION_TIMEOUT") as refused:
        consumer_nodes.collect_inventory(root, python, SLOTS)
    # BL-206 AP-A2: the phase that ran out and what each phase took.
    text = str(refused.value)
    assert ("ran out in root world collection; stopped when the root world collection "
            "was killed; ") in text, text
    assert re.search(r"\d+\.\d s unattributed\. Phases: source hash \d+\.\d s, child environment "
                     r"\d+\.\d s, root world identity \d+\.\d s, root world collection \d+\.\d s$",
                     text), text
    # WO-206-A2b: a deadline that passes between measured phases is said to,
    # with its unattributed time, and the collection it stopped never ran.
    (root / "conftest.py").write_text("", encoding="utf-8")
    scope = consumer_nodes._world_scope
    monkeypatch.setattr(consumer_nodes, "_world_scope", lambda world: (time.sleep(2), scope(world))[1])
    with pytest.raises(ContractError, match="CONSUMER_COLLECTION_TIMEOUT") as refused:
        consumer_nodes.collect_inventory(root, python, SLOTS)
    text = str(refused.value)
    assert ("ran out outside the measured phases; stopped before the root world collection "
            "started; ") in text, text
    unattributed = float(re.search(r"(\d+\.\d) s unattributed", text).group(1))
    assert unattributed >= 1.5, text
    assert "root world collection" not in text.partition("Phases:")[2], text


@pytest.mark.parametrize("slot", ["UI.Alpha", "single", "ui." + "a" * 96, 7])
def test_a_malformed_slot_policy_refuses_before_collection(universe, slot):
    root, python = universe
    with pytest.raises(ContractError, match="CONSUMER_INVENTORY_POLICY_INVALID"):
        consumer_nodes.collect_inventory(root, python, SLOTS | {slot})


def _payload(root, *, world="root", file=TAGGED):
    node = file + "::test_x"
    return {"root": str(root), "python": str(Path(sys.executable).resolve()), "world": world,
            "source": "source", "nonce": "nonce", "requested": list(consumer_nodes._world_scope(world)),
            "mode": "inventory", "errors": [], "deselected": [], "initial": [node],
            "nodes": {node: {"markers": ["os_organism_proof"], "tier_b": False,
                             "proofs": [{"args": [{"type": "str", "value": "ui.alpha"}], "kwargs": []}]}}}


def _set(payload, key, value):
    payload[key] = value
    return payload


def _entry(payload, **changes):
    next(iter(payload["nodes"].values())).update(changes)
    return payload


#: case -> (payload mutation, refusal) for collector output the real child cannot produce
PAYLOAD_FAULTS = {
    "foreign-nonce": (lambda p: _set(p, "nonce", "foreign"), "CONSUMER_INVENTORY_BINDING_MISMATCH"),
    "foreign-source": (lambda p: _set(p, "source", "foreign"), "CONSUMER_INVENTORY_BINDING_MISMATCH"),
    "foreign-world": (lambda p: _set(p, "world", "assessment"), "CONSUMER_INVENTORY_BINDING_MISMATCH"),
    "other-scope": (lambda p: _set(p, "requested", ["os_organism/M2"]), "CONSUMER_INVENTORY_BINDING_MISMATCH"),
    "consumer-mode-payload": (lambda p: _set(p, "mode", None), "CONSUMER_INVENTORY_BINDING_MISMATCH"),
    "extra-field": (lambda p: _set(p, "extra", 1), "CONSUMER_INVENTORY_INVALID"),
    "initial-mismatch": (lambda p: _set(p, "initial", p["initial"] + ["os_organism/ui/tests/x.py::lost"]),
                         "CONSUMER_INVENTORY_PARTIAL"),
    "collector-errors": (lambda p: _set(p, "errors", ["os_organism/ui/tests/x.py"]), "CONSUMER_INVENTORY_PARTIAL"),
    "deselected-nodes": (lambda p: _set(p, "deselected", ["os_organism/ui/tests/x.py::t"]), "CONSUMER_INVENTORY_PARTIAL"),
    "empty-world": (lambda p: _set(_set(p, "nodes", {}), "initial", []), "CONSUMER_INVENTORY_EMPTY"),
    "tier-b-disagrees-with-markers": (lambda p: _entry(p, tier_b=True), "CONSUMER_INVENTORY_INVALID"),
    "proofs-without-marker": (lambda p: _entry(p, markers=[]), "CONSUMER_INVENTORY_INVALID"),
    "node-outside-world-root": (lambda p: _payload(p["root"], file=WORLD_TEST), "CONSUMER_INVENTORY_OUTSIDE_ROOT"),
}


@pytest.mark.parametrize("case", PAYLOAD_FAULTS)
def test_mismatching_or_partial_collector_output_refuses(tmp_path, case):
    mutate, refusal = PAYLOAD_FAULTS[case]
    payload = mutate(_payload(str(tmp_path)))
    with pytest.raises(ContractError, match=refusal):
        consumer_nodes._validate_inventory(
            payload, root=tmp_path, python=Path(sys.executable), world="root", source="source",
            nonce="nonce", scope=consumer_nodes._world_scope("root"), slots=SLOTS)
