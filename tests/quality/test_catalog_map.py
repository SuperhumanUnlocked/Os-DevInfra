# ---
# Header_Standard: "V1.4"
# Title: "Catalog Map Parity"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.Quality.Tests.CatalogMapParity"
# FilePath: "tests/quality/test_catalog_map.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Regenerates CATALOG_MAP.md from the live catalog and refuses any difference, so the map cannot drift from the catalog it describes."
# DocID: "bl138-ap10-catalog-map-parity-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityCatalog"]
# DependsOn: ["pip:pytest"]
# ---

"""The parity half of "generated, never written".

After `test_mirror_parity.py`: a generator alone is a suggestion, because nothing
stops the output being edited afterwards or the generator never being re-run.
This regenerates the section and refuses any difference, so the only way to move
the map is to move the catalog.
"""

from __future__ import annotations

from tests.product_reference import reference

import pytest

from gepetto_devinfra.quality.catalog_map import (
    BEGIN,
    CATALOG_MAP,
    END,
    context,
    render,
    splice,
)
from gepetto_devinfra.quality.catalog import policy_catalog


@pytest.fixture(scope="module")
def catalog():
    # BL-182 A1: the generator renders export policy only; so does the guard,
    # so no Product candidate can make this committed map stale.
    return policy_catalog(context())


@pytest.fixture(scope="module")
def map_document() -> str:
    return CATALOG_MAP.read_text(encoding="utf-8")


class TestCatalogMapParity:

    def test_the_committed_map_is_what_the_generator_produces(self, catalog, map_document):
        """The whole guard. A catalog change that is not re-rendered fails here,
        and so does a hand-edit of the rendered section."""
        assert splice(map_document, render(catalog)) == map_document, (
            "the catalog map is stale; regenerate with "
            "`python -m gepetto_devinfra.quality.catalog_map --write`"
        )


class TestCatalogMapContent:
    def test_every_family_appears_exactly_once(self, catalog, map_document):
        section = map_document.partition(BEGIN)[2].partition(END)[0]
        for family in catalog.families:
            assert section.count(f"| `{family.id}` |") == 1, family.id

    def test_every_owner_is_a_group_with_its_boundary_completeness(
        self, catalog, map_document
    ):
        section = map_document.partition(BEGIN)[2].partition(END)[0]
        for owner in {family.owner for family in catalog.families}:
            boundary = catalog.boundary(owner)
            state = (
                "no boundary" if boundary is None
                else ("complete" if boundary.complete else "incomplete")
            )
            assert f"### {owner} — boundary {state}" in section, owner


# Independent pins: deriving expected values from the registry cannot detect its omission.
VALIDATED_DOCUMENT_ORACLES = (
    ("tools/dev-lanes.FACT_SHEET.md", "dev.lanes_fact_sheet_consistency",
     "tests/devtools/test_dev_lanes_fact_sheet.py"),
    ("docs/quality/CATALOG_MAP.md", "dev.catalog_map_consistency",
     "tests/quality/test_catalog_map.py"),
)


class TestValidatedDocumentProtection:

    @pytest.mark.parametrize("document,family,oracle", VALIDATED_DOCUMENT_ORACLES)
    def test_exactly_dedicated_oracle(self, catalog, document, family, oracle):
        from tests.quality.test_quality_planner import changeset, snapshot_entry
        from gepetto_devinfra.quality.planner import plan_development
        from gepetto_devinfra.quality.planner import _document_oracle
        assert _document_oracle(catalog,document)==family
        assert catalog.declaration(family,'trigger',document).world=='devinfra'
        plan=plan_development(changeset(catalog,snapshot_entry(document)),catalog,product_root=reference().root)
        assert family not in plan.family_ids

    @pytest.mark.parametrize("document,family,oracle", VALIDATED_DOCUMENT_ORACLES)
    @pytest.mark.parametrize("damage", ("omitted", "prose", "irrelevant", "wrong-oracle", "missing-family"))
    def test_omission_or_misclassification_is_red(self, catalog, document, family, oracle, damage, monkeypatch):
        from tests.catalog_fixture import replace
        from gepetto_devinfra.quality import ContractError
        from gepetto_devinfra.quality import planner
        from tests.quality.test_quality_planner import changeset, snapshot_entry
        if damage == "omitted":
            catalog = replace(catalog, machine_consumed_documents=tuple(d for d in catalog.machine_consumed_documents if d != document))
        elif damage == "prose":
            monkeypatch.setattr(planner, "DECLARED_DOCUMENTATION", planner.DECLARED_DOCUMENTATION | {document})
        elif damage == "irrelevant":
            catalog = replace(catalog, irrelevant_surfaces=(document,))
        elif damage == "missing-family":
            catalog = replace(catalog, families=tuple(f for f in catalog.families if f.id != family),
                owner_boundaries=tuple(replace(b, blocking_family_ids=tuple(i for i in b.blocking_family_ids if i != family)) for b in catalog.owner_boundaries))
        else:
            original = catalog.family(family)
            broken = replace(original, members=(replace(original.members[0], id="pytest:wrong.py"),))
            catalog = replace(catalog, families=tuple(broken if f.id == family else f for f in catalog.families))
        with pytest.raises(ContractError):
            planner._document_oracle(catalog, document)
