"""BL-147 AP-1b: a batch declares its interpreter world, and nothing else can.

A world is a provider (`worlds.py`). These tests pin the three places that make
that true -- the catalog derives the world context from the root one, the
executor measures the world interpreter and refuses any other, and the planner
keeps an Assessment-only change bounded -- plus the isolation fact the split
exists for: nothing outside the Assessment tree imports it. The converse half,
run under the Assessment interpreter, is `E3/assessment/tests/test_world_isolation.py`.
"""

from __future__ import annotations
from tests.catalog_fixture import fixture_catalog

from tests.product_reference import reference

from tests.catalog_fixture import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from gepetto_devinfra.quality import (
    ChangeKind,
    ChangeSet,
    ContractError,
    EvidenceCatalog,
    EvidenceMember,
    ExecutionContext,
    GateLevel,
    MemberDerivation,
    MemberRole,
    PrivilegeLevel,
    SnapshotArea,
    SnapshotEntry,
    digest_content,
    execute_plan_batch,
    plan_development,
    representative_catalog,
)
from gepetto_devinfra.quality import execution as execution_module
from gepetto_devinfra.quality.worlds import DependencyDeltas
from gepetto_devinfra.quality.worlds import (
    ASSESSMENT_PYTEST_PROVIDER,
    WORLD_ROOTS,
    pytest_provider_for,
    world_interpreter,
    world_interpreter_identity,
)

REPO_ROOT = reference().root
ROOT_PYTHON = str(reference().python)
WORLD_PYTHON = str(reference().python.parents[2] / "Gepetto/E3/assessment/.venv/Scripts/python.exe")


def context() -> ExecutionContext:
    return ExecutionContext(
        lane_id="1",
        worktree_identity=str(reference().root),
        privilege=PrivilegeLevel.STANDARD,
        interpreter_identity=f"{ROOT_PYTHON}|3.14",
        execution_owner="EX1/ClaudeCode",
        serialized=False,
    )


@pytest.fixture
def catalog() -> EvidenceCatalog:
    return representative_catalog(context())


def plan(catalog: EvidenceCatalog, *paths: str, lock_deltas=None):
    return plan_development(ChangeSet.create(
        base_identity="base:worlds",
        head_identity="head:worlds",
        entries=tuple(
            SnapshotEntry(
                path=path, area=SnapshotArea.WORKTREE, kind=ChangeKind.MODIFIED,
                content_digest=digest_content(path.encode()), file_mode="100644",
            )
            for path in paths
        ),
        catalog_digest=catalog.digest,
    ), catalog, lock_deltas=lock_deltas, product_root=reference().root)


class TestDerivation:
    def test_the_world_interpreter_sits_beside_the_root_venv(self):
        assert str(world_interpreter(Path(ROOT_PYTHON), "assessment")) == WORLD_PYTHON
        assert world_interpreter_identity(f"{ROOT_PYTHON}|3.14", "assessment") == (
            f"{WORLD_PYTHON}|3.14"
        )

    def test_lane_two_binds_the_primary_world_like_the_primary_root(self):
        """D23: lane 2 runs the primary's root interpreter, so it derives the
        primary's world venv -- never one inside its own worktree."""
        lane_two = replace(
            context(), lane_id="2", worktree_identity=r"D:\Gepetto_Os_Worktrees\lane-2",
        )
        world = representative_catalog(lane_two).provider_context(ASSESSMENT_PYTEST_PROVIDER)
        assert world.interpreter_identity == f"{WORLD_PYTHON}|3.14"

    @pytest.mark.parametrize("identity", ("py", "python:3.14", r"D:\python.exe|3.14"))
    def test_a_free_text_identity_yields_an_unbindable_world_context(self, identity):
        """Catalog construction stays total; the binding fails at execution."""
        derived = world_interpreter_identity(identity, "assessment")
        assert derived == f"unbound:assessment:{identity}"
        with pytest.raises(ContractError):
            world_interpreter(Path(identity.partition("|")[0]), "assessment")

    def test_an_unknown_world_is_refused(self):
        with pytest.raises(ContractError, match="unknown dependency world"):
            world_interpreter_identity(f"{ROOT_PYTHON}|3.14", "nowhere")

    def test_placement_is_decided_by_path(self):
        assert pytest_provider_for("Gepetto/E3/assessment/tests/test_x.py::t") == (
            ASSESSMENT_PYTEST_PROVIDER, "pytest-assessment",
        )
        assert pytest_provider_for("Gepetto/E3/assessmentx/test_x.py") == ("pytest", "pytest")


class TestCatalogPlacement:
    def test_the_world_context_differs_from_the_root_one_only_in_its_interpreter(self, catalog):
        root = catalog.provider_context("pytest")
        world = catalog.provider_context(ASSESSMENT_PYTEST_PROVIDER)
        assert world.interpreter_identity == f"{WORLD_PYTHON}|3.14"
        assert replace(world, interpreter_identity=root.interpreter_identity) == root

    def test_every_member_under_the_world_root_runs_in_the_world(self, catalog):
        root = WORLD_ROOTS["assessment"]
        placed = {
            (family.id, member.provider)
            for family in catalog.families for member in family.members
            if member.provider.startswith("pytest")
            and member.id.partition(":")[2].partition("::")[0].startswith(root)
        }
        assert placed and {provider for _, provider in placed} == {ASSESSMENT_PYTEST_PROVIDER}
        assert {family_id for family_id, _ in placed} == {
            "assessment.contracts", "assessment.evaluation_pipeline",
            "ec_registry.instance_lifecycle_authority",
        }

    @pytest.mark.parametrize("member", (
        # a root-world selector inside the world root
        EvidenceMember("pytest:Gepetto/E3/assessment/tests/test_contracts.py",
                       "pytest", MemberRole.ORACLE, MemberDerivation.INDEPENDENT),
        # a world selector outside it
        EvidenceMember("pytest-assessment:Gepetto/M2/tests",
                       ASSESSMENT_PYTEST_PROVIDER, MemberRole.ORACLE, MemberDerivation.INDEPENDENT),
        # the world provider under the wrong prefix
        EvidenceMember("pytest:Gepetto/E3/assessment/tests/test_contracts.py",
                       ASSESSMENT_PYTEST_PROVIDER, MemberRole.ORACLE, MemberDerivation.INDEPENDENT),
    ))
    def test_a_misplaced_member_is_refused_by_the_catalog(self, catalog, member):
        family = catalog.family("assessment.contracts")
        broken = replace(family, members=(member,))
        with pytest.raises(ContractError):
            fixture_catalog(
                catalog.schema_version,
                tuple(broken if f.id == family.id else f for f in catalog.families),
                catalog.provider_contexts,
                catalog.owner_boundaries,
                catalog.irrelevant_surfaces,
                catalog.machine_consumed_documents,
            )


class TestMeasuredBinding:
    def test_a_missing_world_venv_fails_closed(self, tmp_path):
        root_python = tmp_path / ".venv" / "Scripts" / "python.exe"
        with pytest.raises(ContractError, match="not provisioned"):
            execution_module.measure_world_identity(root_python, ASSESSMENT_PYTEST_PROVIDER)

    def test_a_root_provider_is_not_a_world(self):
        with pytest.raises(ContractError, match="not a dependency-world provider"):
            execution_module.measure_world_identity(Path(ROOT_PYTHON), "pytest")

    @pytest.mark.parametrize("stdout,rc,ok", (
        ("3 14\n", 0, True), ("", 0, False), ("3.14\n", 0, False), ("3 14\n", 1, False),
    ))
    def test_the_version_is_asked_of_the_interpreter(self, tmp_path, monkeypatch, stdout, rc, ok):
        root_python = tmp_path / ".venv" / "Scripts" / "python.exe"
        world = world_interpreter(root_python, "assessment")
        world.parent.mkdir(parents=True)
        world.write_bytes(b"")
        monkeypatch.setattr(
            execution_module.subprocess, "run",
            lambda *a, **k: SimpleNamespace(returncode=rc, stdout=stdout, stderr=""),
        )
        if ok:
            assert execution_module.measure_world_identity(
                root_python, ASSESSMENT_PYTEST_PROVIDER
            ) == f"{world}|3.14"
        else:
            with pytest.raises(ContractError, match="did not report a version"):
                execution_module.measure_world_identity(root_python, ASSESSMENT_PYTEST_PROVIDER)

    def test_a_world_batch_refuses_the_root_interpreter(self, catalog):
        result = plan(catalog, "Gepetto/E3/assessment/runner.py")
        # BL-147 AP-4 WO-4-C: a `.py` change also selects the root-world
        # consumer-map parity batch, so the world batch is found by provider.
        batch = next(b for b in result.batches if b.provider == ASSESSMENT_PYTEST_PROVIDER)
        assert batch.provider == ASSESSMENT_PYTEST_PROVIDER
        with pytest.raises(ContractError, match="interpreter_identity"):
            execute_plan_batch(
                plan=result, catalog=catalog, invocation_gate="T1", batch_id=batch.id,
                actual_context=context(),  # the ROOT interpreter, not the world's
                lane_root=reference().root, canonical_python=Path(ROOT_PYTHON),
                powershell_path=Path("pwsh.exe"), source_probe=lambda: result.source_identity,
            )

    def test_the_world_batch_argv_runs_the_world_interpreter(self, catalog):
        result = plan(catalog, "Gepetto/E3/assessment/runner.py")
        # BL-147 AP-4 WO-4-C: a `.py` change also selects the root-world
        # consumer-map parity batch, so the world batch is found by provider.
        batch = next(b for b in result.batches if b.provider == ASSESSMENT_PYTEST_PROVIDER)
        invocation = execution_module.build_provider_invocation(catalog=catalog, 
            plan=result, batch=batch, actual_context=batch.required_context,
            lane_root=reference().root, canonical_python=Path(ROOT_PYTHON),
            powershell_path=Path("pwsh.exe"),
        )
        assert invocation.argv[0] == WORLD_PYTHON
        assert WORLD_ROOTS["assessment"] in invocation.argv


class TestPlanningAcrossWorlds:
    """Design §5.2 and §5.3."""

    def test_an_assessment_lock_change_plans_only_its_declared_evidence(self, catalog):
        # BL-147 AP-4 WO-4-C (F-A): planned against its package deltas; with no
        # package moved, the lock-file Families are the whole plan.
        result = plan(catalog, "Gepetto/E3/assessment/uv.lock", lock_deltas=DependencyDeltas())
        assert result.requested_gate is GateLevel.T1
        # BL-147 AP-3: plus the P6 lock-parity oracle, which an Assessment lock
        # moving on its own is exactly what breaks.
        assert result.family_ids == (
            "assessment.evaluation_pipeline", "cross.world_lock_parity",
            "dev.quality_catalog.test_inventory", "epoptis.dependency_reporting",
        )
        assert result.reasons == ()
        assert not any(batch.provider == "full_pytest" for batch in result.batches)
        for batch in result.batches:
            for reference in batch.members:
                if reference.family_id.startswith("assessment."):
                    assert batch.provider == ASSESSMENT_PYTEST_PROVIDER
                    assert batch.required_context.interpreter_identity == f"{WORLD_PYTHON}|3.14"

    def test_a_root_lock_change_still_reaches_the_assessment_world(self, catalog):
        """PL R3, as resolved by BL-147 AP-4 WO-4-C (design §5.4): no longer a
        blanket `uv.lock` trigger -- a moved package the Assessment world runs on
        reaches it through the package rule, and an unresolved lock is GLOBAL."""
        moved = DependencyDeltas((("uv.lock", "pydantic", "2.1", "2.2"),))
        result = plan(catalog, "uv.lock", lock_deltas=moved)
        assert not any(batch.provider == "full_pytest" for batch in result.batches)
        assert "assessment.evaluation_pipeline" in result.triggered_family_ids
        assert ASSESSMENT_PYTEST_PROVIDER in {batch.provider for batch in result.batches}
        unresolved = plan(catalog, "uv.lock")
        assert any(batch.provider == "full_pytest" for batch in unresolved.batches)

    def test_the_root_manifest_stays_global_and_carries_the_world_batch(self, catalog):
        result = plan(catalog, "pyproject.toml")
        assert result.requested_gate is GateLevel.T2
        providers = {batch.provider for batch in result.batches}
        assert {"full_pytest", ASSESSMENT_PYTEST_PROVIDER} <= providers
        execution_module.require_world_coverage(result)


def test_nothing_outside_the_assessment_tree_imports_it(product_reference, monkeypatch):
    """The isolation fact the split rests on (grimp is static, needs no world)."""
    import grimp

    monkeypatch.syspath_prepend(str(product_reference.root))
    graph = grimp.build_graph(
        "Gepetto", exclude_type_checking_imports=True, cache_dir=None,
    )
    package = "Gepetto.E3.assessment"
    inside = {m for m in graph.modules if m == package or m.startswith(package + ".")}
    importers = {
        importer
        for module in inside
        for importer in graph.find_modules_that_directly_import(module)
        if importer not in inside
    }
    assert importers == set(), sorted(importers)
