"""Consumer containment and source-independent omission-loss controls.

Every reviewed producer -> consumer relation is held at slot level (BL-182 WO-4-C,
PL ruling): a change at the producer A must select the Family that holds the
consumer B's proof, and B's proof is that Family's slot -- never a Product test
path or a member id, since tests inside a slot are Product-owned and move freely.
The slot's members are what the fixture candidate resolves for it
(`tests.catalog_support.slot_member_ids`), and each relation has a red twin
(`test_losing_a_relation_slot_is_red`). The one DevInfra self-test relation keeps
its member, a DevInfra test.
"""

from __future__ import annotations

import pytest

from gepetto_devinfra.quality import (
    ContractError,
    GateLevel,
    MemberRole,
    plan_development,
)
from gepetto_devinfra.quality.contracts import trigger_matches
from gepetto_devinfra.quality.proof_slots import SLOTS
from tests.catalog_fixture import replace
from tests.catalog_support import offline_catalog, slot_member_ids
from tests.product_reference import reference
from tests.quality.test_m2_catalog import CONSUMED_MODULES as M2_CONSUMED_MODULES
from tests.quality.test_quality_planner import (
    actual_tier_b_nodes,
    changeset,
    execution_context,
    integration_selection,
    snapshot_entry,
)
from tests.quality.test_s1_catalog import CONSUMED_MODULES as S1_CONSUMED_MODULES

SLOT = {s.id: s for s in SLOTS}

# Reviewed producer -> consumer relations, deliberately independent of catalog data:
# (Family, producer path, the consumer's slot in that Family, reason). One row per
# (Family, producer, slot); BL-152 AP-4 (F152-09, PL certification 2026-09-20)
# certified the cross-capability rows among them -- each names a consumer-side
# assertion of the RELATION, stated in its reason.
RELATIONS = (('ec_bootstrap.start_decision_core',
  'Gepetto/EC/bootstrap/__main__.py',
  'ec_bootstrap.start_decision_core.wiring',
  'MainHost consumes the Bootstrap facts, observations, start/report or port interface; consumer decision assertions '
  'must execute.'),
 ('ec_bootstrap.start_decision_core',
  'Gepetto/EC/bootstrap/facts.py',
  'ec_bootstrap.start_decision_core.wiring',
  'MainHost consumes the Bootstrap facts, observations, start/report or port interface; consumer decision assertions '
  'must execute.'),
 ('ec_bootstrap.start_decision_core',
  'Gepetto/EC/bootstrap/lock.py',
  'ec_bootstrap.start_decision_core.wiring',
  'MainHost consumes the Bootstrap facts, observations, start/report or port interface; consumer decision assertions '
  'must execute.'),
 ('ec_bootstrap.start_decision_core',
  'Gepetto/EC/bootstrap/observations.py',
  'ec_bootstrap.start_decision_core.wiring',
  'MainHost consumes the Bootstrap facts, observations, start/report or port interface; consumer decision assertions '
  'must execute.'),
 ('ec_bootstrap.start_decision_core',
  'Gepetto/EC/bootstrap/planning.py',
  'ec_bootstrap.start_decision_core.wiring',
  'MainHost consumes the Bootstrap facts, observations, start/report or port interface; consumer decision assertions '
  'must execute.'),
 ('ec_bootstrap.start_decision_core',
  'Gepetto/EC/bootstrap/ports.py',
  'ec_bootstrap.start_decision_core.wiring',
  'MainHost consumes the Bootstrap facts, observations, start/report or port interface; consumer decision assertions '
  'must execute.'),
 ('ec_bootstrap.start_decision_core',
  'Gepetto/EC/bootstrap/probes.py',
  'ec_bootstrap.start_decision_core.wiring',
  'MainHost consumes the Bootstrap facts, observations, start/report or port interface; consumer decision assertions '
  'must execute.'),
 ('ec_bootstrap.start_decision_core',
  'Gepetto/EC/bootstrap/report.py',
  'ec_bootstrap.start_decision_core.wiring',
  'MainHost consumes the Bootstrap facts, observations, start/report or port interface; consumer decision assertions '
  'must execute.'),
 ('ec_device_agents.target_launch_contract',
  'Gepetto/EC/device_agents/app/core/__init__.py',
  'ec_device_agents.target_launch_contract.wiring.registry',
  'Consumer preserves the Agent spec/resolve interface, release identity, binding failure, or deploy-result '
  'vocabulary.'),
 ('ec_device_agents.target_launch_contract',
  'Gepetto/EC/device_agents/app/core/models.py',
  'ec_device_agents.target_launch_contract.wiring.registry',
  'Consumer preserves the Agent spec/resolve interface, release identity, binding failure, or deploy-result '
  'vocabulary.'),
 ('ec_device_agents.target_launch_contract',
  'Gepetto/EC/device_agents/app/core/resolver.py',
  'ec_device_agents.target_launch_contract.wiring.registry',
  'Consumer preserves the Agent spec/resolve interface, release identity, binding failure, or deploy-result '
  'vocabulary.'),
 ('ec_device_agents.target_launch_contract',
  'Gepetto/EC/device_agents/app/core/spec_loader.py',
  'ec_device_agents.target_launch_contract.wiring.registry',
  'Consumer preserves the Agent spec/resolve interface, release identity, binding failure, or deploy-result '
  'vocabulary.'),
 ('ec_device_agents.target_launch_contract',
  'Gepetto/EC/device_agents/deploy/binding.py',
  'ec_device_agents.target_launch_contract.wiring.profiles',
  'Consumer preserves the Agent spec/resolve interface, release identity, binding failure, or deploy-result '
  'vocabulary.'),
 ('ec_device_agents.target_launch_contract',
  'Gepetto/EC/device_agents/deploy/manifests.py',
  'ec_device_agents.target_launch_contract.wiring.registry',
  'Consumer preserves the Agent spec/resolve interface, release identity, binding failure, or deploy-result '
  'vocabulary.'),
 ('ec_device_agents.target_launch_contract',
  'Gepetto/EC/device_agents/deploy/ops.py',
  'ec_device_agents.target_launch_contract.wiring.profiles',
  'Consumer preserves the Agent spec/resolve interface, release identity, binding failure, or deploy-result '
  'vocabulary.'),
 ('ec_mainhost_lifecycle.process_lifecycle_authority',
  'Gepetto/EC/mainhost_lifecycle/guard.py',
  'ec_mainhost_lifecycle.process_lifecycle_authority.wiring',
  'Bootstrap consumes the promoted guard or lifecycle dispatch/report; refusal, lock ownership and output projection '
  'are asserted.'),
 ('ec_mainhost_lifecycle.process_lifecycle_authority',
  'Gepetto/EC/mainhost_lifecycle/operations.py',
  'ec_mainhost_lifecycle.process_lifecycle_authority.wiring',
  'Bootstrap consumes the promoted guard or lifecycle dispatch/report; refusal, lock ownership and output projection '
  'are asserted.'),
 ('ec_mainhost_lifecycle.process_lifecycle_authority',
  'Gepetto/EC/mainhost_lifecycle/report.py',
  'ec_mainhost_lifecycle.process_lifecycle_authority.wiring',
  'Bootstrap consumes the promoted guard or lifecycle dispatch/report; refusal, lock ownership and output projection '
  'are asserted.'),
 ('ec_profiles.desired_release_convergence',
  'Gepetto/EC/profiles/contracts.py',
  'ec_profiles.desired_release_convergence.wiring.registry',
  'Existing Registry writer composition and committed sync-result assertions already bind the Profiles contract.'),
 ('ec_profiles.desired_release_convergence',
  'Gepetto/EC/profiles/reconcile.py',
  'ec_profiles.desired_release_convergence.wiring.registry',
  'Existing Registry writer composition and committed sync-result assertions already bind the Profiles contract.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/cli.py',
  'ec_registry.instance_lifecycle_authority.wiring.persistence',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or restore-result '
  'projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/consistency_scan.py',
  'ec_registry.instance_lifecycle_authority.wiring.persistence',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or restore-result '
  'projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/models.py',
  'ec_registry.instance_lifecycle_authority.wiring.router',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or restore-result '
  'projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/models.py',
  'ec_registry.instance_lifecycle_authority.wiring.m2',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or restore-result '
  'projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/launch_schema.py',
  'ec_registry.instance_lifecycle_authority.wiring.assessment',
  'Method-v2 deployable configuration consumes the existing Registry launch vocabulary and typed writer validation; '
  'the consumer proof exercises both without widening Registry ownership.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/tooling.py',
  'ec_registry.instance_lifecycle_authority.wiring.assessment',
  'Method-v2 deployable configuration consumes the existing Registry launch vocabulary and typed writer validation; '
  'the consumer proof exercises both without widening Registry ownership.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/ollama_desired_state_store.py',
  'ec_registry.instance_lifecycle_authority.wiring.router',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or restore-result '
  'projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/runtime_lifecycle_store.py',
  'ec_registry.instance_lifecycle_authority.wiring.router',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or restore-result '
  'projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/store.py',
  'ec_registry.instance_lifecycle_authority.wiring.profiles',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or restore-result '
  'projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/store.py',
  'ec_registry.instance_lifecycle_authority.wiring.router',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or restore-result '
  'projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/store.py',
  'ec_registry.instance_lifecycle_authority.wiring.m2',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or restore-result '
  'projection.'),
 ('ec_profiles.desired_release_convergence',
  'Gepetto/EC/profiles/__main__.py',
  'ec_profiles.desired_release_convergence.wiring.bootstrap',
  'Explicit reconcile CLI argv and exit-code parity are asserted; the subprocess seam is not a Python import edge.'),
 ('m2.action_vocabulary',
  'Gepetto/M2/flow/action_registry.py',
  'm2.action_vocabulary.wiring',
  'AccessService VALID_ACTIONS consumes the registry; real access decisions must reject unknown actions and retain '
  'granular outcomes.'),
 ('m2.confirmation_lifecycle',
  'Gepetto/M2/flow/confirmation_hub.py',
  'm2.confirmation_lifecycle.wiring.file_service',
  'A workspace-root change must reject only that client pending requests through the real ConfirmationHub store.'),
 ('persistence.managed_database_lifecycle',
  'Gepetto/persistence/state_root.py',
  'persistence.managed_database_lifecycle.wiring.device_agents',
  'Both binding entry points must use the canonical state-root deployment path.'),
 ('persistence.managed_database_lifecycle',
  'Gepetto/persistence/state_root.py',
  'persistence.managed_database_lifecycle.wiring.profiles',
  'The profile reconciler must refuse remote mutation when the production-root guard reports a non-production root.'),
 ('s1.workspace_root_isolation',
  'Gepetto/EC/file_service/adapters/http_deps.py',
  's1.workspace_root_isolation.wiring',
  'Real HTTP file-operation requests consume the service dependency.'),
 ('s1.pending_write_integrity',
  'Gepetto/EC/file_service/adapters/http_endpoints_ops_pending.py',
  's1.pending_write_integrity.wiring',
  'Mounted pending list/detail responses must preserve metadata and exclude staged payload.'),
 ('s1.workspace_path_containment',
  'Gepetto/EC/file_service/path_resolver.py',
  's1.workspace_path_containment.wiring.refusal',
  'A traversal rejected by the resolver must reach the write executor as a domain refusal with no write.'),
 ('m2.confirmation_lifecycle',
  'Gepetto/M2/flow/confirmation_hub.py',
  'm2.confirmation_lifecycle.wiring',
  'Pending writes must forward action, payload, pre-hash and expiry to the confirmation port.'),
 ('m2.result_wire_contracts',
  'Gepetto/M2/flow/operation_result.py',
  'm2.result_wire_contracts.wiring',
  'Confirmation completion and refusals must preserve the typed operation result.'),
 ('m2.validation_outcome',
  'Gepetto/M2/flow/validation_outcome.py',
  'm2.validation_outcome.wiring',
  'The hub must preserve validation failures instead of treating them as successful execution.'),
 ('ec_profiles.desired_release_convergence',
  'Gepetto/EC/profiles/contracts.py',
  'ec_profiles.desired_release_convergence.wiring.registry_write_hook',
  'The Registry write hook reports its outcome in the reconciler vocabulary: a non-authoritative database must '
  'answer the typed ClientSyncStatus.NOT_STATE_ROOT_REGISTRY and ProfileSyncStatus.DEGRADED, not a message the '
  'writer parses.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/store.py',
  'ec_registry.instance_lifecycle_authority.wiring.reconciler_authority',
  'One authority check for every reconcile entry: the gate must read the Registry own store.is_state_root_registry '
  'and not a private copy -- the class patches exactly that function and proves the reconciler moves with it, '
  'generating and deploying nothing when it says no.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/launch_schema.py',
  'ec_registry.instance_lifecycle_authority.wiring.router_deploy_state',
  'DEPLOYED/STALE is a comparison against launch_schema.profile_revision(row) and not against a second digest of the '
  'Router own: the matrix pins that the desired revision defaults to the row own computed value.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/generator/__init__.py',
  'ec_registry.instance_lifecycle_authority.wiring.router_start_gate',
  'The start gate refuses NOT_GENERATABLE on the generator own verdict, carrying the generator own refusal code and '
  'named field; the Router asks the PACKAGE and names no emitter, so a second runtime family answers with its own '
  'verdict instead of UNSUPPORTED_RUNTIME.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/generator/__init__.py',
  'ec_registry.instance_lifecycle_authority.wiring.profiles',
  'A release that does not fully generate reaches no device: the reconciler decision is the generator verdict, so a '
  'REQUIRED_FIELD_NULL row stops the whole client before any remote call and reports no bundle identity.'),
 ('ec_profiles.desired_release_convergence',
  'Gepetto/EC/profiles/__init__.py',
  'ec_profiles.desired_release_convergence.wiring.router_deploy_route',
  'D6 has no second deploy implementation: the route answers the reconciler own ProfileSyncStatus and per-leg '
  'ClientSyncStatus verbatim, through the one EC.profiles bundle entry, for every outcome class the reconciler can '
  'produce.'))

# The DevInfra self-test relation: its consumer is a DevInfra test, not Product evidence.
SELF_TEST_RELATIONS = (('dev.dependency_surface_preflight',
 'Gepetto/E3/devtools/dep_surface.py',
 'Gepetto/E3/quality/catalog_devinfra.py',
 'Gepetto/E3/quality/tests/test_devinfra_catalog.py::TestDependencyContractMapping',
 'WIRING',
 'The catalog consumer must preserve the canonical dependency-trigger set and maintenance gate mapping; no '
 'dependency contract is changed.'),)

# Consumer roots: a foreign WIRING slot never widens the producer's triggers.
PRODUCER_ROOTS = {'Gepetto/EC/bootstrap/': 'ec_bootstrap.start_decision_core',
 'Gepetto/EC/device_agents/': 'ec_device_agents.target_launch_contract',
 'Gepetto/EC/mainhost_lifecycle/': 'ec_mainhost_lifecycle.process_lifecycle_authority',
 'Gepetto/EC/profiles/': 'ec_profiles.desired_release_convergence',
 'Gepetto/EC/registry/': 'ec_registry.instance_lifecycle_authority'}
# BL-160 AP-3 (F160-02): the one exact external trigger a producer root carries.
# BL-178 WO-1h-A (F180-06): persistence's test pins the dev store roles `setup.ps1` creates.
EXTERNAL_TRIGGERS = {'ec_bootstrap.start_decision_core': ('Gepetto/EC/caddy/Caddyfile',),
 'persistence.managed_database_lifecycle': ('Gepetto/setup.ps1',)}
# Family -> its foreign WIRING slots (consumers outside the producer).
REQUIRED_WIRING = {'ec_bootstrap.start_decision_core': ['ec_bootstrap.start_decision_core.wiring'],
 'ec_device_agents.target_launch_contract': ['ec_device_agents.target_launch_contract.wiring.mainhost_lifecycle',
                                             'ec_device_agents.target_launch_contract.wiring.profiles',
                                             'ec_device_agents.target_launch_contract.wiring.registry',
                                             'ec_device_agents.target_launch_contract.wiring.router'],
 'ec_mainhost_lifecycle.process_lifecycle_authority': ['ec_mainhost_lifecycle.process_lifecycle_authority.wiring'],
 'ec_profiles.desired_release_convergence': ['ec_profiles.desired_release_convergence.wiring.bootstrap',
                                             'ec_profiles.desired_release_convergence.wiring.registry_write_hook',
                                             'ec_profiles.desired_release_convergence.wiring.router_deploy_route'],
 'ec_registry.instance_lifecycle_authority': ['ec_registry.instance_lifecycle_authority.wiring.assessment',
                                              'ec_registry.instance_lifecycle_authority.wiring.device_agents',
                                              'ec_registry.instance_lifecycle_authority.wiring.persistence',
                                              'ec_registry.instance_lifecycle_authority.wiring.profiles',
                                              'ec_registry.instance_lifecycle_authority.wiring.reconciler_authority',
                                              'ec_registry.instance_lifecycle_authority.wiring.router',
                                              'ec_registry.instance_lifecycle_authority.wiring.router_deploy_state',
                                              'ec_registry.instance_lifecycle_authority.wiring.router_start_gate'],
 'm2.action_vocabulary': ['m2.action_vocabulary.wiring'],
 'm2.confirmation_lifecycle': ['m2.confirmation_lifecycle.wiring', 'm2.confirmation_lifecycle.wiring.file_service'],
 'm2.result_wire_contracts': ['m2.result_wire_contracts.wiring'],
 'm2.validation_outcome': ['m2.validation_outcome.wiring'],
 'persistence.managed_database_lifecycle': ['persistence.managed_database_lifecycle.wiring.device_agents',
                                            'persistence.managed_database_lifecycle.wiring.profiles'],
 's1.pending_write_integrity': ['s1.pending_write_integrity.wiring'],
 's1.workspace_path_containment': ['s1.workspace_path_containment.wiring.refusal'],
 's1.workspace_root_isolation': ['s1.workspace_root_isolation.wiring']}
SELF_TEST_TRIGGERS = {'dev.dependency_surface_preflight': ('.python-version',
                                      'Gepetto/E3/assessment/.python-version',
                                      'Gepetto/E3/assessment/pyproject.toml',
                                      'Gepetto/E3/assessment/uv.lock',
                                      'Gepetto/E3/devtools/dep_surface.py',
                                      'Gepetto/E3/devtools/tests/dev_lanes_harness.py',
                                      'Gepetto/E3/devtools/tests/test_dep_surface.py',
                                      'Gepetto/E3/devtools/tests/test_dev_lanes_dependency.py',
                                      'Gepetto/E3/tests/**',
                                      'Gepetto/EC/device_agents/.python-version',
                                      'Gepetto/EC/device_agents/pyproject.toml',
                                      'Gepetto/EC/device_agents/uv.lock',
                                      'pyproject.toml',
                                      'tools/dev-lanes.core.ps1',
                                      'tools/dev-lanes.integrate.ps1',
                                      'tools/dev-lanes.lifecycle.ps1',
                                      'tools/dev-lanes.preflight.ps1',
                                      'tools/dev-lanes.ps1',
                                      'tools/dev-lanes.recover.ps1',
                                      'tools/dev-lanes.selfcheck.ps1',
                                      'tools/dev-lanes.status.ps1',
                                      'uv.lock')}

# Existing dedicated ORACLE slots a consumer change must still select.
ORACLE_RELATIONS = (('s1.workspace_root_isolation',
  'Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py',
  's1.workspace_root_isolation.oracle',
  'Existing endpoint contract assertions cover client workspace changes.'),
 ('s1.ui_dto_response_shape',
  'Gepetto/EC/file_service/dtos/ui/governance.py',
  's1.ui_dto_response_shape.oracle',
  'Closed approval vocabulary and payload shape are tested by the dedicated schema oracle.'),
 ('s1.ui_dto_response_shape',
  'Gepetto/EC/file_service/dtos/ui/sessions.py',
  's1.ui_dto_response_shape.oracle',
  'Dedicated pending response oracle covers list/detail fields and extra-field refusal.'),
 ('m2.execute_dto',
  'Gepetto/M2/dtos/ui/execute.py',
  'm2.execute_dto.oracle',
  'Execute contract oracle retains schema evidence; the package consumer only re-exports it.'))


@pytest.fixture(scope="module")
def catalog():
    return offline_catalog(execution_context())


def covers(actual, expected):
    return actual == expected or expected.startswith(actual + "::") or expected.startswith(actual + "/")


def slot_members(catalog, family_id, slot_id, role):
    """The Family's members of `slot_id`; each required and of `role`."""
    ids = slot_member_ids(family_id, slot_id)
    members = [m for m in catalog.family(family_id).members if m.id in ids]
    assert members, (family_id, slot_id)
    assert all(m.role is role and m.required for m in members), (family_id, slot_id)
    assert SLOT[slot_id].role is role and family_id in SLOT[slot_id].families
    return members


def assert_slot_relation(catalog, family_id, producer, slot_id, role=MemberRole.WIRING):
    """A change at `producer` selects `family_id` and binds `slot_id` at its gates:
    its runnable members in the development plan, its tier_b members at T3 only."""
    change = changeset(catalog, snapshot_entry(producer))
    plan = plan_development(change, catalog, product_root=reference().root)
    assert family_id in plan.family_ids, (family_id, producer)
    members = slot_members(catalog, family_id, slot_id, role)
    deferred = {m.id for m in members if "tier_b" in m.deselected_markers}
    runnable = {m.id for m in members} - deferred
    bound = {r.member_id for b in plan.batches for r in b.members if r.family_id == family_id}
    assert runnable <= bound and not deferred & bound, (producer, slot_id)
    t3 = integration_selection(change, catalog)
    assert family_id in t3.family_ids
    assert runnable | deferred <= {r.member_id for b in t3.batches for r in b.members if r.family_id == family_id}


def assert_self_test_relation(catalog, family_id, producer, selector):
    from gepetto_devinfra.quality.repository_policy import SELF_TEST_FAMILY_IDS
    plan = plan_development(changeset(catalog, snapshot_entry(producer)), catalog, product_root=reference().root)
    assert family_id in SELF_TEST_FAMILY_IDS and family_id not in plan.family_ids
    assert any(covers(member.id.partition(":")[2], selector) for member in catalog.family(family_id).members)


def without_slot(catalog, family_id, slot_id):
    ids = slot_member_ids(family_id, slot_id)
    family = catalog.family(family_id)
    broken = replace(family, members=tuple(m for m in family.members if m.id not in ids))
    return replace(catalog, families=tuple(broken if f.id == family_id else f for f in catalog.families))


@pytest.mark.parametrize("family,producer,slot,reason", RELATIONS)
def test_every_reviewed_relation_selects_its_consumer_slot(catalog, family, producer, slot, reason):
    assert reason
    assert_slot_relation(catalog, family, producer, slot)


@pytest.mark.parametrize("family,producer,slot,reason", RELATIONS)
def test_losing_a_relation_slot_is_red(catalog, family, producer, slot, reason):
    with pytest.raises(AssertionError):
        assert_slot_relation(without_slot(catalog, family, slot), family, producer, slot)


@pytest.mark.parametrize("family,producer,consumer,selector,disposition,reason", SELF_TEST_RELATIONS)
def test_the_self_test_relation_names_its_devinfra_member(catalog, family, producer, consumer, selector, disposition, reason):
    assert disposition == "WIRING" and reason
    assert_self_test_relation(catalog, family, producer, selector)
    original = catalog.family(family)
    broken = replace(original, members=tuple(m for m in original.members if not covers(m.id.partition(":")[2], selector)))
    with pytest.raises(AssertionError):
        assert_self_test_relation(replace(catalog, families=tuple(broken if f.id == family else f for f in catalog.families)),
                                  family, producer, selector)


@pytest.mark.parametrize("family_id,slots", sorted(REQUIRED_WIRING.items()))
def test_foreign_wiring_slots_never_widen_the_family_triggers(catalog, family_id, slots):
    """A caller's WIRING slot lies outside the producer and is never one of its triggers;
    a caller suite under a dependency-world root runs in that world (BL-147 AP-1b)."""
    family = catalog.family(family_id)
    root = next((r for r, fid in PRODUCER_ROOTS.items() if fid == family_id), None)
    if root is not None:
        assert family.triggers == (root + "**",) + EXTERNAL_TRIGGERS.get(family_id, ())
    for slot_id in slots:
        for member in slot_members(catalog, family_id, slot_id, MemberRole.WIRING):
            assert member.provider == SLOT[slot_id].provider, (slot_id, member.id)
            if root is None:
                continue  # no consumer root to widen; its trigger tuple was a hand pin (R1)
            for selector in catalog.declaration(family_id, "member", member.id).product_selectors:
                assert not selector.startswith(root), (slot_id, selector)
                assert not any(trigger_matches(t, selector.partition("::")[0]) for t in family.triggers), (slot_id, selector)


def test_the_self_test_family_keeps_its_trigger_pins(catalog):
    for family_id, triggers in SELF_TEST_TRIGGERS.items():
        assert catalog.family(family_id).triggers == triggers


def test_access_service_reaches_existing_explicit_evidence(catalog):
    plan = plan_development(changeset(catalog, snapshot_entry("Gepetto/EC/file_service/access_service.py")), catalog,
                            product_root=reference().root)
    assert {
        "m2.worker_policy_actions", "m2.identity_binding", "s1.workspace_root_isolation",
        "s1.pending_write_integrity", "governance.session_approval_poll",
    } <= set(plan.triggered_family_ids)
    # The granular-actions evidence: the worker-policy ORACLE slot, bound by this plan.
    oracle = {m.id for m in slot_members(catalog, "m2.worker_policy_actions", "m2.worker_policy_actions.oracle",
                                         MemberRole.ORACLE) if "tier_b" not in m.deselected_markers}
    assert oracle & {r.member_id for b in plan.batches for r in b.members if r.family_id == "m2.worker_policy_actions"}


@pytest.mark.parametrize("module", sorted(S1_CONSUMED_MODULES + M2_CONSUMED_MODULES))
def test_a_bounded_module_runs_every_direct_consumer(catalog, module):
    """BL-138 AP-3c, the finding inverted (measured on `fd1739a0`: `path_resolver.py`
    T1 ran 1 of its 4 consumers, `routed_results.py` 1 of 5): a bounded S1 or M2 plan
    stays T1 and binds every node of every Product test the committed consumer map
    names for the module -- its non-tier_b nodes in T1, all of them at T3. BL-182
    WO-4-C: the consumers come from the map, never a pinned list."""
    from gepetto_devinfra.quality.consumer_nodes import collect_consumers
    from gepetto_devinfra.quality.member_coverage import selector_matches_nodeid
    from gepetto_devinfra.quality.planner import committed_consumer_map
    from gepetto_devinfra.quality.repository_policy import PRODUCT, product_catalog

    consumers = committed_consumer_map(reference().root)
    view = product_catalog(catalog)
    tests = sorted(t for t in consumers.modules[module]["tests"]
                   if t not in consumers.unowned and view.world_for_candidate_path(t) == PRODUCT)
    assert tests, module
    change = changeset(catalog, snapshot_entry(module))
    plan = plan_development(change, catalog, product_root=reference().root)
    assert plan.requested_gate is GateLevel.T1 and plan.reasons == (), module

    def selectors(candidate):
        return [s for b in candidate.batches for r in b.members
                for s in catalog.declaration(r.family_id, "member", r.member_id).product_selectors]

    development, integration = selectors(plan), selectors(integration_selection(change, catalog))
    collected = collect_consumers(reference().root, reference().python, tests)
    for test in tests:
        nodes = collected[test]
        assert nodes, test
        missing_a = [n.nodeid for n in nodes if "tier_b" not in n.markers
                     and not any(selector_matches_nodeid(s, n.nodeid) for s in development)]
        missing_t3 = [n.nodeid for n in nodes if not any(selector_matches_nodeid(s, n.nodeid) for s in integration)]
        assert missing_a == [] and missing_t3 == [], (module, test, missing_a[:3], missing_t3[:3])


@pytest.mark.parametrize("family,producer,slot,reason", ORACLE_RELATIONS)
def test_existing_dedicated_oracles_remain_selected(catalog, family, producer, slot, reason):
    assert reason
    oracles = slot_members(catalog, family, slot, MemberRole.ORACLE)
    actual_tier_b_nodes(catalog, [(family, m) for m in oracles])
    assert_slot_relation(catalog, family, producer, slot, MemberRole.ORACLE)
    # Without the slot the relation is red -- or the Family no longer builds at all.
    with pytest.raises((AssertionError, ContractError)):
        assert_slot_relation(without_slot(catalog, family, slot), family, producer, slot, MemberRole.ORACLE)
