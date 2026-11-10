"""Candidate-node inventory: every node of both Python worlds plus Node test files, fail closed.

Real collection in disposable, test-owned product universes (`collect_inventory`);
payload faults the real collector cannot emit are driven through `_validate_inventory`.
One distinct failure mechanism per table row.
"""
import sys
from pathlib import Path

import pytest

from gepetto_devinfra.quality import ContractError, consumer_nodes
from gepetto_devinfra.quality.consumer_nodes import InventoryNode, NodeTestFile
from tests.process_support import install_fixture_interpreters
from tests.test_revisions import git, init

SLOTS = frozenset({"ui.alpha", "ui.beta", "ui.gamma", "assessment.delta"})
TAGGED = "Gepetto/ui/tests/test_tagged.py"
UNTAGGED = "Gepetto/core/tests/test_untagged.py"
WORLD_TEST = "Gepetto/E3/assessment/tests/test_world.py"
NODE_TAGGED = "Gepetto/EC/ui/js/panels/a.test.js"
NODE_PLAIN = "Gepetto/EC/ui/js/panels/b.test.js"
UNIVERSE = {
    "Gepetto/__init__.py": "",
    "pytest.ini": (
        "[pytest]\nstrict_markers = true\nmarkers =\n"
        "    tier_b: T3 only\n    gepetto_proof(slot_id): proof slot membership\n"
    ),
    "pyproject.toml": '[project]\nname="inventory-disposable"\nversion="0"\n',
    "uv.lock": '[[package]]\nname="pytest"\nversion="' + pytest.__version__ + '"\n',
    "Gepetto/E3/assessment/pyproject.toml": '[project]\nname="inventory-world"\nversion="0"\n',
    "Gepetto/E3/assessment/uv.lock": '[[package]]\nname="pytest"\nversion="' + pytest.__version__ + '"\n',
    ".gitignore": ".venv/\n__pycache__/\n*.pyc\n",
    TAGGED: (
        "import pytest\n"
        'pytestmark = pytest.mark.gepetto_proof("ui.alpha")\n'
        '@pytest.mark.gepetto_proof("ui.beta")\n'
        "@pytest.mark.tier_b\n"
        "class TestShape:\n"
        "    def test_a(self): pass\n"
        "    @pytest.mark.gepetto_proof('ui.gamma')\n"
        "    def test_b(self): pass\n"
        "def test_plain(): pass\n"
    ),
    UNTAGGED: "def test_u(): pass\n",
    WORLD_TEST: 'import pytest\n@pytest.mark.gepetto_proof("assessment.delta")\ndef test_w(): pass\n',
    NODE_TAGGED: "// @gepetto-proof ui.alpha\n// @gepetto-proof ui.beta\n'use strict';\n",
    NODE_PLAIN: "'use strict';\n",
    "Gepetto/EC/ui/js/helper.js": "'use strict';\n",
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
    "non-literal-slot": ({TAGGED: 'import pytest\nSLOT = "ui.alpha"\n@pytest.mark.gepetto_proof(SLOT)\ndef test_x(): pass\n'},
                         "CONSUMER_INVENTORY_SLOT_NOT_LITERAL"),
    "non-string-slot": ({TAGGED: "import pytest\n@pytest.mark.gepetto_proof(7)\ndef test_x(): pass\n"},
                        "CONSUMER_INVENTORY_SLOT_MALFORMED"),
    "malformed-slot-grammar": ({TAGGED: 'import pytest\n@pytest.mark.gepetto_proof("UI Alpha")\ndef test_x(): pass\n'},
                               "CONSUMER_INVENTORY_SLOT_MALFORMED"),
    "slot-arity": ({TAGGED: 'import pytest\n@pytest.mark.gepetto_proof("ui.alpha", "ui.beta")\ndef test_x(): pass\n'},
                   "CONSUMER_INVENTORY_SLOT_MALFORMED"),
    "slot-keyword": ({TAGGED: 'import pytest\n@pytest.mark.gepetto_proof(slot_id="ui.alpha")\ndef test_x(): pass\n'},
                     "CONSUMER_INVENTORY_SLOT_MALFORMED"),
    "unknown-python-slot": ({TAGGED: 'import pytest\n@pytest.mark.gepetto_proof("ui.omega")\ndef test_x(): pass\n'},
                            "CONSUMER_INVENTORY_SLOT_UNKNOWN"),
    "node-header-malformed": ({NODE_TAGGED: "// @gepetto-proof ui.alpha ui.beta\n"},
                              "CONSUMER_INVENTORY_NODE_HEADER_MALFORMED"),
    "node-tag-after-header": ({NODE_TAGGED: "'use strict';\n// @gepetto-proof ui.alpha\n"},
                              "CONSUMER_INVENTORY_NODE_HEADER_MALFORMED"),
    "node-header-duplicate": ({NODE_TAGGED: "// @gepetto-proof ui.alpha\n// @gepetto-proof ui.alpha\n"},
                              "CONSUMER_INVENTORY_NODE_HEADER_DUPLICATE"),
    "unknown-node-slot": ({NODE_TAGGED: "// @gepetto-proof ui.omega\n"}, "CONSUMER_INVENTORY_SLOT_UNKNOWN"),
    "node-outside-trusted-root": ({"Gepetto/EC/router/js/c.test.js": "// @gepetto-proof ui.alpha\n"},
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
    with pytest.raises(ContractError, match="CONSUMER_COLLECTION_TIMEOUT"):
        consumer_nodes.collect_inventory(root, python, SLOTS)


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
            "nodes": {node: {"markers": ["gepetto_proof"], "tier_b": False,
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
    "other-scope": (lambda p: _set(p, "requested", ["Gepetto/M2"]), "CONSUMER_INVENTORY_BINDING_MISMATCH"),
    "consumer-mode-payload": (lambda p: _set(p, "mode", None), "CONSUMER_INVENTORY_BINDING_MISMATCH"),
    "extra-field": (lambda p: _set(p, "extra", 1), "CONSUMER_INVENTORY_INVALID"),
    "initial-mismatch": (lambda p: _set(p, "initial", p["initial"] + ["Gepetto/ui/tests/x.py::lost"]),
                         "CONSUMER_INVENTORY_PARTIAL"),
    "collector-errors": (lambda p: _set(p, "errors", ["Gepetto/ui/tests/x.py"]), "CONSUMER_INVENTORY_PARTIAL"),
    "deselected-nodes": (lambda p: _set(p, "deselected", ["Gepetto/ui/tests/x.py::t"]), "CONSUMER_INVENTORY_PARTIAL"),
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


def test_the_valid_payload_the_fault_table_mutates_is_accepted(tmp_path):
    """Non-vacuity of the payload table: unmutated, the same payload is one tagged node."""
    nodes = consumer_nodes._validate_inventory(
        _payload(str(tmp_path)), root=tmp_path, python=Path(sys.executable), world="root",
        source="source", nonce="nonce", scope=consumer_nodes._world_scope("root"), slots=SLOTS)
    assert nodes == [InventoryNode("root", TAGGED + "::test_x", ("ui.alpha",), False)]


def test_consumer_collection_keeps_its_own_payload_and_timeout(universe, monkeypatch):
    """Existing callers are unchanged: requested-file collection, marker names, 30 s default."""
    root, python = universe
    calls = []
    run = consumer_nodes._run
    monkeypatch.setattr(consumer_nodes, "_run", lambda *args, **kwargs: calls.append(kwargs) or run(*args, **kwargs))
    consumer_nodes._CACHE.clear()
    nodes = consumer_nodes.collect_consumers(root, python, [UNTAGGED])
    assert nodes == {UNTAGGED: (consumer_nodes.ConsumerNode(UNTAGGED + "::test_u", frozenset()),)}
    assert calls == [{}] and consumer_nodes.COLLECTION_TIMEOUT == 30
