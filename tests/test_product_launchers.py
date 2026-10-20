"""Real product launcher bytes dispatch only verified disposable exports."""
import base64
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import pytest

from gepetto_devinfra import revisions as rev
from tests.test_revisions import candidate, git
from tests.test_run_bindings import state
from tests.process_support import TOOL_ROOT, install_fixture_interpreters, install_tool_export, seed_product


NAMES = ('dev-lanes.ps1', 'lane-exec.ps1')


@pytest.fixture
def tmp_path():
    # Private Git archive repositories add several levels below each candidate;
    # pytest's provider/session/node prefix can exhaust Git for Windows' buffer.
    with tempfile.TemporaryDirectory(prefix='gdl-') as directory:
        yield Path(directory)


def invoke(launcher, params, cwd, shell='pwsh'):
    literal = json.dumps(params, ensure_ascii=True).replace("'", "''")
    command = ("$p=ConvertFrom-Json -AsHashtable '" + literal + "'; & '" +
               str(launcher).replace("'", "''") + "' @p; exit $LASTEXITCODE")
    encoded = base64.b64encode(command.encode('utf-16-le')).decode()
    return subprocess.run([shutil.which(shell), '-NoProfile', '-EncodedCommand', encoded],
                          cwd=cwd, capture_output=True, text=True, timeout=180)


@pytest.fixture
def launch_case(candidate, product_reference):
    source, sha, product, common, payload = candidate
    package = source / 'gepetto_devinfra'
    (package / 'revisions.py').write_bytes((TOOL_ROOT / 'gepetto_devinfra/revisions.py').read_bytes())
    launchers = product / 'tools'
    launchers.mkdir()
    for name in NAMES:
        raw = (product_reference.root / 'tools' / name).read_bytes()
        (launchers / name).write_bytes(raw)
        text = raw.decode('utf-8').replace('\r\n', '\n')
        params = text[text.index('param('):text.index('Set-StrictMode')]
        stub = params + "\nWrite-Output ('ARGS=' + (ConvertTo-Json -InputObject $PSBoundParameters -Depth 8 -Compress))\n"
        stub += "Write-Output 'REVISION=A'; Write-Output 'RESULT=PASS'; Write-Output 'EXIT_CODE=0'; Write-Output 'RUN_ID=run:delegate'; Write-Output 'RECEIPT_PATH=receipt'; exit 0\n"
        (source / 'tools' / name).write_bytes(stub.replace('\n','\r\n').encode())
    git(source, 'add', '.')
    git(source, 'commit', '-m', 'verified launcher targets A')
    sha = git(source, 'rev-parse', 'HEAD')
    selected = rev.activate(product, sha, source_root=source, binary_source=payload, pl=True)
    return source, product, common, payload, selected


def parameters(name, product):
    if name == 'dev-lanes.ps1':
        return {'Command': 'status', 'RepoRoot': str(product)}
    return {'LaneRoot': str(product), 'Gate': 'NoTest', 'Command': 'untouched command'}


def arguments(result):
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(next(line[5:] for line in result.stdout.splitlines() if line.startswith('ARGS=')))


@pytest.mark.parametrize('name', NAMES)
@pytest.mark.parametrize('phase', ['INTEGRATING', 'VERIFIED', 'SYNC_CONFLICT'])
def test_run_a_survives_activation_b_and_new_run_uses_b(launch_case, name, phase):
    source, product, common, payload, a = launch_case
    bound = rev.acquire_run(product, state(), a['export'])
    bound['phase'] = phase
    slot = common / 'gepetto-run-state.json'
    slot.write_text(json.dumps(bound), encoding='utf-8')
    for target in NAMES:
        p = source / 'tools' / target
        p.write_bytes(p.read_bytes().replace(b'REVISION=A', b'REVISION=B'))
    git(source, 'add', '.')
    git(source, 'commit', '-m', 'verified launcher targets B')
    rev.activate(product, git(source, 'rev-parse', 'HEAD'), source_root=source, pl=True)
    params = parameters(name, product) | {'CanonicalPython': sys.executable}
    active = invoke(product / 'tools' / name, params, product)
    arguments(active)
    assert 'REVISION=A' in active.stdout and 'REVISION=B' not in active.stdout
    assert json.loads(slot.read_text(encoding='utf-8')) == bound
    slot.unlink()
    fresh = invoke(product / 'tools' / name, params, product)
    arguments(fresh)
    assert 'REVISION=B' in fresh.stdout
    new = rev.acquire_run(product, state(), rev.selected_binding(product)['export'])
    assert new['devinfra']['revision'] != bound['devinfra']['revision']


@pytest.mark.parametrize('name', NAMES)
@pytest.mark.parametrize('fault,reason', [
    ('activation','ACTIVATION_UNCONFIGURED'), ('unbound','RUN_BINDING_MISSING'),
    ('ambiguous','duplicate control-state key'), ('state','RUN_STATE_AMBIGUOUS'),
    ('identity','RUN_BINDING_MISMATCH'), ('verifier','EXPORT_CONTENT_MISMATCH'),
    ('entrypoint','EXPORT_CONTENT_MISMATCH'), ('missing','EXPORT_MISSING'),
    ('python','CANONICAL_PYTHON_REQUIRED')])
def test_refusal_never_delegates(launch_case, name, fault, reason):
    source, product, common, payload, a = launch_case
    slot = common / 'gepetto-run-state.json'
    if fault == 'activation':
        git(product, 'config', '--local', '--unset', rev.REVISION_KEY)
    elif fault == 'unbound':
        slot.write_text('{}', encoding='utf-8')
    elif fault == 'ambiguous':
        slot.write_text('{"devinfra":{},"devinfra":{}}', encoding='utf-8')
    elif fault in ('state','identity'):
        value = rev.acquire_run(product, state(), a['export'])
        if fault == 'state': value['schema_version'] = 99
        else: value['devinfra']['export_identity'] = 'sha256:' + '0'*64
        slot.write_text(json.dumps(value), encoding='utf-8')
    elif fault in ('verifier','entrypoint','missing'):
        target = Path(a['export']) / ('gepetto_devinfra/revisions.py' if fault != 'entrypoint' else 'tools/' + name)
        if fault == 'missing': target.unlink()
        else: target.write_bytes(b"throw 'UNTRUSTED_EXECUTED'\n")
    params = parameters(name, product) | {'CanonicalPython': '' if fault == 'python' else sys.executable}
    before = slot.read_bytes() if slot.exists() else None
    result = invoke(product / 'tools' / name, params, product)
    assert result.returncode == 2, result.stdout + result.stderr
    assert reason in result.stdout, result.stdout + result.stderr
    assert 'REVISION=' not in result.stdout and 'UNTRUSTED_EXECUTED' not in result.stdout + result.stderr
    assert result.stdout.count('RESULT=BLOCKED') == 1 and 'EXIT_CODE=2' in result.stdout
    assert re.search(r'RUN_ID=run:[0-9a-f]{32}', result.stdout)
    assert (slot.read_bytes() if slot.exists() else None) == before


@pytest.mark.parametrize('name', NAMES)
def test_all_parameters_and_exit_contract_pass_through(launch_case, name):
    source, product, common, payload, a = launch_case
    params = parameters(name, product) | {'CanonicalPython': sys.executable}
    if name == 'dev-lanes.ps1':
        params |= dict(Action='continue', Branch="branch with ' quote", NewBranch='', MasterRef='other', Remote='upstream',
                       EvidencePlanPath='plan with spaces', EvidenceBundlePath='bundle', OutputRoot='out',
                       ExecutionOwner='owner', RunId='run:input', Fetch=True, Apply=False)
    else:
        params |= dict(Lane='2', NonPrimary=True, PowerShellPath='explicit shell', EvidencePlanPath='plan',
                       BatchId='batch', AttestationOutput='out', ExecutionOwner='owner', Serialized=False,
                       TargetIdentity="target with ' quote")
    actual = arguments(invoke(product / 'tools' / name, params, product.parent))
    for key, value in params.items():
        assert (actual[key]['IsPresent'] if isinstance(value, bool) else actual[key]) == value
    for code, label in [(0,'PASS'), (1,'FAIL'), (2,'BLOCKED'), (3,'ERROR'), (17,'FAIL')]:
        target = source / 'tools' / name
        text = target.read_text(encoding='utf-8')
        text = re.sub(r"Write-Output 'RESULT=[A-Z]+'", "Write-Output 'RESULT="+label+"'", text)
        text = re.sub(r"Write-Output 'EXIT_CODE=\d+'", "Write-Output 'EXIT_CODE="+str(code)+"'", text)
        text = re.sub(r'exit \d+', 'exit '+str(code), text)
        target.write_bytes(text.replace('\n','\r\n').encode())
        git(source,'add','.')
        git(source,'commit','--allow-empty','-m','synthetic exit '+str(code))
        rev.activate(product,git(source,'rev-parse','HEAD'),source_root=source,pl=True)
        result=invoke(product/'tools'/name,params,product)
        assert result.returncode==code, result.stdout+result.stderr
        assert result.stdout.count('RESULT='+label)==1 and result.stdout.count('EXIT_CODE='+str(code))==1
        assert 'RUN_ID=run:delegate' in result.stdout and 'RECEIPT_PATH=receipt' in result.stdout


@pytest.mark.parametrize('name', NAMES)
def test_omitted_python_is_product_default_and_explicit_value_wins(launch_case,name):
    source,product,common,payload,a=launch_case
    canonical=install_fixture_interpreters(product)
    params=parameters(name,product)
    rootkey='RepoRoot' if name=='dev-lanes.ps1' else 'LaneRoot'
    params[rootkey]='.'
    default=arguments(invoke(product/'tools'/name,params,product))
    assert Path(default['CanonicalPython']).resolve()==canonical.resolve()
    explicit=arguments(invoke(product/'tools'/name,params|{'CanonicalPython':sys.executable},product))
    assert explicit['CanonicalPython']==sys.executable


@pytest.mark.parametrize('name',NAMES)
def test_executed_floor_refuses_before_selection(product_reference,tmp_path,name):
    shell=shutil.which('powershell')
    assert shell, 'Windows PowerShell is the required below-floor measurement instrument'
    args=['status','-RepoRoot',str(tmp_path)] if name=='dev-lanes.ps1' else ['-LaneRoot',str(tmp_path),'-Gate','NoTest','-Command','exit 0']
    result=subprocess.run([shell,'-NoProfile','-File',str(product_reference.root/'tools'/name),*args],capture_output=True,text=True,timeout=30)
    assert result.returncode==2, result.stdout+result.stderr
    assert 'POWERSHELL_FLOOR' in result.stdout and 'CANONICAL_PYTHON_REQUIRED' not in result.stdout


@pytest.mark.parametrize('name',NAMES)
def test_structural_launcher_boundary_and_shared_verified_bootstrap(product_reference,name):
    text=(product_reference.root/'tools'/name).read_text(encoding='utf-8')
    tool=(TOOL_ROOT/'tools/dev-lanes.ps1').read_text(encoding='utf-8')
    start='function Invoke-BindingProbe {'
    shared=text[text.index(start):text.index('try {\n    $productRoot')]
    assert shared==tool[tool.index(start):tool.index('# A refusal cannot load mutable siblings')]
    wrapper=(TOOL_ROOT/'tools/lane-exec.ps1').read_text(encoding='utf-8')
    assert wrapper[wrapper.index(start):].startswith(shared.rstrip())
    assert text.index('$PSVersionTable.PSVersion.Major -lt 7') < text.index('function Invoke-BindingProbe')
    for forbidden in ['Cmd-', 'PYTEST_ADDOPTS', 'EvidencePlan::', 'gepetto_devinfra.quality', 'dev-lanes.core', 'switch ($Command)', 'git merge', 'git push', 'Gepetto.E3']:
        assert forbidden not in text
    assert text.count('& $entrypoint @PSBoundParameters')==1
    assert text.count('exit $LASTEXITCODE')==1


@pytest.mark.parametrize('name',NAMES)
def test_real_export_entrypoint_and_result_block(tmp_path,product_reference,name):
    product=tmp_path/'real-product'
    seed_product(product)
    (product/'pyproject.toml').write_text("[project]\nname='synthetic'\n",encoding='utf-8')
    subprocess.run(['git','init','-b','master',str(product)],check=True,capture_output=True)
    canonical=install_fixture_interpreters(product)
    install_tool_export(product)
    launcher=product/'tools'/name
    launcher.parent.mkdir(exist_ok=True)
    launcher.write_bytes((product_reference.root/'tools'/name).read_bytes())
    params=parameters(name,product)|{'CanonicalPython':str(canonical)}
    if name=='lane-exec.ps1': params['Command']="Write-Output 'DELEGATED_CHILD'; exit 0"
    result=invoke(launcher,params,tmp_path)
    assert result.returncode==0,result.stdout+result.stderr
    assert result.stdout.count('RESULT=PASS')==1 and result.stdout.count('EXIT_CODE=0')==1
    if name=='lane-exec.ps1': assert 'DELEGATED_CHILD' in result.stdout


@pytest.mark.parametrize('name', NAMES)
def test_root_alias_and_positional_command_preserve_location(launch_case,name):
    source,product,common,payload,a=launch_case
    launcher=product/'tools'/name
    if name=='lane-exec.ps1':
        result=invoke(launcher,{'RepoRoot':str(product),'CanonicalPython':sys.executable,'Gate':'NoTest','Command':'same text'},product.parent)
        assert arguments(result)['LaneRoot']==str(product)
    else:
        def quote(value): return "'"+str(value).replace("'","''")+"'"
        command='Set-Location -LiteralPath '+quote(product)+'; & '+quote(launcher)+' recover resume -CanonicalPython '+quote(sys.executable)+'; exit $LASTEXITCODE'
        result=subprocess.run([shutil.which('pwsh'),'-NoProfile','-Command',command],cwd=product.parent,capture_output=True,text=True,timeout=180)
        actual=arguments(result)
        assert actual['Command']=='recover' and actual['Action']=='resume' and actual['RepoRoot']=='.'


@pytest.mark.parametrize('name',NAMES)
@pytest.mark.parametrize('routing',['GIT_DIR','GIT_COMMON_DIR','GIT_CONFIG','GIT_CONFIG_GLOBAL','GIT_CONFIG_COUNT'])
def test_ambient_git_routing_cannot_execute_foreign_verifier(launch_case,tmp_path,monkeypatch,name,routing):
    source,product,common,payload,a=launch_case
    foreign=tmp_path/'foreign-product'
    foreign.mkdir()
    git(foreign,'init','-b','master')
    verifier=source/'gepetto_devinfra/revisions.py'
    verifier.write_text("print('FOREIGN_VERIFIER_EXECUTED')\n",encoding='utf-8')
    git(source,'add','.')
    git(source,'commit','-m','foreign untrusted verifier')
    foreign_sha=git(source,'rev-parse','HEAD')
    rev.activate(foreign,foreign_sha,source_root=source,binary_source=payload,pl=True)
    value=str(foreign/'.git') if routing in ('GIT_DIR','GIT_COMMON_DIR') else str(foreign/'.git/config')
    if routing=='GIT_CONFIG_COUNT':
        value='2'
        monkeypatch.setenv('GIT_CONFIG_KEY_0',rev.ROOT_KEY)
        monkeypatch.setenv('GIT_CONFIG_VALUE_0',str(source))
        monkeypatch.setenv('GIT_CONFIG_KEY_1',rev.REVISION_KEY)
        monkeypatch.setenv('GIT_CONFIG_VALUE_1',foreign_sha)
    monkeypatch.setenv(routing,value)
    result=invoke(product/'tools'/name,parameters(name,product)|{'CanonicalPython':sys.executable},product)
    arguments(result)
    assert 'REVISION=A' in result.stdout
    assert 'FOREIGN_VERIFIER_EXECUTED' not in result.stdout+result.stderr
    assert __import__('os').environ[routing]==value
