# ---
# Header_Standard: "V1.4"
# Title: "Consumer Map Parity and Closure"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.Quality.Tests.ConsumerMapParity"
# FilePath: "os_organism/E3/quality/tests/test_consumer_map.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Proves the planner's own map-truth (E1) and plan-completeness (E2) checks with negative probes, the generator's edge rules, and the closure's fail-closed edges: a hole, an absent row and an unavailable map."
# DocID: "bl147-ap4-consumer-map-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityPlanner", "Gepetto.E3.QualityCatalog"]
# DependsOn: ["pip:pytest"]
# ---

"""BL-147 AP-4 WO-4-C, PL R3: the consumer map is generated and pinned.

Since BL-163 AP-5 the pin is the planner's: it regenerates the map when it loads
it and refuses a stale one (E1), and checks every plan it produces against the
map (E2). An import edge the committed map does not know refuses the plan that
introduced it, and the only way back is regenerating the map -- a CATALOG_CHANGE,
planned GLOBAL once. Unless the diff is confined to test modules' own edges
(BL-160 AP-3, F160-01): then the test module plans what it always planned.
"""

from __future__ import annotations

from tests.product_reference import reference

import json
import subprocess
from dataclasses import replace
from types import SimpleNamespace

import pytest

from os_devinfra.quality import (
    ChangeKind,
    ContractError,
    EvidenceCatalog,
    ReasonCode,
    plan_development,
)
from os_devinfra.quality import planner
from os_devinfra.quality.planner import (
    ConsumerMap,
    ConsumerMapDelta,
    _is_test_module,
    committed_consumer_map,
    consumer_closure,
    consumer_map_delta_between,
    plan_completeness_refusals,
    world_family_ids,
)
from os_devinfra.quality.consumer_map import (
    CONSUMER_MAP_RELATIVE,
    DECLARED_FIXTURE_PROVIDERS,
    ScanCache,
    build,
    freshness_refusals,
    is_test_module,
    render,
    scan,
)
from os_devinfra.quality.repository_policy import PRODUCT, product_catalog
from tests.quality.test_quality_planner import (
    changeset,
    execution_context,
    snapshot_entry,
)
from tests.catalog_support import offline_catalog

def _consumer_map():
    return reference().root / CONSUMER_MAP_RELATIVE



TOOL_CATALOG = "os_organism/EC/contracts/tool_catalog.py"
#: A root-world module the Assessment world executes.
ASSESSMENT_IMPORT = "os_organism/EC/file_service/adapters/http_adapter.py"


@pytest.fixture(scope="module")
def catalog() -> EvidenceCatalog:
    return offline_catalog(execution_context())


@pytest.fixture(scope="module")
def committed_text() -> str:
    return _consumer_map().read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def generated() -> dict:
    return build(reference().root, canonical_python=reference().python)


@pytest.fixture(scope="module")
def consumers() -> ConsumerMap:
    return committed_consumer_map(reference().root)


def plan_of(catalog, *paths, consumers=None, kind=ChangeKind.MODIFIED):
    return plan_development(
        changeset(catalog, *(snapshot_entry(path, kind=kind) for path in paths)),
        catalog, consumers=consumers,
         product_root=reference().root,
     )


def is_global(plan) -> bool:
    return any(batch.provider == "full_pytest" for batch in plan.batches)


class TestGenerator:

    def test_bare_sys_path_imports_are_edges(self, generated):
        """F-E: `import bounds` from a test beside the module is an edge now."""
        tests = generated["modules"]["os_organism/EC/file_service/bounds.py"]["tests"]
        assert "os_organism/EC/file_service/tests/test_file_ops.py" in tests
        production = generated["modules"]["os_organism/M2/identity/stores/session_store.py"]["production"]
        assert "os_organism/M2/identity/session_manager.py" in production

    def test_only_an_import_or_a_launch_names_a_module(self):
        """BL-182 AP-9: a string is an edge only where the code imports or launches it."""
        source = (
            '"""Docstring naming os_organism.A.doc."""\n'
            "import importlib\n"
            "import sys\n"
            "from unittest import mock\n"
            "# os_organism.A.comment\n"
            'MESSAGE = "run python -m os_organism.A.message"\n'
            'LOGGER = "os_organism.A.logger"\n'
            'SAME = __name__ == "os_organism.A.compared"\n'
            'importlib.import_module("os_organism.A.imported")\n'
            'ARGV = [sys.executable, "-m", "os_organism.A.launched"]\n'
            'CLI = "os_organism.A.cli"\n'
            'RUN = [sys.executable, "-m", CLI]\n'
            'pytest_plugins = ("os_organism.A.plugin",)\n'
            'mock.patch("os_organism.A.patched.attr")\n'
            "def test_it(monkeypatch):\n"
            '    monkeypatch.setattr("os_organism.A.monkeyed.attr", 1)\n'
            '    monkeypatch.setattr(sys, "os_organism.A.attribute_name", 1)\n'
        )
        assert sorted(scan("os_organism/B/tests/test_it.py", source)["literals"]) == [
            "os_organism.A.cli", "os_organism.A.imported", "os_organism.A.launched",
            "os_organism.A.monkeyed.attr", "os_organism.A.patched.attr", "os_organism.A.plugin",
        ]

    def test_declared_fixture_providers_are_providers(self, generated):
        """Design 3.4: the four persistence/MK holes came from this file."""
        row = generated["modules"]["os_organism/persistence/runner.py"]
        assert "os_organism/EC/file_service/test_support.py" in row["providers"]


class TestClosure:
    def test_an_injected_hole_is_global(self, catalog, consumers):
        """Fail-closed edge of the closure rule: a consumer no Family runs."""
        injected = replace(consumers, modules={
            **consumers.modules,
            TOOL_CATALOG: {**consumers.modules[TOOL_CATALOG],
                           "tests": ("os_organism/nowhere/test_ghost.py",)},
        })
        assert consumer_closure(catalog, injected, TOOL_CATALOG).hole
        plan = plan_of(catalog, TOOL_CATALOG, consumers=injected)
        assert is_global(plan)
        assert {r.code.value for r in plan.reasons} == {"SHARED_GLOBAL_SURFACE"}

    def test_an_unavailable_map_is_the_old_planner(self, catalog):
        """A drill universe mirrors no data: fallback surfaces stay GLOBAL."""
        assert is_global(plan_of(catalog, TOOL_CATALOG, consumers=ConsumerMap.unavailable()))

    def test_an_absent_row_is_not_guessed(self, catalog, consumers):
        pruned = replace(consumers, modules={
            k: v for k, v in consumers.modules.items() if k != TOOL_CATALOG
        })
        assert is_global(plan_of(catalog, TOOL_CATALOG, consumers=pruned))


class TestWorldReach:
    def test_a_hole_never_drops_the_world_reach(self, catalog, consumers):
        path = ASSESSMENT_IMPORT
        injected = replace(consumers, modules={
            **consumers.modules,
            path: {**consumers.modules[path], "tests": ("os_organism/nowhere/test_ghost.py",)},
        })
        closure = consumer_closure(catalog, injected, path)
        assert closure.hole and world_family_ids(catalog, "assessment") <= closure.reach


# --- BL-160 AP-3 (F160-01): a tests-only map diff is not a catalog edit --------

MAP = "os_organism/E3/quality/catalog_consumers.json"
TEST_MODULE = "os_organism/config/tests/test_loader.py"
TARGET = "os_organism/config/models.py"


def _edited(text: str, edit) -> bytes:
    value = json.loads(text)
    edit(value)
    return json.dumps(value).encode("utf-8")


def _add(items: list, path: str) -> None:
    items[:] = sorted({*items, path})


def plan_with(catalog, *paths, delta):
    return plan_development(
        changeset(catalog, *(snapshot_entry(path) for path in paths)),
        catalog, consumer_delta=delta,
         product_root=reference().root,
     )


def primary(plan) -> dict:
    return {reason.affected_surface: reason.code for reason in plan.reasons}


class TestTestsOnlyDiff:
    def test_planner_and_generator_agree_on_what_a_test_module_is(self, generated):
        providers = frozenset(generated["fixture_providers"])
        assert providers == frozenset(DECLARED_FIXTURE_PROVIDERS)
        paths = {*generated["modules"], *DECLARED_FIXTURE_PROVIDERS, "os_organism/E3/quality/node_test.py"}
        assert {p for p in paths if _is_test_module(p, providers)} == {
            p for p in paths if is_test_module(p)
        }

    def test_a_test_modules_edges_are_tests_only(self, committed_text):
        """The BL-160 AP-1 diff, replayed: a tests edge plus the same test
        module's third-party distribution entry, and a brand-new test file."""
        def edit(value):
            _add(value["modules"][TARGET]["tests"], TEST_MODULE)
            _add(value["worlds"]["root"]["distributions"]["pydantic"], TEST_MODULE)
            value["modules"]["os_organism/config/tests/test_new_probe.py"] = {
                "production": [], "providers": [], "tests": [],
            }
        delta = consumer_map_delta_between(committed_text.encode(), _edited(committed_text, edit))
        assert delta == ConsumerMapDelta(
            True, frozenset({TEST_MODULE, "os_organism/config/tests/test_new_probe.py"}),
        )

    @pytest.mark.parametrize("edit", [
        lambda value: _add(value["modules"][TARGET]["production"], "os_organism/nowhere/ghost.py"),
        lambda value: _add(value["modules"][TARGET]["providers"], "os_organism/nowhere/tests/ghost_support.py"),
        lambda value: _add(value["worlds"]["root"]["distributions"]["pydantic"], "os_organism/nowhere/ghost.py"),
        lambda value: value["modules"].pop(TARGET),
        lambda value: value["unowned_tests"].append("os_organism/nowhere/test_ghost.py"),
    ], ids=["production", "providers", "production-distribution", "removed-row", "unowned"])
    def test_anything_else_is_not(self, committed_text, edit):
        delta = consumer_map_delta_between(committed_text.encode(), _edited(committed_text, edit))
        assert delta == ConsumerMapDelta(False)

    @pytest.mark.parametrize("old,new", [(None, b"{}"), (b"{}", None), (b"{", b"{}"), (b"[]", b"[]")])
    def test_an_unreadable_side_is_not_tests_only(self, old, new):
        assert consumer_map_delta_between(old, new) == ConsumerMapDelta(False)

    def test_tests_only_plans_exactly_what_the_test_module_plans(self, catalog):
        """Red if the map diff broadens: same Families, no reason on the map."""
        alone = plan_with(catalog, TEST_MODULE, delta=None)
        both = plan_with(
            catalog, TEST_MODULE, MAP, delta=ConsumerMapDelta(True, frozenset({TEST_MODULE})),
        )
        assert not is_global(both)
        assert MAP not in primary(both)
        assert set(both.family_ids) == set(alone.family_ids)

    @pytest.mark.parametrize("delta", [
        None,
        ConsumerMapDelta(False),
        # tests-only, but the test module whose edge moved is not in the change set
        ConsumerMapDelta(True, frozenset({"os_organism/M2/tests/test_profiles.py"})),
    ], ids=["unmeasured", "production-or-providers", "test-module-absent"])
    def test_otherwise_the_map_stays_a_catalog_change(self, catalog, delta):
        """Red if a production/providers diff, or one not explained by the change
        set, ever stops sweeping (PL R3 unchanged)."""
        result = plan_with(catalog, TEST_MODULE, MAP, delta=delta)
        assert is_global(result)
        assert primary(result)[MAP] is ReasonCode.CATALOG_CHANGE


# --- BL-163 AP-5 (E1): the map is trusted only once it equals the tree ---------

def NO_WORLDS(world):
    """A fixture tree has no venvs: no distributions, no plugins."""
    return {}, set()


MODEL = "os_organism/core/model.py"


@pytest.fixture
def small_tree(tmp_path):
    """A product tree of four modules whose committed map is fresh."""
    root = tmp_path / "product"
    for path, text in {
        "os_organism/__init__.py": "",
        "os_organism/core/__init__.py": "",
        MODEL: "VALUE = 1\n",
        "os_organism/core/tests/test_model.py": "from os_organism.core.model import VALUE\n",
        "os_organism/E3/devtools/ownership_inventory.json": "{}",
    }.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8", newline="\n")
    subprocess.run(("git", "init", "-q", str(root)), check=True)
    target = root / CONSUMER_MAP_RELATIVE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(render(build(root, worlds=NO_WORLDS)).encode("utf-8"))
    return root


class TestMapFreshness:
    def test_a_fresh_map_is_trusted(self, small_tree):
        assert freshness_refusals(small_tree, worlds=NO_WORLDS) == []

    def test_a_stale_map_is_refused_naming_the_edges(self, small_tree):
        """Negative probe: a new consumer the committed map does not know."""
        (small_tree / "os_organism/core/tests/test_more.py").write_text(
            "import os_organism.core.model\n", encoding="utf-8", newline="\n")
        refusals = freshness_refusals(small_tree, worlds=NO_WORLDS)
        # The module and, as the interpreter runs them first, its packages.
        assert refusals == [
            "modules: os_organism/__init__.py lacks tests importer os_organism/core/tests/test_more.py",
            "modules: os_organism/core/__init__.py lacks tests importer os_organism/core/tests/test_more.py",
            f"modules: {MODEL} lacks tests importer os_organism/core/tests/test_more.py",
            "modules: os_organism/core/tests/test_more.py is tracked but not mapped",
        ]

    def test_a_map_with_crlf_line_endings_is_stale(self, small_tree):
        target = small_tree / CONSUMER_MAP_RELATIVE
        target.write_bytes(target.read_bytes().replace(b"\n", b"\r\n"))
        assert freshness_refusals(small_tree, worlds=NO_WORLDS) == [
            "the byte form differs (line endings or layout)",
        ]

    def test_scans_are_kept_by_content(self, small_tree, monkeypatch):
        """The cost of E1 is the parse; an unchanged file is never parsed twice."""
        from os_devinfra.quality import consumer_map
        assert freshness_refusals(small_tree, worlds=NO_WORLDS) == []
        parsed = []
        original = consumer_map.scan

        def counting(path, source):
            parsed.append(path)
            return original(path, source)

        monkeypatch.setattr(consumer_map, "scan", counting)
        assert freshness_refusals(small_tree, worlds=NO_WORLDS) == []
        assert parsed == []
        (small_tree / MODEL).write_text("VALUE = 2\n", encoding="utf-8", newline="\n")
        assert freshness_refusals(small_tree, worlds=NO_WORLDS) == []
        assert parsed == [MODEL]

    def test_a_cache_written_by_another_interpreter_is_not_read(self, small_tree):
        cache = ScanCache(small_tree / "cache.json")
        cache.scan(MODEL, "VALUE = 1\n")
        cache.save()
        assert ScanCache(small_tree / "cache.json").files
        value = json.loads((small_tree / "cache.json").read_text(encoding="utf-8"))
        (small_tree / "cache.json").write_text(json.dumps({**value, "python": "2.7"}), encoding="utf-8")
        assert ScanCache(small_tree / "cache.json").files == {}

    def test_the_planner_refuses_a_stale_map(self, small_tree, monkeypatch):
        monkeypatch.setattr(planner, "freshness_refusals", lambda root: [f"modules: {MODEL} lacks tests importer x"])
        committed_consumer_map.cache_clear()
        try:
            with pytest.raises(ContractError, match="CONSUMER_MAP_STALE") as refused:
                committed_consumer_map(small_tree)
        finally:
            committed_consumer_map.cache_clear()
        assert f"{MODEL} lacks tests importer x" in str(refused.value)


# --- BL-163 AP-5 (E2): every plan runs the map's consumers of what it changes --

WORKER_LOOP = "os_organism/EC/workerbee/worker_loop.py"
GHOST = "os_organism/nowhere/tests/test_ghost.py"


def _without(plan, drop):
    """The plan's batches minus every member `drop` names: a selection defect."""
    return SimpleNamespace(requested_gate=plan.requested_gate, lifecycle=plan.lifecycle,
        triggered_family_ids=plan.triggered_family_ids, family_ids=plan.family_ids, batches=tuple(
        SimpleNamespace(provider=batch.provider, deselected_selectors=batch.deselected_selectors,
                        members=tuple(member for member in batch.members if not drop(member)))
        for batch in plan.batches
    ))


def _runs(view, member, test):
    declaration = view.declaration(member.family_id, "member", member.member_id)
    return declaration.world == PRODUCT and any(
        test == (base := selector.partition("::")[0]) or test.startswith(base + "/")
        for selector in declaration.product_selectors
    )


def _sole_runner(catalog, consumers, plan, path):
    """A consumer of `path` that exactly one planned member runs, and that member."""
    view = product_catalog(catalog)
    for test in sorted(consumers.modules[path]["tests"]):
        runners = [member for batch in plan.batches for member in batch.members if _runs(view, member, test)]
        if len(runners) == 1:
            return test, runners[0]
    raise AssertionError(f"no consumer of {path} has a single runner")


class TestPlanCompleteness:
    @pytest.mark.parametrize("path", [
        TOOL_CATALOG, ASSESSMENT_IMPORT, WORKER_LOOP, "os_organism/E3/assessment/assessment_db.py",
    ])
    def test_real_plans_are_complete(self, catalog, consumers, path):
        """Positive: real plans, root and Assessment world, are accepted."""
        plan = plan_of(catalog, path, consumers=consumers)
        assert plan_completeness_refusals(plan, catalog, consumers, [path], product_root=reference().root) == []

    def test_a_removed_family_is_refused(self, catalog, consumers):
        plan = plan_of(catalog, TOOL_CATALOG, consumers=consumers)
        test, member = _sole_runner(catalog, consumers, plan, TOOL_CATALOG)
        damaged = _without(plan, lambda m: m.family_id == member.family_id)
        assert f"CONSUMER_NOT_RUN: {test} uses {TOOL_CATALOG}" in plan_completeness_refusals(
            damaged, catalog, consumers, [TOOL_CATALOG], product_root=reference().root)

    def test_a_removed_selector_is_refused(self, catalog, consumers):
        plan = plan_of(catalog, TOOL_CATALOG, consumers=consumers)
        test, member = _sole_runner(catalog, consumers, plan, TOOL_CATALOG)
        damaged = _without(plan, lambda m: m == member)
        assert f"CONSUMER_NOT_RUN: {test} uses {TOOL_CATALOG}" in plan_completeness_refusals(
            damaged, catalog, consumers, [TOOL_CATALOG], product_root=reference().root)

    def test_a_family_dropped_from_the_product_view_refuses_the_plan(self, catalog, consumers):
        """Negative probe at plan level: the catalog loses the Family that runs a
        foreign consumer; its tests stay product tests, so the plan is refused."""
        family = "ec_mainhost_lifecycle.process_lifecycle_authority"
        path = "os_organism/EC/bootstrap/facts.py"
        damaged = replace(catalog, repository_selectors=tuple(
            replace(d, product_selectors=()) if d.kind == "member" and d.family_id == family else d
            for d in catalog.repository_selectors))
        with pytest.raises(ContractError, match=(
                f"CONSUMER_NOT_RUN: os_organism/EC/mainhost_lifecycle/tests/test_guard.py uses {path}")):
            plan_of(damaged, path, consumers=consumers)

    def test_an_unmapped_new_consumer_refuses_the_plan(self, catalog, consumers):
        """A consumer no Family runs, of a surface an EXPLICIT Family bounds: the
        closure has a hole and keeps the bounded answer, so before E2 the plan
        stayed T1 and silently skipped it."""
        row = consumers.modules[WORKER_LOOP]
        injected = replace(consumers, modules={
            **consumers.modules, WORKER_LOOP: {**row, "tests": (*row["tests"], GHOST)},
        })
        with pytest.raises(ContractError, match=f"PLAN_INCOMPLETE:\n  CONSUMER_NOT_RUN: {GHOST} uses {WORKER_LOOP}"):
            plan_of(catalog, WORKER_LOOP, consumers=injected)

    def test_an_unbounded_foreign_importer_is_refused(self, catalog, consumers):
        plan = plan_of(catalog, WORKER_LOOP, consumers=consumers)
        row = consumers.modules[WORKER_LOOP]
        injected = replace(consumers, modules={
            **consumers.modules,
            WORKER_LOOP: {**row, "production": (*row["production"], "os_organism/nowhere/ghost.py")},
        })
        assert plan_completeness_refusals(plan, catalog, injected, [WORKER_LOOP], product_root=reference().root) == [
            f"IMPORTER_NOT_BOUNDED: os_organism/nowhere/ghost.py imports {WORKER_LOOP}",
        ]

    def test_a_world_that_executes_the_change_must_run(self, catalog, consumers):
        path = "os_organism/M2/flow/operation_router.py"
        assert path in consumers.executed["assessment"]
        plan = plan_of(catalog, path, consumers=consumers)
        damaged = SimpleNamespace(requested_gate=plan.requested_gate, lifecycle=plan.lifecycle,
            triggered_family_ids=plan.triggered_family_ids, family_ids=plan.family_ids, batches=tuple(
            batch for batch in plan.batches if batch.provider != "pytest_assessment"))
        assert f"WORLD_NOT_RUN: the assessment world executes {path}" in plan_completeness_refusals(
            damaged, catalog, consumers, [path], product_root=reference().root)

    def test_declared_unowned_consumers_are_no_gates(self, catalog, consumers):
        plan = plan_of(catalog, WORKER_LOOP, consumers=consumers)
        row = consumers.modules[WORKER_LOOP]
        injected = replace(consumers, unowned=consumers.unowned | {GHOST}, modules={
            **consumers.modules, WORKER_LOOP: {**row, "tests": (*row["tests"], GHOST)},
        })
        assert plan_completeness_refusals(plan, catalog, injected, [WORKER_LOOP], product_root=reference().root) == []
