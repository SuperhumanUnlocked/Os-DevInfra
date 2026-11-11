"""Test-owned catalog construction for self-tests that do not exercise a candidate.

Since BL-182 AP-3 the UI cohort (C1) is DYNAMIC: a production catalog is built
from the candidate's inventory (`catalog.candidate_catalog`). Self-tests about
everything else need a catalog without collecting a Product, so they build it
from `FIXTURE_INVENTORY`: the six C1 carriers at their Product paths, tagged as
Product tags them, and nothing under the UI root untagged -- the shape of Product
`c4849bb6` (BL-182 WO-2-C live inventory). Tests that prove the candidate path
itself collect a real or disposable product instead.
"""

from __future__ import annotations

from functools import cache

from gepetto_devinfra.quality.catalog import candidate_catalog, representative_catalog
from gepetto_devinfra.quality.consumer_nodes import (
    CandidateInventory,
    InventoryNode,
    NodeTestFile,
)
from gepetto_devinfra.quality.proof_slots import candidate_cohorts

LEDGER = "Gepetto/EC/ui/tests/test_ui_external_consumer_ledger.py"
ROUTER = "Gepetto/EC/router/tests/test_runtime_launch_contract.py"
PANELS = "Gepetto/EC/ui/js/panels/"
SUITES = {
    "completion": PANELS + "completion-contract-view.test.js",
    "pending": PANELS + "reconcile-pending.test.js",
    "runtime": PANELS + "runtime-launch-contract.test.js",
    "behavior": PANELS + "ui-behavior.test.js",
}

FIXTURE_INVENTORY = CandidateInventory(
    "c" * 64,
    (("assessment", "fixture"), ("root", "fixture")),
    (
        InventoryNode("root", ROUTER + "::test_ui_bytes_are_served", ("ec_ui.router_launch.wiring",), True),
        InventoryNode("root", LEDGER + "::test_external_consumer_ledger_is_terminal", ("ec_ui.ledger.wiring",), False),
    ),
    tuple(NodeTestFile(path, (f"ec_ui.{key}.oracle",)) for key, path in sorted(SUITES.items(), key=lambda kv: kv[1])),
)


def offline_catalog(required_context):
    """`representative_catalog` over the test-owned C1 inventory."""
    return representative_catalog(required_context, dynamic=candidate_cohorts(FIXTURE_INVENTORY))


@cache
def reference_catalog(required_context):
    """The candidate catalog of the configured reference Product (`--product-root`).

    What `catalog_map` renders and what a production entry point builds: the
    reference candidate's real inventory, collected once per worker and context.
    The reference must carry the C1 tags, or this refuses (R4).
    """
    from tests.product_reference import reference
    product = reference()
    return candidate_catalog(required_context, product.root, product.python)
