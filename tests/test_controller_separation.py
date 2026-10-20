"""External controller import, hook and recovery boundaries."""
from pathlib import Path
from types import SimpleNamespace
import os
import pytest
from gepetto_devinfra.devtools.provenance import check
from tests import process_support
from tests.devtools.test_provenance import make_lane, good_state


@pytest.mark.parametrize("damage", [None, "tool-first", "tool-missing", "foreign-origin"])
def test_approved_dual_root_provenance(tmp_path, damage):
    product = make_lane(tmp_path, "product")
    tool = tmp_path / "tool"
    module = tool / "gepetto_devinfra/__init__.py"
    module.parent.mkdir(parents=True)
    module.write_text("", encoding="utf-8")
    state = good_state(product)
    entries = [str(product), str(tool)]
    if damage == "tool-first":
        entries.reverse()
    elif damage == "tool-missing":
        entries.pop()
    state["pythonpath"] = os.pathsep.join(entries)
    state["sys_path"] = entries
    origin = tmp_path / "foreign/gepetto_devinfra/__init__.py" if damage == "foreign-origin" else module
    result = check(product, **state, tool_root=tool, tool_importer=lambda: SimpleNamespace(__file__=str(origin)))
    assert result.ok == (damage is None), result.reasons


@pytest.mark.parametrize("name", ["pre-push", "prepare-commit-msg"])
def test_hook_copy_is_byte_identical(tmp_path, product_reference, name):
    source = product_reference.root / ".githooks" / name
    before = source.read_bytes()
    destination = tmp_path / name
    process_support.copy_product_hook(name, destination)
    assert destination.read_bytes() == before
    assert source.read_bytes() == before


def test_synthetic_product_contains_no_embedded_engine(tmp_path):
    product = tmp_path / "product"
    process_support.seed_product(product)
    assert (product / "Gepetto/__init__.py").is_file()
    assert not (product / "Gepetto/E3/quality").exists()
    assert not (product / "gepetto_devinfra").exists()
    assert process_support.product_pythonpath(product).split(os.pathsep) == [str(product), str(process_support.TOOL_ROOT)]


def test_recovery_routes_match_original_with_only_explicit_command_bindings(tmp_path, product_reference):
    import json
    import re
    import shutil
    import subprocess
    import sys
    tool = process_support.TOOL_ROOT
    canonical = Path(sys.executable).resolve()
    product = tmp_path / "synthetic-product"
    product.mkdir()
    template = r"""
$ErrorActionPreference = 'Stop'
. '__CORE__'
. '__RECOVER__'
$script:Root = '__PRODUCT__'
$script:ToolPath = '__CONTROLLER__'
$CanonicalPython = '__PYTHON__'
$rows = @()
$phases = @(Get-Variable PHASE_* | ForEach-Object { [string]$_.Value } | Sort-Object -Unique)
foreach ($kind in @('integrate','assign','sync','retire','park')) {
 foreach ($phase in $phases) {
  foreach ($entry in @($ENTRY_INTEGRATE,'manual')) {
   $payload = [pscustomobject]@{branch='lane/test';new_branch='lane/new';lane=$script:Root;entry=$entry}
   $state = [pscustomobject]@{operation_kind=$kind;phase=$phase;integrate=$payload;assign=$payload;sync=$payload;retire=$payload;park=$payload}
   $route = Get-RecoveryRoute $state
   $rows += [pscustomobject]@{kind=$kind;phase=$phase;entry=$entry;route=$route}
  }
 }
}
ConvertTo-Json -InputObject @($rows) -Depth 12 -Compress
"""
    def run(base, name):
        replacements = {"__CORE__": base / "tools/dev-lanes.core.ps1", "__RECOVER__": base / "tools/dev-lanes.recover.ps1", "__PRODUCT__": product, "__CONTROLLER__": tool / "tools/dev-lanes.ps1", "__PYTHON__": canonical}
        script = template
        for key, value in replacements.items():
            script = script.replace(key, str(value).replace("'", "''"))
        driver = tmp_path / (name + ".ps1")
        driver.write_text(script, encoding="utf-8")
        result = subprocess.run([shutil.which("pwsh"), "-NoProfile", "-File", str(driver)], cwd=tmp_path, capture_output=True, text=True)
        assert result.returncode == 0, result.stdout + result.stderr
        return json.loads(result.stdout)
    original = run(product_reference.root, "original")
    moved = run(tool, "moved")
    assert len(original) == len(moved) and len(moved) > 100
    for before, after in zip(original, moved):
        assert {k:v for k,v in before.items() if k != "route"} == {k:v for k,v in after.items() if k != "route"}
        old, new = before["route"].copy(), after["route"].copy()
        old_command = old.pop("ResumeCommand")
        new_command = new.pop("ResumeCommand")
        assert old == new, (before, after)
        if old_command:
            assert new_command.startswith("& '" + str(tool / "tools/dev-lanes.ps1") + "'")
            assert new_command.count("-CanonicalPython") == new_command.count("-RepoRoot") == 1
            normalized = new_command.replace("& '" + str(tool / "tools/dev-lanes.ps1") + "'", r".\tools\dev-lanes.ps1", 1)
            normalized = normalized.replace(" -CanonicalPython '" + str(canonical) + "'", "")
            normalized = normalized.replace("'" + str(product) + "'", str(product))
            assert normalized == old_command, (old_command, new_command)
        else:
            assert not new_command


def test_wrapper_accepts_explicit_product_root_from_unrelated_cwd(tmp_path):
    import shutil
    import subprocess
    product = tmp_path / "product"
    process_support.seed_product(product)
    (product / "pyproject.toml").write_text("[project]\nname='synthetic'\n", encoding="utf-8")
    canonical = process_support.install_fixture_interpreters(product)
    tool = process_support.TOOL_ROOT / "tools/lane-exec.ps1"
    command = "Write-Output ('CHILD_ROOT=' + (Get-Location).Path); Write-Output ('CHILD_PATH=' + $env:PYTHONPATH); exit 0"
    result = subprocess.run([shutil.which("pwsh"), "-NoProfile", "-File", str(tool), "-RepoRoot", str(product), "-CanonicalPython", str(canonical), "-Gate", "NoTest", "-Command", command], cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "CHILD_ROOT=" + str(product) in result.stdout
    assert "CHILD_PATH=" + process_support.product_pythonpath(product) in result.stdout
    assert "RESULT=PASS" in result.stdout


def test_controller_requires_explicit_canonical_interpreter(tmp_path):
    import shutil
    import subprocess
    product = tmp_path / "product"
    product.mkdir()
    result = subprocess.run([shutil.which("pwsh"), "-NoProfile", "-File", str(process_support.TOOL_ROOT / "tools/dev-lanes.ps1"), "status", "-RepoRoot", str(product)], cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == 2, result.stdout + result.stderr
    assert "Explicit -CanonicalPython is required" in result.stdout
    assert "RESULT=BLOCKED" in result.stdout
    assert not (product / "gepetto-run-state.json").exists()


@pytest.mark.parametrize('payload', ['{}', 'not-json'])
def test_bootstrap_malformed_success_refuses_with_named_reason(tmp_path, payload):
    import json
    import shutil
    import subprocess
    def quote(value):
        return "'" + str(value).replace("'", "''") + "'"
    files = ','.join(quote(process_support.TOOL_ROOT / 'tools' / name)
                     for name in ('dev-lanes.ps1', 'lane-exec.ps1'))
    driver = tmp_path / 'malformed-probe.ps1'
    driver.write_text(
        "$ErrorActionPreference='Stop'\n"
        f"$bad={quote(payload)}\n"
        "function Invoke-BindingProbe { [pscustomobject]@{Code=0;Text=$bad;Error=''} }\n"
        "$out=@()\n"
        f"foreach ($file in @({files})) {{\n"
        "  $tokens=$null; $errors=$null\n"
        "  $ast=[System.Management.Automation.Language.Parser]::ParseFile($file,[ref]$tokens,[ref]$errors)\n"
        "  if ($errors.Count) { throw 'parser error' }\n"
        "  $fn=$ast.Find({param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Invoke-ExportSelection'},$true)\n"
        "  Invoke-Expression $fn.Extent.Text\n"
        "  $out += Invoke-ExportSelection -Python unused -Common unused -ProductRoot unused\n"
        "}\nConvertTo-Json -InputObject $out -Compress\n",
        encoding='utf-8')
    result = subprocess.run([shutil.which('pwsh'), '-NoProfile', '-File', str(driver)],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    values = json.loads(result.stdout)
    assert len(values) == 2
    assert all(v['Code'] == 2 and 'BINDING_PROBE_INVALID' in v['Error'] for v in values)


@pytest.mark.parametrize('missing', ['argument', 'file'])
def test_missing_verifier_cannot_load_mutable_controller_siblings(tmp_path, missing):
    import shutil
    import subprocess
    product = tmp_path / 'product'
    subprocess.run(['git', 'init', '-b', 'master', str(product)], check=True, capture_output=True)
    state = product / '.git/gepetto-run-state.json'
    state.write_bytes(b'{"run_id":"run:unresolved"}')
    tool = tmp_path / 'untrusted-tool/tools'
    tool.mkdir(parents=True)
    entry = tool / 'dev-lanes.ps1'
    entry.write_bytes((process_support.TOOL_ROOT / 'tools/dev-lanes.ps1').read_bytes())
    for name in ('core', 'preflight', 'status', 'selfcheck', 'integrate', 'lifecycle', 'recover'):
        (tool / f'dev-lanes.{name}.ps1').write_text("throw 'mutable sibling executed'\n", encoding='utf-8')
    args = [] if missing == 'argument' else ['-CanonicalPython', str(tmp_path / 'missing-python.exe')]
    result = subprocess.run([shutil.which('pwsh'), '-NoProfile', '-File', str(entry),
                             'recover', 'resume', '-RepoRoot', str(product), *args],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 2, result.stdout + result.stderr
    assert 'CANONICAL_PYTHON_REQUIRED' in result.stdout
    assert 'mutable sibling executed' not in result.stdout + result.stderr
    assert state.read_bytes() == b'{"run_id":"run:unresolved"}'
