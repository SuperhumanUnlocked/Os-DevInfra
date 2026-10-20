"""D-14 candidate selection, explicit worlds and verified-export execution."""
from dataclasses import replace
import ast
import json
import os
from pathlib import Path
import subprocess
import sys
import tomllib

import pytest

from gepetto_devinfra.quality import (representative_catalog, ExecutionContext, PrivilegeLevel,
    ChangeSet, SnapshotEntry, SnapshotArea, ChangeKind, digest_content, plan_development,
    plan_integration, IntegrationPolicy, EvidenceCatalog, ContractError)
from gepetto_devinfra.quality.catalog_map import context
from gepetto_devinfra.quality.execution import build_provider_invocation
from gepetto_devinfra.quality.repository_policy import (PRODUCT, DEVINFRA, SELF_TEST_FAMILY_IDS,
    RepositorySelector, product_catalog, COMMS_PRODUCT_CLASSES, COMMS_SELF_CLASSES)
from gepetto_devinfra.quality.planner import ConsumerMap
from gepetto_devinfra.quality.member_coverage import selector_matches_nodeid, node_trace_path, load_reported_nodeids
from tests.process_support import TOOL_ROOT, seed_product, install_fixture_interpreters, install_tool_export
from tests.test_run_bindings import state
from gepetto_devinfra import revisions


@pytest.fixture
def catalog(): return representative_catalog(context())


def change(catalog,path):
    entry=SnapshotEntry(path,SnapshotArea.WORKTREE,ChangeKind.MODIFIED,digest_content(b'synthetic candidate'),'100644')
    return ChangeSet.create(base_identity='base:worlds',head_identity='head:worlds',entries=(entry,),catalog_digest=catalog.digest)


def plan(catalog,path): return plan_development(change(catalog,path),catalog,consumers=ConsumerMap.unavailable())


@pytest.mark.parametrize('path',['Gepetto/M2/service.py','Gepetto/EC/workerbee/tool_schema.py','alien/unmapped.bin'])
def test_product_plans_never_select_self_tests(catalog,path):
    result=plan(catalog,path)
    assert not set(result.family_ids)&set(SELF_TEST_FAMILY_IDS)
    assert all(not set(m.family_id for m in batch.members)&set(SELF_TEST_FAMILY_IDS) for batch in result.batches)


@pytest.mark.parametrize('path,family',[('Gepetto/E3/devtools/ownership_inventory.json','dev.ownership_ratchet'),
    ('tools/lane-exec.ps1','dev.product_launchers'),('.githooks/pre-push','dev.master_guard_hooks'),
    ('Gepetto/M2/service.py','dev.consumer_map_parity'),('Gepetto/M2/service.py','dev.quality_catalog')])
def test_product_properties_keep_their_guard(catalog,path,family):
    result=plan(catalog,path)
    assert family in result.family_ids
    assert any(ref.family_id==family for batch in result.batches for ref in batch.members)


def test_unknown_product_path_keeps_global_fail_closed(catalog):
    result=plan(catalog,'unregistered/unknown.bin')
    assert result.requested_gate.value=='T2'
    assert any(reason.code.value=='UNMAPPED_CHANGED_PATH' for reason in result.reasons)
    assert set(result.family_ids)=={f.id for f in product_catalog(catalog).families}


@pytest.mark.parametrize('version',[None,1,True,3])
def test_catalog_v1_and_unknown_schemas_have_no_compatibility_path(catalog,version):
    value=catalog.to_dict();value['schema_version']=version
    with pytest.raises(ContractError,match='schema_version'):EvidenceCatalog.from_dict(value)


@pytest.mark.parametrize('damage',['missing-field','missing-entry','unknown-world','duplicate','escaped','widened'])
def test_repository_world_contract_fails_closed(catalog,damage):
    value=catalog.to_dict();rows=value['repository_selectors']
    if damage=='missing-field': del value['repository_selectors']
    elif damage=='missing-entry': rows.pop()
    elif damage=='unknown-world': rows[0]['world']='source-checkout'
    elif damage=='duplicate': rows.append(rows[0])
    elif damage=='escaped': rows[0]['physical']='../outside.py'
    else:
        row=next(r for r in rows if r['kind']=='member');row['product_selectors']=['foreign.py']
    with pytest.raises(ContractError):EvidenceCatalog.from_dict(value)


def test_catalog_roundtrip_world_identity_and_distinct_fact_sheets(catalog):
    assert EvidenceCatalog.from_dict(catalog.to_dict()).to_dict()==catalog.to_dict()
    assert EvidenceCatalog.from_dict(catalog.to_dict()).digest==catalog.digest
    declaration=catalog.declaration('dev.lanes_fact_sheet_consistency','trigger','tools/dev-lanes.FACT_SHEET.md')
    assert declaration.world==DEVINFRA
    assert (TOOL_ROOT/declaration.physical).is_file()
    assert declaration.physical=='tools/dev-lanes.FACT_SHEET.md'
    assert not any(declaration.physical in f.triggers for f in product_catalog(catalog).families)
    altered=replace(declaration,world=PRODUCT)
    changed=replace(catalog,repository_selectors=tuple(altered if r==declaration else r for r in catalog.repository_selectors))
    assert changed.digest!=catalog.digest


@pytest.mark.parametrize('family',['dev.consumer_map_parity','dev.quality_catalog'])
def test_projection_is_explicit_nonempty_and_excluded_members_are_lane9_nodes(catalog,family):
    f=catalog.family(family)
    rows=[catalog.declaration(f.id,'member',m.id) for m in f.members]
    assert any(row.product_selectors for row in rows)
    paths=sorted({row.physical.partition('::')[0] for row in rows if row.world==DEVINFRA})
    result=subprocess.run([sys.executable,'-B','-m','pytest','--collect-only','-q','-p','no:cacheprovider',*paths],
        cwd=TOOL_ROOT,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},capture_output=True,text=True,timeout=120)
    assert result.returncode==0,result.stdout[-2500:]+result.stderr[-1000:]
    nodes={line.strip() for line in result.stdout.splitlines() if line.startswith('tests/') and '::' in line}
    assert nodes
    for row in rows:
        if row.world!=DEVINFRA:continue
        owned={node for node in nodes if selector_matches_nodeid(row.physical,node)}
        assert owned,(row,sorted(nodes)[:5])
        projected={node for node in owned if any(selector_matches_nodeid(sel,node) for sel in row.product_selectors)}
        for selector in row.product_selectors:
            assert any(selector_matches_nodeid(selector,node) for node in owned),(row,selector)
        assert owned-projected or row.product_selectors
    removed=tuple(replace(r,product_selectors=()) if r.family_id==family and r.kind=='member' else r for r in catalog.repository_selectors)
    with pytest.raises(ContractError,match='EMPTY_PRODUCT_PROJECTION'):replace(catalog,repository_selectors=removed)


def test_comms_product_node_coverage_survives_via_m2(catalog,product_reference):
    selector='Gepetto/E3/comms_harness/tests/test_comms_harness.py'
    result=subprocess.run([str(product_reference.python),'-B','-m','pytest','--collect-only','-q','-p','no:cacheprovider',selector],
        cwd=product_reference.root,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':str(product_reference.root)},
        capture_output=True,text=True,timeout=120)
    assert result.returncode==0,result.stdout[-2500:]+result.stderr[-1000:]
    nodes={line.strip() for line in result.stdout.splitlines() if line.startswith(selector+'::')}
    classes={node[len(selector+'::'):].split('::')[0] for node in nodes}
    assert classes==set(COMMS_PRODUCT_CLASSES)|set(COMMS_SELF_CLASSES)
    product_nodes={node for node in nodes if node.split('::')[1] in COMMS_PRODUCT_CLASSES}
    assert product_nodes
    for family in ('m2.component_journey','m2.worker_policy_actions'):
        declared=catalog.declaration(family,'member','pytest:'+selector)
        assert declared.world==PRODUCT
        assert all(any(selector_matches_nodeid(target,node) for target in declared.product_selectors) for node in product_nodes)
    excluded=[row.physical for row in catalog.repository_selectors if row.kind=='full_pytest_exclusion' and row.family_id=='e3.comms_harness_capture']
    assert excluded and all('::' in target for target in excluded)
    assert not any(selector_matches_nodeid(target,node) for node in product_nodes for target in excluded)
    assert all(any(selector_matches_nodeid(target,node) for target in excluded) for node in nodes-product_nodes)


def test_batches_are_homogeneous_and_tool_oracles_never_substitute_full(catalog):
    result=plan(catalog,'unmapped.py')
    for batch in result.batches:
        worlds={catalog.declaration(ref.family_id,'member',ref.member_id).world for ref in batch.members}
        assert len(worlds)==1
        if batch.provider=='full_pytest':assert worlds=={PRODUCT}


def test_exclusion_policy_is_digest_bound_and_contains_no_comms_file_deselect(catalog):
    rows=catalog.repository_selectors
    exclusions=[row for row in rows if row.kind=='full_pytest_exclusion']
    assert exclusions and all(row.world==PRODUCT for row in exclusions)
    item=exclusions[0]
    changed=replace(catalog,repository_selectors=tuple(row for row in rows if row!=item))
    assert changed.digest!=catalog.digest
    assert all('::' in row.physical for row in exclusions if 'comms_harness' in row.physical)


@pytest.mark.parametrize('fault',[None,'tool-first','foreign-tool'])
def test_bound_export_product_oracle_executes_with_explicit_candidate(tmp_path,product_reference,fault):
    root=tmp_path/'candidate'
    seed_product(root)
    (root/'pyproject.toml').write_text("[project]\nname='candidate'\nversion='0'\nrequires-python='>=3.14,<3.15'\n",encoding='utf-8')
    (root/'uv.lock').write_text('version = 1\npackage = []\n',encoding='utf-8')
    tools=root/'tools';tools.mkdir()
    for name in ('dev-lanes.ps1','lane-exec.ps1'):
        (tools/name).write_bytes((product_reference.root/'tools'/name).read_bytes())
    subprocess.run(['git','init','-b','master',str(root)],check=True,capture_output=True)
    canonical=install_fixture_interpreters(root)
    install_tool_export(root)
    selected=revisions.selected_binding(root)
    revisions.acquire_run(root,state(),selected['export'])
    code=r"""
import json,sys
from pathlib import Path
from dataclasses import replace
from gepetto_devinfra.quality import *
from gepetto_devinfra.quality.planner import ConsumerMap
from gepetto_devinfra.quality.execution import build_provider_invocation,run_product_pytest,TimeoutDecision
from gepetto_devinfra.quality.member_coverage import require_bound_member_coverage,node_trace_path,load_reported_nodeids
from gepetto_devinfra import revisions
root=Path(sys.argv[1]);canonical=Path(sys.executable);basetemp=Path(sys.argv[2])
from gepetto_devinfra.devtools.provenance import check
import gepetto_devinfra
guard=check(root,tool_root=Path(gepetto_devinfra.__file__).resolve().parents[1])
assert guard.ok,guard.render()
ctx=ExecutionContext('1',str(root),PrivilegeLevel.STANDARD,str(canonical)+'|3.14','oracle-proof',False)
catalog=representative_catalog(ctx)
node='tests/test_product_launchers.py::test_executed_floor_refuses_before_selection[lane-exec.ps1]'
rows=tuple(replace(row,product_selectors=(node,)) if row.family_id=='dev.product_launchers' and row.kind=='member' else row for row in catalog.repository_selectors)
catalog=replace(catalog,repository_selectors=rows)
entry=SnapshotEntry('tools/lane-exec.ps1',SnapshotArea.WORKTREE,ChangeKind.MODIFIED,digest_content(b'candidate'),'100644')
changes=ChangeSet.create(base_identity='base:synthetic',head_identity='head:synthetic',entries=(entry,),catalog_digest=catalog.digest)
plan=plan_development(changes,catalog,consumers=ConsumerMap.unavailable())
assert plan.family_ids==('dev.product_launchers',)
batch=plan.batches[0]
invocation=build_provider_invocation(plan=plan,batch=batch,actual_context=ctx,lane_root=root,canonical_python=canonical,powershell_path=Path('pwsh'),pytest_basetemp=basetemp,catalog=catalog)
result=run_product_pytest(invocation.argv,root,canonical,'root',inherit_addopts=False,timeout=TimeoutDecision(120,"synthetic oracle smoke"))
assert result.returncode==0,result.stdout+'\n'+result.stderr
require_bound_member_coverage(plan,batch,catalog=catalog)
print(json.dumps({'argv':invocation.argv,'nodes':load_reported_nodeids(node_trace_path(plan,batch)),'identity':revisions.executing_identity(root)}))
"""
    export=Path(selected['export'])
    entries=[str(root),str(export)]
    if fault=='tool-first':entries.reverse()
    elif fault=='foreign-tool':
        foreign=tmp_path/'foreign';(foreign/'gepetto_devinfra').mkdir(parents=True)
        (foreign/'gepetto_devinfra/__init__.py').write_text("raise RuntimeError('FOREIGN_TOOL_ORIGIN')",encoding='utf-8')
        entries=[str(root),str(foreign),str(export)]
    environment={**os.environ,'PYTHONPATH':os.pathsep.join(entries),'PYTHONDONTWRITEBYTECODE':'1','GEPETTO_PRODUCT_ROOT':str(root)}
    result=subprocess.run([str(canonical),'-B','-c',code,str(root),str(tmp_path/'provider-basetemp')],cwd=root,
        env=environment,capture_output=True,text=True,timeout=180)
    if fault:
        assert result.returncode!=0
        expected='PYTHONPATH does not begin with the lane root' if fault=='tool-first' else 'FOREIGN_TOOL_ORIGIN'
        assert expected in result.stdout+result.stderr
        return
    assert result.returncode==0,result.stdout[-5000:]+result.stderr[-2000:]
    measured=json.loads(result.stdout.splitlines()[-1])
    assert measured['identity']==[selected['binding']['revision'],selected['binding']['export_identity']]
    assert measured['argv'][0]==str(canonical)
    assert measured['argv'][measured['argv'].index('--product-root')+1]==str(root.resolve())
    assert measured['argv'][measured['argv'].index('--product-python')+1]==str(canonical.resolve())
    assert measured['nodes']==['devinfra/tests/test_product_launchers.py::test_executed_floor_refuses_before_selection[lane-exec.ps1]']


def test_aggregate_candidate_nodes_are_rebound_to_retained_families(catalog):
    """The audited candidate guard census is explicit; no directory-wide credit."""
    from gepetto_devinfra.quality.repository_policy import CATALOG_PRODUCT_NODES, CONSUMER_PRODUCT_NODES
    census={
        'tests/quality/'+module+'::'+node:'dev.quality_catalog'
        for module,targets in CATALOG_PRODUCT_NODES.items() for node in targets
    }
    census.update({'tests/quality/test_consumer_map.py::'+node:'dev.consumer_map_parity' for node in CONSUMER_PRODUCT_NODES})
    census['tests/quality/test_ui_catalog.py::TestBoundaryProof']='ec_ui.behavior'
    result=subprocess.run([sys.executable,'-B','-m','pytest','--collect-only','-q','-p','no:cacheprovider','tests/quality'],
        cwd=TOOL_ROOT,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},capture_output=True,text=True,timeout=120)
    assert result.returncode==0,result.stdout[-2500:]+result.stderr[-1000:]
    nodes={line.strip() for line in result.stdout.splitlines() if line.startswith('tests/quality/') and '::' in line}
    view=product_catalog(catalog)
    for selector,family in census.items():
        measured={node for node in nodes if selector_matches_nodeid(selector,node)}
        assert measured,selector
        assert family in {f.id for f in view.families}
        declared=[r for r in catalog.repository_selectors if (r.family_id==family or (family=='dev.quality_catalog' and r.family_id.startswith('dev.quality_catalog.'))) and r.kind=='member' and r.world==DEVINFRA]
        assert all(any(selector_matches_nodeid(target,node) for row in declared for target in row.product_selectors) for node in measured),(selector,family)
    for family in ('dev.quality_engine_core','dev.quality_engine_tests'):
        assert family not in {f.id for f in view.families}
        assert all(not catalog.declaration(family,'member',m.id).product_selectors for m in catalog.family(family).members)


@pytest.mark.parametrize('path,scope',[
    ('Gepetto/EC/bootstrap/plan.py','bootstrap'),
    ('Gepetto/M2/service.py','m2'),
    ('.githooks/pre-push','hooks'),
    ('Gepetto/persistence/store.py','persistence'),
])
def test_scoped_guards_have_one_domain_and_do_not_answer_ownership(catalog,path,scope):
    from gepetto_devinfra.quality.repository_policy import scoped_guard_specs
    from gepetto_devinfra.quality.contracts import trigger_matches
    result=plan(catalog,path)
    expected={spec.id for spec in scoped_guard_specs() if trigger_matches(spec.domain,path)}
    assert {f for f in result.family_ids if f.startswith('dev.quality_catalog.')}==expected
    assert 'dev.quality_catalog.'+scope in expected
    assert all(len(catalog.family(fid).triggers)==1 for fid in expected)
    assert not any(batch.provider=='full_pytest' for batch in result.batches)


def test_catalog_source_keeps_original_edge_and_ordinary_python_stays_bounded(catalog):
    from gepetto_devinfra.quality import EdgeQuality
    raw=catalog.family('dev.quality_catalog')
    assert raw.edge_quality is EdgeQuality.INCOMPLETE and raw.fallback=='GLOBAL'
    ordinary=plan(catalog,'Gepetto/EC/bootstrap/plan.py')
    assert ordinary.requested_gate.value=='T1'
    assert 'dev.quality_catalog' in ordinary.family_ids
    source=plan(catalog,'Gepetto/E3/quality/catalog.py')
    assert source.requested_gate.value=='T2'
    assert any(r.code.value=='CATALOG_CHANGE' for r in source.reasons)
    assert any(batch.provider=='full_pytest' for batch in source.batches)


def test_tool_only_consumer_is_not_a_product_hole_but_unknown_product_importer_is(catalog):
    from gepetto_devinfra.quality.planner import committed_consumer_map,consumer_closure
    from tests.product_reference import reference
    view=product_catalog(catalog)
    assert not view.is_product_consumer('Gepetto/E3/comms_harness/capture.py')
    assert view.is_product_consumer('Gepetto/E3/comms_harness/tests/test_comms_harness.py')
    source='Gepetto/EC/contracts/facet_model.py'
    current=committed_consumer_map(reference().root)
    row={'tests':(), 'providers':(), 'production':('Gepetto/E3/comms_harness/capture.py',)}
    tool=replace(current,modules={source:row})
    assert consumer_closure(view,tool,source).hole is None
    damaged=replace(current,modules={source:{**row,'production':('unmapped/product_importer.py',)}})
    assert 'no Family bounds importer' in consumer_closure(view,damaged,source).hole


@pytest.mark.parametrize('fault',[None,'missing','skipped'])
def test_each_explicit_projected_oracle_is_required(catalog,monkeypatch,fault):
    from gepetto_devinfra.quality import member_coverage as coverage
    result=plan(catalog,'Gepetto/EC/bootstrap/plan.py')
    batch=next(b for b in result.batches if any(r.family_id=='dev.consumer_map_parity' and 'test_consumer_map.py' in r.member_id for r in b.members))
    ref=next(r for r in batch.members if r.family_id=='dev.consumer_map_parity' and 'test_consumer_map.py' in r.member_id)
    isolated=replace(batch,members=(ref,))
    selectors=catalog.declaration(ref.family_id,'member',ref.member_id).product_selectors
    assert len(selectors)>1
    reported={'devinfra/'+sel:coverage.PASSED for sel in selectors}
    if fault=='missing':reported.pop('devinfra/'+selectors[-1])
    elif fault=='skipped':reported['devinfra/'+selectors[-1]]=coverage.SKIPPED
    monkeypatch.setattr(coverage,'load_reported_nodes',lambda path:reported)
    if fault:
        with pytest.raises(ContractError,match='reported no pytest node|only SKIPPED'):
            coverage.require_bound_member_coverage(result,isolated,catalog=catalog)
    else:coverage.require_bound_member_coverage(result,isolated,catalog=catalog)


@pytest.mark.parametrize('path',['Gepetto/EC/bootstrap/plan.py','alien/unmapped.bin'])
def test_t3_full_policy_covers_both_worlds_and_omits_no_product_guard_silently(catalog,path):
    from gepetto_devinfra.quality.integration import validate_integration_plan
    fingerprint='c'*64
    result=plan_integration(change(catalog,path),catalog,fingerprint,policy=IntegrationPolicy.REQUIRE_FULL_PYTEST)
    validate_integration_plan(result,catalog,fingerprint,policy=IntegrationPolicy.REQUIRE_FULL_PYTEST)
    omitted={reason.affected_surface for reason in result.reasons if reason.code.value=='DEVINFRA_ONLY_OMITTED'}
    expected={(f.id,m.id) for f in product_catalog(catalog).families for m in f.members
              if m.required and m.provider=='pytest' and f.id not in omitted and catalog.declaration(f.id,'member',m.id).world==DEVINFRA}
    actual={(r.family_id,r.member_id) for b in result.batches if b.provider=='pytest' for r in b.members
            if catalog.declaration(r.family_id,'member',r.member_id).world==DEVINFRA}
    assert actual==expected
    assert not set(SELF_TEST_FAMILY_IDS)&{r.family_id for b in result.batches for r in b.members}
    full=next(b for b in result.batches if b.provider=='full_pytest')
    assert all(catalog.declaration(r.family_id,'member',r.member_id).world==PRODUCT for r in full.members)
    assert not any(selector.startswith('tests/') for selector in full.deselected_selectors)
    if expected:
        tool=next(b for b in result.batches if b.provider=='pytest' and any(catalog.declaration(r.family_id,'member',r.member_id).world==DEVINFRA for r in b.members))
        remaining=tuple(b for b in result.batches if b!=tool)
        # Rebuild the digest so the policy-coverage check, rather than hashing, rejects it.
        from gepetto_devinfra.quality import EvidencePlan
        forged=EvidencePlan.create(requested_gate=result.requested_gate,lifecycle=result.lifecycle,
            source_identity=result.source_identity,catalog_digest=result.catalog_digest,
            family_ids=result.family_ids,triggered_family_ids=result.triggered_family_ids,
            reasons=result.reasons,batches=remaining,secondary_reasons=result.secondary_reasons,lock_deltas=result.lock_deltas)
        with pytest.raises(ContractError,match='missing required evidence|tool policy batch'):
            validate_integration_plan(forged,catalog,fingerprint,policy=IntegrationPolicy.REQUIRE_FULL_PYTEST)
