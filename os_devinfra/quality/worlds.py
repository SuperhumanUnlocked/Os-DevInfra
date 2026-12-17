"""Declared dependency worlds (BL-147 AP-1b).

A world is a PROVIDER. The catalog already binds one `ExecutionContext` per
provider, and `pytest_elevated` is the precedent: the same kind of member, run
by a provider whose context overrides one field. A world overrides
`interpreter_identity` instead of `privilege`, so a plan batch declares its
interpreter without any new field -- the ExecutionContext, ProviderBatch and
EvidencePlan schemas are untouched.

The world interpreter is derived from the ROOT interpreter's location, never
from `worktree_identity`. A lane context that names another worktree still
binds the world beside the root interpreter it was given.
"""

from __future__ import annotations

import json
import re
import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .identity import ContractError

#: world -> the repository tree whose tests run in it. The ONLY enumeration.
WORLD_ROOTS: dict[str, str] = {"assessment": "os_organism/E3/assessment"}
#: The name of the world every path outside `WORLD_ROOTS` runs in.
ROOT_WORLD = "root"

ASSESSMENT_PYTEST_PROVIDER = "pytest_assessment"
#: provider -> world. A provider not listed here runs in the root world.
WORLD_PROVIDERS: dict[str, str] = {ASSESSMENT_PYTEST_PROVIDER: "assessment"}
#: provider -> member-id prefix (without the trailing colon).
WORLD_MEMBER_PREFIXES: dict[str, str] = {ASSESSMENT_PYTEST_PROVIDER: "pytest-assessment"}
#: BL-206 AP-B5 (AC16): world -> the root-world Families that carry its
#: cross-world contracts. A dependency change proven confined to the world plans
#: these beside the world's own Families (`planner.world_confinement`).
WORLD_CONTRACT_FAMILIES: dict[str, frozenset[str]] = {
    "assessment": frozenset({"cross.world_lock_parity", "epoptis.dependency_reporting"}),
}

_VENV_INTERPRETERS = (
    (".venv", "Scripts", "python.exe"),
    (".venv", "bin", "python"),
    (".venv", "bin", "python3"),
)


def split_interpreter_identity(identity: str) -> tuple[Path, str]:
    """`<path>|<major.minor>` -> (path, version). Fail-closed on any other shape."""
    if not isinstance(identity, str) or identity.count("|") != 1:
        raise ContractError(f"interpreter identity {identity!r} is not '<path>|<major.minor>'")
    path, version = identity.split("|")
    if not path or not version:
        raise ContractError(f"interpreter identity {identity!r} is not '<path>|<major.minor>'")
    return Path(path), version


def world_interpreter(root_interpreter: Path, world: str) -> Path:
    """The world's venv interpreter beside the root venv that `root_interpreter` is.

    `<X>\\.venv\\Scripts\\python.exe` -> `<X>\\<world root>\\.venv\\Scripts\\python.exe`.
    Anything that is not a root-venv interpreter cannot be mapped and is refused:
    a world binding is derived or it does not exist.
    """
    root = WORLD_ROOTS.get(world)
    if root is None:
        raise ContractError(f"unknown dependency world {world!r}")
    tail = tuple(part.lower() for part in root_interpreter.parts[-3:])
    for shape in _VENV_INTERPRETERS:
        if tail == tuple(part.lower() for part in shape):
            return root_interpreter.parents[2].joinpath(*root.split("/"), *shape)
    raise ContractError(
        f"cannot derive the {world!r} world interpreter: {str(root_interpreter)!r} "
        "is not a root .venv interpreter"
    )


def world_interpreter_identity(root_identity: str, world: str) -> str:
    """Catalog-side derivation: same version label, world venv path.

    TOTAL on purpose. `ExecutionContext.interpreter_identity` is free text in the
    frozen contract, and building a catalog must not start refusing contexts it
    accepted before. An identity that is not a root-venv interpreter therefore
    yields an `unbound:` identity no interpreter can ever measure to, so a world
    batch planned from it fails closed at execution (`measure_world_identity`
    derives the path strictly and refuses), never at catalog construction.
    """
    if world not in WORLD_ROOTS:
        raise ContractError(f"unknown dependency world {world!r}")
    try:
        path, version = split_interpreter_identity(root_identity)
        return f"{world_interpreter(path, world)}|{version}"
    except ContractError:
        return f"unbound:{world}:{root_identity}"


def pytest_provider_for(selector: str) -> tuple[str, str]:
    """(provider, member prefix) that must run an ordinary pytest selector.

    For builders that place a caller's suite by path: a selector under a world
    root belongs to that world's provider, anything else to plain `pytest`.
    """
    world = world_of_selector(selector)
    if world is None:
        return "pytest", "pytest"
    provider = next(p for p, w in WORLD_PROVIDERS.items() if w == world)
    return provider, WORLD_MEMBER_PREFIXES[provider]


def world_of_selector(selector: str) -> str | None:
    """The world whose root holds this selector's path, or None for the root world."""
    path = selector.partition("::")[0].replace("\\", "/")
    for world, root in WORLD_ROOTS.items():
        if path == root or path.startswith(root + "/"):
            return world
    return None


# --- BL-147 AP-4 WO-4-C: dependency deltas (design §5, PL R4) ----------------
#
# A lock or pyproject edit is a statement about PACKAGES, and the planner can
# only resolve packages it is told moved. These are the files that carry a
# world's dependency contract, and the pure function below turns their bytes at
# HEAD and in the worktree into exactly that statement. The planner never reads
# a file: it receives the deltas as an argument, and a world lock in the change
# set WITHOUT them plans GLOBAL (F-A), because an unresolved package set is an
# unknown one.

#: world -> (pyproject, lock). A file in neither tuple is not a world's contract;
#: `os_organism/EC/device_agents` keeps its own project and its own Family triggers.
WORLD_DEPENDENCY_FILES: dict[str, tuple[str, str]] = {
    ROOT_WORLD: ("pyproject.toml", "uv.lock"),
    "assessment": ("os_organism/E3/assessment/pyproject.toml", "os_organism/E3/assessment/uv.lock"),
}
#: pyproject sections whose change is a package move and nothing else.
PYPROJECT_DEPENDENCY_SECTIONS = frozenset({
    "dependency-groups", "project.dependencies", "project.optional-dependencies",
})
#: pyproject sections that configure a periodic check and no test run.
PYPROJECT_TOOL_CHECK_SECTIONS = frozenset({
    "tool.basedpyright", "tool.deptry", "tool.importlinter", "tool.pyright",
    "tool.ruff", "tool.ty",
})
#: Declared dev tools invoked only as a CLI, never imported (design 5.3 rule 4).
DEPENDENCY_CLI_TOOLS = frozenset({
    "basedpyright", "complexipy", "deptry", "import-linter", "ruff", "ty",
})

_REQUIREMENT_NAME = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


def world_of_dependency_file(path: str) -> tuple[str, str] | None:
    """(world, "pyproject" | "lock") for a world's dependency file, else None."""
    for world, (pyproject, lock) in WORLD_DEPENDENCY_FILES.items():
        if path == pyproject:
            return world, "pyproject"
        if path == lock:
            return world, "lock"
    return None


def normalize_package(name: str) -> str:
    """PEP 503, the spelling `uv.lock` uses."""
    return re.sub(r"[-_.]+", "-", name).lower()


@dataclass(frozen=True, slots=True)
class DependencyDeltas:
    """What moved in the world dependency files, per file. Pure data.

    `packages`: (file, package, old, new) -- a lock package whose resolved entry
    differs, or a pyproject requirement whose specifier set differs; `None` on a
    side means absent there. `sections`: (pyproject file, section) for every
    pyproject section whose parsed value differs. A world file with no entry is
    unchanged in meaning (comments, formatting, the lock `revision`).
    `parents` (BL-147 AP-4 WO-4-D, PL R2): (lock, package, parent) for a moved
    package whose DIRECT dependent `parent` moved in the same lock diff -- the
    only way a package no world imports may resolve instead of planning GLOBAL.
    """

    packages: tuple[tuple[str, str, str | None, str | None], ...] = ()
    sections: tuple[tuple[str, str], ...] = ()
    parents: tuple[tuple[str, str, str], ...] = ()
    #: BL-206 AP-B5 (AC16 2b): the root lock's package names on the planned side,
    #: supplied whether or not the root lock moved. Computed, never recorded: not
    #: in `describe`, not compared. None when missing, incomplete or ambiguous.
    root_packages: frozenset[str] | None = field(default=None, compare=False)

    def __post_init__(self) -> None:
        if not isinstance(self.packages, tuple) or not isinstance(self.sections, tuple):
            raise ContractError("dependency deltas must be tuples")
        for entry in self.packages:
            if (
                not isinstance(entry, tuple) or len(entry) != 4
                or world_of_dependency_file(entry[0]) is None
                or not isinstance(entry[1], str) or entry[1] != normalize_package(entry[1])
                or not all(side is None or isinstance(side, str) for side in entry[2:])
                or entry[2] == entry[3]
            ):
                raise ContractError(f"malformed dependency package delta {entry!r}")
        for entry in self.sections:
            kind = world_of_dependency_file(entry[0]) if isinstance(entry, tuple) and entry else None
            if (
                len(entry) != 2 or kind is None or kind[1] != "pyproject"
                or not isinstance(entry[1], str) or not entry[1]
            ):
                raise ContractError(f"malformed dependency section delta {entry!r}")
        if len({entry[:2] for entry in self.packages}) != len(self.packages):
            raise ContractError("dependency package deltas name one package twice for one file")
        moved = {entry[:2] for entry in self.packages}
        if not isinstance(self.parents, tuple) or not all(
            isinstance(entry, tuple) and len(entry) == 3
            and (world_of_dependency_file(entry[0]) or ("", ""))[1] == "lock"
            and (entry[0], entry[1]) in moved and (entry[0], entry[2]) in moved
            and entry[1] != entry[2]
            for entry in self.parents
        ):
            raise ContractError("dependency parents must name two moved packages of one lock")
        if self.root_packages is not None and (
            not isinstance(self.root_packages, frozenset)
            or not all(isinstance(name, str) and name == normalize_package(name) for name in self.root_packages)
        ):
            raise ContractError("dependency root_packages must be a frozenset of normalized names")
        object.__setattr__(self, "parents", tuple(sorted(set(self.parents))))
        object.__setattr__(self, "packages", tuple(sorted(self.packages, key=lambda e: (e[0], e[1]))))
        object.__setattr__(self, "sections", tuple(sorted(set(self.sections))))

    def moved(self, path: str) -> dict[str, tuple[str | None, str | None]]:
        return {package: (old, new) for file, package, old, new in self.packages if file == path}

    def moved_parents(self, path: str, package: str) -> tuple[str, ...]:
        """The moved direct dependents of `package` in lock `path`."""
        return tuple(parent for file, child, parent in self.parents if file == path and child == package)

    def changed_sections(self, path: str) -> frozenset[str]:
        return frozenset(section for file, section in self.sections if file == path)

    def describe(self, paths: "frozenset[str] | set[str] | None" = None) -> tuple[str, ...]:
        """The canonical diagnostic spelling a plan records (`EvidencePlan.lock_deltas`)."""
        return tuple(sorted(
            [
                f"{file}#{package}={old or '-'}->{new or '-'}"
                for file, package, old, new in self.packages if paths is None or file in paths
            ]
            + [f"{file}#[{section}]" for file, section in self.sections if paths is None or file in paths]
        ))


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _lock_packages(data: bytes | None) -> dict[str, dict]:
    if data is None:
        return {}
    parsed = tomllib.loads(data.decode("utf-8"))
    return {
        normalize_package(item["name"]): item | {"name": normalize_package(item["name"])}
        for item in parsed.get("package", ())
    }


def _requirements(parsed: dict) -> dict[str, set[str]]:
    """Normalized requirement name -> the `section:spec` strings naming it."""
    found: dict[str, set[str]] = {}

    def add(section: str, values: object) -> None:
        for value in values if isinstance(values, list) else ():
            if not isinstance(value, str):
                continue
            match = _REQUIREMENT_NAME.match(value)
            if match:
                found.setdefault(normalize_package(match.group(1)), set()).add(
                    f"{section}:{value.strip()}"
                )

    project = parsed.get("project", {})
    add("project.dependencies", project.get("dependencies"))
    for extra, values in sorted(project.get("optional-dependencies", {}).items()):
        add(f"project.optional-dependencies.{extra}", values)
    for group, values in sorted(parsed.get("dependency-groups", {}).items()):
        add(f"dependency-groups.{group}", values)
    return found


def _pyproject_sections(parsed: dict) -> dict[str, object]:
    sections: dict[str, object] = {}
    for key, value in parsed.items():
        if key in ("project", "tool") and isinstance(value, dict):
            for sub, subvalue in value.items():
                sections[f"{key}.{sub}"] = subvalue
        else:
            sections[key] = value
    return sections


def root_package_inventory(data: bytes | None) -> frozenset[str] | None:
    """The root lock's package names, or None when they are not certain (AC16 2b).

    Missing bytes, a lock that does not parse, an entry without a name and a name
    listed twice (ambiguous) all give None: an uncertain inventory never proves
    that a world move shares nothing with the root world.
    """
    if data is None:
        return None
    try:
        items = tomllib.loads(data.decode("utf-8")).get("package")
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    if not isinstance(items, list) or not items:
        return None
    names = []
    for item in items:
        name = item.get("name") if isinstance(item, dict) else None
        if not isinstance(name, str) or not name.strip():
            return None
        names.append(normalize_package(name))
    return frozenset(names) if len(set(names)) == len(names) else None


def dependency_deltas_between(
    files: dict[str, tuple[bytes | None, bytes | None]],
    *,
    root_lock: bytes | None = None,
) -> DependencyDeltas:
    """Pure: {world file: (old bytes, new bytes)} -> the deltas. No I/O.

    `root_lock`: the root lock's bytes on the planned side, changed or not; its
    package names become `root_packages` (None when absent or uncertain).
    """
    packages: list[tuple[str, str, str | None, str | None]] = []
    sections: list[tuple[str, str]] = []
    parents: list[tuple[str, str, str]] = []
    for path, (old, new) in sorted(files.items()):
        kind = world_of_dependency_file(path)
        if kind is None:
            raise ContractError(f"{path!r} is not a declared world dependency file")
        if kind[1] == "lock":
            before, after = _lock_packages(old), _lock_packages(new)
            for name in sorted(set(before) | set(after)):
                left, right = before.get(name), after.get(name)
                if left is None or right is None or _canonical(left) != _canonical(right):
                    left_version = None if left is None else str(left.get("version"))
                    right_version = None if right is None else str(right.get("version"))
                    if left_version == right_version:
                        # Same version, different source, hashes or dependency edges:
                        # still a move, spelled so the record says which kind.
                        right_version = f"{right_version}+entry"
                    packages.append((path, name, left_version, right_version))
            moved = {entry[1] for entry in packages if entry[0] == path}
            for parent in sorted(moved):
                for side in (before.get(parent), after.get(parent)):
                    for edge in (side or {}).get("dependencies", ()):
                        child = normalize_package(edge.get("name", "")) if isinstance(edge, dict) else ""
                        if child in moved and child != parent:
                            parents.append((path, child, parent))
            continue
        before = tomllib.loads(old.decode("utf-8")) if old is not None else {}
        after = tomllib.loads(new.decode("utf-8")) if new is not None else {}
        left_sections, right_sections = _pyproject_sections(before), _pyproject_sections(after)
        for name in sorted(set(left_sections) | set(right_sections)):
            if _canonical(left_sections.get(name)) != _canonical(right_sections.get(name)):
                sections.append((path, name))
        left_req, right_req = _requirements(before), _requirements(after)
        for name in sorted(set(left_req) | set(right_req)):
            if left_req.get(name) != right_req.get(name):
                packages.append((
                    path, name,
                    ";".join(sorted(left_req[name])) if name in left_req else None,
                    ";".join(sorted(right_req[name])) if name in right_req else None,
                ))
    return DependencyDeltas(
        tuple(packages), tuple(sections), tuple(set(parents)), root_package_inventory(root_lock),
    )


def production_dependency_deltas(root: Path, *, base: str = "HEAD") -> DependencyDeltas | None:
    """What every production planning caller passes (BL-147 AP-4 WO-4-D, PL R1).

    None when the deltas cannot be computed -- git unavailable, a lock that does
    not parse. The planner then plans any world lock in the change set GLOBAL:
    a caller that cannot resolve packages never plans fewer Families (F-A).
    """
    try:
        return dependency_deltas(root, base=base)
    except Exception:  # noqa: BLE001 -- any failure is "cannot resolve", fail-closed
        return None


#: BL-147 AP-5 (PL R5): the `git` row of `execution.TIMEOUT_TABLE`, restated
#: here because `execution` imports this module; a test pins the two equal.
GIT_TIMEOUT_SECONDS = 120.0


def dependency_deltas(root: Path, *, base: str = "HEAD") -> DependencyDeltas:
    """The deltas of every world dependency file between `base` and the worktree.

    `base` defaults to HEAD because `source.collect_development_changeset`
    captures the index and worktree against HEAD: the deltas describe the same
    change the change set does.
    """
    files: dict[str, tuple[bytes | None, bytes | None]] = {}
    root_lock: bytes | None = None
    for pyproject, lock in WORLD_DEPENDENCY_FILES.values():
        for path in (pyproject, lock):
            try:
                shown = subprocess.run(
                    ("git", "-C", str(root), "show", f"{base}:{path}"),
                    capture_output=True, check=False, timeout=GIT_TIMEOUT_SECONDS,
                )
            except subprocess.TimeoutExpired as error:
                raise ContractError(
                    f"git show {base}:{path} timed out after {GIT_TIMEOUT_SECONDS:.0f} s"
                ) from error
            old = shown.stdout if shown.returncode == 0 else None
            target = root / Path(path)
            new = target.read_bytes() if target.is_file() else None
            if path == WORLD_DEPENDENCY_FILES[ROOT_WORLD][1]:
                # AC16 2b: the root inventory is supplied even when the root lock
                # is unchanged, and only the files that moved enter the deltas.
                root_lock = new
            if old != new:
                files[path] = (old, new)
    return dependency_deltas_between(files, root_lock=root_lock)


@dataclass(frozen=True)
class ProductWorld:
    name: str
    root: Path
    interpreter: Path
    project: Path
    lock: Path


def resolve_product_world(product_root: Path, canonical_python: Path, world: str) -> ProductWorld:
    """Resolve runtime inputs only from explicit product and canonical bindings."""
    root = Path(product_root).resolve()
    tool_root = Path(__file__).resolve().parents[2]
    if root == tool_root or not (root / "os_organism/__init__.py").is_file():
        raise ContractError(f"invalid product root: {root}")
    canonical = Path(canonical_python).resolve()
    shapes = [tuple(part.lower() for part in shape) for shape in _VENV_INTERPRETERS]
    if tuple(part.lower() for part in canonical.parts[-3:]) not in shapes:
        raise ContractError(f"canonical product interpreter has no declared venv shape: {canonical}")
    anchor = canonical.parents[2]
    if anchor == tool_root or not (anchor / "os_organism/__init__.py").is_file():
        raise ContractError(f"canonical interpreter is not product-owned: {canonical}")
    if not canonical.is_file():
        raise ContractError(f"root world interpreter missing: {canonical}")
    roots = {ROOT_WORLD: "", **WORLD_ROOTS}
    if world not in roots:
        raise ContractError(f"unknown product dependency world: {world}")
    location = root / roots[world]
    python = canonical if world == ROOT_WORLD else anchor.joinpath(roots[world], *canonical.parts[-3:])
    if not python.resolve().is_relative_to(anchor / roots[world]):
        raise ContractError(f"{world} world interpreter escapes canonical world: {python}")
    if not python.is_file():
        raise ContractError(f"{world} world interpreter missing: {python}")
    project, lock = location / "pyproject.toml", location / "uv.lock"
    for kind, path in (("project", project), ("lock", lock)):
        if not path.resolve().is_relative_to(root):
            raise ContractError(f"{world} world {kind} escapes product root: {path}")
        if not path.is_file():
            raise ContractError(f"{world} world {kind} missing: {path}")
        try:
            parsed = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise ContractError(f"{world} world {kind} unreadable: {path}: {error}") from error
        if kind == "project" and not isinstance(parsed.get("project"), dict):
            raise ContractError(f"{world} world project has no project table: {path}")
        if kind == "lock" and not isinstance(parsed.get("package"), list):
            raise ContractError(f"{world} world lock has no package inventory: {path}")
    anchor_lock = anchor / roots[world] / "uv.lock"
    try:
        if not anchor_lock.resolve().is_relative_to(anchor):
            raise ContractError(f"{world} canonical world lock escapes product root: {anchor_lock}")
        if anchor_lock.read_bytes() != lock.read_bytes():
            raise ContractError(f"{world} canonical world lock differs from product candidate: {anchor_lock} != {lock}")
    except OSError as error:
        raise ContractError(f"{world} canonical world lock unreadable: {anchor_lock}") from error
    return ProductWorld(world, root, python, project, lock)
