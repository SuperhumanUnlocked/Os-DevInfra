"""Actual disposable tool exports are complete, isolated and fail closed."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from gepetto_devinfra import revisions
from tests import process_support


@pytest.fixture(scope="module")
def verified_export():
    source = process_support._FIXTURE_SOURCE
    revision = process_support._FIXTURE_SHA
    selected = revisions.selected_binding(process_support._FIXTURE_DEFAULT)
    export = Path(selected["export"])
    verified = revisions.verify_export(source, revision, export)
    assert verified.identity == selected["binding"]["export_identity"]
    return source, revision, export


def _import_from(export, modules, work):
    """-I defeats even an inherited path pointing at the maintained checkout."""
    code = """
import importlib, json, pathlib, sys
root = pathlib.Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root))
for name in json.loads(sys.argv[2]):
    importlib.import_module(name)
origins = {name: str(pathlib.Path(module.__file__).resolve())
           for name, module in sys.modules.items()
           if name == 'gepetto_devinfra' or name.startswith('gepetto_devinfra.')}
assert origins and all(pathlib.Path(path).is_relative_to(root) for path in origins.values()), origins
print(json.dumps(origins, sort_keys=True))
"""
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", code, str(export), json.dumps(modules)],
        cwd=work, env={**os.environ, "PYTHONPATH": str(process_support.TOOL_ROOT),
                       "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True, text=True, timeout=45,
    )
    (work / "import.stdout").write_text(result.stdout, encoding="utf-8")
    (work / "import.stderr").write_text(result.stderr, encoding="utf-8")
    return result


def test_materialized_export_is_complete_and_imports_without_checkout_fallback(verified_export, tmp_path):
    _, _, export = verified_export
    package = process_support.TOOL_ROOT / "gepetto_devinfra"
    modules = []
    for source in sorted(package.rglob("*.py")):
        relative = source.relative_to(process_support.TOOL_ROOT)
        # This walks maintained source independently of the materializer/export inventory.
        assert (export / relative).is_file(), relative
        assert (export / relative).read_text(encoding="utf-8") == source.read_text(encoding="utf-8"), relative
        if relative.parent.as_posix() == "gepetto_devinfra/quality":
            modules.append("gepetto_devinfra.quality" + ("." + source.stem if source.stem != "__init__" else ""))
    assert "gepetto_devinfra.quality.planner" in modules
    result = _import_from(export, modules, tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    origins = json.loads(result.stdout)
    for name in modules:
        assert Path(origins[name]).is_relative_to(export), (name, origins)


def test_missing_planner_dependency_refuses_import_and_export_verification(verified_export, tmp_path):
    source, revision, export = verified_export
    damaged = tmp_path / "damaged-export"
    shutil.copytree(export, damaged)
    (damaged / "gepetto_devinfra/quality/qualification.py").unlink()
    # A real planner import must fail even though the complete maintained tree is on PYTHONPATH.
    result = _import_from(damaged, ["gepetto_devinfra.quality.planner"], tmp_path)
    assert result.returncode != 0
    assert "ModuleNotFoundError: No module named 'gepetto_devinfra.quality.qualification'" in result.stderr
    with pytest.raises(revisions.RevisionError, match="EXPORT_CONTENT_MISMATCH"):
        revisions.verify_export(source, revision, damaged)
    # Damage was confined to the copy; the fixture's original verified identity is intact.
    assert revisions.verify_export(source, revision, export).path == export
