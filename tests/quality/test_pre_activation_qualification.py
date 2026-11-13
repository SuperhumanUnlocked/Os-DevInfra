"""Qualification has selection parity, but never gate execution authority."""

import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from gepetto_devinfra.quality import (
    ContractError, EvidencePlan, GateLevel, IntegrationPolicy,
    validate_development_plan, validate_integration_plan,
)
from gepetto_devinfra.quality.execution import ExecutionReceipt
from gepetto_devinfra.quality.planner import ConsumerMap
from gepetto_devinfra.quality.qualification import qualify_development, qualify_integration
from tests.catalog_fixture import replace as replace_catalog
from tests.quality.test_tier_b import B_ONLY, MIXED, CANDIDATE, changeset, tier_catalog


def references(result):
    return {(ref.family_id, ref.member_id) for batch in result.selection.batches for ref in batch.members}


@pytest.mark.parametrize(('path', 'gate'), [('bounded.py', GateLevel.T1), ('unmapped.py', GateLevel.T2)])
def test_development_qualification_uses_actual_gate_binding(path, gate):
    catalog = tier_catalog()
    result = qualify_development(changeset(catalog, path), catalog, consumers=ConsumerMap())
    assert result.selection.requested_gate is gate
    assert ('bounded.pytest', 'pytest:' + MIXED) in references(result)
    assert ('bounded.b', 'pytest:' + B_ONLY) not in references(result)
    assert not isinstance(result, EvidencePlan)


@pytest.mark.parametrize('policy', [IntegrationPolicy.OFF, IntegrationPolicy.REQUIRE_FULL_PYTEST])
def test_t3_qualification_uses_same_policy_rewrite(policy):
    catalog = tier_catalog()
    result = qualify_integration(changeset(catalog), catalog, CANDIDATE,
                                 policy=policy, consumers=ConsumerMap())
    assert result.selection.requested_gate is GateLevel.T3
    assert ('bounded.pytest', 'pytest:' + MIXED) in references(result)
    assert ('bounded.b', 'pytest:' + B_ONLY) in references(result)
    assert any(batch.provider == 'full_pytest' for batch in result.selection.batches) is (
        policy is IntegrationPolicy.REQUIRE_FULL_PYTEST
    )


def test_qualification_cannot_be_parsed_or_validated_as_binding_evidence():
    catalog = tier_catalog()
    result = qualify_development(changeset(catalog), catalog, consumers=ConsumerMap())
    payload = json.loads(json.dumps(result.to_dict()))
    assert payload['qualification_only'] is True
    assert payload['execution_authority'] == 'none'
    assert not {'schema_version', 'plan_digest', 'tool_revision', 'export_content_identity'} & payload.keys()
    for parser in (EvidencePlan.from_dict, ExecutionReceipt.from_dict):
        with pytest.raises(ContractError):
            parser(payload)
    for value in (result, result.selection):
        with pytest.raises(ContractError, match='EvidencePlan'):
            validate_development_plan(value, catalog)
        with pytest.raises(ContractError, match='EvidencePlan'):
            validate_integration_plan(value, catalog, CANDIDATE, policy=IntegrationPolicy.OFF)


@pytest.mark.parametrize('mode', ['development', 'integration'])
def test_missing_product_data_refuses(mode, tmp_path):
    catalog = tier_catalog()
    call = qualify_development if mode == 'development' else qualify_integration
    args = (changeset(catalog), catalog) + (() if mode == 'development' else (CANDIDATE,))
    for options in ({}, {'product_root': tmp_path}, {'consumers': ConsumerMap.unavailable()}):
        with pytest.raises(ContractError, match='QUALIFICATION_PRODUCT_DATA_REQUIRED'):
            call(*args, **options)


def test_catalog_mismatch_is_not_a_qualification_success():
    catalog = tier_catalog()
    foreign = replace_catalog(catalog, families=tuple(
        replace(family, property=family.property + ' changed') for family in catalog.families
    ))
    with pytest.raises(ContractError, match='catalog_digest'):
        qualify_development(changeset(catalog), foreign, consumers=ConsumerMap())


def test_e2_still_rejects_an_incomplete_computed_selection(monkeypatch):
    from gepetto_devinfra.quality import planner
    catalog = tier_catalog()
    family = catalog.family('bounded.pytest')
    second = 'Gepetto/tests/test_second.py'
    family = replace(family, members=(*family.members, replace(family.members[0], id='pytest:' + second)))
    catalog = replace_catalog(catalog, families=tuple(
        family if item.id == family.id else item for item in catalog.families
    ))
    consumers = ConsumerMap(modules={'bounded.py': {'tests': (MIXED, second), 'production': (), 'providers': ()}})
    assert qualify_development(changeset(catalog), catalog, consumers=consumers)
    batches = planner._batches

    def omit_consumer(*args, **kwargs):
        return tuple(replace(batch, members=tuple(ref for ref in batch.members
                     if ref.member_id != 'pytest:' + second)) for batch in batches(*args, **kwargs))

    monkeypatch.setattr(planner, '_batches', omit_consumer)
    with pytest.raises(ContractError, match='PLAN_INCOMPLETE.*|CONSUMER_NOT_RUN'):
        qualify_development(changeset(catalog), catalog, consumers=consumers)


def test_binding_rejects_objects_that_could_inject_identity_arguments():
    from gepetto_devinfra.quality.planner import _bind_selection
    class Foreign:
        def _arguments(self):
            raise AssertionError('foreign binder hook must never execute')
    with pytest.raises(ContractError, match='internal selection'):
        _bind_selection(Foreign())


def test_real_source_qualifies_but_productive_plan_remains_export_bound(product_reference, tmp_path):
    # Fresh interpreter: no inherited test-fixture identity monkeypatch or
    # synthetic tool binding. The real product is read only, never activated.
    script = r'''
import json, sys
from pathlib import Path
from gepetto_devinfra import revisions
from gepetto_devinfra.quality import ExecutionContext, PrivilegeLevel, ChangeSet, SnapshotEntry, SnapshotArea, ChangeKind
from gepetto_devinfra.quality.identity import digest_content, ContractError
from gepetto_devinfra.quality.source import collect_development_changeset
from gepetto_devinfra.quality.planner import plan_development
from gepetto_devinfra.quality.integration import candidate_fingerprint, plan_integration
from gepetto_devinfra.quality.qualification import qualify_development, qualify_integration
from tests.catalog_support import offline_catalog
from tests.product_reference import configure
root=Path(sys.argv[1])
configure(root,sys.argv[2])
context=ExecutionContext(lane_id='9',worktree_identity=str(root),privilege=PrivilegeLevel.STANDARD,interpreter_identity=sys.argv[2]+'|3.14',execution_owner='EX2',serialized=False)
catalog=offline_catalog(context)
binding_before=revisions.selected_binding(root,binary_names=())['binding']
snapshot=collect_development_changeset(root,catalog.digest,base_ref='HEAD')
path='Gepetto/EC/registry/tests/test_launch_schema.py'
change=ChangeSet.create(base_identity=snapshot.base_identity,head_identity=snapshot.head_identity,catalog_digest=catalog.digest,entries=(SnapshotEntry(path,SnapshotArea.INDEX,ChangeKind.MODIFIED,digest_content((root/path).read_bytes()),'100644'),))
development=qualify_development(change,catalog,product_root=root)
fingerprint=candidate_fingerprint(root)
integration=qualify_integration(change,catalog,fingerprint,product_root=root)
assert development.selection.family_ids and integration.selection.family_ids
refusals={}
for label,call,args in [('development',plan_development,(change,catalog)),('integration',plan_integration,(change,catalog,fingerprint))]:
    try:
        call(*args,product_root=root)
    except ContractError as error:
        assert 'EXECUTED_EXPORT_MISMATCH' in str(error), str(error)
        refusals[label]=str(error)
    else:
        raise AssertionError('unselected source created a productive plan')
assert revisions.selected_binding(root,binary_names=())['binding']==binding_before
print(json.dumps({'development':development.to_dict(),'integration':integration.to_dict(),'productive_refusals':refusals,'product_head':snapshot.head_identity,'unchanged_selected_binding':binding_before}))
'''
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', GEPETTO_PRODUCT_ROOT=str(product_reference.root),
               PYTHONPATH=str(Path(__file__).resolve().parents[2]))
    completed = subprocess.run([sys.executable, '-B', '-c', script, str(product_reference.root),
                                str(product_reference.python)], env=env, capture_output=True,
                               text=True, timeout=150)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    result = json.loads(completed.stdout)
    assert result['development']['qualification_only'] and result['integration']['qualification_only']
    assert set(result['productive_refusals']) == {'development', 'integration'}
    assert all('EXECUTED_EXPORT_MISMATCH' in text for text in result['productive_refusals'].values())
    (tmp_path / 'real-qualification.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
