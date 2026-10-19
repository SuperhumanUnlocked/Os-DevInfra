"""Explicit product-map ownership, fail-closed loading and read-only CLI defaults."""
import json
from pathlib import Path
import subprocess

import pytest

from gepetto_devinfra.quality import consumer_map, planner, representative_catalog
from gepetto_devinfra.quality.catalog_map import context


@pytest.mark.parametrize("raw", [None, b"{", b"[]", b"{}", b"\xff", b'{"schema_version":1,"modules":{},"worlds":{"root":{"distributions":[]}}}'])
def test_missing_or_unreadable_map_fails_closed(tmp_path, raw):
    path = planner.consumer_map_path(tmp_path)
    if raw is not None:
        path.parent.mkdir(parents=True)
        path.write_bytes(raw)
    assert planner.committed_consumer_map(tmp_path) == planner.ConsumerMap.unavailable()


def test_map_read_error_fails_closed(tmp_path, monkeypatch):
    def denied(*args, **kwargs):
        raise PermissionError("synthetic unreadable candidate")
    monkeypatch.setattr(Path, "read_text", denied)
    assert not planner.committed_consumer_map(tmp_path).available


def test_no_product_root_never_uses_tool_location(tmp_path, monkeypatch):
    monkeypatch.setattr(planner, "__file__", str(tmp_path / "planner.py"))
    (tmp_path / "catalog_consumers.json").write_text(
        '{"schema_version":1,"modules":{},"worlds":{}}', encoding="utf-8",
    )
    assert not planner.committed_consumer_map(None).available


def test_map_is_resolved_only_under_the_explicit_candidate(tmp_path, product_reference):
    path = planner.consumer_map_path(tmp_path)
    path.parent.mkdir(parents=True)
    raw = planner.consumer_map_path(product_reference.root).read_bytes()
    path.write_bytes(raw)
    assert planner.committed_consumer_map(tmp_path).available
    assert not planner.committed_consumer_map(tmp_path / "other-candidate").available
    assert path.read_bytes() == raw


@pytest.mark.parametrize("mode", [[], ["--check"], ["--write"]], ids=["default-check", "check", "explicit-write"])
def test_generator_only_writes_with_explicit_authorization(tmp_path, monkeypatch, mode):
    payload = {"schema_version": 1, "modules": {}, "worlds": {}}
    calls = []
    def build(root, *, canonical_python):
        calls.append((root, canonical_python))
        return payload
    monkeypatch.setattr(consumer_map, "build", build)
    output = planner.consumer_map_path(tmp_path)
    output.parent.mkdir(parents=True)
    before = b"intentionally stale bytes\n"
    output.write_bytes(before)
    python = tmp_path / ".venv/Scripts/python.exe"
    status = consumer_map.main(["--product-root", str(tmp_path), "--product-python", str(python), *mode])
    assert calls == [(tmp_path.resolve(), python)]
    assert status == (0 if mode == ["--write"] else 1)
    assert output.read_bytes() == (consumer_map.render(payload).encode("utf-8") if mode == ["--write"] else before)


def test_root_world_metadata_uses_canonical_interpreter(tmp_path, monkeypatch):
    canonical = tmp_path / "product/.venv/Scripts/python.exe"
    expected = tmp_path / "product/.venv/Lib/site-packages"
    calls = []
    def probe(command, **kwargs):
        calls.append(command)
        return str(expected) + "\n"
    monkeypatch.setattr(consumer_map.subprocess, "check_output", probe)
    assert consumer_map._site_packages("root", canonical) == expected
    assert calls[0][0] == str(canonical)
    assert calls[0][1] == "-B"


def test_generator_requires_explicit_canonical_metadata(tmp_path):
    with pytest.raises(ValueError, match="canonical_python"):
        consumer_map.build(tmp_path, files=(), read=lambda path: "", unowned=[])


def test_registry_diff_is_document_identity_only(product_reference):
    code = (
        "import json; from Gepetto.E3.quality import representative_catalog; "
        "from Gepetto.E3.quality.tests.catalog_map import context; "
        "print(json.dumps(representative_catalog(context()).to_dict()))"
    )
    product = json.loads(subprocess.check_output(
        [str(product_reference.python), "-B", "-c", code], cwd=product_reference.root, text=True,
    ))
    relocations = {
        "Gepetto/E3/quality/CATALOG_MAP.md": "docs/quality/CATALOG_MAP.md",
        "Gepetto/E3/quality/FACT_SHEET.md": "docs/quality/FACT_SHEET.md",
    }
    def normalize(value):
        if isinstance(value, str):
            return relocations.get(value, value)
        if isinstance(value, dict):
            return {key: normalize(item) for key, item in value.items()}
        if isinstance(value, list):
            items = [normalize(item) for item in value]
            return sorted(items) if all(isinstance(item, str) for item in items) else items
        return value
    assert normalize(product) == normalize(representative_catalog(context()).to_dict())
