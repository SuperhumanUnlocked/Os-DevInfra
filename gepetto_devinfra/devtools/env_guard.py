"""Central-environment fingerprinting for the zero-mutation proof (AP-7/AP-10).

Three signals, chosen because each catches a different kind of drift:
``uv.lock`` hash (contract changed), ``pyvenv.cfg`` (interpreter/uv changed),
installed top-level names (something was installed or removed out of band).
Every function only reads; nothing here creates, syncs, or repairs a ``.venv``.
"""
from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

MISSING = "<missing>"

# Directories inside site-packages that describe rather than provide a package.
_METADATA_SUFFIXES = (".dist-info", ".egg-info", ".egg-link")
_IGNORED_TOP_LEVEL = frozenset({"__pycache__", "__editable__"})


@dataclass(frozen=True)
class EnvFingerprint:
    """Immutable, JSON-round-trippable snapshot of one dependency world."""

    world_root: str
    uv_lock_sha256: str
    pyvenv_cfg: str
    top_level: tuple[str, ...] = field(default=())

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> EnvFingerprint:
        return cls(
            world_root=data["world_root"],
            uv_lock_sha256=data["uv_lock_sha256"],
            pyvenv_cfg=data["pyvenv_cfg"],
            top_level=tuple(data.get("top_level", ())),
        )


def _sha256(path: Path) -> str:
    if not path.is_file():
        return MISSING
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def site_packages_dir(venv_root: Path) -> Path | None:
    """Locate site-packages for either layout; ``None`` if the venv has none."""
    windows = venv_root / "Lib" / "site-packages"
    if windows.is_dir():
        return windows
    for candidate in sorted((venv_root / "lib").glob("python*/site-packages")):
        if candidate.is_dir():
            return candidate
    return None


def top_level_names(venv_root: Path) -> tuple[str, ...]:
    """Sorted, de-duplicated importable top-level names, metadata dirs stripped."""
    sp = site_packages_dir(venv_root)
    if sp is None:
        return ()
    names: set[str] = set()
    for entry in sp.iterdir():
        name = entry.name
        if name in _IGNORED_TOP_LEVEL or name.startswith("."):
            continue
        if entry.is_dir():
            if name.endswith(_METADATA_SUFFIXES):
                continue
            names.add(name)
        elif entry.suffix in (".py", ".pth"):
            names.add(entry.name)
    return tuple(sorted(names))


def fingerprint(world_root: str | os.PathLike[str]) -> EnvFingerprint:
    """Fingerprint the dependency world rooted at ``world_root`` (holds uv.lock + .venv)."""
    root = Path(world_root).expanduser().resolve()
    venv = root / ".venv"
    cfg = venv / "pyvenv.cfg"
    return EnvFingerprint(
        world_root=str(root),
        uv_lock_sha256=_sha256(root / "uv.lock"),
        pyvenv_cfg=cfg.read_text(encoding="utf-8") if cfg.is_file() else MISSING,
        top_level=top_level_names(venv),
    )


def capture(world_roots: Sequence[str | os.PathLike[str]]) -> dict:
    """Fingerprint every world; the returned dict is the on-disk proof artifact."""
    return {"worlds": [fingerprint(r).to_dict() for r in world_roots]}


def compare(before: dict, after: dict) -> tuple[str, ...]:
    """Differences between two captures; empty means zero mutation."""
    diffs: list[str] = []
    b = {w["world_root"]: EnvFingerprint.from_dict(w) for w in before.get("worlds", [])}
    a = {w["world_root"]: EnvFingerprint.from_dict(w) for w in after.get("worlds", [])}

    for root in sorted(set(b) - set(a)):
        diffs.append(f"{root}: world disappeared from the capture")
    for root in sorted(set(a) - set(b)):
        diffs.append(f"{root}: world appeared in the capture")

    for root in sorted(set(b) & set(a)):
        fb, fa = b[root], a[root]
        if fb.uv_lock_sha256 != fa.uv_lock_sha256:
            diffs.append(f"{root}: uv.lock changed ({fb.uv_lock_sha256[:12]} -> {fa.uv_lock_sha256[:12]})")
        if fb.pyvenv_cfg != fa.pyvenv_cfg:
            diffs.append(f"{root}: pyvenv.cfg changed")
        added = sorted(set(fa.top_level) - set(fb.top_level))
        removed = sorted(set(fb.top_level) - set(fa.top_level))
        if added:
            diffs.append(f"{root}: packages added: {', '.join(added)}")
        if removed:
            diffs.append(f"{root}: packages removed: {', '.join(removed)}")
    return tuple(diffs)


def main(argv: Sequence[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="python -m gepetto_devinfra.devtools.env_guard",
        description="Capture or compare central-environment fingerprints (read-only).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_cap = sub.add_parser("capture", help="Write a fingerprint JSON to stdout or --out.")
    p_cap.add_argument("world_roots", nargs="+", help="Dependency-world roots (hold uv.lock + .venv).")
    p_cap.add_argument("--out", default=None, help="Write JSON here instead of stdout.")

    p_cmp = sub.add_parser("compare", help="Compare two capture files; exit 1 on any difference.")
    p_cmp.add_argument("before")
    p_cmp.add_argument("after")

    args = parser.parse_args(argv)

    if args.command == "capture":
        payload = json.dumps(capture(args.world_roots), indent=2, sort_keys=True)
        if args.out:
            Path(args.out).write_text(payload, encoding="utf-8")
            print(f"captured {len(args.world_roots)} world(s) -> {args.out}")
        else:
            print(payload)
        return 0

    diffs = compare(
        json.loads(Path(args.before).read_text(encoding="utf-8")),
        json.loads(Path(args.after).read_text(encoding="utf-8")),
    )
    if not diffs:
        print("UNCHANGED")
        return 0
    print("CHANGED")
    for d in diffs:
        print(f"  - {d}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
