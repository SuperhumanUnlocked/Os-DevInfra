"""BL-182 AP-2 WO-2-C: export-owned cohort modes and the DYNAMIC C1 catalog path.

C1 is LEGACY: the catalog every production entry point builds is the pinned
one, byte for byte. DYNAMIC is reachable only through the trusted
`DynamicCohorts` parameter; its inventories here are the test-owned universes of
`test_proof_slots.py` (the live Product proof is in the WO report).
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from gepetto_devinfra.quality import ContractError, proof_slots
from gepetto_devinfra.quality import catalog_cohorts as catalog_module
from gepetto_devinfra.quality.catalog import (
    CohortRecord,
    EvidenceCatalog,
    representative_catalog,
)
from gepetto_devinfra.quality.catalog_bootstrap import CADDYFILE
from gepetto_devinfra.quality.catalog_map import context as map_context
from gepetto_devinfra.quality.consumer_nodes import NodeTestFile
from gepetto_devinfra.quality.contracts import GateLevel, MemberRole, member_is_bound
from gepetto_devinfra.quality.identity import canonical_json
from gepetto_devinfra.quality.proof_slots import (
    COHORT_MODES,
    CohortMode,
    DynamicCohorts,
    effective_modes,
)
from gepetto_devinfra.quality.repository_policy import (
    RepositorySelector,
    maintained_declarations,
    product_catalog,
)
from tests.quality.test_proof_slots import (
    LEDGER,
    LEDGER_SLOT,
    PANELS,
    ROUTER,
    ROUTER_SLOT,
    SUITES,
    mirror,
    py,
)
from tests.quality.test_quality_planner import execution_context

TOOL_ROOT = Path(__file__).resolve().parents[2]
#: R1/MUST 2: the LEGACY catalog digests at base 7cebe58e, unchanged by this WO.
LEGACY_DIGEST = "sha256:e0d7cfdee4cf4d9e9d1e9f5739ec61e10fbac12214940d6c1180d54f3c3a27c7"
LEGACY_MAP_DIGEST = "sha256:8d1cdacc9322147edccf3ae72e904a08aea81bd879110ec285bc76c6872dd592"
UI = ("ec_ui.behavior", "ec_ui.completion", "ec_ui.pending", "ec_ui.runtime")
RESIDUAL = "ec_ui.residual_tests"


def dynamic(inventory):
    return representative_catalog(execution_context(), dynamic=DynamicCohorts(frozenset({"C1"}), inventory))


def family(catalog, family_id):
    return next((f for f in catalog.families if f.id == family_id), None)


@pytest.fixture(scope="module")
def legacy():
    return representative_catalog(execution_context())


@pytest.fixture(scope="module")
def mirrored():
    return dynamic(mirror())


class TestLegacyIsTheBase:
    def test_legacy_digest_is_the_base_digest(self, legacy):
        assert legacy.digest == LEGACY_DIGEST
        assert representative_catalog(map_context()).digest == LEGACY_MAP_DIGEST
        assert legacy.cohorts == () and "cohorts" not in legacy.to_dict()

    def test_no_override_is_the_export_mode(self, legacy):
        assert canonical_json(representative_catalog(execution_context(), dynamic=None).to_dict()) == canonical_json(legacy.to_dict())

    def test_c1_is_legacy_and_the_modes_are_read_only(self):
        assert dict(COHORT_MODES) == {"C1": CohortMode.LEGACY}
        with pytest.raises(TypeError):
            COHORT_MODES["C1"] = CohortMode.DYNAMIC  # type: ignore[index]
        assert effective_modes(None) == {"C1": CohortMode.LEGACY}

    def test_no_production_entry_point_passes_the_override(self):
        calls = []
        for path in sorted((TOOL_ROOT / "gepetto_devinfra").rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", None)) == "representative_catalog":
                    calls.append((path.relative_to(TOOL_ROOT).as_posix(), [k.arg for k in node.keywords]))
        assert len(calls) >= 5
        assert all(keywords == [] for _path, keywords in calls), calls


class TestDynamicC1:
    def test_triggers_are_the_prefix_and_the_caddyfile(self, mirrored):
        for family_id in UI:
            expected = (CADDYFILE, "Gepetto/EC/ui/**") if family_id == "ec_ui.runtime" else ("Gepetto/EC/ui/**",)
            assert family(mirrored, family_id).triggers == expected

    def test_members_are_the_resolved_slots_with_their_roles(self, mirrored, legacy):
        for family_id in UI:
            assert {(m.id, m.role) for m in family(mirrored, family_id).members} == {
                (m.id, m.role) for m in family(legacy, family_id).members}
        node = family(mirrored, "ec_ui.behavior").members[0]
        assert (node.id, node.role) == ("node_test:" + SUITES["behavior"], MemberRole.ORACLE)

    def test_members_bind_by_their_gates(self, mirrored):
        for family_id in ("ec_ui.behavior", "ec_ui.runtime"):
            router = next(m for m in family(mirrored, family_id).members if m.id == "pytest:" + ROUTER)
            assert [g for g in GateLevel if member_is_bound(router, family_triggered=True, gate=g)] == [GateLevel.T3]
            ledger = next(m for m in family(mirrored, family_id).members if m.id == "pytest:" + LEDGER)
            assert [g for g in GateLevel if member_is_bound(ledger, family_triggered=True, gate=g)] == list(GateLevel)

    def test_a_proven_empty_residual_is_omitted_and_recorded(self, mirrored):
        assert family(mirrored, RESIDUAL) is None
        (record,) = mirrored.cohorts
        assert record == CohortRecord("C1", "DYNAMIC", "EC.UI", RESIDUAL, "f" * 64, True,
                                      tuple(sorted(s.id for s in proof_slots.C1_SLOTS)))
        assert mirrored.to_dict()["cohorts"] == [record.to_dict()]

    def test_untagged_tests_make_a_residual_with_a_node_part(self):
        new_py, new_js = "Gepetto/EC/ui/tests/test_new.py", PANELS + "new.test.js"
        catalog = dynamic(mirror(python=[py(new_py + "::test_a")], node=[NodeTestFile(new_js, ())]))
        residual = family(catalog, RESIDUAL)
        assert residual.triggers == ("Gepetto/EC/ui/**",) and residual.semantic_proof_required
        assert {m.id: catalog.declaration(RESIDUAL, "member", m.id).product_selectors for m in residual.members} == {
            "pytest:Gepetto/EC/ui": (new_py,), "node_test:Gepetto/EC/ui": (new_js,)}
        assert catalog.cohorts[0].residual_empty_proven is False

    def test_the_catalog_round_trips_and_projects(self, mirrored):
        assert EvidenceCatalog.from_dict(mirrored.to_dict()).digest == mirrored.digest
        projected = product_catalog(mirrored)
        assert set(UI) <= {f.id for f in projected.families}
        assert projected.boundary("EC.UI").blocking_family_ids == UI

    def test_the_digest_binds_the_candidate(self, mirrored, legacy):
        moved = mirror(node=[NodeTestFile(PANELS + "moved/ui-behavior.test.js", ("ec_ui.behavior.oracle",))],
                       drop={SUITES["behavior"]})
        assert len({legacy.digest, mirrored.digest, dynamic(moved).digest}) == 3
        assert dynamic(mirror()).digest == mirrored.digest

    def test_outside_c1_the_catalog_is_unchanged(self, mirrored, legacy):
        def strip(catalog):
            value = catalog.to_dict()
            value.pop("cohorts", None)
            value["families"] = [f for f in value["families"] if not f["id"].startswith("ec_ui.")]
            value["repository_selectors"] = [s for s in value["repository_selectors"] if not s["family_id"].startswith("ec_ui.")]
            return value
        assert strip(mirrored) == strip(legacy)


def _lying_residual(monkeypatch):
    real = catalog_module.resolve_cohorts

    def lying(inventory, names):
        return tuple(r._replace(residual_empty_proven=True, families=tuple(
            f._replace(members=()) if f.family_id == r.residual_family else f for f in r.families))
            for r in real(inventory, names))
    monkeypatch.setattr(catalog_module, "resolve_cohorts", lying)


def _gate_drift(monkeypatch):
    real = catalog_module.resolve_cohorts

    def drifted(inventory, names):
        return tuple(r._replace(families=tuple(f._replace(members=tuple(
            m._replace(gates=tuple(GateLevel)) if m.slot == ROUTER_SLOT else m for m in f.members))
            for f in r.families)) for r in real(inventory, names))
    monkeypatch.setattr(catalog_module, "resolve_cohorts", drifted)


LEDGER_IDS = (LEDGER + "::test_every_reader_is_declared", LEDGER + "::test_ledger_names_existing_files")

#: (id, inventory, monkeypatch setup, refusal) -- MUST 5, one mechanism per row.
BUILD_FAULTS = (
    ("missing-slot", mirror(drop={SUITES["pending"]}), None, "SLOT_EMPTY: ec_ui.pending.oracle$"),
    ("removed-tag", mirror(python=[py(i) for i in LEDGER_IDS], drop=set(LEDGER_IDS)), None, "SLOT_EMPTY: ec_ui.ledger.wiring$"),
    ("wrong-world-tag", mirror(python=[py("Gepetto/E3/assessment/tests/test_w.py::test_w", LEDGER_SLOT, world="assessment")]),
     None, "SLOT_OUTSIDE_WORLD"),
    ("residual-claimed-empty", mirror(python=[py("Gepetto/EC/ui/tests/test_u.py::test_u")]), _lying_residual,
     "COHORT_CENSUS_INCOMPLETE: C1 unowned \\['Gepetto/EC/ui/tests/test_u.py::test_u'\\]"),
    ("candidate-mode-tag", mirror(node=[NodeTestFile(PANELS + "x.test.js", ("c1.mode.dynamic",))]), None,
     "SLOT_UNKNOWN: .*'c1.mode.dynamic'"),
    ("gate-not-bound-as-resolved", mirror(), _gate_drift, "COHORT_GATE_BINDING_MISMATCH: ec_ui.behavior pytest:" + ROUTER),
)


@pytest.mark.parametrize(("inventory", "setup", "refusal"), [r[1:] for r in BUILD_FAULTS], ids=[r[0] for r in BUILD_FAULTS])
def test_a_faulty_candidate_refuses_the_dynamic_build(inventory, setup, refusal, monkeypatch):
    if setup:
        setup(monkeypatch)
    with pytest.raises(ContractError, match=refusal):
        dynamic(inventory)


def _tampered(mirrored, change):
    value = mirrored.to_dict() if change != "claim-empty-with-residual" else dynamic(
        mirror(python=[py("Gepetto/EC/ui/tests/test_u.py::test_u")])).to_dict()
    if change == "claim-empty-with-residual":
        value["cohorts"][0]["residual_empty_proven"] = True
    elif change == "unclaim-without-residual":
        value["cohorts"][0]["residual_empty_proven"] = False
    elif change == "legacy-record":
        value["cohorts"][0]["mode"] = "LEGACY"
    elif change == "empty-cohorts":
        value["cohorts"] = []
    return value


#: Serialized catalogs a plan could carry, tampered after the build.
CATALOG_FAULTS = (
    ("claim-empty-with-residual", "COHORT_RESIDUAL_CLAIM_FALSE: ec_ui.residual_tests is present but recorded empty"),
    ("unclaim-without-residual", "COHORT_RESIDUAL_CLAIM_FALSE: ec_ui.residual_tests is empty or missing without proof"),
    ("legacy-record", "COHORT_RECORD_INVALID: C1 mode 'LEGACY'"),
    ("empty-cohorts", "catalog.cohorts must be a non-empty array when present"),
)


@pytest.mark.parametrize(("change", "refusal"), CATALOG_FAULTS, ids=[r[0] for r in CATALOG_FAULTS])
def test_a_tampered_catalog_refuses_on_load(mirrored, change, refusal):
    with pytest.raises(ContractError, match=refusal):
        EvidenceCatalog.from_dict(_tampered(mirrored, change))


def test_dropping_the_record_moves_the_digest(mirrored):
    # A catalog may hold any subset of Families, so the record's absence alone loads;
    # the digest every plan is bound to no longer matches.
    value = mirrored.to_dict()
    del value["cohorts"]
    assert EvidenceCatalog.from_dict(value).digest != mirrored.digest


@pytest.mark.parametrize(("attempt", "refusal"), (
    ({"C1": "DYNAMIC"}, "COHORT_MODE_UNTRUSTED: dict"),
    ("C1=DYNAMIC", "COHORT_MODE_UNTRUSTED: str"),
), ids=("mapping", "string"))
def test_only_the_trusted_type_can_override_a_mode(attempt, refusal):
    with pytest.raises(ContractError, match=refusal):
        effective_modes(attempt)
    with pytest.raises(ContractError, match=refusal):
        representative_catalog(execution_context(), dynamic=attempt)


@pytest.mark.parametrize(("arguments", "refusal"), (
    ((frozenset(), mirror()), "non-empty frozenset"),
    ((frozenset({"C9"}), mirror()), "unknown cohorts C9"),
    ((frozenset({"C1"}), {"python": ()}), "inventory must be a CandidateInventory"),
), ids=("no-cohort", "unknown-cohort", "not-an-inventory"))
def test_the_override_itself_is_validated(arguments, refusal):
    with pytest.raises(ContractError, match="COHORT_MODE_INVALID: .*" + refusal):
        DynamicCohorts(*arguments)


def test_a_dynamic_export_mode_without_an_inventory_refuses(monkeypatch):
    monkeypatch.setattr(proof_slots, "COHORT_MODES", {"C1": CohortMode.DYNAMIC})
    with pytest.raises(ContractError, match="COHORT_INVENTORY_REQUIRED"):
        representative_catalog(execution_context())


def test_the_projection_override_must_match_and_be_used(legacy):
    families = legacy.families
    bad = {("ec_ui.pending", "pytest:" + LEDGER): RepositorySelector("ec_ui.pending", "member", "pytest:other", "product-candidate", LEDGER)}
    with pytest.raises(ContractError, match="DYNAMIC_PROJECTION_INVALID: ec_ui.pending"):
        maintained_declarations(families, bad)
    unused = {("ec_ui.pending", "pytest:nowhere"): RepositorySelector("ec_ui.pending", "member", "pytest:nowhere", "product-candidate", LEDGER)}
    with pytest.raises(ContractError, match="DYNAMIC_PROJECTION_UNUSED"):
        maintained_declarations(families, unused)
    assert maintained_declarations(families, None) == maintained_declarations(families) == legacy.repository_selectors
