"""Domain-based selection is the planner's default (BL-147 AP-4 WO-4-C).

Three groups, after the WO's MUST list. `TestRetainedGlobals`: every GLOBAL the
design keeps has a fixture that makes it fire. `TestBoundedRules`: every new
bounded rule, each beside the edge where it must still fail closed.
`TestPackageRule` / `TestDependencyDeltas`: a lock move resolves package ->
Family per world (PL R4, F-A). `TestExpectedShapes` protects the gate, required
evidence and world reach of the design's §7 scenarios.
"""

from __future__ import annotations
from os_devinfra.quality.repository_policy import product_catalog
from tests.catalog_fixture import fixture_catalog

from tests.product_reference import reference

import subprocess

import pytest

from os_devinfra.quality import (
    ChangeKind,
    ContractError,
    EvidenceCatalog,
    EvidenceCategory,
    EvidencePlan,
    GateLevel,
    ReasonCode,
    plan_development,
)
from os_devinfra.quality.planner import domain_family_ids, world_family_ids
from tests.quality.test_quality_planner import (
    changeset,
    execution_context,
    snapshot_entry,
)
from os_devinfra.quality.worlds import (
    DependencyDeltas,
    dependency_deltas_between,
)
from tests.catalog_support import offline_catalog

ROOT_LOCK = "uv.lock"
ROOT_PYPROJECT = "pyproject.toml"
WORLD_LOCK = "os_organism/E3/assessment/uv.lock"
WORLD_PYPROJECT = "os_organism/E3/assessment/pyproject.toml"
LOCK_FILE_FAMILIES = {
    "cross.world_lock_parity", "epoptis.dependency_reporting",
}


@pytest.fixture(scope="module")
def catalog() -> EvidenceCatalog:
    return offline_catalog(execution_context())


def plan(catalog, *paths, kind=ChangeKind.MODIFIED, deltas=None):
    return plan_development(
        changeset(catalog, *(snapshot_entry(path, kind=kind) for path in paths)),
        catalog, lock_deltas=deltas,
         product_root=reference().root,
     )


def is_global(result: EvidencePlan) -> bool:
    return any(batch.provider == "full_pytest" for batch in result.batches)


def primary(result: EvidencePlan) -> dict[str, ReasonCode]:
    return {reason.affected_surface: reason.code for reason in result.reasons}


def moved(*entries: tuple[str, str]) -> DependencyDeltas:
    return DependencyDeltas(tuple((path, package, "1.0", "1.1") for path, package in entries))


def with_family(catalog, **fields) -> EvidenceCatalog:
    base = catalog.family("dev.quality_gate_timing").to_dict()
    from os_devinfra.quality import EvidenceFamily
    return fixture_catalog(
        1, catalog.families + (EvidenceFamily.from_dict(base | fields),),
        catalog.provider_contexts, catalog.owner_boundaries,
        catalog.irrelevant_surfaces,
    )


# (path, kind, expected primary code). Each is a retained GLOBAL of the design's
# §1 table; each must still plan GLOBAL with Full-pytest substitution.
RETAINED = (
    # Unmeasured map diff (no `consumer_delta`): fail-closed. A measured
    # tests-only diff plans bounded -- BL-160 F160-01, `test_consumer_map.py`.
    ("os_organism/E3/quality/catalog_consumers.json", ChangeKind.MODIFIED, ReasonCode.CATALOG_CHANGE),
    # Synthetic: a module a candidate could add under the logical quality root.
    ("os_organism/E3/quality/brand_new_module.py", ChangeKind.ADDED, ReasonCode.SHARED_GLOBAL_SURFACE),
    ("os_organism/E3/quality/tests/conftest.py", ChangeKind.MODIFIED, ReasonCode.SHARED_GLOBAL_SURFACE),
    ("pytest.ini", ChangeKind.MODIFIED, ReasonCode.GLOBAL_TEST_INFRA_CHANGE),
    ("conftest.py", ChangeKind.MODIFIED, ReasonCode.GLOBAL_TEST_INFRA_CHANGE),
    (".gitignore", ChangeKind.MODIFIED, ReasonCode.GLOBAL_TEST_INFRA_CHANGE),
    (".gitattributes", ChangeKind.MODIFIED, ReasonCode.GLOBAL_TEST_INFRA_CHANGE),
    ("pyproject.toml", ChangeKind.MODIFIED, ReasonCode.GLOBAL_TEST_INFRA_CHANGE),
    # 4c: a conftest under the incomplete E3 owner.
    ("os_organism/Epoptis/dependency_reporting/live_tests/conftest.py", ChangeKind.MODIFIED, ReasonCode.GLOBAL_TEST_INFRA_CHANGE),
    # 8: no owner, no Family, no consumer -- unknown domain.
    ("os_organism/nowhere/unmapped_probe.txt", ChangeKind.MODIFIED, ReasonCode.UNMAPPED_CHANGED_PATH),
    # 7: under the incomplete E3 owner, and nothing consumes it.
    ("tools/scc_production.ignore", ChangeKind.MODIFIED, ReasonCode.INCOMPLETE_EDGE),
    # 9: structural file introduced under no owner.
    ("os_organism/nowhere/adapters/new_adapter.py", ChangeKind.ADDED, ReasonCode.STRUCTURAL_EXPANSION),
    # 8: the launchers' proposed `ec_bootstrap` declaration was not adopted --
    # an exact trigger breaks the bootstrap Family's prefix-only partition proof.
    ("os_organism/bin/gepetto.cmd", ChangeKind.MODIFIED, ReasonCode.UNMAPPED_CHANGED_PATH),
    ("os_organism/bin/gepetto-mcp.cmd", ChangeKind.MODIFIED, ReasonCode.UNMAPPED_CHANGED_PATH),
    (".gitleaks.toml", ChangeKind.MODIFIED, ReasonCode.UNMAPPED_CHANGED_PATH),
    ("os_organism/tests/__init__.py", ChangeKind.MODIFIED, ReasonCode.UNMAPPED_CHANGED_PATH),
    ("tools/check-gitattributes.py", ChangeKind.MODIFIED, ReasonCode.INCOMPLETE_EDGE),
    # 12 / F-A: a world lock without package resolution.
    (ROOT_LOCK, ChangeKind.MODIFIED, ReasonCode.UNMAPPED_CHANGED_PATH),
    (WORLD_LOCK, ChangeKind.MODIFIED, ReasonCode.UNMAPPED_CHANGED_PATH),
)


class TestRetainedGlobals:
    @pytest.mark.parametrize("path,kind,code", RETAINED, ids=[p for p, _, _ in RETAINED])
    def test_it_still_fires(self, catalog, path, kind, code):
        result = plan(catalog, path, kind=kind)
        assert is_global(result), path
        assert set(result.family_ids) == {family.id for family in product_catalog(catalog).families}
        assert primary(result)[path] is code

    def test_unknown_semantic_owner_still_sweeps(self, catalog):
        mystery = with_family(
            catalog, id="mystery.family", owner="Mystery",
            triggers=["os_organism/nowhere/mystery.py"], edge_quality="INCOMPLETE",
            fallback="OWNER:Mystery",
        )
        result = plan(mystery, "os_organism/nowhere/mystery.py")
        assert is_global(result)
        assert primary(result)["os_organism/nowhere/mystery.py"] is ReasonCode.UNKNOWN_SEMANTIC_OWNER

    def test_a_quality_tests_path_is_shared(self, catalog):
        """PL E40: under the logical quality root only the catalog has a class of
        its own; a test or fixture path is SHARED_GLOBAL_SURFACE with the ordinary
        rules' secondaries."""
        path='os_organism/E3/quality/tests/fixtures/unnamed_probe.json'
        result=plan(catalog,path)
        assert is_global(result)
        assert primary(result)[path] is ReasonCode.SHARED_GLOBAL_SURFACE
        assert [r.code for r in result.secondary_reasons] == [ReasonCode.UNMAPPED_CHANGED_PATH]
        assert 'dev.quality_engine_core' not in result.family_ids


class TestBoundedRules:
    def test_caddyfile_is_owned_by_its_two_readers(self, catalog):
        """BL-160 AP-3 (F160-02): retired from RETAINED. The Caddyfile plans its
        exact-trigger Families -- the bootstrap ENV placeholder contract and the
        UI revalidation header -- not GLOBAL."""
        path = "os_organism/EC/caddy/Caddyfile"
        result = plan(catalog, path)
        assert not is_global(result)
        assert path not in primary(result)
        assert {"ec_bootstrap.start_decision_core", "ec_ui.runtime"} <= set(result.family_ids)
        assert "node_test" in {batch.provider for batch in result.batches}

    def test_gate_timing_under_the_logical_root_is_shared(self, catalog):
        """PL E40: the module is the export's; its old logical path is a plain
        non-catalog quality path, never `dev.quality_gate_timing` evidence."""
        path='os_organism/E3/quality/gate_timing.py'
        result=plan(catalog,path)
        assert is_global(result)
        assert primary(result)[path] is ReasonCode.SHARED_GLOBAL_SURFACE
        assert [r.code for r in result.secondary_reasons] == [ReasonCode.UNMAPPED_CHANGED_PATH]
        assert 'dev.quality_gate_timing' not in result.family_ids

    def test_an_added_quality_module_is_shared(self, catalog):
        for path in ('os_organism/E3/quality/gate_timing.py','os_organism/E3/quality/zz_new_diagnostic.py'):
            result=plan(catalog,path,kind=ChangeKind.ADDED)
            assert is_global(result)
            assert primary(result)[path] is ReasonCode.SHARED_GLOBAL_SURFACE
            assert sorted(r.code.value for r in result.secondary_reasons) == [
                "STRUCTURAL_EXPANSION", "UNMAPPED_CHANGED_PATH"]
            assert 'dev.quality_gate_timing' not in result.family_ids

    def test_a_cross_fallback_surface_is_closure_bounded(self, catalog):
        """Design §1 #5 / §3: the consumers the fallback stood in for."""
        path = "os_organism/EC/file_service/adapters/mcp_adapter.py"
        result = plan(catalog, path)
        assert not is_global(result)
        assert result.requested_gate is GateLevel.T2
        assert primary(result)[path] is ReasonCode.INCOMPLETE_EDGE
        assert "cross.adapter_parity" in result.family_ids

    def test_a_complete_owners_package_marker_is_bounded_by_its_residual(self, catalog):
        """`E3/devtools/__init__.py` changes how every test under it imports, so its
        residual Family names it exactly: bounded T1, never GLOBAL."""
        path = "os_organism/E3/devtools/__init__.py"
        result = plan(catalog, path)
        assert not is_global(result) and result.requested_gate is GateLevel.T1
        assert "e3_devtools.residual_tests" in result.family_ids

    def test_a_structural_file_added_under_a_complete_owner_is_contained(self, catalog):
        """Design §1 #9: M2 is complete; nothing under its prefix is unowned."""
        path = "os_organism/M2/adapters/new_adapter.py"
        result = plan(catalog, path, kind=ChangeKind.ADDED)
        assert not is_global(result)
        assert primary(result)[path] is ReasonCode.INCOMPLETE_EDGE
        assert set(catalog.boundary("M2").blocking_family_ids) <= set(result.family_ids)

    def test_domain_global_selects_the_declared_domain_only(self, catalog):
        """PL R4: an incomplete path whose domain a Family declares widens to
        that domain (plus reach), never to every domain."""
        # Not an EOL-policy extension: a kind-of-file Family must not join the probe.
        path = "tools/zz_domain_probe.txt"
        probe = with_family(
            catalog, id="dev.domain_probe", triggers=[path],
            edge_quality="INCOMPLETE", fallback="OWNER:E3",
        )
        result = plan(probe, path)
        assert not is_global(result)
        assert result.requested_gate is GateLevel.T2
        devinfra = domain_family_ids(product_catalog(probe), EvidenceCategory.DEVINFRA)
        assert devinfra <= set(result.family_ids)
        assert not {
            f for f in result.family_ids
            if probe.family(f).evidence_category is EvidenceCategory.PRODUCT
        }

    def test_domain_global_edge_no_domain_is_full_global(self, catalog):
        """Fail-closed edge: same owner, no Family, nothing consumes it."""
        assert is_global(plan(catalog, "tools/zz_no_domain_probe.ps1"))

    def test_the_ui_favicon_is_irrelevant(self, catalog):
        """Design §1 #8: the UI favicon is decorative, no code reads it."""
        result = plan(catalog, "os_organism/EC/ui/assets/os.ico")
        assert not result.reasons and not is_global(result)


class TestPackageRule:
    """Design §5.3 as ruled by PL R4; one fixture per rule, and F-A."""

    def test_rule_1_pytest_itself_is_global(self, catalog):
        result = plan(catalog, ROOT_LOCK, deltas=moved((ROOT_LOCK, "pytest")))
        assert is_global(result)
        assert primary(result)["uv.lock#pytest"] is ReasonCode.GLOBAL_TEST_INFRA_CHANGE

    def test_rule_1_a_pytest_plugin_is_global(self, catalog):
        result = plan(catalog, ROOT_LOCK, deltas=moved((ROOT_LOCK, "pytest-xdist")))
        assert is_global(result)
        assert primary(result)["uv.lock#pytest-xdist"] is ReasonCode.GLOBAL_TEST_INFRA_CHANGE

    def test_rule_2_a_shared_package_is_bounded(self, catalog):
        result = plan(
            catalog, ROOT_LOCK, WORLD_LOCK,
            deltas=moved((ROOT_LOCK, "pydantic"), (WORLD_LOCK, "pydantic")),
        )
        assert not is_global(result)
        assert primary(result)["uv.lock#pydantic"] is ReasonCode.INCOMPLETE_EDGE
        assert LOCK_FILE_FAMILIES | world_family_ids(catalog, "assessment") <= set(result.family_ids)
        assert result.lock_deltas == (
            "os_organism/E3/assessment/uv.lock#pydantic=1.0->1.1", "uv.lock#pydantic=1.0->1.1",
        )

    def test_rule_2_an_assessment_only_package_stays_in_its_world(self, catalog):
        result = plan(catalog, WORLD_LOCK, deltas=moved((WORLD_LOCK, "inspect-ai")))
        assert not is_global(result)
        assert world_family_ids(catalog, "assessment") <= set(result.family_ids)
        assert not {
            f for f in result.family_ids
            if catalog.family(f).evidence_category is EvidenceCategory.PRODUCT
            and f not in LOCK_FILE_FAMILIES | world_family_ids(catalog, "assessment")
        }

    def test_r4_a_transitive_only_package_is_global(self, catalog):
        result = plan(catalog, ROOT_LOCK, deltas=moved((ROOT_LOCK, "pydantic-core")))
        assert is_global(result)
        assert primary(result)["uv.lock#pydantic-core"] is ReasonCode.UNMAPPED_CHANGED_PATH

    def test_rule_4_a_cli_tool_runs_its_periodic_checks(self,catalog):
        result=plan(catalog,ROOT_LOCK,deltas=moved((ROOT_LOCK,'ruff')))
        assert is_global(result)
        assert primary(result)['uv.lock#ruff'] is ReasonCode.UNMAPPED_CHANGED_PATH
        assert 'dev.dependency_surface_preflight' not in result.family_ids

    def test_rule_5_an_unknown_package_is_global(self, catalog):
        result = plan(catalog, ROOT_LOCK, deltas=moved((ROOT_LOCK, "zz-unknown-package")))
        assert is_global(result)
        assert primary(result)["uv.lock#zz-unknown-package"] is ReasonCode.UNMAPPED_CHANGED_PATH

    def test_f_a_a_root_lock_only_change_never_plans_fewer(self, catalog):
        """F-A: the resolved set is contained in the plan, and without the
        resolution the plan is GLOBAL."""
        resolved = plan(catalog, ROOT_LOCK, deltas=moved((ROOT_LOCK, "pydantic")))
        importer = plan(catalog, "os_organism/EC/file_service/adapters/http_adapter.py")
        assert set(importer.family_ids) <= set(resolved.family_ids)
        assert is_global(plan(catalog, ROOT_LOCK))

    def test_a_lock_with_no_moved_package_is_its_lock_file_families(self, catalog):
        result = plan(catalog, ROOT_LOCK, deltas=DependencyDeltas())
        assert set(result.family_ids) == LOCK_FILE_FAMILIES
        assert result.lock_deltas == ()


class TestSectionAwarePyproject:
    """Design §1 #4b."""

    def test_dependency_sections_only_resolve_packages(self, catalog):
        deltas = DependencyDeltas(
            ((ROOT_PYPROJECT, "psutil", "project.dependencies:psutil>=5", "project.dependencies:psutil>=6"),),
            ((ROOT_PYPROJECT, "project.dependencies"),),
        )
        result = plan(catalog, ROOT_PYPROJECT, deltas=deltas)
        assert not is_global(result)
        assert primary(result)["pyproject.toml#psutil"] is ReasonCode.INCOMPLETE_EDGE

    @pytest.mark.parametrize("section", ("tool.pytest.ini_options", "build-system", "tool.zz-unknown"))
    def test_a_gate_semantic_or_unknown_section_is_global(self, catalog, section):
        deltas = DependencyDeltas((), ((ROOT_PYPROJECT, section),))
        result = plan(catalog, ROOT_PYPROJECT, deltas=deltas)
        assert is_global(result)
        assert primary(result)[ROOT_PYPROJECT] is ReasonCode.GLOBAL_TEST_INFRA_CHANGE

    def test_a_periodic_check_section_runs_its_owner(self, catalog):
        deltas = DependencyDeltas((), ((ROOT_PYPROJECT, "tool.ruff"),))
        result = plan(catalog, ROOT_PYPROJECT, deltas=deltas)
        assert not is_global(result)
        assert result.family_ids==("cross.world_lock_parity",)


class TestDependencyDeltas:
    LOCK_OLD = b'version = 1\n[[package]]\nname = "pydantic"\nversion = "2.1"\n[[package]]\nname = "Six"\nversion = "1.0"\n'
    LOCK_NEW = b'version = 1\n[[package]]\nname = "pydantic"\nversion = "2.2"\n[[package]]\nname = "six"\nversion = "1.0"\n[[package]]\nname = "idna"\nversion = "3"\n'

    def test_a_lock_diff_names_each_moved_package(self):
        deltas = dependency_deltas_between({ROOT_LOCK: (self.LOCK_OLD, self.LOCK_NEW)})
        assert deltas.moved(ROOT_LOCK) == {"idna": (None, "3"), "pydantic": ("2.1", "2.2")}

    def test_a_pyproject_diff_names_sections_and_requirements(self):
        old = b'[project]\nname="x"\ndependencies=["psutil>=5"]\n[tool.ruff]\nline-length=100\n'
        new = b'[project]\nname="x"\ndependencies=["psutil>=6"]\n[tool.ruff]\nline-length=120\n'
        deltas = dependency_deltas_between({ROOT_PYPROJECT: (old, new)})
        assert deltas.changed_sections(ROOT_PYPROJECT) == {"project.dependencies", "tool.ruff"}
        assert set(deltas.moved(ROOT_PYPROJECT)) == {"psutil"}

    @pytest.mark.parametrize("entry", (
        ("setup.cfg", "x", "1", "2"),
        (ROOT_LOCK, "Not_Normal", "1", "2"),
        (ROOT_LOCK, "same", "1", "1"),
    ))
    def test_a_malformed_delta_is_refused(self, entry):
        with pytest.raises(ContractError):
            DependencyDeltas((entry,))

    def test_a_non_dependency_file_is_refused(self):
        with pytest.raises(ContractError):
            dependency_deltas_between({"setup.cfg": (b"", b"x")})


class TestLockDeltasPlanField:
    def test_absent_when_empty_and_digest_bearing_when_present(self, catalog):
        bare = plan(catalog, ROOT_LOCK, deltas=DependencyDeltas())
        assert "lock_deltas" not in bare.to_dict()
        carried = plan(catalog, ROOT_LOCK, deltas=moved((ROOT_LOCK, "psutil")))
        assert carried.to_dict()["lock_deltas"] == ["uv.lock#psutil=1.0->1.1"]
        assert EvidencePlan.from_dict(carried.to_dict()) == carried
        forged = carried.to_dict() | {"lock_deltas": ["uv.lock#psutil=1.0->9"]}
        with pytest.raises(ContractError):
            EvidencePlan.from_dict(forged)

    def test_an_explicit_empty_field_is_refused(self, catalog):
        value = plan(catalog, ROOT_LOCK, deltas=DependencyDeltas()).to_dict() | {"lock_deltas": []}
        with pytest.raises(ContractError, match="present only when non-empty"):
            EvidencePlan.from_dict(value)


def _bl159_paths() -> tuple[str, ...]:
    # BL-205: d9202742 predates the os_organism layout; its paths are planned in
    # the current one (a pure prefix rename, D-15).
    return tuple(path.replace("Gepetto/", "os_organism/", 1) if path.startswith("Gepetto/") else path
                 for path in subprocess.run(
        ("git", "-C", str(reference().root), "diff", "--name-only", "d9202742^1", "d9202742"),
        capture_output=True, text=True, check=True,
    ).stdout.split())


class TestExpectedShapes:
    """Design §7 scenarios preserve gate, required evidence and world reach."""

    def test_bl159(self, catalog):
        paths = _bl159_paths()
        assert len(paths) == 13
        result = plan(catalog, *paths)
        assert not is_global(result) and result.requested_gate is GateLevel.T2
        # File operations still reach the action executor and capability gate.
        assert "s1.file_action_executor" in result.family_ids
        assert "m2.capability_gate" in result.family_ids
        # S1 containment also carries the E3 Observer Control peer.
        assert "epoptis.observer_control" in result.family_ids

    def test_f150_02(self, catalog):
        result = plan(
            catalog, "os_organism/EC/file_service/adapters/mcp_adapter.py",
            "os_organism/EC/file_service/tests/test_mcp_manifest_pilot.py",
        )
        assert not is_global(result) and result.requested_gate is GateLevel.T2
        assert not any(b.provider == "pytest_elevated" for b in result.batches)
        assert "e3.comms_harness_capture" not in result.family_ids
        assert {"m2.component_journey","m2.worker_policy_actions"}&set(result.family_ids)
        assert "s1.file_action_executor" in result.family_ids
        # S1 containment also carries the E3 Observer Control peer.
        assert "epoptis.observer_control" in result.family_ids

    def test_dev_lanes_core_is_unchanged(self,catalog):
        from os_devinfra.quality.repository_policy import SELF_TEST_FAMILY_IDS
        result=plan(catalog,'tools/dev-lanes.core.ps1')
        assert result.requested_gate is GateLevel.T2 and is_global(result)
        assert not set(result.family_ids)&set(SELF_TEST_FAMILY_IDS)

    def test_assessment_lock_bump(self, catalog):
        result = plan(catalog, WORLD_LOCK, deltas=moved((WORLD_LOCK, "inspect-ai")))
        assert not is_global(result)
        assert world_family_ids(catalog, "assessment") <= set(result.family_ids)

    def test_shared_package_bump(self, catalog):
        result = plan(
            catalog, ROOT_LOCK, WORLD_LOCK,
            deltas=moved((ROOT_LOCK, "pydantic"), (WORLD_LOCK, "pydantic")),
        )
        assert not is_global(result)
        # Shared dependency reach retains action and capability evidence.
        assert "s1.file_action_executor" in result.family_ids
        assert "m2.capability_gate" in result.family_ids
        # S1 containment also carries the E3 Observer Control peer.
        assert "epoptis.observer_control" in result.family_ids


class TestTransitiveMovesThroughAMovedParent:
    """PL R2 (WO-4-D): a transitive-only move resolves through its DIRECT
    dependent when that dependent moved in the same lock diff; otherwise GLOBAL."""

    def test_the_lock_diff_records_the_moved_parent(self):
        old = (b'version = 1\n[[package]]\nname = "pydantic"\nversion = "2.1"\n'
               b'dependencies = [{ name = "pydantic-core" }]\n'
               b'[[package]]\nname = "pydantic-core"\nversion = "2.0"\n')
        new = old.replace(b'"2.1"', b'"2.2"').replace(b'"2.0"', b'"2.9"')
        deltas = dependency_deltas_between({ROOT_LOCK: (old, new)})
        assert deltas.moved_parents(ROOT_LOCK, "pydantic-core") == ("pydantic",)
        assert deltas.moved_parents(ROOT_LOCK, "pydantic") == ()

    def test_pydantic_with_pydantic_core_is_bounded(self, catalog):
        deltas = DependencyDeltas(
            ((ROOT_LOCK, "pydantic", "2.1", "2.2"), (ROOT_LOCK, "pydantic-core", "2.0", "2.9")),
            (), ((ROOT_LOCK, "pydantic-core", "pydantic"),),
        )
        result = plan(catalog, ROOT_LOCK, deltas=deltas)
        assert not is_global(result)
        assert primary(result)["uv.lock#pydantic-core"] is ReasonCode.INCOMPLETE_EDGE
        alone = plan(catalog, ROOT_LOCK, deltas=moved((ROOT_LOCK, "pydantic")))
        assert set(result.family_ids) == set(alone.family_ids)

    def test_pydantic_core_alone_is_global(self, catalog):
        result = plan(catalog, ROOT_LOCK, deltas=moved((ROOT_LOCK, "pydantic-core")))
        assert is_global(result)
        assert primary(result)["uv.lock#pydantic-core"] is ReasonCode.UNMAPPED_CHANGED_PATH

    def test_a_moved_parent_nothing_imports_does_not_resolve(self, catalog):
        deltas = DependencyDeltas(
            ((ROOT_LOCK, "zz-parent", "1", "2"), (ROOT_LOCK, "zz-child", "1", "2")),
            (), ((ROOT_LOCK, "zz-child", "zz-parent"),),
        )
        assert is_global(plan(catalog, ROOT_LOCK, deltas=deltas))

    def test_parents_must_both_have_moved(self):
        with pytest.raises(ContractError):
            DependencyDeltas(((ROOT_LOCK, "a", "1", "2"),), (), ((ROOT_LOCK, "a", "b"),))


class TestEveryProductionCallerPassesDeltas:
    """PL R1 (WO-4-D): the development entry point and T3 planning compute the
    world deltas themselves; a caller that cannot passes None -> GLOBAL."""

    @pytest.fixture(autouse=True)
    def _borrowed_map(self, monkeypatch):
        """The fixture repository borrows the reference product's map for a tree
        of one lock file; E1 rightly refuses that map, so it is not asked here."""
        from os_devinfra.quality import planner
        monkeypatch.setattr(planner, "freshness_refusals", lambda root: [])
        planner.committed_consumer_map.cache_clear()
        yield
        planner.committed_consumer_map.cache_clear()

    def _repo(self, tmp_path):
        def git(*args):
            subprocess.run(("git", "-C", str(tmp_path), *args), check=True, capture_output=True)

        git("init", "-q", "-b", "master")
        lock = tmp_path / ROOT_LOCK
        lock.write_bytes(
            b'version = 1\n[[package]]\nname = "pydantic"\nversion = "2.1"\n'
        )
        from os_devinfra.quality.planner import consumer_map_path
        candidate_map = consumer_map_path(tmp_path)
        candidate_map.parent.mkdir(parents=True, exist_ok=True)
        candidate_map.write_bytes(consumer_map_path(reference().root).read_bytes())
        git("add", ROOT_LOCK, "os_organism/E3/quality/catalog_consumers.json")
        git("-c", "user.email=ex@example.invalid", "-c", "user.name=ex", "commit", "-q", "-m", "base")
        lock.write_bytes(lock.read_bytes().replace(b'"2.1"', b'"2.2"'))
        return tmp_path

    def test_the_development_entry_point_carries_the_deltas(self, catalog, tmp_path):
        from os_devinfra.quality.planner import plan_worktree
        from os_devinfra.quality.worlds import dependency_deltas

        root = self._repo(tmp_path)
        result = plan_worktree(root, catalog)
        assert result.lock_deltas == ("uv.lock#pydantic=2.1->2.2",)
        assert not is_global(result)
        # The worktree side of the same diff: back at the committed bytes, nothing moved.
        lock = root / ROOT_LOCK
        lock.write_bytes(lock.read_bytes().replace(b'"2.2"', b'"2.1"'))
        assert dependency_deltas(root) == DependencyDeltas()

    def test_uncomputable_deltas_plan_global(self, catalog, tmp_path, monkeypatch):
        from os_devinfra.quality import worlds
        from os_devinfra.quality.planner import plan_worktree

        def broken(root, *, base="HEAD"):
            raise OSError("no git")

        monkeypatch.setattr(worlds, "dependency_deltas", broken)
        assert worlds.production_dependency_deltas(tmp_path) is None
        result = plan_worktree(self._repo(tmp_path), catalog)
        assert is_global(result)
        assert primary(result)[ROOT_LOCK] is ReasonCode.UNMAPPED_CHANGED_PATH

    def test_t3_planning_passes_and_records_the_deltas(self, catalog):
        import inspect

        from os_devinfra.quality import integration
        from tests.quality.test_quality_planner import changeset as cs

        source = inspect.getsource(integration._cli)
        assert "lock_deltas=production_dependency_deltas(root)" in source
        assert "product_root=root" in source
        plan_t3 = integration.plan_integration(
            cs(catalog, snapshot_entry(ROOT_LOCK)), catalog, "a" * 64,
            lock_deltas=moved((ROOT_LOCK, "pydantic")), product_root=reference().root,
        )
        assert plan_t3.lock_deltas == ("uv.lock#pydantic=1.0->1.1",)
        assert not any(b.provider == "full_pytest" for b in plan_t3.batches)
        unresolved = integration.plan_integration(
            cs(catalog, snapshot_entry(ROOT_LOCK)), catalog, "a" * 64,
        )
        assert any(b.provider == "full_pytest" for b in unresolved.batches)


# --- BL-206 AP-B5 (AC16): a dependency change confined to a non-root world ----

#: The F167-04 change set (Lane 2 518debb9..8bd43eb2): the Assessment world's
#: dependency files plus the code and tests that moved with them.
F167_04_PATHS = (
    "os_organism/E3/assessment/FACT_SHEET.md",
    "os_organism/E3/assessment/inspect_adapter.py",
    "os_organism/E3/assessment/inventory.py",
    "os_organism/E3/assessment/oracle_runtime.py",
    WORLD_PYPROJECT,
    "os_organism/E3/assessment/tests/test_method_v2_private.py",
    "os_organism/E3/assessment/tests/test_oracle_runtime.py",
    WORLD_LOCK,
)
#: What it plans when confined: the world's Families, its two contract Families,
#: and the Families the moved code paths select on their own.
F167_04_CONFINED = {
    "assessment.contracts", "assessment.evaluation_pipeline",
    "ec_registry.instance_lifecycle_authority", "cross.world_lock_parity",
    "epoptis.dependency_reporting", "config.direct_env_registration",
    "e3_devtools.repository_hygiene",
}
#: hypothesis: a plugin of the Assessment world only; ifbench: nothing imports
#: it; inspect-ai: imported (the bounded rule, unchanged).
F167_04_MOVES = ("hypothesis", "ifbench", "inspect-ai")


def _root_inventory() -> frozenset[str]:
    from os_devinfra.quality.worlds import root_package_inventory
    inventory = root_package_inventory((reference().root / ROOT_LOCK).read_bytes())
    assert inventory is not None and not inventory & set(F167_04_MOVES)
    return inventory


def _f167_deltas(*extra, root_packages=None) -> DependencyDeltas:
    moves = [(file, package) for package in F167_04_MOVES for file in (WORLD_PYPROJECT, WORLD_LOCK)]
    return DependencyDeltas(
        tuple((file, package, "1.0", "1.1") for file, package in (*moves, *extra)),
        ((WORLD_PYPROJECT, "project.dependencies"),),
        root_packages=root_packages,
    )


def _without_member_root(catalog) -> EvidenceCatalog:
    """The catalog whose world member selects only the world's tests, not its whole root."""
    from os_devinfra.quality import EvidenceFamily
    root = "pytest-assessment:os_organism/E3/assessment"
    families = []
    for family in catalog.families:
        data = family.to_dict()
        if family.id == "assessment.evaluation_pipeline":
            data["members"] = [
                member | {"id": root + "/tests"} if member["id"] == root else member
                for member in data["members"]
            ]
        families.append(EvidenceFamily.from_dict(data))
    return fixture_catalog(1, tuple(families), catalog.provider_contexts, catalog.owner_boundaries,
                           catalog.irrelevant_surfaces)


def _with_partial_root_selectors(catalog) -> EvidenceCatalog:
    """B5-07: the world member keeps an id naming the whole world root, but its
    declared selectors cover only part of it (a dynamic member's id is the common
    physical prefix of partial selectors, `proof_slots._physical`)."""
    from dataclasses import replace

    root = "pytest-assessment:os_organism/E3/assessment"
    partial = ("os_organism/E3/assessment/tests",)
    declarations = tuple(
        replace(item, product_selectors=partial)
        if item.key == ("assessment.evaluation_pipeline", "member", root) else item
        for item in catalog.repository_selectors
    )
    assert declarations != catalog.repository_selectors
    return replace(catalog, repository_selectors=declarations)


def _with_root_import(consumers):
    from dataclasses import replace
    modules = dict(consumers.modules)
    target = "os_organism/E3/assessment/contracts.py"
    row = modules.get(target, {"production": (), "providers": (), "tests": ()})
    modules[target] = row | {"production": (*row["production"], "os_organism/EC/registry/generator/core.py")}
    return replace(consumers, modules=modules)


# Each variant breaks exactly one clause of the confinement predicate (MUST 2).
# (paths added, extra moves, root inventory edit, catalog edit, consumer edit)
CONFINEMENT_BREAKS = {
    "2a-world-python-version": (("os_organism/E3/assessment/.python-version",), (), None, None, None),
    "2a-device-lock": (("os_organism/EC/device_agents/uv.lock",), (), None, None, None),
    "2b-inventory-missing": ((), (), "missing", None, None),
    "2b-shared-package-moved": ((), ((WORLD_LOCK, "pydantic"),), None, None, None),
    "2c-runner-moved": ((), ((WORLD_LOCK, "pytest"),), {"pytest"}, None, None),
    "2c-root-plugin-moved": ((), ((WORLD_LOCK, "pytest-xdist"),), {"pytest-xdist"}, None, None),
    "2d-world-root-not-gate-bound": ((), (), None, _without_member_root, None),
    "2d-member-id-root-partial-selectors": ((), (), None, _with_partial_root_selectors, None),
    "2e-map-not-verified-fresh": ((), (), None, None, "stale"),
    "2e-root-world-imports-into-world": ((), (), None, None, _with_root_import),
}


#: What a DEVELOPMENT plan bounded to the Assessment world shows (B5-05).
BOUNDED_NOTE = ("assessment dependency change bounded to the assessment world: every package surface of it "
                "is INCOMPLETE_EDGE; the plan does not record whether the confined rule (AC16) or the "
                "imported-package rule bounded each one")


class TestWorldConfinedDependencies:
    """AC16: plan the world, not GLOBAL, only when confinement is proven."""

    def _plan(self, catalog, paths=F167_04_PATHS, deltas=None, consumers=None, notes=None):
        return plan_development(
            changeset(catalog, *(snapshot_entry(path) for path in paths)),
            catalog, lock_deltas=deltas, consumers=consumers, product_root=reference().root, notes=notes,
        )

    def test_the_f167_04_shape_plans_the_world_through_plan_worktree(self, catalog, tmp_path, monkeypatch):
        """Production entry point: the root inventory comes from the unchanged root lock.

        The fixture tree borrows the reference map, which E1 rightly refuses for it,
        so E1 is not asked (as `TestEveryProductionCallerPassesDeltas`)."""
        from os_devinfra.quality import planner
        from os_devinfra.quality.planner import (
            committed_consumer_map,
            consumer_map_path,
            plan_worktree,
            world_dependency_plan_notes,
        )
        from os_devinfra.quality.worlds import production_dependency_deltas

        def git(*args):
            subprocess.run(("git", "-C", str(tmp_path), *args), check=True, capture_output=True)

        def lock(version):
            return "version = 1\n" + "".join(
                f'[[package]]\nname = "{name}"\nversion = "{version}"\n' for name in F167_04_MOVES
            )

        def project(version):
            pins = ", ".join(f'"{name}>={version}"' for name in F167_04_MOVES)
            return f'[project]\nname = "os-assessment"\nversion = "0.0.0"\ndependencies = [{pins}]\n'

        monkeypatch.setattr(planner, "freshness_refusals", lambda root: [])
        planner.committed_consumer_map.cache_clear()
        git("init", "-q", "-b", "master")
        (tmp_path / ROOT_LOCK).write_bytes((reference().root / ROOT_LOCK).read_bytes())
        consumer_map_path(tmp_path).parent.mkdir(parents=True)
        consumer_map_path(tmp_path).write_bytes(consumer_map_path(reference().root).read_bytes())
        for path in F167_04_PATHS:
            (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / path).write_text(
                lock("1.0") if path == WORLD_LOCK else project("1.0") if path == WORLD_PYPROJECT else "base\n",
                encoding="utf-8", newline="\n",
            )
        git("add", "-A")
        git("-c", "user.email=ex@example.invalid", "-c", "user.name=ex", "commit", "-q", "-m", "base")
        for path in F167_04_PATHS:
            (tmp_path / path).write_text(
                lock("1.1") if path == WORLD_LOCK else project("1.1") if path == WORLD_PYPROJECT else "tip\n",
                encoding="utf-8", newline="\n",
            )

        planned_notes: list[str] = []
        result = plan_worktree(tmp_path, catalog, notes=planned_notes)
        assert planned_notes == [BOUNDED_NOTE]
        assert result.requested_gate is GateLevel.T2
        assert set(result.family_ids) == F167_04_CONFINED
        assert {batch.provider for batch in result.batches} <= {"pytest", "pytest_assessment"}
        assert {reason.code for reason in result.reasons} == {ReasonCode.INCOMPLETE_EDGE}
        deltas = production_dependency_deltas(tmp_path)
        assert deltas.root_packages and ROOT_LOCK not in {entry[0] for entry in deltas.packages}
        assert committed_consumer_map(tmp_path).fresh
        assert world_dependency_plan_notes(result) == (BOUNDED_NOTE,)

    @pytest.mark.parametrize("variant", sorted(CONFINEMENT_BREAKS))
    def test_a_clause_that_fails_keeps_global(self, catalog, variant):
        from dataclasses import replace

        from os_devinfra.quality.planner import (
            committed_consumer_map,
            world_dependency_plan_notes,
        )
        from os_devinfra.quality.qualification import qualify_development

        paths, extra, inventory_edit, catalog_edit, consumer_edit = CONFINEMENT_BREAKS[variant]
        inventory = _root_inventory()
        root_packages = (None if inventory_edit == "missing"
                         else inventory - inventory_edit if inventory_edit else inventory)
        deltas = _f167_deltas(*extra, root_packages=root_packages)
        consumers = committed_consumer_map(reference().root)
        if consumer_edit == "stale":
            consumers = replace(consumers, fresh=False)
        elif consumer_edit is not None:
            consumers = consumer_edit(consumers)
        planned = catalog_edit(catalog) if catalog_edit else catalog
        all_paths = (*F167_04_PATHS, *paths)

        planned_notes: list[str] = []
        result = self._plan(planned, all_paths, deltas, consumers, notes=planned_notes)
        assert is_global(result)
        # Where the plan is made (PL E38), the clause is named from its own inputs.
        (made,) = planned_notes
        assert made.startswith("assessment dependency change not confined") and f"; {variant[:2]}:" in made
        assert primary(result)[f"{WORLD_LOCK}#hypothesis"] is ReasonCode.GLOBAL_TEST_INFRA_CHANGE
        assert primary(result)[f"{WORLD_LOCK}#ifbench"] is ReasonCode.UNMAPPED_CHANGED_PATH
        # The batch reads the plan alone: not confined, the clause not recorded.
        (batch_note,) = world_dependency_plan_notes(result)
        assert batch_note.startswith("assessment dependency change not confined")
        assert batch_note.endswith("; the plan does not record which clause failed")
        # Qualification states the clause, from the inputs it selected from.
        qualified = qualify_development(
            changeset(planned, *(snapshot_entry(p) for p in all_paths)), planned,
            product_root=reference().root, consumers=consumers, lock_deltas=deltas,
        )
        (note,) = [n for n in qualified.notes if n.startswith("assessment dependency")]
        assert note.startswith("assessment dependency change not confined")
        assert f"; {variant[:2]}:" in note

    def test_a_bounded_note_never_claims_the_rule(self, catalog):
        """B5-05: only imported packages moved (rule 2), or the plan is GLOBAL
        through another surface: the note never says the confined rule applied."""
        from os_devinfra.quality.planner import world_dependency_plan_notes

        inventory = _root_inventory()
        imported = DependencyDeltas(
            tuple((file, "inspect-ai", "1.0", "1.1") for file in (WORLD_PYPROJECT, WORLD_LOCK)),
            ((WORLD_PYPROJECT, "project.dependencies"),), root_packages=inventory,
        )
        only_imported = self._plan(catalog, (WORLD_PYPROJECT, WORLD_LOCK), imported)
        assert not is_global(only_imported)
        assert world_dependency_plan_notes(only_imported) == (BOUNDED_NOTE,)
        elsewhere = self._plan(catalog, (*F167_04_PATHS, "os_organism/nowhere/unmapped_probe.txt"),
                               _f167_deltas(root_packages=inventory))
        assert is_global(elsewhere)
        assert primary(elsewhere)[f"{WORLD_LOCK}#hypothesis"] is ReasonCode.INCOMPLETE_EDGE
        assert world_dependency_plan_notes(elsewhere) == (
            "assessment dependency change: every package surface of it is bounded, and the plan is GLOBAL "
            "through other surfaces, so the confined rule (AC16) decides nothing here",
        )

    def test_a_failing_note_leaves_the_plan_unchanged(self, catalog, monkeypatch):
        """PL E38 with B5-06/B5-08: asking for the note never changes what the
        selection receives -- `consumers` stays None when the caller gave none --
        and the note's own map read, or the note, failing is one bounded line."""
        from os_devinfra.quality import planner

        received = []
        real_plan, real_map = planner._plan_architecture, planner.committed_consumer_map
        real_notes = planner.world_dependency_plan_notes
        planned = {"done": False}

        def spy(*args, **kwargs):
            received.append((args, kwargs))
            plan = real_plan(*args, **kwargs)
            planned["done"] = True
            return plan

        def map_failing_after_the_plan(root):
            if planned["done"]:
                raise OSError("map unreadable\nsecond line")
            return real_map(root)

        monkeypatch.setattr(planner, "_plan_architecture", spy)
        deltas = _f167_deltas(root_packages=_root_inventory())
        bare = self._plan(catalog, deltas=deltas)
        working: list[str] = []
        assert self._plan(catalog, deltas=deltas, notes=working) == bare
        assert working == [BOUNDED_NOTE]
        # B5-08: the selection receives exactly the caller's arguments.
        assert received[1] == received[0] and received[0][1]["consumers"] is None

        def fail(*_args):
            raise RuntimeError("note defect\nsecond line")

        monkeypatch.setattr(planner, "world_dependency_plan_notes", fail)
        failing: list[str] = []
        assert self._plan(catalog, deltas=deltas, notes=failing) == bare
        assert failing == ["AC16 world dependency note unavailable: RuntimeError: note defect"]

        monkeypatch.setattr(planner, "world_dependency_plan_notes", real_notes)
        monkeypatch.setattr(planner, "committed_consumer_map", map_failing_after_the_plan)
        planned["done"] = False
        unreadable: list[str] = []
        assert self._plan(catalog, deltas=deltas, notes=unreadable) == bare
        assert unreadable == ["AC16 world dependency note unavailable: OSError: map unreadable"]

        assert len(received) == 4 and all(item == received[0] for item in received)

    def test_a_failing_note_leaves_qualification_unchanged(self, catalog, monkeypatch):
        """B5-06: any failure of the AC16 note is one bounded line; the selection
        and every other note are what they are without it."""
        from os_devinfra.quality import planner
        from os_devinfra.quality.qualification import qualify_development

        def qualify():
            return qualify_development(
                changeset(catalog, *(snapshot_entry(p) for p in F167_04_PATHS)), catalog,
                product_root=reference().root,
                lock_deltas=_f167_deltas(root_packages=_root_inventory()),
            )

        working = qualify()
        assert working.notes[-1] == BOUNDED_NOTE

        def fail(*_args):
            raise RuntimeError("note defect\nsecond line")

        monkeypatch.setattr(planner, "world_dependency_plan_notes", fail)
        failing = qualify()
        monkeypatch.setattr(planner, "world_dependency_plan_notes", lambda *_args: ())
        absent = qualify()
        assert failing.selection == working.selection == absent.selection
        assert failing.notes == (*absent.notes, "AC16 world dependency note unavailable: RuntimeError: note defect")
        assert working.notes == (*absent.notes, BOUNDED_NOTE)

    def test_a_missing_or_uncertain_root_inventory_is_none(self):
        from os_devinfra.quality.worlds import root_package_inventory

        assert root_package_inventory(b'[[package]]\nname = "Py_Dantic"\n') == frozenset({"py-dantic"})
        for data in (None, b"not [[[ toml", b"version = 1\n", b'[[package]]\nversion = "1"\n',
                     b'[[package]]\nname = "a"\n[[package]]\nname = "A"\n'):
            assert root_package_inventory(data) is None

    def test_t3_selection_ignores_confinement(self, catalog):
        from os_devinfra.quality import integration
        from os_devinfra.quality.qualification import _Selection

        def select(root_packages):
            return _Selection._arguments(integration._select_integration(
                changeset(catalog, *(snapshot_entry(path) for path in F167_04_PATHS)), catalog, "a" * 64,
                policy=integration.IntegrationPolicy.REQUIRE_FULL_PYTEST,
                lock_deltas=_f167_deltas(root_packages=root_packages), product_root=reference().root,
            ))

        confined, unconfined = select(_root_inventory()), select(None)
        assert confined == unconfined
        assert any(batch.provider == "full_pytest" for batch in confined["batches"])
