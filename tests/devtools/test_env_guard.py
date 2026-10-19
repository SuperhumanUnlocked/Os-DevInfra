"""Fingerprint stability and tamper detection on synthetic worlds."""

import json

import pytest

from gepetto_devinfra.devtools.env_guard import (
    MISSING,
    EnvFingerprint,
    capture,
    compare,
    fingerprint,
    site_packages_dir,
    top_level_names,
)


def make_world(tmp_path, name="world", *, lock="lock-v1", cfg="version_info = 3.14.6",
               packages=("fastapi", "pydantic"), layout="windows"):
    """Synthetic dependency world: uv.lock + a .venv-shaped directory tree."""
    root = tmp_path / name
    root.mkdir(parents=True, exist_ok=True)
    (root / "uv.lock").write_text(lock, encoding="utf-8")
    sp = (
        root / ".venv" / "Lib" / "site-packages"
        if layout == "windows"
        else root / ".venv" / "lib" / "python3.14" / "site-packages"
    )
    sp.mkdir(parents=True, exist_ok=True)
    (root / ".venv" / "pyvenv.cfg").write_text(cfg, encoding="utf-8")
    for pkg in packages:
        (sp / pkg).mkdir(exist_ok=True)
        (sp / f"{pkg}-1.0.0.dist-info").mkdir(exist_ok=True)
    return root


class TestFingerprint:
    def test_captures_all_three_signals(self, tmp_path):
        fp = fingerprint(make_world(tmp_path))
        assert len(fp.uv_lock_sha256) == 64
        assert "version_info" in fp.pyvenv_cfg
        assert fp.top_level == ("fastapi", "pydantic")

    def test_is_stable_across_repeat_reads(self, tmp_path):
        root = make_world(tmp_path)
        assert fingerprint(root) == fingerprint(root)

    def test_missing_uv_lock_is_marked_not_crashed(self, tmp_path):
        root = make_world(tmp_path)
        (root / "uv.lock").unlink()
        assert fingerprint(root).uv_lock_sha256 == MISSING

    def test_missing_venv_is_marked_not_crashed(self, tmp_path):
        root = tmp_path / "bare"
        root.mkdir()
        fp = fingerprint(root)
        assert fp.pyvenv_cfg == MISSING
        assert fp.top_level == ()

    def test_round_trips_through_json(self, tmp_path):
        fp = fingerprint(make_world(tmp_path))
        assert EnvFingerprint.from_dict(json.loads(json.dumps(fp.to_dict()))) == fp

    def test_reading_does_not_create_a_venv(self, tmp_path):
        root = tmp_path / "bare"
        root.mkdir()
        fingerprint(root)
        assert not (root / ".venv").exists()


class TestTopLevelNames:
    def test_metadata_directories_are_excluded(self, tmp_path):
        root = make_world(tmp_path, packages=("httpx",))
        assert top_level_names(root / ".venv") == ("httpx",)

    def test_posix_layout_is_found(self, tmp_path):
        root = make_world(tmp_path, layout="posix", packages=("uvicorn",))
        assert top_level_names(root / ".venv") == ("uvicorn",)

    def test_modules_and_pth_files_count(self, tmp_path):
        root = make_world(tmp_path, packages=())
        sp = site_packages_dir(root / ".venv")
        (sp / "six.py").write_text("", encoding="utf-8")
        (sp / "_virtualenv.pth").write_text("", encoding="utf-8")
        assert top_level_names(root / ".venv") == ("_virtualenv.pth", "six.py")

    def test_pycache_and_dotfiles_ignored(self, tmp_path):
        root = make_world(tmp_path, packages=("mcp",))
        sp = site_packages_dir(root / ".venv")
        (sp / "__pycache__").mkdir()
        (sp / ".lock").write_text("", encoding="utf-8")
        assert top_level_names(root / ".venv") == ("mcp",)

    def test_venv_without_site_packages(self, tmp_path):
        assert site_packages_dir(tmp_path / "nothing") is None
        assert top_level_names(tmp_path / "nothing") == ()


class TestCompare:
    @pytest.fixture
    def world(self, tmp_path):
        return make_world(tmp_path)

    def test_noop_is_unchanged(self, world):
        before = capture([world])
        assert compare(before, capture([world])) == ()

    def test_tampered_lock_detected(self, world):
        before = capture([world])
        (world / "uv.lock").write_text("lock-v2", encoding="utf-8")
        diffs = compare(before, capture([world]))
        assert len(diffs) == 1
        assert "uv.lock changed" in diffs[0]

    def test_tampered_pyvenv_cfg_detected(self, world):
        before = capture([world])
        (world / ".venv" / "pyvenv.cfg").write_text("version_info = 3.13.0", encoding="utf-8")
        assert any("pyvenv.cfg changed" in d for d in compare(before, capture([world])))

    def test_added_package_detected(self, world):
        before = capture([world])
        (world / ".venv" / "Lib" / "site-packages" / "sneaky").mkdir()
        assert any("packages added: sneaky" in d for d in compare(before, capture([world])))

    def test_removed_package_detected(self, world):
        before = capture([world])
        (world / ".venv" / "Lib" / "site-packages" / "fastapi").rmdir()
        assert any("packages removed: fastapi" in d for d in compare(before, capture([world])))

    def test_multiple_worlds_are_reported_independently(self, tmp_path):
        a = make_world(tmp_path, "root-world")
        b = make_world(tmp_path, "device-agent-world")
        before = capture([a, b])
        (b / "uv.lock").write_text("changed", encoding="utf-8")
        diffs = compare(before, capture([a, b]))
        assert len(diffs) == 1
        assert "device-agent-world" in diffs[0]

    def test_world_appearing_and_disappearing(self, tmp_path):
        a = make_world(tmp_path, "a")
        b = make_world(tmp_path, "b")
        assert any("disappeared" in d for d in compare(capture([a, b]), capture([a])))
        assert any("appeared" in d for d in compare(capture([a]), capture([a, b])))

    def test_capture_payload_is_json_serialisable(self, world):
        assert json.loads(json.dumps(capture([world])))["worlds"][0]["world_root"]
