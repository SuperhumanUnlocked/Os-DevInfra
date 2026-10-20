"""The ownership ratchet.

A node no Family claims is executed by every GLOBAL run and attested by nothing.
AP-1 measured 2883 of them. That number is allowed to fall and is not allowed to
rise by accident, and this file is the mechanism: **debt must be declared to be
incurred.**

Two set inclusions, asserted separately because their failure messages mean
opposite things:

  * `unowned ⊆ inventory` — a node became unowned and nobody said so. New debt.
  * `inventory ⊆ unowned` — a node in the inventory is now owned, or no longer
    collected. Stale debt, and the half that makes the ratchet monotone: paying
    debt down forces the file to shrink, so the count cannot drift upward while
    looking untouched.

Together they say `unowned == inventory`, but never as one assertion.

Ownership is resolved with the catalog's own matcher,
`member_coverage.selector_matches_nodeid` — the same function the gate uses to
decide whether a bound member reported a node. AP-1 validated it against pytest
itself over the whole tree: 3219 nodes each way, symmetric difference 0. A
reimplementation here could drift from the rule that is actually enforced.

Collection is a real `--collect-only` run over `execution._FULL_PYTEST_SCOPE` —
the exact tree a GLOBAL plan's Full-pytest batch executes — and not a parse:
decorators, parametrisation and marker inheritance are not readable from source.

**Two dispositions, deliberately not one.**

  * `exempt` — the node is unowned for a reason that registering a Family would
    not change. That was all of `Gepetto/E3/quality/**` until BL-138 AP-3c WO-5:
    the planner treats the prefix as `SHARED_GLOBAL_SURFACE`, so a Family there
    changes no selection — but it does change attestation, and 595 nodes running
    under every sweep while no plan claimed them was the reason to register one
    anyway. `dev.quality_engine_surface` owned them from then; BL-147 AP-3 split
    it into the five `dev.quality_*` Families, and the group is empty.
    The disposition stays in `EXEMPT_REASONS`: it is still the only reason an
    exemption may be claimed, and the empty group is the evidence that none is.
  * `unregistered` — the node is unowned because its capability has no Family
    yet. This is the debt BL-138 exists to retire, and it is **shrink-only**: an
    entry may leave, and a new one may only appear by editing this file, in a
    diff a reviewer sees.
"""

from __future__ import annotations

from tests.product_reference import reference

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from gepetto_devinfra.quality import ExecutionContext, PrivilegeLevel, representative_catalog
from gepetto_devinfra.quality.execution import _FULL_PYTEST_SCOPE
from gepetto_devinfra.quality.member_coverage import member_selector, selector_matches_nodeid
from gepetto_devinfra.quality.worlds import WORLD_ROOTS, world_interpreter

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

_NODE = re.compile(r"^Gepetto/\S+\.py::")


def context() -> ExecutionContext:
    return ExecutionContext(
        lane_id="1",
        worktree_identity="wt",
        privilege=PrivilegeLevel.STANDARD,
        interpreter_identity="py",
        execution_owner="EX1",
        serialized=False,
    )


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


def _collect(python: str, *targets: str) -> tuple[set[str], subprocess.CompletedProcess]:
    completed = subprocess.run(
        [python, "-m", "pytest", "--collect-only", "-q", "--no-header",
         "-p", "no:cacheprovider", *targets],
        cwd=str(REPO_ROOT), capture_output=True, text=True, check=False,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
    )
    excluded=[item.physical for item in representative_catalog(context()).repository_selectors if item.kind=='full_pytest_exclusion']
    nodes = {
        line.strip().replace("\\", "/")
        for line in completed.stdout.splitlines()
        if _NODE.match(line.strip().replace("\\", "/"))
    }
    nodes={node for node in nodes if not any(selector_matches_nodeid(selector,node) for selector in excluded)}
    return nodes, completed


@pytest.fixture(scope="module")
def unowned() -> set[str]:
    """Every collected node that no required Family member claims.

    BL-147 AP-1b. Two collections that partition the tree, exactly as Full pytest
    and the world batches do: the root interpreter over `_FULL_PYTEST_SCOPE` with
    every dependency-world root ignored (it cannot import them), and each world's
    own interpreter over its root. A missing world venv FAILS the ratchet -- a
    skip would let that world's nodes leave the ratchet without anyone noticing.
    """
    nodes, completed = _collect(
        str(reference().python), *_FULL_PYTEST_SCOPE,
        *(f"--ignore={root}" for _world, root in sorted(WORLD_ROOTS.items())),
    )
    assert len(nodes) > 1000, (
        "collection returned too few nodes; the ratchet would be vacuous.\n"
        f"stdout:\n{completed.stdout[-2000:]}\nstderr:\n{completed.stderr[-2000:]}"
    )
    for world, root in sorted(WORLD_ROOTS.items()):
        python = world_interpreter(reference().python, world)
        assert python.is_file(), (
            f"the {world!r} world interpreter is not provisioned ({python}); its "
            f"nodes under {root} cannot be ratcheted. Operator: `uv sync --locked` in {root}."
        )
        world_nodes, world_run = _collect(str(python), root)
        assert world_nodes and all(n.startswith(root + "/") for n in world_nodes), (
            f"{world!r} world collection is empty or strays outside {root}.\n"
            f"stdout:\n{world_run.stdout[-2000:]}\nstderr:\n{world_run.stderr[-2000:]}"
        )
        assert not nodes & world_nodes
        nodes |= world_nodes
    catalog = representative_catalog(context())
    from gepetto_devinfra.quality.repository_policy import PRODUCT
    selectors = [selector for item in catalog.repository_selectors
                 if item.kind=='member' and item.world==PRODUCT
                 for selector in item.product_selectors]
    owned = {
        node for node in nodes
        for selector in selectors
        if selector_matches_nodeid(selector, node)
    }
    return nodes - owned


class TestOwnershipRatchet:
    def test_no_new_unowned_node(self, unowned, declared):
        """New debt must be declared to be incurred."""
        undeclared = sorted(unowned - set(declared))
        assert undeclared == [], (
            f"{len(undeclared)} collected node(s) are owned by no Family member and "
            f"are not in {INVENTORY_PATH.name}. Register them in a Family, or add "
            f"them to the inventory with a disposition and say why:\n"
            + "\n".join(f"  {node}" for node in undeclared[:20])
        )

    def test_inventory_has_no_stale_entries(self, unowned, declared):
        """Shrink-only: paying debt down must shrink the file."""
        stale = sorted(set(declared) - unowned)
        assert stale == [], (
            f"{len(stale)} inventory entr(ies) are no longer unowned (now claimed "
            f"by a Family, or no longer collected). Remove them from "
            f"{INVENTORY_PATH.name} so the count stays honest:\n"
            + "\n".join(f"  {node} [{declared[node]}]" for node in stale[:20])
        )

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
