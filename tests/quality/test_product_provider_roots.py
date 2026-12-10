"""Explicit product/world bindings and child provenance refusal properties."""
from pathlib import Path
from types import SimpleNamespace
import hashlib
import os

import pytest

from os_devinfra.quality.identity import ContractError
from os_devinfra.quality.worlds import resolve_product_world
from os_devinfra.quality.member_coverage import product_provider_environment, TOOL_ROOT
from os_devinfra.devtools import provenance


def product(tmp_path, name="product"):
    root = tmp_path / name
    (root / "os_organism").mkdir(parents=True)
    (root / "os_organism/__init__.py").write_text("", encoding="utf-8")
    for rel in ("", "os_organism/E3/assessment"):
        world = root / rel
        python = world / ".venv/Scripts/python.exe"
        python.parent.mkdir(parents=True)
        python.write_bytes(b"fake interpreter; never executed")
        (world / "pyproject.toml").write_text("[project]\nname='fixture'\n", encoding="utf-8")
        (world / "uv.lock").write_text("version=1\npackage=[]\n", encoding="utf-8")
    return root, root / ".venv/Scripts/python.exe"


@pytest.mark.parametrize("world,relative", [("root", ""), ("assessment", "os_organism/E3/assessment")])
def test_world_paths_follow_explicit_product_inputs(tmp_path, world, relative):
    root, canonical = product(tmp_path)
    binding = resolve_product_world(root, canonical, world)
    assert binding.interpreter == root / relative / ".venv/Scripts/python.exe"
    assert binding.lock == root / relative / "uv.lock"
    assert binding.project == root / relative / "pyproject.toml"


@pytest.mark.parametrize("relative,reason", [
    (".venv/Scripts/python.exe", "root world interpreter missing"),
    ("os_organism/E3/assessment/.venv/Scripts/python.exe", "assessment world interpreter missing"),
    ("os_organism/E3/assessment/uv.lock", "assessment world lock missing"),
    ("os_organism/E3/assessment/pyproject.toml", "assessment world project missing"),
])
def test_missing_world_inputs_fail_closed(tmp_path, relative, reason):
    root, canonical = product(tmp_path)
    (root / relative).unlink()
    with pytest.raises(ContractError, match=reason):
        resolve_product_world(root, canonical, "assessment")


def test_tool_venv_cannot_supply_a_product_world(tmp_path):
    root, _ = product(tmp_path)
    with pytest.raises(ContractError, match="not product-owned"):
        resolve_product_world(root, TOOL_ROOT / ".venv/Scripts/python.exe", "root")


@pytest.mark.parametrize("package", [None, "Gepetto"])
def test_wrong_product_root_fails_closed(tmp_path, package):
    """An empty directory and a pre-M2 `Gepetto` tree are both no product root (D-15)."""
    _, canonical = product(tmp_path)
    wrong = tmp_path / "wrong"
    wrong.mkdir()
    if package:
        (wrong / package).mkdir()
        (wrong / package / "__init__.py").write_text("", encoding="utf-8")
    with pytest.raises(ContractError, match="invalid product root"):
        resolve_product_world(wrong, canonical, "root")


def test_malformed_world_lock_fails_with_named_world(tmp_path):
    root, canonical = product(tmp_path)
    (root / "os_organism/E3/assessment/uv.lock").write_text("not toml", encoding="utf-8")
    with pytest.raises(ContractError, match="assessment world lock unreadable"):
        resolve_product_world(root, canonical, "assessment")


@pytest.mark.parametrize("mismatch", [False, True])
def test_explicit_central_interpreter_requires_candidate_lock_parity(tmp_path, mismatch):
    candidate, _ = product(tmp_path, "candidate")
    primary, canonical = product(tmp_path, "primary")
    if mismatch:
        (candidate / "os_organism/E3/assessment/uv.lock").write_text("package=[]\nversion=2\n", encoding="utf-8")
        with pytest.raises(ContractError, match="canonical world lock differs"):
            resolve_product_world(candidate, canonical, "assessment")
    else:
        bound = resolve_product_world(candidate, canonical, "assessment")
        assert bound.interpreter == primary / "os_organism/E3/assessment/.venv/Scripts/python.exe"
        assert bound.lock == candidate / "os_organism/E3/assessment/uv.lock"


def test_provider_environment_is_product_then_tool_and_world_bound(tmp_path, monkeypatch):
    root, canonical = product(tmp_path)
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "foreign"))
    env, python = product_provider_environment(root, canonical, "assessment", inherit_addopts=False)
    assert env["PYTHONPATH"].split(os.pathsep)[:2] == [str(root), str(TOOL_ROOT)]
    assert python == root / "os_organism/E3/assessment/.venv/Scripts/python.exe"
    assert env["OS_DEVINFRA_PROVIDER_PYTHON"] == str(python)
    assert env["OS_DEVINFRA_PROVIDER_LOCK"] == str(root / "os_organism/E3/assessment/uv.lock")


@pytest.mark.parametrize("damage", [None, "python", "prefix", "lock", "module", "namespace"])
def test_child_provenance_refuses_foreign_or_changed_inputs(tmp_path, monkeypatch, damage):
    root, canonical = product(tmp_path)
    lock = root / "uv.lock"
    digest = hashlib.sha256(lock.read_bytes()).hexdigest()
    monkeypatch.setattr(provenance, "check", lambda *args, **kwargs: provenance.ProvenanceResult(provenance.PASS))
    module = SimpleNamespace(__file__=str(root / "os_organism/item.py"))
    if damage == "module":
        module.__file__ = str(tmp_path / "foreign.py")
    elif damage == "namespace":
        module = SimpleNamespace(__path__=[str(tmp_path / "foreign")])
    elif damage == "lock":
        lock.write_text("package=[]\nversion=2\n", encoding="utf-8")
    actual = tmp_path / "foreign.exe" if damage == "python" else canonical
    result = provenance.check_provider(root, TOOL_ROOT, expected_python=canonical,
        actual_python=actual, actual_prefix=(tmp_path / "foreign" if damage == "prefix" else canonical.parent.parent), lock_path=lock, lock_sha256=digest,
        modules={"os_organism.item": module})
    assert result.ok is (damage is None)
    if damage:
        assert result.reasons


def test_root_lock_cannot_escape_product_tree(tmp_path, monkeypatch):
    root, canonical = product(tmp_path)
    monkeypatch.setattr(provenance, "check", lambda *args, **kwargs: provenance.ProvenanceResult(provenance.PASS))
    result = provenance.check_provider(root, TOOL_ROOT, expected_python=canonical,
        actual_python=canonical, lock_path=tmp_path / "foreign.lock", lock_sha256="0"*64, modules={})
    assert not result.ok and "outside product root" in str(result.reasons)


def test_nested_plain_provider_environment_drops_outer_binding(tmp_path, monkeypatch):
    from os_devinfra.quality.member_coverage import provider_environment
    monkeypatch.setenv("OS_DEVINFRA_PROVIDER_PYTHON", "foreign-parent.exe")
    assert "OS_DEVINFRA_PROVIDER_PYTHON" not in provider_environment(tmp_path, inherit_addopts=False)


@pytest.mark.parametrize("kind", ["interpreter", "lock"])
def test_resolved_world_inputs_cannot_escape_to_tool_tree(tmp_path, monkeypatch, kind):
    root, canonical = product(tmp_path)
    target = root / "os_organism/E3/assessment" / (".venv/Scripts/python.exe" if kind == "interpreter" else "uv.lock")
    original = Path.resolve
    def redirected(path, *args, **kwargs):
        if path == target:
            return TOOL_ROOT / (".venv/Scripts/python.exe" if kind == "interpreter" else "uv.lock")
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, "resolve", redirected)
    with pytest.raises(ContractError, match="escapes"):
        resolve_product_world(root, canonical, "assessment")


@pytest.mark.parametrize("damage", ["python", "plugin"])
def test_real_boundary_refuses_wrong_interpreter_or_missing_plugin(tmp_path, damage):
    from os_devinfra.quality.execution import run_product_pytest, TimeoutDecision
    from os_devinfra.quality.os_node_trace import PLUGIN_MODULE
    root, canonical = product(tmp_path)
    python = tmp_path / "wrong.exe" if damage == "python" else canonical
    argv = (str(python), "-m", "pytest") + (() if damage == "plugin" else ("-p", PLUGIN_MODULE))
    with pytest.raises(ContractError, match="interpreter mismatch|explicit tool trace plugin"):
        run_product_pytest(argv, root, canonical, "root", inherit_addopts=False,
            timeout=TimeoutDecision(20.0, "negative proof"))


def test_foreign_tool_namespace_is_refused_before_plugin_import(tmp_path):
    from tests.process_support import install_fixture_interpreters
    from os_devinfra.quality.execution import run_product_pytest, TimeoutDecision
    from os_devinfra.quality.os_node_trace import PLUGIN_MODULE
    root, _ = product(tmp_path)
    canonical = install_fixture_interpreters(root)
    foreign = root / "os_devinfra"
    foreign.mkdir()
    (foreign / "__init__.py").write_text("raise AssertionError('foreign package ran')\n", encoding="utf-8")
    argv = (str(canonical), "-m", "pytest", "-p", PLUGIN_MODULE)
    with pytest.raises(ContractError, match="os_devinfra resolves outside") as caught:
        run_product_pytest(argv, root, canonical, "root", inherit_addopts=False,
            timeout=TimeoutDecision(20.0, "foreign namespace proof"))
    assert "foreign package ran" not in str(caught.value)


def test_trace_guard_cannot_be_disabled_by_mutating_child_environment(monkeypatch):
    from os_devinfra.quality import os_node_trace as trace
    calls = []
    monkeypatch.setattr(trace, "_PROVIDER_BINDING", None)
    for key in ("PRODUCT_ROOT", "TOOL_ROOT", "PYTHON", "LOCK", "LOCK_SHA256"):
        monkeypatch.setenv("OS_DEVINFRA_PROVIDER_" + key, key)
    monkeypatch.setattr(provenance, "check_provider", lambda *args, **kwargs:
        calls.append((args, kwargs)) or provenance.ProvenanceResult(provenance.PASS))
    trace._check_provider_origin()
    monkeypatch.delenv("OS_DEVINFRA_PROVIDER_PRODUCT_ROOT")
    trace._check_provider_origin()
    assert len(calls) == 2 and calls[0] == calls[1]
