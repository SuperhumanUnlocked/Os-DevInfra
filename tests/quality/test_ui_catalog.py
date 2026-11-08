"""EC.UI path partition, consumer preservation and executable Node selection.

The partition checks mapping completeness, not pixel/HTTP coverage. Node oracles
prove the accepted UI properties; foreign static guards supplement them only.
"""

from tests.product_reference import reference
from tests.catalog_fixture import replace
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from gepetto_devinfra.quality import ContractError, MemberRole, ProviderOutcome, GateLevel, representative_catalog, plan_development
from gepetto_devinfra.quality.catalog import UI_OWNER, UI_PREFIX, UI_PATHS, UI_SUITES, UI_PROOF, UI_CONSUMER, UI_EXTERNAL_TRIGGERS
from gepetto_devinfra.quality.catalog_owners import RESIDUAL_ROOTS
from gepetto_devinfra.quality.node_test import node_selectors, node_result, run_node, resolve_node_runtime, parse_node_results
from .test_quality_planner import execution_context, changeset, snapshot_entry
from .test_node_test import xml

ROOT = reference().root
UI_RESIDUAL = RESIDUAL_ROOTS[UI_OWNER][0]
TOOL_ROOT = Path(__file__).resolve().parents[2]


def physical_source(logical):
    from gepetto_devinfra.quality.repository_policy import DEVINFRA, maintained_location
    if logical == "Gepetto/E3/quality/FACT_SHEET.md":
        return TOOL_ROOT / "docs/quality/FACT_SHEET.md"
    world, physical = maintained_location(logical)
    return (TOOL_ROOT if world == DEVINFRA else ROOT) / physical.partition("::")[0]

# Independent oracle inventory: never infer required members from the catalog.
REQUIRED = {
    "completion": "completion-contract-view.test.js",
    "pending": "reconcile-pending.test.js",
    "runtime": "runtime-launch-contract.test.js",
    "behavior": "ui-behavior.test.js",
}


def catalog():
    return representative_catalog(execution_context())


def inventory():
    result = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "--", UI_PREFIX],
                            cwd=ROOT, text=True, capture_output=True, check=True)
    return set(result.stdout.splitlines())


def prove_partition(cat, paths):
    expected = {UI_PREFIX + path for path in UI_PATHS}
    assert paths == expected, ("UI path partition mismatch", sorted(paths - expected), sorted(expected - paths))
    # The residual owns the folder (its pytest evidence); the property Families
    # are the four Node-backed ones.
    families = {f.id: f for f in cat.families if f.owner == UI_OWNER and f.id != UI_RESIDUAL}
    assert set(families) == {"ec_ui." + key for key in REQUIRED}
    for relative, (kind, keys, reason) in UI_PATHS.items():
        path = UI_PREFIX + relative
        assert reason and (ROOT / path).is_file(), path
        derived = ("test" if relative.endswith(".test.js") or relative.rsplit("/", 1)[-1].startswith("test_")
                   else "documentation" if relative.endswith(".md")
                   else "static asset" if relative.endswith(".ico") else "product source")
        assert kind == derived, path
        if keys:
            assert {f.id for f in families.values() if path in f.triggers} == {"ec_ui." + key for key in keys}, path
        else:
            assert relative in {"FACT_SHEET.md", "assets/os.ico"}, path
    for key, filename in REQUIRED.items():
        family = families["ec_ui." + key]
        external = UI_EXTERNAL_TRIGGERS.get(key, ())
        assert all((t in paths and UI_PATHS[t[len(UI_PREFIX):]][1]) or t in external
                   for t in family.triggers)
        # BL-160 F160-02: an external trigger is exact, exists, and is read by
        # this Family's own Node oracle -- never a foreign root.
        oracle = (ROOT / UI_PREFIX / "js/panels" / filename).read_text(encoding="utf-8")
        for trigger in external:
            assert trigger in family.triggers and (ROOT / trigger).is_file(), trigger
            assert not trigger.startswith(UI_PREFIX) and not trigger.endswith("**"), trigger
            assert Path(trigger).name in oracle, trigger
        nodes = [m for m in family.members if m.provider == "node_test"]
        assert len(nodes) == 1 and nodes[0].required and nodes[0].role is MemberRole.ORACLE
        assert nodes[0].id == "node_test:" + UI_PREFIX + "js/panels/" + filename
        assert "pytest:" + UI_PROOF in {m.id for m in family.members if m.required}
        assert all(physical_source(m.id.partition(":")[2]).is_file() for m in family.members)
    boundary = cat.boundary(UI_OWNER)
    assert boundary.path_prefixes == (UI_PREFIX,)
    assert set(boundary.blocking_family_ids) == set(families)
    assert not boundary.peer_family_ids


def test_live_partition_both_directions():
    """Catalog facts against the live tree: a DevInfra self-test since BL-163 AP-5.

    An undeclared UI file still plans the whole UI owner (the planner's owner
    sweep, `test_unmapped_new_product_path_forced_red`), and a Node member whose
    file is gone is refused at the receipt (E4), so no product gate re-proves it.
    """
    prove_partition(catalog(), inventory())


def test_ui_families_keep_file_scoped_consumer_evidence():
    """Catalog facts: the ledger itself is product-owned since BL-163 AP-5 WO-5-B
    (`Gepetto/EC/ui/tests/test_ui_external_consumer_ledger.py`)."""
    cat = catalog()
    for key in ("runtime", "behavior"):
        family = cat.family("ec_ui." + key)
        assert any(m.id == "pytest:" + UI_CONSUMER and m.required and m.role is MemberRole.WIRING for m in family.members)
    # Consumer evidence stays file/class scoped; no foreign root trigger.
    external = {t for triggers in UI_EXTERNAL_TRIGGERS.values() for t in triggers}
    assert all(t.startswith(UI_PREFIX) or t in external
               for f in cat.families if f.owner == UI_OWNER for t in f.triggers)
    properties = [f for f in cat.families if f.owner == UI_OWNER and f.id != UI_RESIDUAL]
    assert all(m.id in {"pytest:" + UI_PROOF, "pytest:" + UI_CONSUMER}
               for f in properties for m in f.members if m.provider != "node_test")
    # The ledger is product evidence under the owner it guards, and the owner's
    # residual runs any Python test that joins it there.
    assert UI_PROOF.startswith(UI_PREFIX)
    assert all(cat.declaration(f.id, "member", "pytest:" + UI_PROOF).world == "product-candidate"
               for f in properties)
    assert [m.id for m in cat.family(UI_RESIDUAL).members] == ["pytest:" + UI_PREFIX.rstrip("/")]


@pytest.mark.parametrize("key", REQUIRED)
def test_missing_required_member_forced_red(key):
    cat = catalog()
    family = cat.family("ec_ui." + key)
    with pytest.raises((ContractError, AssertionError)):
        damaged = replace(family, members=tuple(m for m in family.members if m.provider != "node_test"))
        cat = replace(cat, families=tuple(damaged if f.id == family.id else f for f in cat.families))
        prove_partition(cat, inventory())


def test_unmapped_new_product_path_forced_red():
    with pytest.raises(AssertionError, match="partition mismatch"):
        prove_partition(catalog(), inventory() | {UI_PREFIX + "js/new-product.js"})
    cat = catalog()
    plan = plan_development(changeset(cat, snapshot_entry(UI_PREFIX + "js/new-product.js")), cat, product_root=reference().root)
    assert plan.requested_gate is GateLevel.T2
    assert {m.member_id for b in plan.batches if b.provider == "node_test" for m in b.members} == {
        "node_test:" + UI_PREFIX + "js/panels/" + file for file in REQUIRED.values()}
    assert any(m.member_id == "pytest:" + UI_PROOF for b in plan.batches for m in b.members)


@pytest.mark.parametrize("damage", ["trigger", "member"])
def test_stale_trigger_or_member_forced_red(damage):
    cat = catalog()
    family = cat.family("ec_ui.completion")
    if damage == "trigger":
        broken = replace(family, triggers=family.triggers + (UI_PREFIX + "js/retired.js",))
    else:
        broken = replace(family, members=tuple(replace(m, id="node_test:" + UI_PREFIX + "js/retired.test.js")
                                               if m.provider == "node_test" else m for m in family.members))
    cat = replace(cat, families=tuple(broken if f.id == family.id else f for f in cat.families))
    with pytest.raises(AssertionError):
        prove_partition(cat, inventory())


@pytest.mark.parametrize("relative", [p for p, (kind, _, _) in UI_PATHS.items() if kind in {"product source", "test"}])
def test_each_product_and_test_path_selects_its_node_properties(relative):
    cat = catalog()
    plan = plan_development(changeset(cat, snapshot_entry(UI_PREFIX + relative)), cat, product_root=reference().root)
    assert plan.requested_gate is GateLevel.T1
    selected = {m.member_id for b in plan.batches if b.provider == "node_test" for m in b.members}
    assert selected == {"node_test:" + UI_PREFIX + UI_SUITES[key] for key in UI_PATHS[relative][1]}


def ui_batch():
    cat = catalog()
    plan = plan_development(changeset(cat, snapshot_entry(UI_PREFIX + "index.html")), cat, product_root=reference().root)
    return next(b for b in plan.batches if b.provider == "node_test")


def test_actual_node_all_four_members():
    batch = ui_batch()
    runtime = resolve_node_runtime()
    result = run_node((runtime[0], "--test", "--test-reporter=junit", "--", *node_selectors(batch, ROOT)), ROOT)
    outcome, detail = node_result(result, batch, ROOT)
    assert outcome is ProviderOutcome.PASS, detail
    records = parse_node_results(result.stdout, ROOT)
    assert set(records) == {UI_PREFIX + "js/panels/" + file for file in REQUIRED.values()}
    assert all(values and "PASS" in values and "FAIL" not in values for values in records.values())


@pytest.mark.parametrize("damage", ["missing", "empty", "skipped", "unknown"])
def test_ui_batch_member_evidence_cannot_be_vacuous(damage):
    batch = ui_batch()
    files = node_selectors(batch, ROOT)
    output = "".join(xml(ROOT, file=f).removeprefix("<testsuites>").removesuffix("</testsuites>") for f in files[1:])
    if damage != "missing":
        status = '<skipped type="skipped" message="control"/>' if damage == "skipped" else '<unknown/>' if damage == "unknown" else ''
        first = xml(ROOT, name=files[0] if damage == "empty" else "control", file=files[0], status=status)
        output += first.removeprefix("<testsuites>").removesuffix("</testsuites>")
    outcome, detail = node_result(SimpleNamespace(returncode=0, stdout="<testsuites>" + output + "</testsuites>"), batch, ROOT)
    assert outcome is ProviderOutcome.EXECUTION_ERROR, detail


def test_global_full_pytest_never_substitutes_node():
    cat = catalog()
    plan = plan_development(changeset(cat, snapshot_entry("Gepetto/E3/quality/catalog.py")), cat, product_root=reference().root)
    assert plan.requested_gate is GateLevel.T2
    assert any(b.provider == "full_pytest" for b in plan.batches)
    assert {m.member_id for b in plan.batches if b.provider == "node_test" for m in b.members} == {
        "node_test:" + UI_PREFIX + "js/panels/" + file for file in REQUIRED.values()}
    assert all(not m.member_id.startswith("node_test:") for b in plan.batches if b.provider == "full_pytest" for m in b.members)


def test_disposable_orchestration_members_execute_real_node(tmp_path):
    # A controller fixture is not UI product evidence; it still needs structured
    # Node results when the real catalog binds Node members.
    from gepetto_devinfra.quality.member_coverage import plant_member_stubs
    plant_member_stubs(tmp_path)
    batch = ui_batch()
    runtime = resolve_node_runtime()
    argv = (runtime[0], "--test", "--test-reporter=junit", "--", *node_selectors(batch, tmp_path))
    completed = run_node(argv, tmp_path)
    outcome, detail = node_result(completed, batch, tmp_path)
    assert outcome is ProviderOutcome.PASS, detail
    assert "PASS=4 FAIL=0 SKIP=0" in detail
