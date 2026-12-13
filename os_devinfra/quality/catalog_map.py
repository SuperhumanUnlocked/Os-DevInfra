# ---
# Header_Standard: "V1.4"
# Title: "Generated Catalog Map"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.E3.Quality.Tests.CatalogMap"
# FilePath: "os_devinfra/quality/catalog_map.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Renders the live evidence catalog on demand as a Markdown map: one row per Family, grouped by owner, carrying category, observation scope, declared property, trigger surface, edge quality and fallback."
# DocID: "bl138-ap10-catalog-map-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityCatalog"]
# DependsOn: []
# ---

"""The catalog map is rendered on demand, never committed.

Every hand-maintained list in this BL drifted -- three mirror lists, the
`irrelevant_surfaces` entry that named a path the repository never tracked, the
enumerated Epoptis family. A map of the Families written by hand would be the
next one, and it would be worse than none: a map that disagrees with the catalog
is read as the catalog.

So the map is rendered from the catalog whenever someone wants to read it, and
no copy is kept in the repository (BL-205 PL ruling 3): a committed copy needed a
parity test and made a document change select tests. Standard output by default,
or a file named with `--output`:

    python -m os_devinfra.quality.catalog_map --product-root <LaneRoot> --product-python <LaneRoot>/.venv/Scripts/python.exe [--output <file>]

What the map does NOT do is vouch for the property texts. They are declarations
by their authors; AP-10 WO-1 measured all 88 as substantive but found 32 that
attest vocabulary their text never names. The map shows what a Family says about
itself, and the header of the rendered document says so.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from os_devinfra.quality import (
    ExecutionContext,
    PrivilegeLevel,
)
from os_devinfra.quality.catalog import EvidenceCatalog, policy_catalog
from os_devinfra.quality.catalog_devinfra import OWNERSHIP_EXEMPT_REASONS
from os_devinfra.quality.consumer_map import validate_product

HEADER = """# E³ catalog map — rendered

*Rendered on demand by `os_devinfra/quality/catalog_map.py` from the live catalog;
never committed. Behaviour, refusals and the decision procedure of the Test Center
live in `docs/quality/FACT_SHEET.md`.*

**The protected-property column is a declaration, not a proof.** It is what each
Family says about itself. BL-138 AP-10 WO-1 measured all 88 as substantive
statements, and found 32 that attest evidence their own text never names; the map
reports the text, it does not assert that the text is complete. `evidence
category` (the domain: product, devinfra, assessment or cross) and `observation
scope` are different in kind: the domain is re-derived from each Family's oracle
and the scope is refutable, both by `tests/test_evidence_category.py`.
`disposition` is BL-147 AP-2's ruled record (`catalog.FAMILY_DISPOSITIONS`):
KEEP, or the reshaping ruled for the Family -- RECLASSIFY already applied, SPLIT
and NARROW owed by AP-3. It is not a planner input.

**DYNAMIC cohorts are rendered as policy only** (BL-182): their members are each
candidate's tagged tests, so this map shows the export-owned slots, Families,
roles, providers, allowed roots and triggers, never a candidate's members. The map
is rendered from `catalog.policy_catalog` (one canonical carrier per slot) and names
that catalog's digest; a planning catalog is the candidate's (`candidate_catalog`).
"""


def _triggers(family) -> str:
    """The shape of a Family's trigger surface, not its full list.

    Prefixes verbatim -- they are the completeness claim -- and exact paths as a
    count, because eighteen file names in a table cell inform nobody.
    """
    prefixes = sorted(t for t in family.triggers if t.endswith("/**"))
    globs = sorted(t for t in family.triggers if t.startswith("**/"))
    exact = [t for t in family.triggers if t not in prefixes and t not in globs]
    parts = [f"`{t}`" for t in prefixes + globs]
    if exact:
        parts.append(f"{len(exact)} exact" if len(exact) > 1 else f"`{exact[0]}`")
    return " · ".join(parts)


def _scope(family) -> str:
    value = family.observation_scope.value
    return "—" if value == "not_assessed" else f"**{value}**"


def _disposition(family) -> str:
    value = family.disposition.value
    return value if value == "KEEP" else f"**{value}**"


def _members(catalog, family, dynamic_families) -> str:
    """The member count of a factory Family; the slot count of a cohort one."""
    if family.id in dynamic_families:
        from .proof_slots import SLOTS
        recorded = {record.cohort for record in catalog.cohorts}
        return f"DYNAMIC: {sum(family.id in slot.families for slot in SLOTS if slot.cohort in recorded)} slots"
    return str(sum(bool(d.product_selectors) for d in catalog.repository_selectors
                   if d.family_id == family.id and d.kind == 'member'))


def _cohort_policy(catalog) -> list[str]:
    """The export-owned policy of every DYNAMIC cohort: slots and triggers."""
    from .proof_slots import COHORTS, SLOTS
    lines = []
    recorded = {record.cohort for record in catalog.cohorts}
    for cohort in COHORTS:
        if cohort.id not in recorded:
            continue
        lines.append(f"\n### Cohort {cohort.id} ({cohort.owner}) — DYNAMIC, policy\n")
        lines.append("| slot | provider / world | Families | role | allowed roots |")
        lines.append("|---|---|---|---|---|")
        for slot in sorted((s for s in SLOTS if s.cohort == cohort.id), key=lambda s: s.id):
            lines.append(f"| `{slot.id}` | {slot.provider} / {slot.world} | "
                         f"{', '.join(slot.families)} | {slot.role.value} | "
                         f"{', '.join(f'`{r}`' for r in slot.allowed_roots)} |")
        lines.append("")
        for family_id, triggers in cohort.triggers:
            lines.append(f"- `{family_id}` triggers: {' · '.join(f'`{t}`' for t in triggers)}")
        lines.append(f"- Residual `{cohort.residual_family}`: every untagged test under `{cohort.owner_root}`; "
                     "omitted when the candidate's inventory proves it empty.")
    return lines


def render(catalog: EvidenceCatalog) -> str:
    """The whole map document, deterministic for a given catalog."""
    lines = [HEADER]
    lines.append(
        f"\n{len(catalog.families)} Families over "
        f"{sum(len(f.members) for f in catalog.families)} members and "
        f"{len(catalog.owner_boundaries)} owner boundaries.\n"
    )
    lines.append(f"Catalog policy digest (map context): `{catalog.digest}`\n")
    lines.append(f"Catalog schema: {catalog.schema_version}; digest-bound repository addresses: {len(catalog.repository_selectors)}.\n")
    lines.append(
        "Ownership inventory: the only admissible `exempt` reasons "
        "(`catalog_devinfra.OWNERSHIP_EXEMPT_REASONS`, enforced by the T3 ownership census):\n"
    )
    for prefix, reason in sorted(OWNERSHIP_EXEMPT_REASONS.items()):
        lines.append(f"- `{prefix}` -- {reason}")
    lines.extend(_cohort_policy(catalog))
    from .catalog import dynamic_family_ids
    dynamic_families = dynamic_family_ids(catalog)
    by_owner: dict[str, list] = {}
    for family in catalog.families:
        by_owner.setdefault(family.owner, []).append(family)
    for owner in sorted(by_owner):
        boundary = catalog.boundary(owner)
        completeness = (
            "no boundary" if boundary is None
            else ("complete" if boundary.complete else "incomplete")
        )
        lines.append(f"\n### {owner} — boundary {completeness}\n")
        lines.append(
            "| family | evidence category | observation scope | disposition | "
            "edge quality | fallback | trigger surface | protected property | repository worlds | candidate members |"
        )
        lines.append("|---|---|---|---|---|---|---|---|---|---|")
        for family in sorted(by_owner[owner], key=lambda item: item.id):
            lines.append(
                f"| `{family.id}` | {family.evidence_category.value} | "
                f"{_scope(family)} | {_disposition(family)} | "
                f"{family.edge_quality.value} | "
                f"{family.fallback or '—'} | {_triggers(family)} | "
                f"{family.property} | "
                f"{', '.join(sorted({d.world for d in catalog.repository_selectors if d.family_id==family.id and d.kind in ('trigger','member')}))} | "
                f"{_members(catalog, family, dynamic_families)} |"
            )
    return "\n".join(lines) + "\n"


def context() -> ExecutionContext:
    return ExecutionContext(
        lane_id="1", worktree_identity="wt", privilege=PrivilegeLevel.STANDARD,
        interpreter_identity="py", execution_owner="EX1", serialized=False,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render DevInfra catalog documentation for an explicit product reference.")
    parser.add_argument("--product-root", type=Path, required=True)
    parser.add_argument("--product-python", "--canonical-python", dest="product_python", type=Path, required=True)
    parser.add_argument("--output", type=Path, help="write the map here instead of standard output")
    args = parser.parse_args(argv)
    validate_product(args.product_root.resolve(), args.product_python.resolve())
    # This historical, fixed map context is intentionally independent of machine identity,
    # so the map digest stays comparable across worktrees and interpreters. BL-182 WO-3-A
    # A1: DYNAMIC cohorts render policy only (`policy_catalog`); no candidate reaches the
    # map, and the product arguments stay validated. Nothing is read before rendering.
    document = render(policy_catalog(context()))
    if args.output is None:
        sys.stdout.buffer.write(document.encode("utf-8"))
        sys.stdout.buffer.flush()
    else:
        args.output.write_text(document, encoding="utf-8", newline="\n")
        print(f"wrote {args.output}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
