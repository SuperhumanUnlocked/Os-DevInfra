"""Slot delta: proof-slot membership of a Product candidate against a base commit.

Diagnostic only (BL-182 AP-10). It authorizes nothing, writes nothing into the
Product, and no planner, execution or integration path calls it. Tests inside a
slot are Product-owned and freely reorganizable (PL ruling); this report makes
the membership changes visible for Product review. It does not judge them and
it has no rename heuristics: a moved or renamed test is one removal plus one
addition.

Both sides are full `consumer_nodes.collect_inventory` inventories with
undefined-but-well-formed slot ids admitted. The candidate is the Product root
as it stands (HEAD, index, worktree). The base is a fresh Git repository in a
scratch directory that borrows the Product's object store read-only (an
`objects/info/alternates` entry) and checks out the base commit there. The
Product repository, its refs, index and worktree are only read. Both sides
collect in the candidate's interpreter worlds, so every world lock of the base
must equal the candidate's (`worlds.resolve_product_world`); `--base-python`
names another interpreter for a base whose locks differ.

Every defined slot of every cohort is covered. A tag
slot's members are the nodes tagged with it; a root slot's members are every
collected node of its world under its root, as `proof_slots` resolves them.

    python -m os_devinfra.quality.slot_delta --product-root <root>
        --python <root>/.venv/Scripts/python.exe --base <commit> --json <out.json>
        [--base-python <python>] [--scratch <dir>]

Exit 0 for a completed report whatever it contains; 2 when no report could be
produced (the reason on stderr, no JSON written).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

SCHEMA = "gepetto.slot_delta/1"
EMPTY, TIER_B_ONLY, RUNNABLE = "empty", "tier_b_only", "runnable"


def _git(root, *args, env=None):
    from ..revisions import _git_environment
    from .identity import ContractError
    result = subprocess.run(["git", "--no-replace-objects", "-C", str(root), *args],
                            env=env or _git_environment(), capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise ContractError(f"SLOT_DELTA_GIT: git {' '.join(args)}: {(result.stderr or result.stdout).strip()[-500:]}")
    return result.stdout.strip()


def resolve_base(product_root, base):
    """The full commit id of `base` in the Product repository (read-only)."""
    return _git(product_root, "rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}")


def line_ending(data):
    """"lf" or "crlf" when every line of `data` ends that way; None when mixed or none."""
    crlf, lf = data.count(b"\r\n"), data.count(b"\n")
    if lf == 0 or 0 < crlf < lf:
        return None
    return "crlf" if crlf else "lf"


def lock_line_endings(product_root):
    """World lock path -> the line ending the Product worktree holds it in.

    Read-only. A lock that is absent, unreadable, without line endings or mixed
    is not listed, so its checkout keeps the Product's own Git settings.
    """
    from .worlds import WORLD_DEPENDENCY_FILES
    found = {}
    for _pyproject, lock in sorted(WORLD_DEPENDENCY_FILES.values()):
        try:
            data = (Path(product_root) / lock).read_bytes()
        except OSError:
            continue
        eol = line_ending(data)
        if eol is not None:
            found[lock] = eol
    return found


def materialize_base(product_root, commit, target):
    """Check `commit` out into `target`, a new repository borrowing the Product's objects.

    Only reads the Product repository: `rev-parse`, `config --get` and the bytes of
    its world locks. Writes go to `target` alone. The checkout uses the Product's
    own line-ending settings, so the base bytes are what a checkout in the Product
    would give, with one exception: each world lock is checked out in the line
    ending the Product's worktree holds it in (`lock_line_endings`), because `uv`
    writes a lock in LF whatever Git's settings and the world rule
    (`worlds.resolve_product_world`) compares exact bytes. Only the
    representation follows the worktree. The content is always the commit's, so a
    lock that differs in content from the commit's is still refused by that rule.
    """
    from .identity import ContractError
    target = Path(target)
    objects = Path(_git(product_root, "rev-parse", "--path-format=absolute", "--git-common-dir")) / "objects"
    _git(target.parent, "init", "-q", str(target))
    # Bytes: a text-mode write would end the line in CR LF, which Git reads as part of the path.
    (target / ".git/objects/info/alternates").write_bytes(str(objects).replace("\\", "/").encode("utf-8") + b"\n")
    for key in ("core.autocrlf", "core.eol", "core.symlinks"):
        try:
            value = _git(product_root, "config", "--get", key)
        except ContractError:  # an unset key is `git config` exit 1
            continue
        _git(target, "config", key, value)
    # `info/attributes` outranks the commit's `.gitattributes` and `core.autocrlf`.
    attributes = "".join(f"/{lock} text eol={eol}\n" for lock, eol in lock_line_endings(product_root).items())
    if attributes:
        (target / ".git/info").mkdir(exist_ok=True)
        (target / ".git/info/attributes").write_bytes(attributes.encode("utf-8"))
    _git(target, "-c", "advice.detachedHead=false", "checkout", "-q", "--detach", commit)
    return target


def _members(inventory, slots):
    """slot id -> {node key: tier_b}; node key -> its literal tags; every defined slot present."""
    from .proof_slots import ROOT_SLOT, _under
    nodes = {f"{n.world}:{n.nodeid}": (n.world, n.nodeid.partition("::")[0], frozenset(n.slots), n.tier_b)
             for n in inventory.python}
    nodes.update({f"node:{f.path}": ("node", f.path, frozenset(f.slots), False) for f in inventory.node})
    members = {s.id: {} for s in slots}
    for key, (_world, _file, tags, tier_b) in nodes.items():
        for tag in tags:
            members.setdefault(tag, {})[key] = tier_b
    for slot in slots:
        if slot.kind == ROOT_SLOT:
            members[slot.id] = {key: tier_b for key, (world, file, _tags, tier_b) in nodes.items()
                                if world == slot.world and _under(file, slot.allowed_roots[0])}
    return members, {key: tags for key, (_w, _f, tags, _t) in nodes.items()}


def _state(members):
    if not members:
        return EMPTY
    return TIER_B_ONLY if all(members.values()) else RUNNABLE


def compare(base, candidate, slots):
    """The delta of two inventories over `slots`; deterministic, JSON-ready."""
    from .catalog_cohorts import RECORD_MODE

    defined = {s.id: s for s in slots}
    base_members, base_tags = _members(base, slots)
    cand_members, cand_tags = _members(candidate, slots)
    changed = []
    for slot_id in sorted(defined):
        was, now = base_members[slot_id], cand_members[slot_id]
        before, after = _state(was), _state(now)
        flags = []
        if before == EMPTY and after != EMPTY:
            flags.append("became_non_empty")
        if before != EMPTY and after == EMPTY:
            flags.append("became_empty")
        if EMPTY not in (before, after) and before != after:
            flags.append("tier_changed")
        removed, added = sorted(set(was) - set(now)), sorted(set(now) - set(was))
        if removed or added or flags:
            slot = defined[slot_id]
            changed.append({
                "slot": slot_id, "cohort": slot.cohort, "mode": RECORD_MODE, "kind": slot.kind,
                "removed": removed, "added": added, "flags": flags,
                "base": {"nodes": len(was), "state": before},
                "candidate": {"nodes": len(now), "state": after},
            })
    both = sorted(set(base_tags) & set(cand_tags))
    undefined = {}
    for side, members in (("base", base_members), ("candidate", cand_members)):
        undefined[side] = {slot: sorted(nodes) for slot, nodes in sorted(members.items()) if slot not in defined}
    return {
        "slots": changed,
        "nodes_lost_all_tags": [k for k in both if base_tags[k] and not cand_tags[k]],
        "nodes_gained_first_tag": [k for k in both if cand_tags[k] and not base_tags[k]],
        "undefined_slots": undefined,
    }


def report(product_root, canonical_python, base, *, base_python=None, scratch=None):
    """Collect both inventories and compare them; the full JSON document."""
    from .consumer_nodes import collect_inventory
    from .proof_slots import SLOTS
    root = Path(product_root).resolve()
    commit = resolve_base(root, base)
    ids = frozenset(s.id for s in SLOTS)
    work = Path(tempfile.mkdtemp(prefix="slot-delta-", dir=scratch))
    try:
        tree = materialize_base(root, commit, work / "base")
        candidate = collect_inventory(root, canonical_python, ids, admit_undefined=True)
        base_inventory = collect_inventory(tree, base_python or canonical_python, ids, admit_undefined=True)
    finally:
        _remove(work)
    delta = compare(base_inventory, candidate, SLOTS)
    flags = [f for s in delta["slots"] for f in s["flags"]]
    return {
        "schema": SCHEMA,
        "product_root": str(root),
        "base_commit": commit,
        "candidate_source": candidate.source,
        "base_source": base_inventory.source,
        "defined_slots": len(SLOTS),
        "summary": {
            "slots_changed": len(delta["slots"]),
            "nodes_removed": sum(len(s["removed"]) for s in delta["slots"]),
            "nodes_added": sum(len(s["added"]) for s in delta["slots"]),
            "became_empty": flags.count("became_empty"),
            "became_non_empty": flags.count("became_non_empty"),
            "tier_changed": flags.count("tier_changed"),
            "nodes_lost_all_tags": len(delta["nodes_lost_all_tags"]),
            "nodes_gained_first_tag": len(delta["nodes_gained_first_tag"]),
            "undefined_slots": {side: len(v) for side, v in delta["undefined_slots"].items()},
            "inventory": {"base": [len(base_inventory.python), len(base_inventory.node)],
                          "candidate": [len(candidate.python), len(candidate.node)]},
        },
        **delta,
    }


def render(document):
    """The human-readable summary of a report document."""
    s = document["summary"]
    lines = [
        f"Slot delta {document['base_commit'][:12]} -> candidate {document['product_root']}",
        f"  defined slots {document['defined_slots']}, changed {s['slots_changed']}; "
        f"nodes removed {s['nodes_removed']}, added {s['nodes_added']}",
        f"  became empty {s['became_empty']}, became non-empty {s['became_non_empty']}, tier changed {s['tier_changed']}",
        f"  nodes lost all tags {s['nodes_lost_all_tags']}, gained first tag {s['nodes_gained_first_tag']}; "
        f"undefined slot ids base {s['undefined_slots']['base']}, candidate {s['undefined_slots']['candidate']}",
    ]
    if not (s["slots_changed"] or s["nodes_lost_all_tags"] or s["nodes_gained_first_tag"]
            or s["undefined_slots"]["base"] or s["undefined_slots"]["candidate"]):
        lines.append("  no membership change")
    for entry in document["slots"]:
        b, c = entry["base"], entry["candidate"]
        flags = f" [{', '.join(entry['flags'])}]" if entry["flags"] else ""
        lines.append(f"{entry['slot']} ({entry['cohort']} {entry['mode']}): "
                     f"{b['nodes']} {b['state']} -> {c['nodes']} {c['state']}{flags}")
        lines += [f"  - {key}" for key in entry["removed"]] + [f"  + {key}" for key in entry["added"]]
    for title, keys in (("nodes that lost all tags", document["nodes_lost_all_tags"]),
                        ("nodes that gained their first tag", document["nodes_gained_first_tag"])):
        if keys:
            lines.append(title + ":")
            lines += [f"  {key}" for key in keys]
    for side in ("base", "candidate"):
        for slot, keys in document["undefined_slots"][side].items():
            lines.append(f"undefined slot {slot!r} in {side}:")
            lines += [f"  {key}" for key in keys]
    return "\n".join(lines) + "\n"


def _remove(path):
    def writable(function, name, _info):
        os.chmod(name, stat.S_IWRITE)
        function(name)
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=writable)
    else:  # pragma: no cover - the export runs 3.14
        shutil.rmtree(path, onerror=writable)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m os_devinfra.quality.slot_delta",
                                     description="Proof-slot membership delta of a Product candidate against a base commit (diagnostic only).")
    parser.add_argument("--product-root", required=True, type=Path)
    parser.add_argument("--python", required=True, type=Path, help="the Product's canonical root-world interpreter")
    parser.add_argument("--base", required=True, help="the base commit (any commit-ish the Product repository resolves)")
    parser.add_argument("--json", required=True, type=Path, help="where the machine-readable report is written")
    parser.add_argument("--base-python", type=Path, help="interpreter for the base when its world locks differ")
    parser.add_argument("--scratch", type=Path, help="parent directory for the base checkout (default: system temp)")
    args = parser.parse_args(argv)
    from .identity import ContractError
    try:
        document = report(args.product_root, args.python, args.base, base_python=args.base_python, scratch=args.scratch)
        text = json.dumps(document, indent=2, sort_keys=True) + "\n"
        temporary = args.json.with_name(args.json.name + ".tmp")
        temporary.write_bytes(text.encode("utf-8"))
        os.replace(temporary, args.json)
    except (ContractError, OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"slot_delta: no report: {error}", file=sys.stderr)
        return 2
    sys.stdout.write(render(document))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
