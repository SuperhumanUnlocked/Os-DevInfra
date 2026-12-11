"""Run-bound revision and cleanup proofs using disposable repositories only."""
import json
from pathlib import Path
import os
import time

import pytest

from os_devinfra import revisions as rev
from os_devinfra.quality.contracts import EvidencePlan, ContractError
from os_devinfra.quality.execution import ExecutionReceipt
from tests.test_revisions import candidate, git


def state():
    return {'schema_version': 1, 'run_id': 'run:synthetic', 'operation_kind': 'integrate',
            'phase': 'INTEGRATING', 'owner': {'pid': 1, 'host': 'synthetic', 'process_start_time': 'fixed'},
            'state_hashes': {'head': '0'*40, 'target_tip': None, 'return_tip': None, 'origin_master': None, 'index_state': 'CLEAN'}, 'timestamps': {'created': 'fixed', 'updated': 'fixed'}, 'integrate': {}}


def activated(candidate):
    source, sha, product, common, payload = candidate
    rev.activate(product, sha, source_root=source, binary_source=payload, pl=True)
    return rev.selected_binding(product)


def activate_b(candidate):
    source, sha, product, common, payload = candidate
    (source / 'engine.txt').write_text('tested B\n', encoding='utf-8')
    git(source, 'add', '.')
    git(source, 'commit', '-m', 'tested B')
    return rev.activate(product, git(source, 'rev-parse', 'HEAD'), source_root=source, pl=True)


def test_activation_change_does_not_rebind_active_or_recoverable_run(candidate):
    source, sha, product, common, payload = candidate
    a = activated(candidate)
    bound = rev.acquire_run(product, state(), a['export'])
    (source / 'engine.txt').write_text('new tested revision\n', encoding='utf-8')
    git(source, 'add', '.')
    git(source, 'commit', '-m', 'tested B')
    b_sha = git(source, 'rev-parse', 'HEAD')
    rev.activate(product, b_sha, source_root=source, binary_source=payload, pl=True)
    for phase in ('INTEGRATING', 'VERIFIED', 'SYNC_CONFLICT'):
        bound['phase'] = phase
        (common / 'gepetto-run-state.json').write_text(json.dumps(bound), encoding='utf-8')
        assert rev.selected_binding(product, require_run=True) == a
    (common / 'gepetto-run-state.json').unlink()
    b = rev.selected_binding(product)
    assert b['binding']['revision'] == b_sha
    assert rev.acquire_run(product, state(), b['export'])['devinfra'] == b['binding']


@pytest.mark.parametrize('fault', ['identity', 'binding', 'old_schema'])
def test_binding_refuses_bad_export_or_state(candidate, fault):
    source, sha, product, common, payload = candidate
    a = activated(candidate)
    value = rev.acquire_run(product, state(), a['export'])
    if fault == 'identity':
        value['devinfra']['export_identity'] = 'sha256:' + '0' * 64
    elif fault == 'binding':
        del value['devinfra']
    else:
        value['schema_version'] = 2
    (common / 'gepetto-run-state.json').write_text(json.dumps(value), encoding='utf-8')
    with pytest.raises(rev.RevisionError):
        rev.selected_binding(product, require_run=True)


def test_unactivated_acquisition_leaves_slot_absent(candidate):
    source, sha, product, common, payload = candidate
    with pytest.raises(rev.RevisionError, match='ACTIVATION_UNCONFIGURED'):
        rev.acquire_run(product, state(), source)
    assert not (common / 'gepetto-run-state.json').exists()


def test_activation_race_refuses_acquisition_from_previous_export(candidate):
    source, sha, product, common, payload = candidate
    a = activated(candidate)
    activate_b(candidate)
    with pytest.raises(rev.RevisionError, match='EXECUTED_EXPORT_MISMATCH'):
        rev.acquire_run(product, state(), a['export'])
    assert not (common / 'gepetto-run-state.json').exists()


@pytest.mark.parametrize('schema', [1, 2, 4, True, '3'])
def test_plan_refuses_every_non_v3_schema_before_shape(schema):
    with pytest.raises(ContractError, match='unsupported EvidencePlan'):
        EvidencePlan.from_dict({'schema_version': schema})


@pytest.mark.parametrize('schema', [1, 3, True, '2'])
def test_receipt_refuses_every_non_v2_schema_before_shape(schema):
    with pytest.raises(ContractError, match='unsupported ExecutionReceipt'):
        ExecutionReceipt.from_dict({'schema_version': schema})


@pytest.mark.parametrize('case', ['activated', 'active', 'recoverable_archive', 'corrupt', 'unbound', 'unknown_phase', 'kind_phase_mismatch'])
def test_cleanup_refuses_protected_or_ambiguous_exports(candidate, case):
    source, sha, product, common, payload = candidate
    a = activated(candidate)
    if case != 'activated':
        activate_b(candidate)
        value = state() | {'devinfra': a['binding']}
        path = common / 'gepetto-run-state.json'
        if case == 'recoverable_archive':
            path = common / 'gepetto-run-archive/run.json'
            path.parent.mkdir()
        if case == 'unbound': del value['devinfra']
        if case == 'unknown_phase': value['phase'] = 'FUTURE'
        if case == 'kind_phase_mismatch': value.update(operation_kind='assign', phase='ABORTED')
        path.write_text('{' if case == 'corrupt' else json.dumps(value), encoding='utf-8')
    with pytest.raises(rev.RevisionError):
        rev.cleanup(product, sha, pl=True)
    assert Path(a['export']).is_dir()


def test_cleanup_removes_only_unreferenced_export_and_retains_terminal_archive(candidate):
    source, sha, product, common, payload = candidate
    a = activated(candidate)
    activate_b(candidate)
    archive = common / 'gepetto-run-archive/run.json'
    archive.parent.mkdir()
    archive.write_text(json.dumps(state() | {'phase': 'ABORTED', 'devinfra': a['binding']}), encoding='utf-8')
    assert rev.cleanup(product, sha, pl=True) == {'removed_export': sha}
    assert not Path(a['export']).exists()
    assert archive.exists()


def test_cleanup_requires_explicit_pl_authority(candidate):
    source, sha, product, common, payload = candidate
    activated(candidate)
    with pytest.raises(rev.RevisionError, match='PL_AUTHORIZATION_REQUIRED'):
        rev.cleanup(product, sha)


def test_stale_cleanup_refuses_live_owner_and_unknown_stage(candidate):
    source, sha, product, common, payload = candidate
    activated(candidate)
    root = common / 'gepetto-devinfra'
    lock = root / ('a' * 40 + '.lock')
    lock.write_text(str(os.getpid()), encoding='ascii')
    os.utime(lock, (time.time() - 120,) * 2)
    with pytest.raises(rev.RevisionError, match='STALE_OWNER_ALIVE'):
        rev.cleanup(product, artifact=lock.name, pl=True)
    unknown = root / '.export-unknown'
    unknown.mkdir()
    with pytest.raises(rev.RevisionError, match='STALE_ARTIFACT_AMBIGUOUS'):
        rev.cleanup(product, artifact=unknown.name, pl=True)


def test_source_checkout_cannot_claim_an_executed_export_identity(candidate):
    source, sha, product, common, payload = candidate
    activated(candidate)
    with pytest.raises(rev.RevisionError, match='EXECUTED_EXPORT_MISMATCH'):
        rev.executing_identity(product)



@pytest.mark.parametrize('layout', ['os_devinfra', 'gepetto_devinfra'])
def test_executed_identity_is_checked_against_the_executing_package(candidate, layout):
    """D-16: the engine proves it runs from the selected export under its own package.

    An export of the current layout runs its own engine and gets its identity. With a
    pre-rename `gepetto_devinfra` export selected, this engine is not that export's and
    fails closed; such an export answers through its own engine.
    """
    import subprocess
    import sys
    source, _, product, _, payload = candidate
    if layout != 'os_devinfra':
        git(source, 'mv', 'os_devinfra', layout)
    (source / layout / 'revisions.py').write_bytes(Path(rev.__file__).read_bytes())
    git(source, 'add', '.')
    git(source, 'commit', '-m', layout)
    sha = git(source, 'rev-parse', 'HEAD')
    rev.activate(product, sha, source_root=source, binary_source=payload, pl=True)
    selected = rev.selected_binding(product)
    with pytest.raises(rev.RevisionError, match='EXECUTED_EXPORT_MISMATCH'):
        rev.executing_identity(product)
    probe = ("import sys; sys.path.insert(0, sys.argv[1]); "
             f"from {layout} import revisions as r; print(*r.executing_identity(sys.argv[2]))")
    run = subprocess.run([sys.executable, '-I', '-B', '-c', probe, selected['export'], str(product)],
                         capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert run.stdout.split() == [sha, selected['binding']['export_identity']]


def test_explicit_pl_cleanup_can_remove_only_proved_dead_control_lock(candidate):
    source, sha, product, common, payload = candidate
    activated(candidate)
    lock = common / 'gepetto-devinfra/control.lock'
    lock.write_text('2147483000', encoding='ascii')
    os.utime(lock, (time.time() - 120,) * 2)
    assert rev.cleanup(product, artifact='control.lock', pl=True) == {'removed_artifact': 'control.lock'}
    assert not lock.exists()
    assert rev.status(product)['export_state'] == 'VERIFIED'


def test_binary_consumer_checks_its_selected_manifest_slot(candidate):
    source, sha, product, common, payload = candidate
    a = activated(candidate)
    selected = rev.selected_binding(product, binary_names=('solo',))
    assert set(selected['binaries']) == {'solo'}
    Path(selected['binaries']['solo']).unlink()
    with pytest.raises(rev.RevisionError, match='BINARY_'):
        rev.selected_binding(product, binary_names=('solo',))



def test_verified_revision_module_refuses_a_foreign_loaded_engine_namespace(candidate, monkeypatch):
    import importlib.util
    import sys
    # Loaded in this process, so the inherited variable does not apply: without this
    # the loader caches bytecode inside the export and its inventory refuses.
    monkeypatch.setattr(sys, 'dont_write_bytecode', True)
    source, sha, product, common, payload = candidate
    (source / 'os_devinfra/revisions.py').write_bytes(Path(rev.__file__).read_bytes())
    git(source, 'add', '.')
    git(source, 'commit', '-m', 'tool verifier')
    sha = git(source, 'rev-parse', 'HEAD')
    rev.activate(product, sha, source_root=source, binary_source=payload, pl=True)
    path = common / 'gepetto-devinfra' / sha / 'os_devinfra/revisions.py'
    spec = importlib.util.spec_from_file_location('export_revision_probe', path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
        with pytest.raises(module.RevisionError, match='EXECUTED_MODULE_ORIGIN_MISMATCH'):
            module.executing_identity(product)
    finally:
        del sys.modules[spec.name]



def test_cleanup_refuses_ambiguous_targets_and_foreign_lock_names(candidate):
    source, sha, product, common, payload = candidate
    activated(candidate)
    with pytest.raises(rev.RevisionError, match='CLEANUP_TARGET_AMBIGUOUS'):
        rev.cleanup(product, sha, artifact='control.lock', pl=True)
    lock = common / 'gepetto-devinfra/foreign.lock'
    lock.write_text('2147483000', encoding='ascii')
    os.utime(lock, (time.time() - 120,) * 2)
    with pytest.raises(rev.RevisionError, match='STALE_ARTIFACT_AMBIGUOUS'):
        rev.cleanup(product, artifact=lock.name, pl=True)
    assert lock.is_file()



@pytest.mark.parametrize('reader', ['execution', 'integration'])
def test_contract_file_readers_refuse_duplicate_binding_keys(tmp_path, reader):
    from os_devinfra.quality import execution, integration
    path = tmp_path / 'ambiguous.json'
    path.write_text('{"tool_revision":"old","tool_revision":"new"}', encoding='utf-8')
    load = execution._strict_json_file if reader == 'execution' else integration._json_object
    with pytest.raises(ContractError, match='duplicate JSON contract key'):
        load(path)



def test_invalid_acquisition_never_publishes_a_control_slot(candidate):
    source, sha, product, common, payload = candidate
    a = activated(candidate)
    value = state()
    value['schema_version'] = True
    with pytest.raises(rev.RevisionError, match='RUN_STATE_INVALID'):
        rev.acquire_run(product, value, a['export'])
    assert not (common / 'gepetto-run-state.json').exists()


def test_cleanup_retains_exports_when_a_legacy_lock_makes_control_ambiguous(candidate):
    source, sha, product, common, payload = candidate
    activated(candidate)
    legacy = common / 'gepetto-integration.lock'
    legacy.write_bytes(b'{"phase":"VERIFIED"}')
    before = legacy.read_bytes()
    with pytest.raises(rev.RevisionError, match='CLEANUP_AMBIGUOUS'):
        rev.cleanup(product, sha, pl=True)
    assert legacy.read_bytes() == before
    assert (common / 'gepetto-devinfra' / sha).is_dir()
