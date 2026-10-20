"""The dev-binary channel's oracle.

`tools/fetch_dev_binaries.py` is what stands between an audited upstream digest
and an executable this repository runs, and until BL-161 AP-1b nothing collected
it: no Family claimed the script or its manifest, so an edit to either planned a
GLOBAL sweep and still executed no test of the thing that changed.

Everything here is offline and lives in `tmp_path`. The fetch path is exercised
through a real `urllib.request.urlopen` against a `file://` URL rather than a
stubbed one -- a stub would prove the test's own fake, and the one behaviour most
worth proving is that the bytes the code digests are the bytes it wrote. The
module's `BIN` is redirected per test, so nothing reads or writes the real
`tools/bin/`, and the real `manifest.toml` is never opened.
"""
from __future__ import annotations

import hashlib
import importlib.util
import zipfile
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _REPO_ROOT / "tools" / "fetch_dev_binaries.py"


def _load():
    """Import the script by path; it is a tool, not a package member."""
    spec = importlib.util.spec_from_file_location("gepetto_fetch_dev_binaries", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _sha(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


# Deliberately not all executables: `etc/fstab` is the non-exe member, and it is
# the one that would be silently dropped by an extractor that assumed "binary".
PAYLOADS = {
    "usr/bin/sh.exe": b"MZ fake shell payload",
    "usr/bin/msys-2.0.dll": b"MZ fake runtime payload",
    "etc/fstab": b"none /tmp usertemp binary 0 0\n",
}
SOLO = b"MZ fake single-file tool"


@pytest.fixture
def bin_dir(tmp_path, monkeypatch):
    """Redirect the module's BIN at the module global the functions read."""
    target = tmp_path / "bin"
    target.mkdir()
    module = _load()
    monkeypatch.setattr(module, "BIN", target)
    return module, target


@pytest.fixture
def bundle_zip(tmp_path):
    archive = tmp_path / "bundle-fixture.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        for name, blob in PAYLOADS.items():
            handle.writestr(name, blob)
    return archive


@pytest.fixture
def solo_zip(tmp_path):
    archive = tmp_path / "solo-fixture.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("nested/tool.exe", SOLO)
    return archive


def _url(path: Path) -> str:
    return path.resolve().as_uri()


def _solo_entry(archive: Path) -> dict:
    return {
        "name": "solo",
        "version": "1.0.0",
        "exe": "tool.exe",
        "exe_sha256": _sha(SOLO),
        "url": _url(archive),
        "sha256": _sha(archive.read_bytes()),
        "archive_member": "nested/tool.exe",
    }


def _bundle_entry(archive: Path, *, digests: dict | None = None, exe: str | None = None) -> dict:
    digests = digests or {}
    return {
        "name": "bundle",
        "version": "2.0.0",
        "bundle_dir": "kit",
        "exe": exe or "kit/usr/bin/sh.exe",
        "url": _url(archive),
        "sha256": _sha(archive.read_bytes()),
        "archive_members": [
            {"path": name, "sha256": digests.get(name, _sha(blob))}
            for name, blob in PAYLOADS.items()
        ],
    }


def _write_manifest(bin_path: Path, *entries: dict) -> None:
    """A manifest in the redirected BIN, so `main()` never sees the real one."""
    lines = []
    for entry in entries:
        lines.append("[[binary]]")
        for key, value in entry.items():
            if key == "archive_members":
                lines.append("archive_members = [")
                for member in value:
                    lines.append(
                        f'    {{ path = "{member["path"]}", sha256 = "{member["sha256"]}" }},'
                    )
                lines.append("]")
            else:
                lines.append(f'{key} = "{value}"')
        lines.append("")
    (bin_path / "manifest.toml").write_text("\n".join(lines), encoding="utf-8")


class TestSingleFileEntry:
    """The pre-existing shape, unchanged by the bundle work."""

    def test_it_extracts_the_named_member_and_then_verifies_it(self, bin_dir, solo_zip):
        module, target = bin_dir
        entry = _solo_entry(solo_zip)

        assert module._fetch(entry) is None
        assert (target / "tool.exe").read_bytes() == SOLO
        assert module._verify(entry) == (True, "OK")

    def test_the_downloaded_archive_is_removed_after_extraction(self, bin_dir, solo_zip):
        module, target = bin_dir
        module._fetch(_solo_entry(solo_zip))

        assert list(target.iterdir()) == [target / "tool.exe"]

    def test_a_wrong_archive_digest_refuses_before_extracting(self, bin_dir, solo_zip):
        module, target = bin_dir
        entry = _solo_entry(solo_zip) | {"sha256": "0" * 64}

        error = module._fetch(entry)

        assert error is not None and error.startswith("DOWNLOAD MISMATCH")
        assert not (target / "tool.exe").exists()


class TestBundleEntry:
    """Several members of one asset, each pinned on its own."""

    def test_every_member_lands_at_its_archive_relative_path(self, bin_dir, bundle_zip):
        module, target = bin_dir

        assert module._fetch(_bundle_entry(bundle_zip)) is None

        for name, blob in PAYLOADS.items():
            assert (target / "kit" / Path(name)).read_bytes() == blob

    def test_the_non_executable_member_is_extracted_too(self, bin_dir, bundle_zip):
        """`etc/fstab` is not an .exe and is not optional."""
        module, target = bin_dir
        module._fetch(_bundle_entry(bundle_zip))

        assert (target / "kit" / "etc" / "fstab").read_bytes() == PAYLOADS["etc/fstab"]

    def test_a_complete_bundle_verifies(self, bin_dir, bundle_zip):
        module, _ = bin_dir
        entry = _bundle_entry(bundle_zip)
        module._fetch(entry)

        assert module._verify(entry) == (True, "OK")

    def test_the_archive_is_removed_and_no_member_is_flattened(self, bin_dir, bundle_zip):
        module, target = bin_dir
        module._fetch(_bundle_entry(bundle_zip))

        assert not list(target.glob("*.zip"))
        assert not (target / "kit" / "sh.exe").exists()

    def test_an_exe_that_exists_but_is_unpinned_is_refused(self, bin_dir, bundle_zip):
        """The case an existence test cannot see, and the reason this check exists.

        Until BL-161 AP-X-3 the entry point was proved with `is_file()`, which this
        file satisfies: it is a real file, sitting inside the bundle directory, next
        to the members -- and no digest in the manifest covers a byte of it. Delete
        the membership check in `_verify()` and this case returns (True, "OK"); that
        is what makes it the non-vacuous half of the property. The absent-path case
        below cannot show it, because `is_file()` already refused that one.
        """
        module, target = bin_dir
        entry = _bundle_entry(bundle_zip, exe="kit/usr/bin/intruder.exe")
        module._fetch(entry)
        intruder = target / "kit" / "usr" / "bin" / "intruder.exe"
        intruder.write_bytes(b"MZ unpinned payload")
        assert intruder.is_file()

        ok, message = module._verify(entry)

        assert ok is False
        assert message == "MISMATCH exe kit/usr/bin/intruder.exe is not a verified member"

    def test_an_absent_exe_is_refused_as_a_manifest_defect_not_as_missing(self, bin_dir, bundle_zip):
        """An entry point outside the bundle reads the same whether or not it exists.

        A re-fetch writes members; it never writes an `exe` the manifest did not pin,
        so "missing" would send the operator to the one remedy that cannot work.
        """
        module, _ = bin_dir
        entry = _bundle_entry(bundle_zip, exe="kit/usr/bin/absent.exe")
        module._fetch(entry)

        ok, message = module._verify(entry)

        assert ok is False
        assert message == "MISMATCH exe kit/usr/bin/absent.exe is not a verified member"


class TestVerifyExitCodes:
    """`--check` keeps its 0 / 1 / 2 contract across both entry shapes."""

    def test_an_intact_bundle_exits_zero(self, bin_dir, bundle_zip, monkeypatch):
        module, target = bin_dir
        entry = _bundle_entry(bundle_zip)
        _write_manifest(target, entry)
        module._fetch(entry)
        monkeypatch.setattr(module.sys, "argv", ["fetch", "--check"])

        assert module.main() == 0

    def test_a_missing_member_exits_one_and_names_it(self, bin_dir, bundle_zip, monkeypatch):
        module, target = bin_dir
        entry = _bundle_entry(bundle_zip)
        _write_manifest(target, entry)
        module._fetch(entry)
        (target / "kit" / "etc" / "fstab").unlink()
        monkeypatch.setattr(module.sys, "argv", ["fetch", "--check"])

        assert module._verify(entry) == (False, "MISSING kit/etc/fstab")
        assert module.main() == 1

    def test_a_corrupted_member_exits_two_and_names_it(self, bin_dir, bundle_zip, monkeypatch):
        module, target = bin_dir
        entry = _bundle_entry(bundle_zip)
        _write_manifest(target, entry)
        module._fetch(entry)
        member = target / "kit" / "usr" / "bin" / "msys-2.0.dll"
        member.write_bytes(member.read_bytes() + b"tampered")
        monkeypatch.setattr(module.sys, "argv", ["fetch", "--check"])

        ok, message = module._verify(entry)

        assert ok is False
        assert message.startswith("MISMATCH msys-2.0.dll sha256=")
        assert module.main() == 2

    def test_an_entry_point_outside_the_bundle_exits_two(self, bin_dir, bundle_zip, monkeypatch):
        """2, not 1: fetching cannot repair a manifest, so this is not "missing"."""
        module, target = bin_dir
        entry = _bundle_entry(bundle_zip, exe="kit/usr/bin/intruder.exe")
        _write_manifest(target, entry)
        module._fetch(entry)
        (target / "kit" / "usr" / "bin" / "intruder.exe").write_bytes(b"MZ unpinned payload")
        monkeypatch.setattr(module.sys, "argv", ["fetch", "--check"])

        assert module.main() == 2

    def test_check_never_repairs_what_it_found_wrong(self, bin_dir, bundle_zip, monkeypatch):
        module, target = bin_dir
        entry = _bundle_entry(bundle_zip)
        _write_manifest(target, entry)
        module._fetch(entry)
        member = target / "kit" / "usr" / "bin" / "sh.exe"
        member.write_bytes(b"tampered")
        monkeypatch.setattr(module.sys, "argv", ["fetch", "--check"])

        assert module.main() == 2
        assert member.read_bytes() == b"tampered"


class TestBundleWritesNothingOnAMismatch:
    """All-or-nothing: a bad member must not leave a partial bundle behind."""

    def test_one_wrong_digest_writes_no_member_at_all(self, bin_dir, bundle_zip):
        module, target = bin_dir
        entry = _bundle_entry(bundle_zip, digests={"etc/fstab": "1" * 64})

        error = module._fetch(entry)

        assert error is not None and error.startswith("MEMBER MISMATCH etc/fstab")
        assert not (target / "kit").exists()

    def test_the_rejected_member_is_not_the_first_one_read(self, bin_dir, bundle_zip):
        """The guard must hold when the bad member is last, not only when first.

        Written because a loop that wrote as it went would pass a first-member
        case and still leave the earlier members on disk here.
        """
        module, target = bin_dir
        assert list(PAYLOADS)[-1] == "etc/fstab"
        entry = _bundle_entry(bundle_zip, digests={"etc/fstab": "2" * 64})

        module._fetch(entry)

        assert not (target / "kit").exists()

    def test_a_member_absent_from_the_archive_is_named_not_raised(self, bin_dir, bundle_zip):
        module, target = bin_dir
        entry = _bundle_entry(bundle_zip)
        entry["archive_members"].append({"path": "usr/bin/ghost.exe", "sha256": "3" * 64})

        error = module._fetch(entry)

        assert error is not None and error.startswith("MEMBER ABSENT usr/bin/ghost.exe")
        assert not (target / "kit").exists()


class TestDigestCheckIsLoadBearing:
    """Non-vacuity: prove the digest comparison is what decides, not the path.

    Every assertion above is about a refusal. A verifier that always refused
    would satisfy most of them, and one that never compared bytes would satisfy
    the rest. These two cases pin the hinge: identical calls, one byte apart.
    """

    def test_the_same_member_passes_then_fails_on_a_single_byte(self, bin_dir, bundle_zip):
        module, target = bin_dir
        entry = _bundle_entry(bundle_zip)
        module._fetch(entry)
        assert module._verify(entry) == (True, "OK")

        member = target / "kit" / "usr" / "bin" / "sh.exe"
        original = member.read_bytes()
        member.write_bytes(original[:-1] + bytes([original[-1] ^ 0x01]))

        ok, message = module._verify(entry)
        assert ok is False and message.startswith("MISMATCH sh.exe")

        member.write_bytes(original)
        assert module._verify(entry) == (True, "OK")

    def test_a_manifest_digest_that_does_not_match_the_asset_is_rejected(self, bin_dir, bundle_zip):
        """And the asset digest is checked before any member digest."""
        module, target = bin_dir
        good = _bundle_entry(bundle_zip)
        assert module._fetch(good) is None

        bad = _bundle_entry(bundle_zip) | {"sha256": _sha(b"a different asset entirely")}
        error = module._fetch(bad)

        assert error is not None and error.startswith("DOWNLOAD MISMATCH")


@pytest.fixture(autouse=True)
def offline_fetch_channel(monkeypatch):
    import urllib.request
    original = urllib.request.urlopen

    def only_local(request, *args, **kwargs):
        url = getattr(request, "full_url", request)
        assert str(url).startswith("file://"), "Binary tests must not access the network"
        return original(request, *args, **kwargs)

    monkeypatch.setattr(urllib.request, "urlopen", only_local)


@pytest.mark.parametrize("damage", [None, "missing", "entry", "runtime"])
def test_resolver_requires_the_complete_pinned_bundle(bin_dir, bundle_zip, damage):
    module, target = bin_dir
    entry = _bundle_entry(bundle_zip)
    _write_manifest(target, entry)
    module._fetch(entry)
    if damage == "missing":
        (target / "kit/usr/bin/sh.exe").unlink()
    elif damage:
        relative = "usr/bin/sh.exe" if damage == "entry" else "usr/bin/msys-2.0.dll"
        (target / "kit" / relative).write_bytes(b"tampered")
    if damage:
        with pytest.raises(RuntimeError, match="MISSING|MISMATCH"):
            module.resolve_binary("bundle")
    else:
        assert module.resolve_binary("bundle") == target / entry["exe"]


def test_resolver_refuses_an_existing_uncovered_entry_point(bin_dir, bundle_zip):
    module, target = bin_dir
    entry = _bundle_entry(bundle_zip, exe="kit/usr/bin/intruder.exe")
    _write_manifest(target, entry)
    module._fetch(entry)
    (target / entry["exe"]).write_bytes(b"unverified")
    with pytest.raises(RuntimeError, match="not a verified member"):
        module.resolve_binary("bundle")


@pytest.mark.parametrize("matches", [0, 2])
def test_resolver_refuses_missing_or_ambiguous_manifest_identity(bin_dir, bundle_zip, matches):
    module, target = bin_dir
    _write_manifest(target, *([_bundle_entry(bundle_zip)] * matches))
    # Empty TOML needs the list declaration to distinguish it from an invalid document.
    if not matches:
        (target / "manifest.toml").write_text("binary = []\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="exactly one"):
        module.resolve_binary("bundle")


def test_normal_fetch_does_not_repair_or_execute_a_mismatched_install(bin_dir, bundle_zip, monkeypatch):
    module, target = bin_dir
    entry = _bundle_entry(bundle_zip)
    _write_manifest(target, entry)
    module._fetch(entry)
    member = target / "kit/usr/bin/sh.exe"
    member.write_bytes(b"tampered")
    monkeypatch.setattr(module.sys, "argv", ["fetch"])
    monkeypatch.setattr(module, "_fetch", lambda _: pytest.fail("Mismatch must not trigger download"))
    assert module.main() == 2
    assert member.read_bytes() == b"tampered"


def test_default_install_root_follows_tool_file_not_cwd(tmp_path, monkeypatch):
    foreign = tmp_path / "product"
    (foreign / "tools/bin").mkdir(parents=True)
    monkeypatch.chdir(foreign)
    assert _load().BIN == _SCRIPT.parent / "bin"


@pytest.mark.parametrize("damage", [None, "missing", "entry", "runtime"])
def test_harness_uses_only_verified_tool_root_bundle(tmp_path, bundle_zip, monkeypatch, damage):
    from tests.devtools import dev_lanes_harness as harness
    tool = tmp_path / "tool"
    script = tool / "tools/fetch_dev_binaries.py"
    script.parent.mkdir(parents=True)
    script.write_bytes(_SCRIPT.read_bytes())
    target = tool / "tools/bin"
    target.mkdir()
    entry = _bundle_entry(bundle_zip) | {"name": "posix_sh"}
    _write_manifest(target, entry)
    module = _load()
    monkeypatch.setattr(module, "BIN", target)
    module._fetch(entry)
    from gepetto_devinfra import revisions
    from tests.test_revisions import git
    package = tool / 'gepetto_devinfra'
    package.mkdir()
    (package / '__init__.py').write_text('', encoding='utf-8')
    git(tool, 'init', '-b', 'master')
    git(tool, 'config', 'user.name', 'Synthetic tool')
    git(tool, 'config', 'user.email', 'tool@example.invalid')
    # Installed payloads are provisioning inputs, never Git export content.
    (tool / '.gitattributes').write_bytes((_SCRIPT.parent.parent / '.gitattributes').read_bytes())
    git(tool, 'add', '.gitattributes', 'gepetto_devinfra', 'tools/fetch_dev_binaries.py', 'tools/bin/manifest.toml')
    git(tool, '-c', 'core.hooksPath=NUL', 'commit', '-m', 'tested binary manifest')
    product = tmp_path / 'product'
    product.mkdir()
    git(product, 'init', '-b', 'master')
    revisions.activate(product, git(tool, 'rev-parse', 'HEAD'), source_root=tool, binary_source=target, pl=True)
    selected = revisions.selected_binding(product, binary_names=('posix_sh',))
    executable = Path(selected['binaries']['posix_sh'])
    if damage == 'missing':
        executable.unlink()
    elif damage:
        path = executable if damage == 'entry' else executable.parent / 'msys-2.0.dll'
        path.write_bytes(b'tampered')
    monkeypatch.setattr(harness.shutil, 'which', lambda _: 'foreign-shell.exe')
    if damage:
        for resolver in (harness._pinned_sh_bin, harness._posix_sh, harness._posix_sh_env):
            with pytest.raises(RuntimeError, match='MISSING|MISMATCH'):
                resolver(product)
    else:
        import os
        expected = executable.parent
        assert harness._pinned_sh_bin(product) == expected
        assert harness._posix_sh(product) == str(expected / 'sh.exe')
        assert harness._posix_sh_env(product)['PATH'].split(os.pathsep)[0] == str(expected)
