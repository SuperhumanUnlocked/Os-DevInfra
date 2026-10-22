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
from gepetto_devinfra.quality.node_test import node_selectors, node_result, run_node, resolve_node_runtime, parse_node_results
from .test_quality_planner import execution_context, changeset, snapshot_entry
from .test_node_test import xml

ROOT = reference().root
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
# Terminal external ledger. No directory member or consumer-root trigger is added.
CONSUMERS = {
    "Gepetto/E3/quality/FACT_SHEET.md": ("NOT_MATERIAL", "Behavioral documentation mentions UI paths and tokens; it does not consume EC.UI product bytes."),
    "Gepetto/E3/quality/member_coverage.py": ("NOT_MATERIAL", "Catalog member-stub helper plants disposable evidence, never consumes product UI bytes."),
    "Gepetto/E3/devtools/tests/dev_lanes_harness.py": ("NOT_MATERIAL", "Isolated catalog/receipt fixture now dispatches its Node stubs; not a UI behavior consumer."),
    "Gepetto/E3/tests/drill_harness.py": ("NOT_MATERIAL", "Mirrors evidence machinery and plants disposable catalog members; no product UI content dependency."),
    "Gepetto/E3/quality/catalog.py": ("KEEP", "Owns UI evidence declarations; catalog changes already force GLOBAL including Node."),
    "Gepetto/E3/quality/catalog_devinfra.py": ("NOT_MATERIAL", "Declares the UI fact sheet as prose; does not consume UI behavior."),
    "Gepetto/E3/quality/tests/test_quality_planner.py": ("NOT_MATERIAL", "Synthetic unknown UI document path exercises fail-closed planning, not UI bytes."),
    "Gepetto/E3/quality/tests/test_ui_catalog.py": ("ORACLE", "This exact boundary/member proof accompanies every UI Family; actual Node execution also verifies the four members."),
    "Gepetto/EC/router/tests/test_runtime_launch_contract.py": ("WIRING", "Reads current UI transport/status/markup sources; exact file retained beside runtime and behavior Node oracles."),
    "Gepetto/EC/caddy/Caddyfile": ("KEEP", "Opaque static file server, no UI semantic transformation; exact trigger of ec_ui.runtime (BL-160 F160-02) because the runtime Node suite reads its cache-revalidation header."),
    "Gepetto/EC/bootstrap/facts.py": ("KEEP", "Passes configured absolute UI root through Caddy environment; UI byte changes do not change bootstrap facts."),
    "Gepetto/config/env_registry.py": ("KEEP", "Declares absolute-only UI-root override; does not read UI files."),
    "Gepetto/config/models.py": ("KEEP", "Path field only, no UI content consumer."),
    "Gepetto/config/runtime.json": ("KEEP", "Names static UI root, no behavior dependency on its bytes."),
    "tools/check-gitattributes.py": ("KEEP", "Checks attribute policy on representative icon/logo names, explicitly independent of file existence/content."),
    **{path: ("NOT_MATERIAL", "Prose reference, not executable UI consumption.") for path in (
        "Gepetto/config/FACT_SHEET.md", "Gepetto/EC/caddy/README.md", "Gepetto/EC/bootstrap/FACT_SHEET.md")},
    **{path: ("NOT_MATERIAL", "Synthetic path/environment fixture; does not read owned UI bytes.") for path in (
        "Gepetto/EC/bootstrap/tests/support.py", "Gepetto/EC/bootstrap/tests/test_campaign.py",
        "Gepetto/EC/bootstrap/tests/test_facts.py", "Gepetto/EC/bootstrap/tests/test_preflight.py",
        "Gepetto/EC/router/tests/test_config_loader.py", "Gepetto/EC/router/tests/test_s2_registry.py",
        "Gepetto/EC/workerbee/tests/test_config_resolution.py", "Gepetto/M2/tests/test_service_config.py",
        "Gepetto/config/tests/test_contract.py", "Gepetto/config/tests/test_loader.py",
        )},
    "Gepetto/EC/registry/tests/test_migration_011.py": ("NOT_MATERIAL", "Reads M2 DTO source, not owned EC/UI files; ui path token is a different tree."),
    # BL-152 AP-4 (F152-09 #9-10), PL certification 2026-09-20. Neither file
    # reads a byte under `Gepetto/EC/ui/`. `test_client_deploy.py` matches on
    # `TESTS.parent / "dtos" / "ui"`, the Router's own DTO package; the ledger
    # scan's `/ "ui"` alternative cannot tell those two path expressions apart.
    # `test_deploy_state.py` matches on the literal `"ui_root": "EC/ui"` inside
    # a config-key fixture it asserts the Router does NOT consult.
    **{path: ("NOT_MATERIAL", "false-positive textual match in test fixture; no UI production dependency") for path in (
        "Gepetto/EC/router/tests/test_client_deploy.py",
        "Gepetto/EC/router/tests/test_deploy_state.py",
        )},
    # BL-157 AP-5 (WO-5-A). Both match on the prose token `EC/ui`: the
    # assessment sheet cites `EC/ui/js/panels/chat-view.js:582-583` as the
    # evidence for the chat dropdown's max_tokens default, and the M2 sheet
    # points the reader at the `EC/ui` FACT_SHEET. Neither reads UI bytes.
    **{path: ("NOT_MATERIAL", "Prose citation of UI source as evidence; documentation, not UI consumption.") for path in (
        "Gepetto/E3/assessment/FACT_SHEET.md",
        "Gepetto/M2/FACT_SHEET.md",
        )},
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
    families = {f.id: f for f in cat.families if f.owner == UI_OWNER}
    assert set(families) == {"ec_ui." + key for key in REQUIRED}
    for relative, (kind, keys, reason) in UI_PATHS.items():
        path = UI_PREFIX + relative
        assert reason and (ROOT / path).is_file(), path
        derived = ("test" if relative.endswith(".test.js") else "documentation" if relative.endswith(".md")
                   else "static asset" if relative.endswith(".ico") else "product source")
        assert kind == derived, path
        if keys:
            assert {f.id for f in families.values() if path in f.triggers} == {"ec_ui." + key for key in keys}, path
        else:
            assert relative in {"FACT_SHEET.md", "Gepetto.ico"}, path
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


class TestBoundaryProof:
    # The one inexpensive structural proof that accompanies bounded UI changes.
    # It never invokes the other Node suites behind a narrower selection. It
    # stays a product gate: a file that READS UI bytes without importing them is
    # a consumer the import map (E1/E2) cannot see.
    def test_external_consumer_ledger_is_terminal(self):
        result = subprocess.run(["git", "grep", "-l", "--untracked", "--exclude-standard", "-I", "-E",
            r'GEPETTO_UI_ROOT|EC[/\\]ui|runtime-launch-renderer.js|runtime_specs.v0.json|/ "ui"',
            "--", "Gepetto", "tools"], cwd=ROOT, text=True, capture_output=True, check=True)
        candidates = {p for p in result.stdout.splitlines()
                      if not p.startswith(UI_PREFIX)}
        assert candidates <= CONSUMERS.keys(), sorted(candidates - CONSUMERS.keys())
        for path, (disposition, reason) in CONSUMERS.items():
            assert physical_source(path).is_file() and reason, path
            assert disposition in {"WIRING", "ORACLE", "KEEP", "NOT_MATERIAL"}
        cat = catalog()
        for key in ("runtime", "behavior"):
            family = cat.family("ec_ui." + key)
            assert any(m.id == "pytest:" + UI_CONSUMER and m.required and m.role is MemberRole.WIRING for m in family.members)
        # Consumer evidence stays file/class scoped; no foreign root trigger.
        external = {t for triggers in UI_EXTERNAL_TRIGGERS.values() for t in triggers}
        assert all(t.startswith(UI_PREFIX) or t in external
                   for f in cat.families if f.owner == UI_OWNER for t in f.triggers)
        assert all(m.id in {"pytest:" + UI_PROOF, "pytest:" + UI_CONSUMER}
                   for f in cat.families if f.owner == UI_OWNER for m in f.members if m.provider != "node_test")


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
