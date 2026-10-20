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
    import itertools
    import json
    import shutil
    import subprocess
    import sys
    tool = process_support.TOOL_ROOT
    fixtures = tool / "tests/fixtures"
    import hashlib
    frozen = fixtures / "recovery_routes_19172a15.json"
    assert hashlib.sha256(frozen.read_bytes()).hexdigest() == "47b952083924c4241ef70d1e8094ec13615b22283fcdedaed9258398441ef2a2"
    expected = json.loads(frozen.read_text(encoding="utf-8"))
    assert hashlib.sha256((fixtures / "recovery_routes.ps1").read_bytes()).hexdigest() == expected["source"]["driver_sha256"]
    product = tmp_path / "synthetic-product"
    product.mkdir()
    result = subprocess.run([
        shutil.which("pwsh"), "-NoProfile", "-File", str(fixtures / "recovery_routes.ps1"),
        "-Core", str(tool / "tools/dev-lanes.core.ps1"),
        "-Recover", str(tool / "tools/dev-lanes.recover.ps1"),
        "-ProductRoot", str(product), "-Controller", str(tool / "tools/dev-lanes.ps1"),
        "-Python", sys.executable,
    ], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    actual = json.loads(result.stdout)
    for key in ("kinds", "phases", "entries"):
        assert actual[key] == expected[key], key
    key_of = lambda row: (row["kind"], row["phase"], row["entry"])
    combinations = set(itertools.product(expected["kinds"], expected["phases"], expected["entries"]))
    assert {key_of(row) for row in expected["rows"]} == combinations
    assert len(actual["rows"]) == len(expected["rows"]) == len(combinations)
    before = {key_of(row): row["route"] for row in expected["rows"]}
    after = {}
    for row in actual["rows"]:
        route = row["route"]
        command = route["ResumeCommand"]
        if command:
            executable = "& '" + str(tool / "tools/dev-lanes.ps1") + "'"
            assert command.startswith(executable)
            assert command.count("-CanonicalPython") == command.count("-RepoRoot") == 1
            command = command.replace(executable, r".\tools\dev-lanes.ps1", 1)
            command = command.replace(" -CanonicalPython '" + str(Path(sys.executable).resolve()) + "'", "")
            command = command.replace("'" + str(product) + "'", "<PRODUCT_ROOT>")
        route["ResumeCommand"] = command
        after[key_of(row)] = route
    assert set(after) == combinations
    assert after == before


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
