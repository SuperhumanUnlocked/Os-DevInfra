r"""Fetch and verify pinned development binaries (BL-120 AP-4).

Reads tools/bin/manifest.toml, downloads each Windows x64 asset into tools/bin/, verifies its
SHA-256 against the manifest, extracts the executable from an archive where needed, and deletes
the archive. A binary already present with the recorded exe_sha256 is skipped, so a re-run is
cheap and needs no network.

    .venv\Scripts\python.exe tools\fetch_dev_binaries.py            fetch + verify
    .venv\Scripts\python.exe tools\fetch_dev_binaries.py --check    verify only, no network

EXIT 0 = every binary present and verified. EXIT 1 = --check found one missing. EXIT 2 = a
SHA-256 mismatch. A mismatch is never repaired automatically: the file is left where it is and
the run stops, because a wrong digest means the asset is not the one that was audited.

Two entry shapes (BL-161 AP-1). A SINGLE-FILE entry names one `exe` and one `exe_sha256`, and
optionally one `archive_member` to lift out of a zip. A BUNDLE entry names `bundle_dir` plus
`archive_members` -- several members of one asset, each with its own sha256 -- and carries no
`exe_sha256`, because every digest it needs already lives once in `archive_members`; its `exe`
names the bundle's entry point relative to tools/bin/. A bundle exists because some tools are
not one file: POSIX sh needs its msys runtime and the coreutils the hooks call, and a shell
without them would verify clean and then fail at the first `date`.

Bundle members are digest-checked IN FULL BEFORE ANY of them is written, so a tampered member
cannot leave a half-extracted bundle on disk that the next --check would report as merely
"missing" something. Member digests are verified only after the enclosing asset's own digest
has passed, never instead of it.

The binaries are gitignored; only this script and manifest.toml are tracked. Runtime binaries
belong under os_organism/EC/Tools/, never here (PL ruling 2026-09-10).
"""
import hashlib
import sys
import tomllib
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

BIN = Path(__file__).resolve().parent / "bin"

def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()

def _members(entry):
    """[(path_in_archive, destination, sha256)] for a bundle entry, [] for a single-file one.

    Each member keeps its archive-relative path under BIN/<bundle_dir>/ -- it is NOT flattened
    to a basename. That layout is load-bearing, not cosmetic: msys derives its virtual root
    from where msys-2.0.dll sits (two levels up from the dll), and then looks for programs on
    /usr/bin:/bin under that root. Flattened into BIN/<bundle_dir>/, the dll would put the root
    at BIN/ and every one of sh's own utilities would fall outside the search path -- measured,
    BL-161 AP-1: `uname: command not found`, and the same for date, tr and cat. Kept at
    usr/bin/, the root lands on BIN/<bundle_dir>/ and the shell finds its siblings.
    """
    specs = entry.get("archive_members")
    if not specs:
        return []
    root = BIN / entry["bundle_dir"]
    return [(s["path"], root / PurePosixPath(s["path"]), s["sha256"]) for s in specs]

def _verify(entry):
    """(ok, message) for what this entry should have on disk right now."""
    members = _members(entry)
    if members:
        for _, destination, expected in members:
            if not destination.is_file():
                return False, "MISSING %s" % destination.relative_to(BIN).as_posix()
            got = _sha256(destination)
            if got != expected:
                return False, "MISMATCH %s sha256=%s..." % (destination.name, got[:16])
        # The entry point is what every consumer actually invokes, so a manifest whose `exe`
        # does not name one of the members it just verified is a defect, not a fetch problem.
        # `is_file()` proved only that some file sits at that path -- including one no digest
        # in this manifest covers -- while the property this channel promises is membership.
        # Every member reaching this line has been is_file- and digest-checked above, so
        # membership subsumes the existence test rather than sitting beside it. Compared as
        # paths, not strings: pathlib normalizes separators, and case on the platforms that
        # fold it; a `.`/`..` segment is left uncollapsed and so refused, which is the safe
        # direction for the value that decides what gets executed. Reported under MISMATCH
        # because no re-fetch repairs a manifest, and main() must not read it as merely
        # missing and then try.
        if (BIN / entry["exe"]) not in {destination for _, destination, _ in members}:
            return False, "MISMATCH exe %s is not a verified member" % entry["exe"]
        return True, "OK"
    exe = BIN / entry["exe"]
    if not exe.is_file():
        return False, "MISSING"
    got = _sha256(exe)
    if got != entry["exe_sha256"]:
        return False, "MISMATCH exe sha256=%s..." % got[:16]
    return True, "OK"

def _extract_bundle(archive_path, members):
    """Read every member, digest it, and only then write any of them. Error string or None."""
    payloads = []
    with zipfile.ZipFile(archive_path) as archive:
        for name, destination, expected in members:
            try:
                blob = archive.read(name)
            except KeyError:
                return "MEMBER ABSENT %s not in %s" % (name, archive_path.name)
            got = hashlib.sha256(blob).hexdigest()
            if got != expected:
                return "MEMBER MISMATCH %s expected=%s... got=%s..." % (name, expected[:16], got[:16])
            payloads.append((destination, blob))
    for destination, blob in payloads:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(blob)
    return None

def _fetch(entry):
    """Download, verify the archive digest, extract. Returns an error string or None."""
    url = entry["url"]
    tmp = BIN / url.rsplit("/", 1)[-1]
    request = urllib.request.Request(url, headers={"User-Agent": "gepetto-dev-binaries"})
    with urllib.request.urlopen(request, timeout=300) as response:
        tmp.write_bytes(response.read())
    got = _sha256(tmp)
    if got != entry["sha256"]:
        return "DOWNLOAD MISMATCH %s expected=%s... got=%s..." % (tmp.name, entry["sha256"][:16], got[:16])
    members = _members(entry)
    if members:
        error = _extract_bundle(tmp, members)
        if error:
            return error
        tmp.unlink()
        return None
    member = entry.get("archive_member")
    if member:
        with zipfile.ZipFile(tmp) as archive:
            (BIN / entry["exe"]).write_bytes(archive.read(member))
        tmp.unlink()
    elif tmp.name != entry["exe"]:
        tmp.replace(BIN / entry["exe"])
    return None

def resolve_binary(name):
    """Return only a manifest-covered executable with all required bytes verified.

    Bundled runtimes and utilities are part of the executable contract: checking
    the entry point alone can accept a shell that cannot run the repository hooks.
    Resolution never fetches or falls back to an ambient executable.
    """
    entries = tomllib.loads((BIN / "manifest.toml").read_text(encoding="utf-8"))["binary"]
    matches = [entry for entry in entries if entry["name"] == name]
    if len(matches) != 1:
        raise RuntimeError(f"Expected exactly one pinned binary named {name!r}")
    entry = matches[0]
    ok, message = _verify(entry)
    if not ok:
        raise RuntimeError(f"Pinned binary {name}: {message}; run tools/fetch_dev_binaries.py --check")
    return BIN / entry["exe"]


def main():
    check_only = "--check" in sys.argv
    entries = tomllib.loads((BIN / "manifest.toml").read_text(encoding="utf-8"))["binary"]
    rc = 0
    for entry in entries:
        ok, message = _verify(entry)
        if ok:
            print("  %-12s %-8s OK (verified)" % (entry["name"], entry["version"]))
            continue
        if message.startswith("MISMATCH") and not check_only:
            print("  %-12s %-8s %s" % (entry["name"], entry["version"], message))
            return 2
        if check_only:
            print("  %-12s %-8s %s" % (entry["name"], entry["version"], message))
            rc = max(rc, 2 if message.startswith("MISMATCH") else 1)
            continue
        error = _fetch(entry)
        if error:
            print("  %-12s %s" % (entry["name"], error))
            return 2
        ok, message = _verify(entry)
        print("  %-12s %-8s %s" % (entry["name"], entry["version"], "OK (fetched)" if ok else message))
        if not ok:
            return 2
    return rc

if __name__ == "__main__":
    sys.exit(main())
