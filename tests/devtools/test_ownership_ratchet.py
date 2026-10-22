"""Bookkeeping of the product ownership inventory.

Whether every collected product node is owned or inventoried is the engine's T3
census (`member_coverage.ownership_census`). What the census does not judge is the
inventory's own discipline, kept here:

  * an `exempt` group may only name a reason from `EXEMPT_REASONS`, so a new
    exemption cannot be invented by editing data alone, and every node sits under
    the prefix of the group it is filed in;
  * the recorded counts agree with the entries, so a hand edit that touches one
    and not the other is visible.
"""

from __future__ import annotations

import json

import pytest

from tests.product_reference import reference

REPO_ROOT = reference().root
INVENTORY_PATH = REPO_ROOT / "Gepetto" / "E3" / "devtools" / "ownership_inventory.json"
INVENTORY_SCHEMA = "gepetto-ownership-inventory-v1"

# The one prefix whose nodes may be `exempt`, and why. Named here rather than
# free text in the inventory so a new exemption cannot be invented by editing
# data alone.
EXEMPT_REASONS = {
    "Gepetto/E3/quality/": (
        # Historical rationale, corrected at BL-147 AP-4 WO-4-D (F-F): since
        # AP-4 R3 only the machinery, the catalog and unclassified modules under
        # this prefix are GLOBAL; tests, the two documents, `worlds.py` and
        # `gate_timing.py` plan bounded to the `dev.quality_*` Families that own
        # every node here. The prefix therefore holds no exemption (the group
        # is empty); the entry is kept only as the one admissible reason.
        "SHARED_GLOBAL_SURFACE for the quality machinery, catalog and "
        "unclassified modules; every node under this prefix is owned by a "
        "dev.quality_* Family, so no node here is exempt."
    ),
}


@pytest.fixture(scope="module")
def inventory() -> dict:
    raw = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    assert raw.get("schema") == INVENTORY_SCHEMA, raw.get("schema")
    return raw


@pytest.fixture(scope="module")
def declared(inventory) -> dict[str, str]:
    """node id -> disposition, flattened from the grouped inventory."""
    flat: dict[str, str] = {}
    for reason_key, nodes in inventory["exempt"].items():
        for node in nodes:
            assert node not in flat, f"duplicate inventory entry: {node}"
            flat[node] = f"exempt:{reason_key}"
    for capability, nodes in inventory["unregistered"].items():
        for node in nodes:
            assert node not in flat, f"duplicate inventory entry: {node}"
            flat[node] = f"unregistered:{capability}"
    return flat


class TestOwnershipRatchet:
    def test_every_entry_has_a_valid_disposition(self, inventory, declared):
        """A disposition is a claim, not a label."""
        assert set(inventory["exempt"]) <= set(EXEMPT_REASONS), (
            "exempt reasons must come from EXEMPT_REASONS, not from free text: "
            f"{sorted(set(inventory['exempt']) - set(EXEMPT_REASONS))}"
        )
        for prefix, nodes in inventory["exempt"].items():
            misplaced = [node for node in nodes if not node.startswith(prefix)]
            assert misplaced == [], (
                f"exempt under {prefix!r} but outside it: {misplaced[:10]}"
            )
        # An `unregistered` node must NOT be exemptible: otherwise the shrink-only
        # half could be sidestepped by filing real debt under a growable reason.
        for capability, nodes in inventory["unregistered"].items():
            assert nodes, f"empty unregistered group: {capability}"
            wrong = [
                node for node in nodes
                if any(node.startswith(prefix) for prefix in EXEMPT_REASONS)
            ]
            assert wrong == [], (
                f"{capability}: exemptible nodes filed as unregistered: {wrong[:10]}"
            )
            misplaced = [node for node in nodes if not node.startswith(capability)]
            assert misplaced == [], (
                f"unregistered under {capability!r} but outside it: {misplaced[:10]}"
            )
        assert declared, "the inventory is empty; the ratchet would be vacuous"

    def test_recorded_counts_match_the_entries(self, inventory, declared):
        """A hand-edited count that disagrees with the list is a tamper signal."""
        exempt = sum(len(nodes) for nodes in inventory["exempt"].values())
        unregistered = sum(len(nodes) for nodes in inventory["unregistered"].values())
        assert inventory["counts"] == {
            "exempt": exempt,
            "unregistered": unregistered,
            "total": exempt + unregistered,
        }
        assert exempt + unregistered == len(declared)
