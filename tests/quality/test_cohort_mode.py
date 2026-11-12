"""BL-182 cohort modes: C1 is DYNAMIC at every catalog build.

The export owns the mode (`proof_slots.COHORT_MODES`). Every production entry
point builds through `catalog.candidate_catalog`, which collects the candidate's
inventory once; nothing builds C1 without one. Pure cases use the test-owned
universes of `test_proof_slots.py`; `TestTheCandidatePath` collects a disposable
product for real, tagged and untagged (R4). Since BL-182 WO-4-C (W1-W4 DYNAMIC)
every C1 universe also carries the export's AP-4 policy carriers
(`tests/catalog_support.with_ap4`), or the flipped cohorts would refuse SLOT_EMPTY;
C1 sorts first among the cohort records.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from gepetto_devinfra.quality import ContractError, proof_slots
from gepetto_devinfra.quality import catalog_cohorts as catalog_module
from gepetto_devinfra.quality.catalog import (
    EvidenceCatalog,
    candidate_catalog,
    representative_catalog,
)
from gepetto_devinfra.quality.catalog_bootstrap import CADDYFILE
from gepetto_devinfra.quality.catalog_cohorts import catalog_notices
from gepetto_devinfra.quality.consumer_nodes import NodeTestFile
from gepetto_devinfra.quality.contracts import GateLevel, MemberRole, member_is_bound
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
from tests.catalog_support import ap4_carriers, with_ap4
from tests.process_support import install_fixture_interpreters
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
from tests.test_revisions import git, init

TOOL_ROOT = Path(__file__).resolve().parents[2]
UI = ("ec_ui.behavior", "ec_ui.completion", "ec_ui.pending", "ec_ui.runtime")
RESIDUAL = "ec_ui.residual_tests"
ENTRY_MODULES = ("gepetto_devinfra/quality/execution.py", "gepetto_devinfra/quality/integration.py")


def dynamic(inventory):
    return representative_catalog(execution_context(), dynamic=DynamicCohorts(frozenset({"C1"}), with_ap4(inventory)))


def c1_record(catalog):
    record = catalog.cohorts[0]
    assert record.cohort == "C1" and [r.cohort for r in catalog.cohorts] == sorted(
        c for c, m in COHORT_MODES.items() if m is CohortMode.DYNAMIC)
    return record


def family(catalog, family_id):
    return next((f for f in catalog.families if f.id == family_id), None)


@pytest.fixture(scope="module")
def mirrored():
    return dynamic(mirror())


def _calls(name):
    out = []
    for path in sorted((TOOL_ROOT / "gepetto_devinfra").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", None)) == name:
                out.append((path.relative_to(TOOL_ROOT).as_posix(), node))
    return out


class TestTheModeIsDynamic:
    def test_c1_is_dynamic_and_the_modes_are_read_only(self):
        # BL-182: W1-W4 flipped in WO-4-C (proven on Product fd06900b), W5 in WO-8-B (cda1eedd).
        assert {c for c, m in COHORT_MODES.items() if m is CohortMode.LEGACY} == set()
        assert len(COHORT_MODES) == 19
        with pytest.raises(TypeError):
            COHORT_MODES["C1"] = CohortMode.LEGACY  # type: ignore[index]

    def test_no_catalog_is_built_without_an_inventory(self):
        with pytest.raises(ContractError, match="COHORT_INVENTORY_REQUIRED: cohorts C1, C2-core, C2-cross, C3-core, C3-cross, C4, C5-EC.Contracts, "
                           "C5-EC.DeviceAgents, C5-EC.MainHostLifecycle, C5-EC.Profiles, C5-EC.Registry, C5-EC.Router, "
                           "C5-EC.WorkerBee, C5-Gepetto.Config, C5-MK, C6, C7, C8, C8-technical are DYNAMIC"):
            effective_modes(None)
        with pytest.raises(ContractError, match="COHORT_INVENTORY_REQUIRED"):
            representative_catalog(execution_context())

    def test_every_production_build_carries_an_inventory(self):
        # The factory is called with the trusted inventory carrier everywhere,
        # and each production entry point builds through `candidate_catalog`.
        builds = _calls("representative_catalog")
        assert builds and all(any(k.arg == "dynamic" for k in node.keywords) for _path, node in builds), builds
        assert {path for path, _node in _calls("candidate_catalog")} >= set(ENTRY_MODULES)
        assert not any(path in ENTRY_MODULES for path, _node in builds)
        # Candidate-independent consumers render export policy only: the committed
        # map and the test-justification reporter (which reads no Product).
        assert {path for path, _node in _calls("policy_catalog")} == {
            "gepetto_devinfra/quality/catalog_map.py", "gepetto_devinfra/test_justification/eligibility.py"}


class TestDynamicC1:
    def test_triggers_are_the_prefix_and_the_caddyfile(self, mirrored):
        for family_id in UI:
            expected = (CADDYFILE, "Gepetto/EC/ui/**") if family_id == "ec_ui.runtime" else ("Gepetto/EC/ui/**",)
            assert family(mirrored, family_id).triggers == expected

    def test_members_are_the_resolved_slots_with_their_roles(self, mirrored):
        for key in ("behavior", "completion", "pending", "runtime"):
            expected = {("node_test:" + SUITES[key], MemberRole.ORACLE), ("pytest:" + LEDGER, MemberRole.WIRING)}
            if key in ("behavior", "runtime"):
                expected.add(("pytest:" + ROUTER, MemberRole.WIRING))
            assert {(m.id, m.role) for m in family(mirrored, "ec_ui." + key).members} == expected

    def test_members_bind_by_their_gates(self, mirrored):
        for family_id in ("ec_ui.behavior", "ec_ui.runtime"):
            router = next(m for m in family(mirrored, family_id).members if m.id == "pytest:" + ROUTER)
            assert [g for g in GateLevel if member_is_bound(router, family_triggered=True, gate=g)] == [GateLevel.T3]
            ledger = next(m for m in family(mirrored, family_id).members if m.id == "pytest:" + LEDGER)
            assert [g for g in GateLevel if member_is_bound(ledger, family_triggered=True, gate=g)] == list(GateLevel)

    def test_the_record_states_t3_only_slots_and_the_proven_empty_residual(self, mirrored):
        assert family(mirrored, RESIDUAL) is None
        record = c1_record(mirrored)
        assert (record.cohort, record.mode, record.owner, record.residual_family) == ("C1", "DYNAMIC", "EC.UI", RESIDUAL)
        assert record.slots == tuple(sorted(s.id for s in proof_slots.C1_SLOTS))
        assert (record.tier_b_only_slots, record.residual_empty_proven) == ((ROUTER_SLOT,), True)
        assert mirrored.to_dict()["cohorts"][0] == record.to_dict()
        # C1's own notices; the flipped AP-4 records state theirs (BL-182 WO-4-C).
        notices = [n for n in catalog_notices(mirrored) if n.startswith("cohort C1:")]
        assert len(notices) == 2
        assert ROUTER_SLOT in notices[0] and "not required at T1/T2" in notices[0] and "tier_b" in notices[0]
        assert RESIDUAL in notices[1] and "proven empty" in notices[1]

    def test_untagged_tests_make_a_residual_with_a_node_part(self):
        new_py, new_js = "Gepetto/EC/ui/tests/test_new.py", PANELS + "new.test.js"
        catalog = dynamic(mirror(python=[py(new_py + "::test_a")], node=[NodeTestFile(new_js, ())]))
        residual = family(catalog, RESIDUAL)
        assert residual.triggers == ("Gepetto/EC/ui/**",) and residual.semantic_proof_required
        assert {m.id: catalog.declaration(RESIDUAL, "member", m.id).product_selectors for m in residual.members} == {
            "pytest:Gepetto/EC/ui": (new_py,), "node_test:Gepetto/EC/ui": (new_js,)}
        assert c1_record(catalog).residual_empty_proven is False
        assert not any("proven empty" in line for line in catalog_notices(catalog))

    def test_the_catalog_round_trips_and_projects(self, mirrored):
        assert EvidenceCatalog.from_dict(mirrored.to_dict()).digest == mirrored.digest
        projected = product_catalog(mirrored)
        assert set(UI) <= {f.id for f in projected.families}
        assert projected.boundary("EC.UI").blocking_family_ids == UI

    def test_the_digest_binds_the_cohort_inventory_and_nothing_else(self, mirrored):
        moved = mirror(node=[NodeTestFile(PANELS + "moved/ui-behavior.test.js", ("ec_ui.behavior.oracle",))],
                       drop={SUITES["behavior"]})
        untagged_ui = mirror(python=[py("Gepetto/EC/ui/tests/test_x.py::test_x")])
        # Outside every DYNAMIC root slot and owner root (since WO-8-B every cohort is
        # DYNAMIC, `Gepetto/E3/devtools` included); `Gepetto/E3/tests` is none of them.
        elsewhere = mirror(python=[py("Gepetto/E3/tests/test_new.py::test_new")])
        assert dynamic(mirror()).digest == mirrored.digest
        assert len({mirrored.digest, dynamic(moved).digest, dynamic(untagged_ui).digest}) == 3
        # A test outside the cohort's root and slots is not the cohort's input.
        assert dynamic(elsewhere).digest == mirrored.digest
        assert dynamic(mirror()._replace(source="e" * 64)).digest == mirrored.digest

    def test_outside_c1_the_catalog_does_not_depend_on_the_inventory(self, mirrored):
        def strip(catalog):
            value = catalog.to_dict()
            value.pop("cohorts", None)
            value["families"] = [f for f in value["families"] if not f["id"].startswith("ec_ui.")]
            value["repository_selectors"] = [s for s in value["repository_selectors"] if not s["family_id"].startswith("ec_ui.")]
            return value
        other = dynamic(mirror(python=[py("Gepetto/EC/ui/tests/test_x.py::test_x")]))
        assert strip(mirrored) == strip(other)


LEDGER_CARRIER = ("import pytest\n\npytestmark = pytest.mark.gepetto_proof(\"ec_ui.ledger.wiring\")\n\n\n"
                  "def test_ledger():\n    pass\n")
ROUTER_CARRIER = ("import pytest\n\npytestmark = [pytest.mark.tier_b, pytest.mark.gepetto_proof(\"ec_ui.router_launch.wiring\")]\n\n\n"
                  "def test_router():\n    pass\n")
C1_UNIVERSE = {
    "Gepetto/__init__.py": "",
    "pytest.ini": ("[pytest]\nstrict_markers = true\nmarkers =\n    tier_b: T3 only\n"
                   "    gepetto_proof(slot_id): proof slot membership\n"),
    "pyproject.toml": '[project]\nname="c1-disposable"\nversion="0"\n',
    "uv.lock": '[[package]]\nname="pytest"\nversion="' + pytest.__version__ + '"\n',
    "Gepetto/E3/assessment/pyproject.toml": '[project]\nname="c1-world"\nversion="0"\n',
    "Gepetto/E3/assessment/uv.lock": '[[package]]\nname="pytest"\nversion="' + pytest.__version__ + '"\n',
    "Gepetto/E3/assessment/tests/test_world.py": "def test_world():\n    pass\n",
    ".gitignore": ".venv/\n__pycache__/\n*.pyc\n",
    LEDGER: LEDGER_CARRIER,
    ROUTER: ROUTER_CARRIER,
    **{path: f"// @gepetto-proof ec_ui.{key}.oracle\n'use strict';\n" for key, path in SUITES.items()},
    # The flipped AP-4 cohorts' policy carriers (BL-182 WO-4-C).
    **{relative: body for relative, body, _entry in ap4_carriers()},
}


def _universe(tmp_path, *, tagged):
    root = tmp_path / ("tagged" if tagged else "untagged")
    init(root)
    for name, text in C1_UNIVERSE.items():
        if not tagged:
            text = "\n".join(line for line in text.split("\n") if "gepetto_proof(" not in line and "@gepetto-proof" not in line)
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    python = install_fixture_interpreters(root)
    git(root, "add", ".")
    git(root, "commit", "-m", "c1 universe")
    return root, python


class TestTheCandidatePath:
    def test_a_tagged_candidate_builds_its_own_catalog(self, tmp_path):
        root, python = _universe(tmp_path, tagged=True)
        catalog = candidate_catalog(execution_context(), root, python)
        record = c1_record(catalog)
        assert (record.residual_empty_proven, record.tier_b_only_slots) == (True, (ROUTER_SLOT,))
        assert {m.id for m in family(catalog, "ec_ui.runtime").members} == {
            "node_test:" + SUITES["runtime"], "pytest:" + LEDGER, "pytest:" + ROUTER}
        assert candidate_catalog(execution_context(), root, python).digest == catalog.digest

    def test_a_candidate_without_the_tags_refuses_naming_slots_and_remedy(self, tmp_path):
        root, python = _universe(tmp_path, tagged=False)
        with pytest.raises(ContractError) as refusal:
            candidate_catalog(execution_context(), root, python)
        message = str(refusal.value)
        assert message.startswith("SLOT_EMPTY: " + ", ".join(sorted(s.id for s in proof_slots.C1_SLOTS)))
        assert "must contain the Product commit that tags them" in message
        assert "cannot plan under this export" in message


def _lying_residual(monkeypatch):
    real = catalog_module.resolve_cohorts

    def lying(inventory, names):
        return tuple(r._replace(residual_empty_proven=True, families=tuple(
            f._replace(members=()) if f.family_id == r.residual_family else f for f in r.families))
            if r.cohort == "C1" else r for r in real(inventory, names))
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
    ("missing-slot", mirror(drop={SUITES["pending"]}), None, "SLOT_EMPTY: ec_ui.pending.oracle -- "),
    ("removed-tag", mirror(python=[py(i) for i in LEDGER_IDS], drop=set(LEDGER_IDS)), None, "SLOT_EMPTY: ec_ui.ledger.wiring -- "),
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


def test_the_projection_override_must_match_and_be_used(mirrored):
    families = mirrored.families
    bad = {("ec_ui.pending", "pytest:" + LEDGER): RepositorySelector("ec_ui.pending", "member", "pytest:other", "product-candidate", LEDGER)}
    with pytest.raises(ContractError, match="DYNAMIC_PROJECTION_INVALID: ec_ui.pending"):
        maintained_declarations(families, bad)
    unused = {("ec_ui.pending", "pytest:nowhere"): RepositorySelector("ec_ui.pending", "member", "pytest:nowhere", "product-candidate", LEDGER)}
    with pytest.raises(ContractError, match="DYNAMIC_PROJECTION_UNUSED"):
        maintained_declarations(families, unused)
    # Every DYNAMIC member's resolved projection: C1's and, since WO-4-C, the AP-4 cohorts'.
    dynamic = {(m.family_id, m.member_id) for r in proof_slots.resolve_cohorts(
        with_ap4(mirror()), {c for c, mode in COHORT_MODES.items() if mode is CohortMode.DYNAMIC})
        for f in r.families for m in f.members}
    resolved = {(d.family_id, d.logical): d for d in mirrored.repository_selectors
                if d.kind == "member" and (d.family_id, d.logical) in dynamic}
    assert maintained_declarations(families, resolved) == mirrored.repository_selectors
    assert maintained_declarations(families, None) == maintained_declarations(families)


def test_one_family_can_hold_dynamic_and_legacy_members_at_once():
    # BL-182 AP-4: a DYNAMIC cohort replaces only the LEGACY members its slots name,
    # so a Family spanning two cohorts keeps the LEGACY cohort's pins (item 3).
    from gepetto_devinfra.quality.catalog_cohorts import apply_cohorts
    from gepetto_devinfra.quality.proof_slots import (
        CohortResolution,
        ResolvedFamily,
        ResolvedMember,
    )
    from tests.catalog_support import offline_catalog
    catalog = offline_catalog(execution_context())
    family = catalog.family("ec_registry.instance_lifecycle_authority")
    keep, drop = family.members[0], family.members[1]
    added = ResolvedMember(family.id, "x.slot", "pytest:Gepetto/EC/registry/tests/test_new.py", "pytest",
                           drop.role, "Gepetto/EC/registry/tests/test_new.py",
                           ("Gepetto/EC/registry/tests/test_new.py",), (), tuple(GateLevel), 1, 0, drop.derivation)
    resolution = CohortResolution("X", "s", (ResolvedFamily(family.id, (), (added,)),), "", (), "", "", False,
                                  ((family.id, drop.id),))
    (applied,) = (f for f in apply_cohorts(catalog.families, {"X": resolution}) if f.id == family.id)
    ids = {m.id for m in applied.members}
    assert keep.id in ids and drop.id not in ids and added.member_id in ids
    assert (applied.triggers, applied.property, applied.owner) == (family.triggers, family.property, family.owner)
