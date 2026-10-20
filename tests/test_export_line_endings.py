"""Canonical export bytes remain independent of Git checkout text conversion."""
from pathlib import Path
import hashlib
import io
import tarfile

import pytest

from gepetto_devinfra import revisions as rev
from tests.test_revisions import candidate, git


def commit_file(source, name, raw):
    target = source / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)
    (source / '.gitattributes').write_text(
        '* text=auto\n*.ps1 text eol=crlf\n*.bin binary\n', encoding='utf-8')
    git(source, 'add', '.')
    git(source, 'commit', '-m', 'synthetic text conversion contract')
    return git(source, 'rev-parse', 'HEAD')


def tar_file(raw, name):
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        return archive.extractfile(name).read()


def test_driver_crlf_archive_policy_preserves_canonical_export(candidate):
    source, _, product, common, payload = candidate
    name = 'tests/fixtures/recovery_routes.ps1'
    raw = (Path(__file__).parent / 'fixtures/recovery_routes.ps1').read_bytes()
    assert hashlib.sha256(raw).hexdigest() == '4b8647df947efab9794ec08e0b640195ceb2349bd5880a8222b8e42792f46d95'
    sha = commit_file(source, name, raw)
    blob = rev._git(source, 'cat-file', 'blob', sha + ':' + name)
    ordinary = tar_file(rev._git(source, 'archive', '--format=tar', sha), name)
    assert blob == raw and ordinary == raw.replace(b'\n', b'\r\n')
    assert ordinary != blob
    export = rev.build_export(source, sha, common)
    assert (export.path / name).read_bytes() == blob
    assert rev.verify_export(source, sha, export.path) == export
    (export.path / name).write_bytes(ordinary)
    with pytest.raises(rev.RevisionError, match='EXPORT_CONTENT_MISMATCH'):
        rev.verify_export(source, sha, export.path)


@pytest.mark.parametrize('name,raw', [
    ('lf.ps1', b'one\ntwo\n'),
    ('mixed.ps1', b'one\r\ntwo\n'),
    ('lone-cr.ps1', b'one\rtwo\n'),
    ('bom.ps1', b'\xef\xbb\xbf' + b'one\ntwo\n'),
    ('binary.bin', b'one\x00two\n'),
    ('text.txt', b'one\ntwo\n'),
    ('node.test.cjs', b'one\ntwo\n'),
])
def test_export_bytes_are_committed_bytes(candidate, name, raw):
    source, _, product, common, payload = candidate
    git(source, 'config', 'core.autocrlf', 'true')
    sha = commit_file(source, name, raw)
    expected = rev._git(source, 'cat-file', 'blob', sha + ':' + name)
    export = rev.build_export(source, sha, common)
    assert (export.path / name).read_bytes() == expected
    assert rev.verify_export(source, sha, export.path) == export


@pytest.mark.parametrize('damage', ['content', 'eol'])
def test_corrupt_archive_payload_is_still_refused(candidate, monkeypatch, damage):
    source, _, product, common, payload = candidate
    name = 'driver.ps1'
    sha = commit_file(source, name, b'one\ntwo\n')
    original = rev._canonical_archive
    def corrupt(*args):
        output = io.BytesIO()
        with tarfile.open(fileobj=io.BytesIO(original(*args))) as incoming:
            with tarfile.open(fileobj=output, mode='w') as outgoing:
                for member in incoming:
                    if not member.isfile():
                        outgoing.addfile(member)
                        continue
                    raw = incoming.extractfile(member).read()
                    if member.name == name:
                        raw = raw.replace(b'one', b'bad') if damage == 'content' else raw.replace(b'\n', b'\r\n')
                        member.size = len(raw)
                    outgoing.addfile(member, io.BytesIO(raw))
        return output.getvalue()
    monkeypatch.setattr(rev, '_canonical_archive', corrupt)
    with pytest.raises(rev.RevisionError, match='EXPORT_CONTENT_MISMATCH: driver.ps1'):
        rev.build_export(source, sha, common)
    assert not (common / 'gepetto-devinfra' / sha).exists()


def test_mutable_source_attributes_cannot_hide_export_entries(candidate):
    source, sha, product, common, payload = candidate
    info = source / '.git/info/attributes'
    info.write_text('engine.txt export-ignore\n', encoding='utf-8')
    export = rev.build_export(source, sha, common)
    assert (export.path / 'engine.txt').read_bytes() == rev._git(source, 'cat-file', 'blob', sha + ':engine.txt')
