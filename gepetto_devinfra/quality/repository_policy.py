"""Digest-bound repository addresses and candidate-facing evidence projection."""
from dataclasses import dataclass, replace
from pathlib import PurePosixPath

from .identity import ContractError, strict_object

PRODUCT = 'product-candidate'
DEVINFRA = 'devinfra'
WORLDS = frozenset({PRODUCT, DEVINFRA})
CATALOG_SCHEMA_VERSION = 2

SELF_TEST_FAMILY_IDS = ('dev.basetemp_privilege_isolation', 'dev.catalog_map_consistency', 'dev.dependency_surface_preflight', 'dev.dev_binary_channel', 'dev.drill_assign_sync', 'dev.drill_control_state', 'dev.drill_harness', 'dev.drill_lifecycle_status', 'dev.drill_park', 'dev.drill_retire_recover', 'dev.drill_selfcheck', 'dev.drill_t3_orchestration', 'dev.environment_mutation', 'dev.gate_declaration', 'dev.gate_evidence_verified', 'dev.integration_candidate_state_machine', 'dev.lane_provenance', 'dev.lanes_fact_sheet_consistency', 'dev.mirror_parity', 'dev.mutation_sentinel', 'dev.quality_engine_core', 'dev.quality_engine_tests', 'dev.quality_gate_timing', 'dev.quality_node_trace', 'dev.run_result_contract', 'dev.session_write_boundary', 'dev.shell_python_identity', 'dev.t0_parallel_policy', 'dev.worktree_mode_observation', 'e3.comms_harness_capture')
PRODUCT_FAMILY_IDS = ('dev.master_guard_hooks', 'assessment.contracts', 'assessment.evaluation_pipeline', 'config.direct_env_registration', 'config.runtime_configuration_contract', 'cross.action_parameter_parity', 'cross.adapter_parity', 'cross.contract_declaration_surface', 'cross.failure_vocabulary', 'cross.governance_diagnostics', 'cross.governance_library_surface', 'cross.persistence_library_surface', 'cross.runtime_config_surface', 'cross.tool_catalog', 'cross.tool_failure_surface', 'cross.ui_dto_discipline', 'cross.ui_endpoint_dto_discipline', 'cross.worker_tool_surface', 'cross.world_lock_parity', 'dev.consumer_map_parity', 'dev.ownership_ratchet', 'dev.quality_catalog', 'dev.release_tooling', 'ec_bootstrap.real_observation_contract', 'ec_bootstrap.start_decision_core', 'ec_contracts.declaration_authority', 'ec_device_agents.target_launch_contract', 'ec_mainhost_lifecycle.process_lifecycle_authority', 'ec_profiles.desired_release_convergence', 'ec_registry.instance_lifecycle_authority', 'ec_router.runtime_orchestration', 'ec_ui.behavior', 'ec_ui.completion', 'ec_ui.pending', 'ec_ui.runtime', 'ec_workerbee.tool_execution_contract', 'epoptis.dependency_reporting', 'epoptis.real_observation_contract', 'governance.ops_authorization', 'governance.session_approval_poll', 'm2.action_vocabulary', 'm2.batch_preflight', 'm2.caller_gate', 'm2.capability_gate', 'm2.component_journey', 'm2.config_dynamic_endpoint', 'm2.confirmation_lifecycle', 'm2.correlation', 'm2.discovery', 'm2.displaced_s1_evidence', 'm2.execute_dto', 'm2.governance_bundle', 'm2.identity_binding', 'm2.instance_selection', 'm2.package_surface', 'm2.poll_projection', 'm2.profile_dto', 'm2.result_capture', 'm2.result_store_durability', 'm2.result_wire_contracts', 'm2.routing', 'm2.s2_forwarding', 'm2.s5_forwarding', 'm2.sessions', 'm2.thin_boundary_sentinel', 'm2.validation_outcome', 'm2.worker_policy_actions', 'mk.governance_authority', 'persistence.managed_database_lifecycle', 's1.file_action_executor', 's1.file_io_search_resource_bounds', 's1.http_projection', 's1.mcp_projection', 's1.package_surface', 's1.pending_write_integrity', 's1.persistence_bootstrap', 's1.ui_dto_response_shape', 's1.workspace_path_containment', 's1.workspace_root_isolation', 'shared.input_bound_parity', 'shared.tool_catalog_contract',
    'e3_devtools.repository_hygiene', 'e3_comms_harness.residual_tests', 'e3_devtools.residual_tests', 'm2.residual_tests', 's1.residual_tests')


@dataclass(frozen=True)
class RepositorySelector:
    family_id: str
    kind: str
    logical: str
    world: str
    physical: str
    product_selectors: tuple[str, ...] = ()

    def __post_init__(self):
        if not all(isinstance(value,str) and value for value in (self.family_id,self.kind,self.logical,self.world,self.physical)):
            raise ContractError('INVALID_REPOSITORY_SELECTOR')
        if self.world not in WORLDS:
            raise ContractError('UNKNOWN_REPOSITORY_WORLD: '+str(self.world))
        if self.kind not in ('trigger','member','full_pytest_exclusion','complete_guard_trigger') or not self.family_id or not self.logical:
            raise ContractError('INVALID_REPOSITORY_SELECTOR')
        if not isinstance(self.product_selectors,tuple) or not all(isinstance(value,str) and value for value in self.product_selectors):
            raise ContractError('INVALID_PRODUCT_PROJECTION')
        for selector in (self.physical,*self.product_selectors):
            path=selector.partition('::')[0]
            if not path or '\\' in path or ':' in path or PurePosixPath(path).is_absolute() or '..' in PurePosixPath(path).parts:
                raise ContractError('REPOSITORY_SELECTOR_ESCAPE: '+selector)
        if not isinstance(self.product_selectors,tuple) or len(set(self.product_selectors))!=len(self.product_selectors):
            raise ContractError('INVALID_PRODUCT_PROJECTION')
        if any(item!=self.physical and not item.startswith(self.physical+'::') and not item.startswith(self.physical+'/') for item in self.product_selectors):
            raise ContractError('PRODUCT_PROJECTION_WIDENS_MEMBER')
        if self.kind in ('trigger','complete_guard_trigger') and self.product_selectors:
            raise ContractError('trigger cannot declare member projection')

    @property
    def key(self): return self.family_id,self.kind,self.logical

    def to_dict(self):
        return dict(family_id=self.family_id,kind=self.kind,logical=self.logical,world=self.world,
                    physical=self.physical,product_selectors=list(self.product_selectors))

    @classmethod
    def from_dict(cls,value):
        item=strict_object(value,required=('family_id','kind','logical','world','physical','product_selectors'),contract='RepositorySelector')
        if not isinstance(item['product_selectors'],list): raise ContractError('product_selectors must be an array')
        return cls(item['family_id'],item['kind'],item['logical'],item['world'],item['physical'],tuple(item['product_selectors']))


def require_catalog_schema(value):
    if type(value) is not int or value!=CATALOG_SCHEMA_VERSION:
        raise ContractError(f'unsupported EvidenceCatalog schema_version {value!r}; supported=[2]')
    return value


def validate_declarations(families,declarations):
    expected={(f.id,'trigger',t) for f in families for t in f.triggers}|{(f.id,'member',m.id) for f in families for m in f.members}
    if any(f.id=='dev.quality_catalog' for f in families):expected.add(('dev.quality_catalog','complete_guard_trigger','**/*.py'))
    if not isinstance(declarations,tuple) or not all(isinstance(d,RepositorySelector) for d in declarations):
        raise ContractError('REPOSITORY_DECLARATIONS_REQUIRED')
    for family in families:
        if family.id in {'dev.quality_catalog','dev.consumer_map_parity'} and not any(d.kind=='member' and d.family_id==family.id and d.product_selectors for d in declarations):
            raise ContractError('EMPTY_PRODUCT_PROJECTION: '+family.id)
    keys=[d.key for d in declarations]
    if any(d.kind=='full_pytest_exclusion' and (d.world!=PRODUCT or d.family_id not in {f.id for f in families} or d.product_selectors) for d in declarations):
        raise ContractError('INVALID_PRODUCT_SELF_TEST_EXCLUSION')
    if len(set(keys))!=len(keys): raise ContractError('DUPLICATE_REPOSITORY_DECLARATION')
    if any(d.kind=='complete_guard_trigger' and (d.family_id!='dev.quality_catalog' or d.world!=PRODUCT or d.physical!='**/*.py' or d.logical!=d.physical or d.product_selectors) for d in declarations): raise ContractError('INVALID_COMPLETE_GUARD_TRIGGER')
    if {key for key in keys if key[1]!='full_pytest_exclusion'}!=expected: raise ContractError('REPOSITORY_DECLARATIONS_INCOMPLETE: '+str(sorted(expected-set(keys))))
    require_honest_exclusions(families,declarations)


def _overlaps(a,b):
    from .member_coverage import selector_matches_nodeid
    return selector_matches_nodeid(a,b) or selector_matches_nodeid(b,a)


def require_honest_exclusions(families,declarations):
    """A full-pytest exclusion may hide only declared self-tests inside a complete owner's folder.

    Two refusals. An exclusion overlapping a product member's selector deselects
    evidence a product Family claims -- in either direction: the exclusion inside
    the member, or the member inside the exclusion. And an exclusion outside every
    residual folder deselects tests no owner accounts for, so the T3 census can
    never see them: that is how a dead or misplaced name hid a future file. Inside
    a residual folder the exclusion is the owner's explicit self-test carve-out,
    and the residual member (a directory) is the one selector it may overlap.
    """
    residual={s for d in declarations if d.kind=='member' and d.world==PRODUCT
              and d.family_id.endswith(RESIDUAL_FAMILY_SUFFIX) for s in d.product_selectors}
    claimed=[(d.family_id,s) for d in declarations if d.kind=='member' and d.world==PRODUCT
             and not d.family_id.endswith(RESIDUAL_FAMILY_SUFFIX) for s in d.product_selectors]
    for d in declarations:
        if d.kind!='full_pytest_exclusion': continue
        hidden=sorted(f'{family}:{selector}' for family,selector in claimed if _overlaps(d.physical,selector))
        if hidden:
            raise ContractError('EXCLUSION_HIDES_PRODUCT_EVIDENCE: '+d.physical+' -> '+', '.join(hidden))
        if not any(_overlaps(root,d.physical) and d.physical!=root for root in residual):
            raise ContractError('EXCLUSION_OUTSIDE_COMPLETE_OWNER: '+d.physical)


COMMS_PRODUCT_CLASSES = ("TestSerializationAnchors","TestPerToolAllowance","TestBl084ToolsAreServed","TestFrameworkStructure","TestCaptureMirrorsLiveCodePaths")
COMMS_SELF_CLASSES = ("TestFrozenMethod","TestCaptureCompleteness","TestDiffHazardRules","TestDiffVerdict","TestTokenizeIsLazy","TestCommandLine")
BATTERY_SELF_CLASSES = ("TestBatteryFile","TestPromptsAreVerbatim","TestRootCoverage","TestSubstitution","TestScratchBuilder","TestSummaryExtraction","TestWriteGrantPrecondition")

# DevInfra self-test modules the catalog still names by their legacy product path
# under `Gepetto/E3/devtools/tests`. Only these names relocate: any other file in
# that folder is product evidence of the complete `E3.DevTools` owner, so a new
# product test there can never be silently turned into a DevInfra selector.
DEVINFRA_DEVTOOLS_TESTS = frozenset({'dev_lanes_harness.py','test_dev_lanes_dependency.py','test_dev_lanes_fact_sheet.py','test_dev_lanes_forbidden.py','test_dev_lanes_gate.py','test_dev_lanes_hooks.py','test_dev_lanes_mutation.py','test_dev_lanes_state.py','test_env_guard.py','test_fetch_dev_binaries.py','test_lane_exec.py','test_mirror_parity.py','test_ownership_ratchet.py','test_provenance.py'})

# A complete owner's residual Family (`catalog_owners`) owns, and an owner sweep
# runs, every test under the owner's folder; the suffix is how the exclusion guard
# below recognises it.
RESIDUAL_FAMILY_SUFFIX = '.residual_tests'

def maintained_location(selector):
    path,sep,suffix=selector.partition('::')
    retained=path.rsplit('/',1)[-1]
    if path.startswith('tests/'): return DEVINFRA,selector
    if path=='Gepetto/E3/quality/catalog_consumers.json': return PRODUCT,selector
    if path in {'Gepetto/E3/quality/tests/consumer_map.py','Gepetto/E3/quality/tests/catalog_map.py'}:
        return DEVINFRA,'gepetto_devinfra/quality/'+retained+(sep+suffix if sep else '')
    if path=='Gepetto/E3/devtools/tests/test_dep_surface.py' and suffix and not suffix.startswith('TestWorldLockParity'):
        return DEVINFRA,'tests/devtools/test_dep_surface.py'+sep+suffix
    if path=='Gepetto/E3/devtools/tests' or path.startswith('Gepetto/E3/devtools/tests/'):
        if path.rsplit('/',1)[0]=='Gepetto/E3/devtools/tests' and retained in DEVINFRA_DEVTOOLS_TESTS:
            return DEVINFRA,'tests/devtools/'+retained+(sep+suffix if sep else '')
        return PRODUCT,selector
    for legacy,physical in (('Gepetto/E3/quality/tests','tests/quality'),('Gepetto/E3/tests','tests/drills'),('Gepetto/E3/quality','gepetto_devinfra/quality'),('Gepetto/E3/devtools/provenance.py','gepetto_devinfra/devtools/provenance.py'),('Gepetto/E3/devtools/env_guard.py','gepetto_devinfra/devtools/env_guard.py'),('Gepetto/E3/devtools/dep_surface.py','gepetto_devinfra/devtools/dep_surface.py')):
        if path==legacy or path.startswith(legacy+'/'):
            return DEVINFRA,physical+path[len(legacy):]+(sep+suffix if sep else '')
    if path.startswith('docs/quality/') or path.startswith('tools/dev-lanes') or path in {'tools/lane-exec.ps1','tools/fetch_dev_binaries.py','tools/bin/manifest.toml'}:
        return DEVINFRA,selector
    return PRODUCT,selector


# Only declarations which measure candidate facts are projected into product plans.
# The complete original modules remain collected by Lane-9 self-proof.
CONSUMER_PRODUCT_NODES = (
    'TestParity::test_committed_map_is_what_the_graph_produces',
    'TestParity::test_the_file_is_lf_only_and_tracked_as_such',
    'TestParity::test_the_map_holds_every_static_edge',
    'TestParity::test_bare_sys_path_imports_are_edges',
    'TestParity::test_declared_fixture_providers_are_providers',
    'TestClosure::test_no_mapped_module_has_a_hole',
    'TestClosure::test_every_direct_test_consumer_runs_in_the_producers_plan',
    'TestClosure::test_the_named_anchor_selects_its_consumers',
    'TestWorldReach::test_the_nine_former_triggers_stay_reached',
    'TestWorldReach::test_f_b_a_transitively_executed_module_runs_the_assessment_world',
)
CATALOG_PRODUCT_NODES = {
    'test_bootstrap_catalog.py': (
        'TestCompletenessPartition::test_nothing_owned_is_unmapped',
        'TestCompletenessPartition::test_nothing_collected_is_unowned',
        'TestCompletenessPartition::test_the_collected_set_is_not_trivially_small',
        'TestStructuralCompleteness::test_no_conftest_is_required_under_the_boundary',
    ),
    'test_capability_catalog.py': (
        'TestCompletenessPartition::test_nothing_owned_is_unmapped',
        'TestCompletenessPartition::test_nothing_collected_is_unowned',
        'TestCompletenessPartition::test_every_consumer_selector_lies_outside_the_boundary',
        'TestCompletenessPartition::test_the_collected_set_is_not_trivially_small',
        'TestConsumedApiRestoresItsConsumers::test_a_worker_surface_change_runs_every_consumer',
        'TestConsumedApiRestoresItsConsumers::test_a_governance_surface_change_runs_every_consumer',
        'TestConsumedApiRestoresItsConsumers::test_a_declaration_surface_change_runs_every_consumer',
        'TestConsumedApiRestoresItsConsumers::test_a_failure_surface_change_runs_every_consumer',
        'TestConsumedApiRestoresItsConsumers::test_a_runtime_config_change_runs_every_consumer',
        'TestConsumedApiRestoresItsConsumers::test_a_persistence_surface_change_runs_every_consumer',
        'TestConsumedApiRestoresItsConsumers::test_a_transitively_consumed_module_is_not_bounded',
    ),
    'test_consumer_containment.py': (
        'test_no_new_external_production_relation_can_hide_behind_complete_true',
        'test_m2_service_keeps_its_foreign_consumers_and_fixture',
    ),
    'test_cross_domain_catalog.py': (
        'TestCrossDomainFamilies::test_all_required_members_resolve_to_current_evidence',
    ),
    'test_devinfra_catalog.py': (
        'TestLiveDeselectionInteraction',
        'TestOwnershipInvariantIsReachable::test_the_ratchet_triggers_on_every_collected_test_module',
        'TestDirectoryScopedFamilies::test_hook_family_covers_every_hook_in_the_directory',
        'TestDirectoryScopedFamilies::test_the_offline_directory_carries_no_live_node_at_all',
        'TestDirectoryScopedFamilies::test_the_two_directories_partition_the_package',
        'TestDirectoryScopedFamilies::test_the_persistence_tree_carries_no_marker_to_deselect',
        'TestProcessDeselectionInvariant::test_every_required_member_declares_exactly_the_markers_it_carries',
    ),
    'test_m2_catalog.py': (
        'TestM2Families::test_every_required_member_resolves_to_existing_evidence',
        'TestM2CompletenessPartition::test_nothing_owned_is_unmapped',
        'TestM2CompletenessPartition::test_nothing_collected_is_unowned',
        'TestM2CompletenessPartition::test_the_partition_is_not_propped_up_by_foreign_coverage',
        'TestM2CompletenessPartition::test_the_collected_set_is_not_trivially_small',
        'TestM2ConsumerMembers::test_a_consumer_member_is_wiring_and_independent_never_an_oracle',
    ),
    'test_s1_catalog.py': (
        'TestFrozenFamilies::test_all_required_members_point_to_existing_evidence',
        'TestS1CompletenessPartition::test_nothing_owned_is_unmapped',
        'TestS1CompletenessPartition::test_nothing_collected_is_unowned',
        'TestS1CompletenessPartition::test_the_peers_are_load_bearing_together',
        'TestS1CompletenessPartition::test_the_peers_are_the_census_set_and_the_m2_only_nodes_stay_m2',
        'TestS1ConsumerMembers::test_a_consumer_member_is_wiring_and_independent_never_an_oracle',
    ),
    # UI candidate import/ownership assertions are already projected explicitly by
    # the four ec_ui.* families; their engine unit tests are not repeated here.
}


@dataclass(frozen=True)
class ScopedGuard:
    id: str
    domain: str
    property: str
    nodes: tuple[str, ...]


def scoped_guard_specs():
    from .catalog_capabilities import CAPABILITY_PREFIXES
    c=CATALOG_PRODUCT_NODES
    def nodes(module,targets):return tuple('tests/quality/'+module+'::'+node for node in targets)
    inventory=nodes('test_devinfra_catalog.py',tuple(n for n in c['test_devinfra_catalog.py'] if n.startswith(('TestLiveDeselectionInteraction','TestOwnershipInvariantIsReachable','TestProcessDeselectionInvariant'))))
    inventory+=nodes('test_cross_domain_catalog.py',c['test_cross_domain_catalog.py'])
    inventory+=nodes('test_capability_catalog.py',tuple(n for n in c['test_capability_catalog.py'] if n.startswith('TestConsumedApiRestoresItsConsumers')))
    out=[ScopedGuard('dev.quality_catalog.test_inventory','Gepetto/**',
        'The candidate root-world test inventory and required selectors have honest live/process marker declarations, complete ownership-trigger reach and resolvable consumer evidence.',inventory),
        ScopedGuard('dev.quality_catalog.bootstrap','Gepetto/EC/bootstrap/**',
        'Every candidate bootstrap path and collected test remains covered by its complete boundary, without an unaccounted conftest.',nodes('test_bootstrap_catalog.py',c['test_bootstrap_catalog.py']))]
    for owner,prefix in sorted(CAPABILITY_PREFIXES.items()):
        suffix=owner.lower().replace('.','_')
        targets=tuple(n+'['+owner+']' for n in c['test_capability_catalog.py'] if n.startswith('TestCompletenessPartition'))
        out.append(ScopedGuard('dev.quality_catalog.'+suffix,prefix+'**',
            'The candidate '+owner+' boundary completely maps its owned paths and collected nodes, with resolvable external consumer evidence.',nodes('test_capability_catalog.py',targets)))
    out.extend((
        ScopedGuard('dev.quality_catalog.m2','Gepetto/M2/**',
            'Candidate M2 ownership and collection form a complete honest partition, and its declared consumer evidence remains resolvable.',
            nodes('test_m2_catalog.py',c['test_m2_catalog.py'])+nodes('test_consumer_containment.py',('test_m2_service_keeps_its_foreign_consumers_and_fixture',))),
        ScopedGuard('dev.quality_catalog.s1','Gepetto/EC/file_service/**',
            'Candidate S1 paths, collected tests and displaced M2 peers retain their complete ownership partition and resolvable evidence.',nodes('test_s1_catalog.py',c['test_s1_catalog.py'])),
        ScopedGuard('dev.quality_catalog.hooks','.githooks/**',
            'Every candidate hook is reached by the real-byte product hook oracle, including future hook paths.',nodes('test_devinfra_catalog.py',('TestDirectoryScopedFamilies::test_hook_family_covers_every_hook_in_the_directory',))),
        ScopedGuard('dev.quality_catalog.reporting','Gepetto/Epoptis/dependency_reporting/**',
            'Candidate reporting test directories completely partition live and offline nodes without dishonest member deselection.',nodes('test_devinfra_catalog.py',('TestDirectoryScopedFamilies::test_the_offline_directory_carries_no_live_node_at_all','TestDirectoryScopedFamilies::test_the_two_directories_partition_the_package'))),
        ScopedGuard('dev.quality_catalog.persistence','Gepetto/persistence/**',
            'The entire candidate persistence test directory carries no marker that would silently narrow its declared evidence.',nodes('test_devinfra_catalog.py',('TestDirectoryScopedFamilies::test_the_persistence_tree_carries_no_marker_to_deselect',))),
    ))
    return tuple(out)


def scoped_guard_families():
    from .contracts import (EvidenceFamily,EvidenceMember,EvidenceCategory,ObservationScope,
        EdgeQuality,MemberRole,MemberDerivation,SCHEMA_VERSION)
    return tuple(EvidenceFamily(schema_version=SCHEMA_VERSION,id=spec.id,property=spec.property,
        owner='E3',evidence_category=EvidenceCategory.DEVINFRA,observation_scope=ObservationScope.REPO_WIDE,
        triggers=(spec.domain,),edge_quality=EdgeQuality.DERIVABLE_COMPLETE,fallback=None,
        semantic_proof_required=True,non_vacuity_required=False,
        members=tuple(EvidenceMember('pytest:Gepetto/E3/quality/tests/'+node[len('tests/quality/'):],
            'pytest',MemberRole.ORACLE,MemberDerivation.INDEPENDENT,True) for node in spec.nodes)) for spec in scoped_guard_specs())


def maintained_declarations(families):
    out=[]
    for family in families:
        if family.id not in set(PRODUCT_FAMILY_IDS)|set(SELF_TEST_FAMILY_IDS)|{spec.id for spec in scoped_guard_specs()}:
            raise ContractError('FAMILY_AUDIENCE_UNDECLARED: '+family.id)
        for trigger in family.triggers:
            world,physical=maintained_location(trigger)
            out.append(RepositorySelector(family.id,'trigger',trigger,world,physical))
        for member in family.members:
            selector=member.id.partition(':')[2]
            world,physical=maintained_location(selector)
            projection=(physical,) if family.id in PRODUCT_FAMILY_IDS or family.id.startswith('dev.quality_catalog.') else ()
            if family.id=='dev.consumer_map_parity' and selector.endswith('test_consumer_map.py'):
                projection=tuple(physical+'::'+node for node in CONSUMER_PRODUCT_NODES)
            if family.id=='dev.quality_catalog':
                projection=(physical+'::test_no_new_external_production_relation_can_hide_behind_complete_true',) if physical=='tests/quality/test_consumer_containment.py' else ()
            if family.id in ('m2.component_journey','m2.worker_policy_actions') and selector=='Gepetto/E3/comms_harness/tests/test_comms_harness.py':
                projection=tuple(physical+'::'+name for name in COMMS_PRODUCT_CLASSES)
            out.append(RepositorySelector(family.id,'member',member.id,world,physical,projection))
    if 'dev.quality_catalog' in {f.id for f in families}:
        out.append(RepositorySelector('dev.quality_catalog','complete_guard_trigger','**/*.py',PRODUCT,'**/*.py'))
    if 'e3.comms_harness_capture' in {f.id for f in families}:
        for module,classes in [('test_comms_harness.py',COMMS_SELF_CLASSES),('test_run_battery.py',BATTERY_SELF_CLASSES)]:
            for name in classes:
                selector='Gepetto/E3/comms_harness/tests/'+module+'::'+name
                out.append(RepositorySelector('e3.comms_harness_capture','full_pytest_exclusion',selector,PRODUCT,selector))
    return tuple(sorted(out,key=lambda d:d.key))


@dataclass(frozen=True)
class ProjectedFamily:
    source: object
    members: tuple
    triggers: tuple
    product_node_selectors: tuple
    supplemental_guard: bool = False
    def __getattr__(self,name):
        if self.source.id=='dev.quality_catalog':
            if name=='edge_quality':
                from .contracts import EdgeQuality
                return EdgeQuality.DERIVABLE_COMPLETE
            if name=='fallback':return None
        return getattr(self.source,name)


class ProductCatalog:
    """A selection view keeps the serialized catalog identity unchanged."""
    def __init__(self,catalog):
        self.source=catalog
        self.repository_selectors=catalog.repository_selectors
        self.families=tuple(ProjectedFamily(f,tuple(m for m in f.members if self.declaration(f.id,'member',m.id).product_selectors),
            tuple(d.physical for d in catalog.repository_selectors if d.family_id==f.id and d.kind in ('trigger','complete_guard_trigger') and d.world==PRODUCT),
            tuple(selector for d in catalog.repository_selectors if d.family_id==f.id and d.kind=='member' and d.world==PRODUCT for selector in d.product_selectors),
            f.id=='dev.quality_catalog' or f.id.startswith('dev.quality_catalog.'))
            for f in catalog.families if not f.members or any(self.declaration(f.id,'member',m.id).product_selectors for m in f.members))
        self.machine_consumed_documents=tuple(d for d in catalog.machine_consumed_documents if any(x.kind=='trigger' and x.world==PRODUCT and x.physical==d for x in self.repository_selectors))
        retained={f.id for f in self.families}
        self.owner_boundaries=tuple(replace(b,blocking_family_ids=tuple(x for x in b.blocking_family_ids if x in retained),peer_family_ids=tuple(x for x in b.peer_family_ids if x in retained))
            for b in catalog.owner_boundaries if any(x in retained for x in b.blocking_family_ids))
    def __getattr__(self,name): return getattr(self.source,name)
    def declaration(self,family,kind,logical): return self.source.declaration(family,kind,logical)
    def world_for_candidate_path(self,path):
        if any(d.world==PRODUCT and d.kind in ("member","trigger") and d.physical.partition("::")[0]==path for d in self.repository_selectors):return PRODUCT
        return maintained_location(path)[0]
    def is_product_consumer(self,path):
        if self.world_for_candidate_path(path)!=PRODUCT:return False
        # A test module a product member executes is product evidence whatever a
        # self-test Family's triggers say about its folder. Test modules only: a
        # residual member selects a whole folder, production files included.
        if path.rsplit('/',1)[-1].startswith('test_') and any(
                base==path or path.startswith(base+'/') for f in self.families
                for base in (s.partition('::')[0] for s in f.product_node_selectors)):return True
        from .contracts import trigger_matches
        guards={'dev.quality_catalog',*(spec.id for spec in scoped_guard_specs())}
        bounds={f.id for f in self.source.families if f.id not in guards and any(
            self.declaration(f.id,'trigger',trigger).world==PRODUCT and
            not self.declaration(f.id,'trigger',trigger).physical.startswith('**/') and
            trigger_matches(self.declaration(f.id,'trigger',trigger).physical,path) for trigger in f.triggers)}
        retained={f.id for f in self.families}
        return not bounds or bool(bounds&retained)
    def family(self,family_id):
        for f in self.families:
            if f.id==family_id:return f
        raise ContractError('SELF_TEST_NOT_PRODUCT_EVIDENCE: '+family_id)
    def boundary(self,owner):return next((b for b in self.owner_boundaries if b.owner==owner),None)


def product_catalog(catalog):
    return catalog if isinstance(catalog,ProductCatalog) else ProductCatalog(catalog)
