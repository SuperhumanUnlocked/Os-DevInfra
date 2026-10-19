# ---
# Header_Standard: "V1.4"
# Title: "Catalog Map Parity"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.Quality.Tests.CatalogMapParity"
# FilePath: "Gepetto/E3/quality/tests/test_catalog_map.py"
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

from gepetto_devinfra.quality import (
    EvidenceCategory,
    ObservationScope,
    representative_catalog,
)
from gepetto_devinfra.quality.catalog_devinfra import DOCUMENTATION_CONSUMERS
from gepetto_devinfra.quality.catalog_map import (
    BEGIN,
    CATALOG_MAP,
    END,
    context,
    render,
    splice,
)


@pytest.fixture(scope="module")
def catalog():
    return representative_catalog(context())


@pytest.fixture(scope="module")
def map_document() -> str:
    return CATALOG_MAP.read_text(encoding="utf-8")


class TestCatalogMapParity:
    def test_the_file_carries_exactly_one_generated_section(self, map_document):
        assert map_document.count(BEGIN) == 1
        assert map_document.count(END) == 1
        assert map_document.index(BEGIN) < map_document.index(END)

    def test_the_committed_map_is_what_the_generator_produces(self, catalog, map_document):
        """The whole guard. A catalog change that is not re-rendered fails here,
        and so does a hand-edit of the rendered section."""
        assert splice(map_document, render(catalog)) == map_document, (
            "the catalog map is stale; regenerate with "
            "`python -m gepetto_devinfra.quality.catalog_map --write`"
        )

    def test_the_guard_notices_a_hand_edit(self, catalog, map_document):
        """Red proof, kept rather than performed once.

        A parity guard that never fires is indistinguishable from one that
        cannot. The edit is made to a copy of the file, so nothing on disk moves.
        """
        tampered = map_document.replace(
            "| `dev.ownership_ratchet` | devinfra |",
            "| `dev.ownership_ratchet` | product |",
            1,
        )
        assert tampered != map_document, "the fixture row moved; pick another"
        assert splice(tampered, render(catalog)) != tampered
        # ...and the untouched file still passes, so the difference is the edit.
        assert splice(map_document, render(catalog)) == map_document

    def test_the_guard_notices_a_catalog_change_that_was_not_rendered(
        self, catalog, map_document
    ):
        """The other direction: the map going stale against a moved catalog."""
        from dataclasses import replace

        from gepetto_devinfra.quality.catalog import EvidenceCatalog

        moved = EvidenceCatalog(
            catalog.schema_version,
            tuple(
                replace(
                    family,
                    evidence_category=EvidenceCategory.CROSS,
                    observation_scope=ObservationScope.NOT_ASSESSED,
                )
                if family.id == "dev.mirror_parity" else family
                for family in catalog.families
            ),
            catalog.provider_contexts, catalog.owner_boundaries,
            catalog.irrelevant_surfaces, catalog.machine_consumed_documents,
        )
        assert splice(map_document, render(moved)) != map_document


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

    def test_the_header_says_the_property_column_is_a_declaration(self, map_document):
        """The map must not be read as vouching for the property texts: WO-1
        measured 32 of 88 Families attesting vocabulary their own text never
        names, and a map that looked authoritative about them would be worse
        than none."""
        section = map_document.partition(BEGIN)[2].partition(END)[0]
        assert "declaration, not a proof" in section
        assert "Generated by" in section


class TestDocumentationConsumersAreReal:
    """`master.md` 6.1 keeps a machine-consumed document triggerable, so the
    claim that a document IS machine-consumed has to be checked, not declared."""

    @pytest.mark.parametrize(("document", "consumer"), DOCUMENTATION_CONSUMERS)
    def test_the_named_consumer_resolves_the_document(self, document, consumer):
        """Measured through the consumer's own namespace, not by grepping it.

        Both consumers reach their document through an imported constant --
        `DEV_LANES_FACT_SHEET` and `catalog_map.CATALOG_MAP` -- so a text search
        for the file name finds nothing and would pass a Family that had stopped
        reading it. Importing the module and looking at what its names actually
        resolve to is the check that means something.
        """
        import json
        import subprocess
        from pathlib import Path

        if document == "docs/quality/CATALOG_MAP.md":
            # Import the migrated oracle in this environment; its imported constant
            # must resolve the actual DevInfra document, not a matching string.
            from tests.quality import test_catalog_map as module
            assert module.CATALOG_MAP.is_file()
            assert module.CATALOG_MAP == Path(__file__).resolve().parents[2] / document
        else:
            # The controller fact-sheet consumer remains product-owned until AP-2c.
            # Resolve its constants under the canonical product interpreter without
            # importing the product namespace into the DevInfra environment.
            product = reference()
            code = (
                "import importlib,json; from pathlib import Path; "
                f"m=importlib.import_module({consumer.removesuffix('.py').replace('/', '.')!r}); "
                "print(json.dumps([str(v).replace(chr(92),'/') for v in vars(m).values() if isinstance(v,(str,Path))]))"
            )
            resolved = json.loads(subprocess.check_output(
                [str(product.python), "-B", "-c", code], cwd=product.root, text=True,
            ))
            assert (product.root / document).is_file()
            assert any(document in value for value in resolved), (document, consumer)

    def test_each_consumed_document_is_declared_on_the_catalog(self, catalog):
        assert catalog.machine_consumed_documents == tuple(sorted(
            document for document, _ in DOCUMENTATION_CONSUMERS
        ))


# Independent pins: deriving expected values from the registry cannot detect its omission.
VALIDATED_DOCUMENT_ORACLES = (
    ("tools/dev-lanes.FACT_SHEET.md", "dev.lanes_fact_sheet_consistency",
     "Gepetto/E3/devtools/tests/test_dev_lanes_fact_sheet.py"),
    ("docs/quality/CATALOG_MAP.md", "dev.catalog_map_consistency",
     "Gepetto/E3/quality/tests/test_catalog_map.py"),
)


class TestValidatedDocumentProtection:
    def test_both_current_documents_are_pinned(self, catalog):
        from gepetto_devinfra.quality.catalog_devinfra import (
            DECLARED_DOCUMENTATION, DOCUMENTATION_ORACLE_FAMILIES,
        )
        assert set(DOCUMENTATION_CONSUMERS) == {(d, o) for d, _, o in VALIDATED_DOCUMENT_ORACLES}
        assert DOCUMENTATION_ORACLE_FAMILIES == {d: f for d, f, _ in VALIDATED_DOCUMENT_ORACLES}
        assert set(catalog.machine_consumed_documents) == {d for d, _, _ in VALIDATED_DOCUMENT_ORACLES}
        assert not DECLARED_DOCUMENTATION.intersection(catalog.machine_consumed_documents)

    def test_documentation_declarations_name_current_tracked_paths(self):
        import subprocess
        from gepetto_devinfra.quality.catalog_devinfra import DECLARED_DOCUMENTATION
        product = reference().root
        tool = CATALOG_MAP.resolve().parents[2]
        tracked = set(subprocess.check_output(
            ["git", "ls-files", "*.md", "*.MD"], cwd=product, text=True,
        ).splitlines())
        relocation = {
            "docs/quality/CATALOG_MAP.md": "Gepetto/E3/quality/CATALOG_MAP.md",
            "docs/quality/FACT_SHEET.md": "Gepetto/E3/quality/FACT_SHEET.md",
        }
        documents = DECLARED_DOCUMENTATION | {d for d, _, _ in VALIDATED_DOCUMENT_ORACLES}
        for document in documents:
            assert relocation.get(document, document) in tracked, document
            assert ((tool if document in relocation else product) / document).is_file(), document

    @pytest.mark.parametrize("document,family,oracle", VALIDATED_DOCUMENT_ORACLES)
    def test_exactly_dedicated_oracle(self, catalog, document, family, oracle):
        from tests.quality.test_quality_planner import changeset, snapshot_entry
        from gepetto_devinfra.quality.planner import plan_development
        plan = plan_development(changeset(catalog, snapshot_entry(document)), catalog, product_root=reference().root)
        assert plan.family_ids == plan.triggered_family_ids == (family,)
        assert [(r.family_id, r.member_id) for b in plan.batches for r in b.members] == [
            (family, f"pytest:{oracle}")]

    @pytest.mark.parametrize("document,family,oracle", VALIDATED_DOCUMENT_ORACLES)
    @pytest.mark.parametrize("damage", ("omitted", "prose", "irrelevant", "wrong-oracle", "missing-family"))
    def test_omission_or_misclassification_is_red(self, catalog, document, family, oracle, damage, monkeypatch):
        from dataclasses import replace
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
            planner.plan_development(changeset(catalog, snapshot_entry(document)), catalog, product_root=reference().root)
