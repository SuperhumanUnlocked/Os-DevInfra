"""EC.UI executable Node selection and evidence (cohort C1, DYNAMIC since BL-182 AP-3).

What the UI Families are is decided per candidate by its tags (`proof_slots`,
`test_proof_slots.py`, `test_cohort_mode.py`). These cases prove behaviour that
does not depend on a pin: a UI change plans the four Node suites at T1, the real
suites pass on the Product, their evidence cannot be vacuous, Full pytest never
stands in for them, and disposable repositories run real Node too.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from gepetto_devinfra.quality import GateLevel, ProviderOutcome, plan_development
from gepetto_devinfra.quality.catalog import UI_PREFIX, representative_catalog
from gepetto_devinfra.quality.node_test import node_result, node_selectors, parse_node_results, resolve_node_runtime, run_node
from gepetto_devinfra.quality.proof_slots import candidate_cohorts
from tests.catalog_support import SUITES, offline_catalog, reference_catalog
from tests.product_reference import reference

from .test_node_test import xml
from .test_quality_planner import changeset, execution_context, snapshot_entry

ROOT = reference().root
TOOL_ROOT = Path(__file__).resolve().parents[2]


def catalog():
    return offline_catalog(execution_context())


@pytest.mark.parametrize("relative", ["index.html", "css/tokens.css", "js/shared/markdown.js", "js/new-module.js"])
def test_a_ui_change_plans_the_four_node_suites_at_t1(relative):
    # Any path under the prefix -- a file no pin ever named included -- selects
    # all four Families, so every Node oracle runs.
    cat = catalog()
    plan = plan_development(changeset(cat, snapshot_entry(UI_PREFIX + relative)), cat, product_root=ROOT)
    assert plan.requested_gate is GateLevel.T1
    selected = {m.member_id for b in plan.batches if b.provider == "node_test" for m in b.members}
    assert selected == {"node_test:" + path for path in SUITES.values()}


def ui_batch(cat=None):
    cat = cat or catalog()
    plan = plan_development(changeset(cat, snapshot_entry(UI_PREFIX + "index.html")), cat, product_root=ROOT)
    return next(b for b in plan.batches if b.provider == "node_test")


def reference_ui_batch():
    # Real Node runs against the reference Product, so its batch is that
    # candidate's own: whatever Node tests it tags (added, renamed or moved)
    # are what run, and no fixed path can go stale (BL-182 A1).
    from gepetto_devinfra.quality.execution import node_addressed_batch
    cat = reference_catalog(execution_context())
    return node_addressed_batch(ui_batch(cat), cat)


def test_actual_node_all_four_members():
    batch = reference_ui_batch()
    runtime = resolve_node_runtime()
    result = run_node((runtime[0], "--test", "--test-reporter=junit", "--", *node_selectors(batch, ROOT)), ROOT)
    outcome, detail = node_result(result, batch, ROOT)
    assert outcome is ProviderOutcome.PASS, detail
    records = parse_node_results(result.stdout, ROOT)
    assert set(records) == set(node_selectors(batch, ROOT)) and len(records) >= 4
    assert all(values and "PASS" in values and "FAIL" not in values for values in records.values())


@pytest.mark.parametrize("damage", ["missing", "empty", "skipped", "unknown"])
def test_ui_batch_member_evidence_cannot_be_vacuous(damage):
    batch = reference_ui_batch()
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
    plan = plan_development(changeset(cat, snapshot_entry("Gepetto/E3/quality/catalog.py")), cat, product_root=ROOT)
    assert plan.requested_gate is GateLevel.T2
    assert any(b.provider == "full_pytest" for b in plan.batches)
    assert {m.member_id for b in plan.batches if b.provider == "node_test" for m in b.members} == {
        "node_test:" + path for path in SUITES.values()}
    assert all(not m.member_id.startswith("node_test:") for b in plan.batches if b.provider == "full_pytest" for m in b.members)


def test_disposable_orchestration_members_execute_real_node(tmp_path):
    # A controller fixture is not UI product evidence; it still needs structured
    # Node results when the catalog binds Node members. Its tagged carriers are
    # the members, so the catalog is built from what was planted.
    from gepetto_devinfra.quality.member_coverage import plant_member_stubs
    carriers = plant_member_stubs(tmp_path)
    cat = representative_catalog(execution_context(), dynamic=candidate_cohorts(carriers))
    batch = ui_batch(cat)
    runtime = resolve_node_runtime()
    argv = (runtime[0], "--test", "--test-reporter=junit", "--", *node_selectors(batch, tmp_path))
    completed = run_node(argv, tmp_path)
    outcome, detail = node_result(completed, batch, tmp_path)
    assert outcome is ProviderOutcome.PASS, detail
    assert "PASS=4 FAIL=0 SKIP=0" in detail


def test_a_directory_member_runs_its_declared_files(tmp_path):
    # A DYNAMIC Node member id may be a directory: the residual's Node part, or a
    # slot whose candidate tagged several files. Execution addresses the declared
    # files (`execution.node_addressed_batch`); the raw id is no file at all.
    from gepetto_devinfra.quality import ContractError
    from gepetto_devinfra.quality.consumer_nodes import NodeTestFile
    from gepetto_devinfra.quality.execution import node_addressed_batch
    from gepetto_devinfra.quality.member_coverage import plant_member_stubs
    carriers = plant_member_stubs(tmp_path)
    extra = UI_PREFIX + "untagged-extra.test.js"
    (tmp_path / extra).write_text("require('node:test').test('untagged extra', () => {});\n", encoding="utf-8")
    inventory = carriers._replace(node=tuple(sorted((*carriers.node, NodeTestFile(extra, ())))))
    cat = representative_catalog(execution_context(), dynamic=candidate_cohorts(inventory))
    batch = ui_batch(cat)
    assert "node_test:Gepetto/EC/ui" in {m.member_id for m in batch.members}
    with pytest.raises(ContractError, match="invalid repo-relative Node test-file member"):
        node_selectors(batch, tmp_path)
    addressed = node_addressed_batch(batch, cat)
    files = node_selectors(addressed, tmp_path)
    assert extra in files and len(files) == 5
    runtime = resolve_node_runtime()
    completed = run_node((runtime[0], "--test", "--test-reporter=junit", "--", *files), tmp_path)
    outcome, detail = node_result(completed, addressed, tmp_path)
    assert outcome is ProviderOutcome.PASS, detail
    assert "PASS=5 FAIL=0 SKIP=0" in detail
