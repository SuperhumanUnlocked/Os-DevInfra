"""Binary fixture materialization self-tests; no product hook contract."""

import errno
import os
from pathlib import Path
import shutil
import tempfile

import pytest


class TestFixtureMaterialization:
    @pytest.fixture
    def materialize(self, monkeypatch, tmp_path):
        from tests import process_support as support
        from gepetto_devinfra import revisions

        common = tmp_path / "scratch"
        monkeypatch.setattr(support, "_FIXTURE_INSTALLED", {})
        monkeypatch.setattr(revisions, "common_directory", lambda root: common)
        monkeypatch.setattr(revisions, "activate", lambda *args, **kwargs: None)
        monkeypatch.setattr(revisions, "selected_binding", lambda root: {"verified": True})

        def install(pool):
            monkeypatch.setattr(support, "_FIXTURE_POOL", pool)
            support.install_tool_export(tmp_path)
            return common / "gepetto-devinfra/bin-store/payload.exe"

        return install

    @pytest.mark.parametrize("cross_volume", [False, True])
    def test_fixture_materialization_real_volumes(self, materialize, tmp_path, cross_volume):
        # Select a C: pool explicitly without changing the process TEMP/TMP.
        pool_parent = Path.home() / "AppData/Local/Temp" if cross_volume else tmp_path
        if cross_volume and (os.name != "nt" or tmp_path.drive.lower() != "d:"):
            pytest.skip("Real cross-volume probe requires Windows D: scratch")
        with tempfile.TemporaryDirectory(dir=pool_parent) as base:
            pool = Path(base)
            source = pool / "payload.exe"
            source.write_bytes(b"MZ\x00fixture\xff\r\n")
            os.utime(source, ns=(1700000000000000000, 1700000000000000000))
            before = source.stat()
            if cross_volume:
                assert source.drive.lower() == "c:"
                assert tmp_path.drive.lower() == "d:"
                with pytest.raises(OSError) as caught:
                    os.link(source, tmp_path / "cross-volume-probe")
                assert caught.value.errno == errno.EXDEV or caught.value.winerror == 17
            target = materialize(pool)
            assert target.read_bytes() == source.read_bytes()
            assert target.stat().st_mtime_ns == before.st_mtime_ns
            assert target.stat().st_mode == before.st_mode
            assert os.path.samefile(source, target) is (not cross_volume)

    @pytest.mark.parametrize("code", [errno.EXDEV, 17, errno.EACCES, errno.EIO])
    def test_fixture_materialization_error_boundary(self, materialize, tmp_path, monkeypatch, code):
        pool = tmp_path / "pool"
        pool.mkdir()
        (pool / "payload.exe").write_bytes(b"MZ\x00fixture")
        error = OSError(code, "injected link failure")
        if code == 17:
            error.winerror = 17

        def fail_link(*args):
            raise error

        monkeypatch.setattr(os, "link", fail_link)
        if code in (errno.EXDEV, 17):
            assert materialize(pool).read_bytes() == b"MZ\x00fixture"
        else:
            with pytest.raises(OSError) as caught:
                materialize(pool)
            assert caught.value is error

    def test_fixture_materialization_copy_error_propagates(self, materialize, tmp_path, monkeypatch):
        pool = tmp_path / "pool"
        pool.mkdir()
        (pool / "payload.exe").write_bytes(b"MZ")
        error = OSError(errno.EIO, "injected copy failure")

        def fail_link(*args):
            raise OSError(errno.EXDEV, "cross-volume")

        def fail_copy(*args):
            raise error

        monkeypatch.setattr(os, "link", fail_link)
        monkeypatch.setattr(shutil, "copy2", fail_copy)
        with pytest.raises(OSError) as caught:
            materialize(pool)
        assert caught.value is error

