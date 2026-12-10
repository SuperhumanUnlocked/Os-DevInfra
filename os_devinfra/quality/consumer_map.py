# ---
# Header_Standard: "V1.4"
# Title: "Generated Consumer Map"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.E3.Quality.Tests.ConsumerMap"
# FilePath: "os_devinfra/quality/consumer_map.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Derives catalog_consumers.json from the tracked tree and the two dependency-world venvs: every Python module's direct test, fixture-provider and production importers, each world's executed module set, and the third-party distributions each world imports."
# DocID: "bl147-ap4-consumer-map-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityWorlds"]
# DependsOn: []
# ---

"""The consumer map is generated, never written (BL-147 AP-4 WO-4-C, PL R3).

    python -m os_devinfra.quality.consumer_map --product-root <LaneRoot> --product-python <LaneRoot>/.venv/Scripts/python.exe --check

The planner reads `catalog_consumers.json` to answer "who else runs this file":
a Family bounds the surface it names, but not the modules that import it, and
until this map the only stand-in for those consumers was GLOBAL. The map is
derived from source by this module and nothing else; `test_consumer_map.py`
regenerates it and refuses any difference, and it runs on every `.py` change,
so an import edge the committed map does not know about turns the gate red in
the same plan that introduced it.

WHAT AN EDGE IS. Static, from the AST of every tracked Python file:

* `import os_organism.X` / `from os_organism.X import Y` / relative imports, resolved
  to the most specific tracked file -- the `_Graph` rule of
  `test_evidence_category.py`, unchanged;
* every package `__init__.py` the interpreter executes on the way to a target
  (importing `a.b.c` runs `a/__init__` and `a/b/__init__` first);
* bare `sys.path`-relative imports (`import bounds`), resolved against the
  importing file's directory and its ancestors -- invisible to `_Graph` (F-E);
* a string literal naming a `os_organism.X` module, ONLY where the code itself
  imports or launches it (BL-182 AP-9): the first argument of an import call
  (`importlib.import_module`, `__import__`, `runpy.run_module`,
  `pytest.importorskip`, `pkgutil.resolve_name`, `uvicorn.run("X:app")`), the
  target of `mock.patch` / `patch.dict` / `patch.multiple` and of the
  `monkeypatch.setattr` / `delattr` import-path form (each imports its target),
  every module a `pytest_plugins` assignment names, and an argv element right
  after `"-m"` -- a literal, or a module-level `NAME = "os_organism.X"` constant;
  plus X's `__main__.py`. A docstring,
  comment, message, logger name, comparison or any other string is no edge;
  the `literal_sites` rule below is the whole list;
* an OPAQUE file -- a dynamic import whose target is not a literal -- walks
  every module under each os_organism package it names statically. That is the
  over-approximation of what a `pkgutil` walk can reach, recorded under
  `opaque` so the widening is visible.

THIRD-PARTY IMPORTS are resolved per dependency world to distributions with the
metadata of that world's own venv, read by path -- the metadata the running
interpreter has for another venv would be the wrong world's.
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import uuid
from collections import deque
from importlib import metadata
from pathlib import Path

from os_devinfra.quality.identity import ContractError
from os_devinfra.quality.worlds import WORLD_ROOTS, world_interpreter

CONSUMER_MAP_RELATIVE = Path("os_organism/E3/quality/catalog_consumers.json")
SCHEMA_VERSION = 1

#: Fixture providers outside a `tests/` directory, declared by path. A module
#: under `tests/` that is not itself a test module, and every `conftest.py`, is
#: a provider by position; these are the ones position cannot find (design 3.4:
#: the four `persistence`/`MK.governance` holes all came from this file).
DECLARED_FIXTURE_PROVIDERS: tuple[str, ...] = (
    "os_organism/EC/file_service/test_support.py",
    "os_organism/EC/registry/test_support.py",
)
#: The shrink-only ownership inventory (checked by the T3 ownership census). A test module
#: it lists as `unregistered` is a DECLARED consumer no Family runs -- the live
#: smokes no development gate executes, Full pytest included -- so the planner
#: may tell it apart from an undeclared hole.
OWNERSHIP_INVENTORY_RELATIVE = Path("os_organism/E3/devtools/ownership_inventory.json")
ROOT_WORLD = "root"

_DYNAMIC_IMPORTS = frozenset({"import_module", "run_module", "run_path", "spec_from_file_location", "__import__"})
_MODULE_LITERAL = re.compile(r"(?<![\w.])os_organism(?:\.[A-Za-z_]\w*)+")
_RELATIVE_LITERAL = re.compile(r"(\.+)([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)")


def is_test_module(path: str) -> bool:
    """`test_*.py`, and not a declared provider. `*_test.py` is pytest's other
    default spelling, but the one tracked file using it (`quality/node_test.py`)
    is a production module, so it is not read as a test here."""
    return path.rsplit("/", 1)[-1].startswith("test_") and path not in DECLARED_FIXTURE_PROVIDERS


def is_fixture_provider(path: str) -> bool:
    return not is_test_module(path) and (
        path.rsplit("/", 1)[-1] == "conftest.py"
        or "/tests/" in f"/{path}"
        or path in DECLARED_FIXTURE_PROVIDERS
    )


def importer_class(path: str) -> str:
    if is_test_module(path):
        return "tests"
    if is_fixture_provider(path):
        return "providers"
    return "production"


def world_of_path(path: str) -> str:
    for world, root in WORLD_ROOTS.items():
        if path == root or path.startswith(root + "/"):
            return world
    return ROOT_WORLD


def normalize(name: str) -> str:
    """PEP 503 distribution name, the spelling `uv.lock` uses."""
    return re.sub(r"[-_.]+", "-", name).lower()


def tracked_python(root: Path) -> tuple[str, ...]:
    """Tracked and non-ignored untracked Python files: the development snapshot's
    view (`source.collect_development_changeset`), so the map a change is planned
    against already knows the modules that change introduces."""
    listed: set[str] = set()
    for extra in ((), ("--others", "--exclude-standard")):
        listed.update(subprocess.run(
            ("git", "-C", str(root), "ls-files", "-z", *extra, "--", "*.py"),
            capture_output=True, check=True,
        ).stdout.decode("utf-8").split("\0"))
    return tuple(sorted(path for path in listed if path and (root / path).is_file()))


_STDLIB = frozenset(sys.stdlib_module_names) | {"__future__"}

#: Calls whose first argument is a module the call imports.
_IMPORT_CALLS = frozenset({"import_module", "__import__", "run_module", "importorskip", "resolve_name"})
#: `mock.patch("a.b.name")` and `patch.dict` / `patch.multiple` import `a.b` to patch it.
_PATCH_METHODS = frozenset({"dict", "multiple"})
#: `monkeypatch.setattr("a.b.name", value)` imports `a.b`; the `(obj, "name")` form
#: has no string first argument and is not read.
_MONKEYPATCH_METHODS = frozenset({"setattr", "delattr"})


def module_constants(tree: ast.Module) -> dict[str, str]:
    """Module-level `NAME = "text"` bindings, for a `-m` argv that names one."""
    return {
        node.targets[0].id: node.value.value for node in tree.body
        if isinstance(node, ast.Assign) and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
    }


def literal_sites(node: ast.AST, constants: dict[str, str] | None = None) -> list[str]:
    """The strings in `node` that the code itself imports or launches.

    BL-182 AP-9: only these make an edge. Every other string -- a docstring, a
    comment, an error message, a logger name, a comparison -- names a module
    without executing it. `constants` resolves a `-m` argv element given by a
    module-level name (`[python, "-m", CLI]`).
    """
    constants = constants or {}
    if isinstance(node, (ast.List, ast.Tuple)):
        found = []
        for before, after in zip(node.elts, node.elts[1:]):
            if not (isinstance(before, ast.Constant) and before.value == "-m"):
                continue
            if isinstance(after, ast.Constant) and isinstance(after.value, str):
                found.append(after.value)
            elif isinstance(after, ast.Name) and after.id in constants:
                found.append(constants[after.id])
        return found
    if (
        isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "pytest_plugins" for target in node.targets
        )
    ):
        # pytest imports every plugin module named here.
        value = node.value
        items = value.elts if isinstance(value, (ast.List, ast.Tuple)) else [value]
        return [item.value for item in items if isinstance(item, ast.Constant) and isinstance(item.value, str)]
    if not (
        isinstance(node, ast.Call) and node.args
        and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)
    ):
        return []
    text = node.args[0].value
    func = node.func
    if not isinstance(func, ast.Attribute):
        return [text] if getattr(func, "id", None) in _IMPORT_CALLS | {"patch"} else []
    owner = func.value
    owner_name = owner.attr if isinstance(owner, ast.Attribute) else getattr(owner, "id", None)
    if (
        func.attr in _IMPORT_CALLS | {"patch"} | _MONKEYPATCH_METHODS
        or (func.attr in _PATCH_METHODS and owner_name == "patch")
        or (func.attr == "run" and owner_name == "uvicorn")
    ):
        return [text]
    return []


def scan(path: str, source: str) -> dict:
    """What one file names, before any of it is resolved against a tree.

    Pure in `(path, source)` and this interpreter's stdlib, which is what lets
    `ScanCache` keep it by content: parsing is nearly all of a build's cost.
    """
    tree = ast.parse(source)
    module_name = (
        path[: -len("/__init__.py")] if path.endswith("/__init__.py") else path[:-3]
    ).replace("/", ".")
    package = module_name if path.endswith("/__init__.py") else module_name.rpartition(".")[0]
    absolute: list[list] = []
    bare: list[list] = []
    literals: list[str] = []
    dynamic = False

    def named(stem: str, names: list[str]) -> None:
        if stem.split(".")[0] == "os_organism":
            absolute.append([stem, names])
        elif stem.split(".")[0] not in _STDLIB:
            bare.append([stem, names])

    constants = module_constants(tree)
    for node in ast.walk(tree):
        for text in literal_sites(node, constants):
            literals.extend(_MODULE_LITERAL.findall(text))
            relative = _RELATIVE_LITERAL.fullmatch(text)
            if relative:
                up = len(relative.group(1)) - 1
                base = package.split(".")
                literals.append(".".join(
                    (base[: len(base) - up] if up else base) + relative.group(2).split(".")
                ))
        if isinstance(node, ast.Import):
            for alias in node.names:
                named(alias.name, [])
        elif isinstance(node, ast.ImportFrom):
            names = [alias.name for alias in node.names if alias.name != "*"]
            if node.level:
                base = package.split(".")
                up = node.level - 1
                absolute.append([".".join(
                    (base[: len(base) - up] if up else base)
                    + ([node.module] if node.module else [])
                ), names])
            elif node.module:
                named(node.module, names)
        elif isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if name in _DYNAMIC_IMPORTS and not (
                node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                dynamic = True
    return {"absolute": absolute, "bare": bare, "literals": literals, "dynamic": dynamic}


class Graph:
    """Import edges over the tracked Python files (module docstring: WHAT AN EDGE IS).

    The one import parser of the engine and its self-tests. `imports` holds every
    edge; `direct` only the import statements themselves (absolute, relative and
    `sys.path`-relative), the narrower view the evidence-category guards read.
    """

    def __init__(self, files: tuple[str, ...], read, *, scanner=scan) -> None:
        self.files = files
        self.fileset = set(files)
        self.imports: dict[str, set[str]] = {}
        self.direct: dict[str, set[str]] = {}
        self.third_party: dict[str, set[str]] = {}
        self.opaque: dict[str, list[str]] = {}
        for path in files:
            self.imports[path], self.direct[path], external, walked = self._targets(
                path, scanner(path, read(path)),
            )
            self.third_party[path] = external
            if walked is not None:
                self.opaque[path] = walked

    def _path_of(self, parts: list[str], base: str = "") -> str | None:
        stem = "/".join(([base] if base else []) + parts)
        for candidate in (f"{stem}.py", f"{stem}/__init__.py"):
            if candidate in self.fileset:
                return candidate
        return None

    def _resolve(self, parts: list[str], base: str = "") -> str | None:
        for count in range(len(parts), 0, -1):
            hit = self._path_of(parts[:count], base)
            if hit:
                return hit
        return None

    def _literal(self, parts: list[str]) -> str | None:
        """A dotted name in a string: the module itself, or a module plus attributes.

        Never a package reached by dropping components: `os_organism.EC.FileService`
        in a docstring is a component label, not a reference to `os_organism/EC`.
        """
        exact = self._path_of(parts)
        if exact:
            return exact
        hit = self._resolve(parts)
        return hit if hit and not hit.endswith("/__init__.py") else None

    def _ancestors(self, target: str) -> set[str]:
        """The package `__init__.py` files executed before `target` is."""
        parts = target.split("/")[:-1]
        found = set()
        for count in range(1, len(parts) + 1):
            init = "/".join(parts[:count]) + "/__init__.py"
            if init in self.fileset and init != target:
                found.add(init)
        return found

    def _bare(self, path: str, parts: list[str]) -> str | None:
        """A `sys.path`-relative import, resolved from the file's directory upward."""
        directory = path.rsplit("/", 1)[0] if "/" in path else ""
        while True:
            hit = self._resolve(parts, directory)
            if hit:
                return hit
            if not directory:
                return None
            directory = directory.rsplit("/", 1)[0] if "/" in directory else ""

    def _targets(self, path: str, facts: dict):
        found: set[str] = set()
        external: set[str] = set()
        named_packages: set[str] = set()

        for stem, names in facts["absolute"]:
            parts = stem.split(".")
            hit = self._resolve(parts)
            if hit:
                found.add(hit)
                if hit.endswith("/__init__.py"):
                    named_packages.add(hit)
            for name in names:
                sub = self._resolve(parts + [name])
                if sub:
                    found.add(sub)
        for stem, names in facts["bare"]:
            hit = self._bare(path, stem.split("."))
            if not hit:
                external.add(stem.split(".")[0])
                continue
            found.add(hit)
            for name in names:
                sub = self._bare(path, stem.split(".") + [name])
                if sub:
                    found.add(sub)
        direct = found - {path}
        for literal in facts["literals"]:
            hit = self._literal(literal.split("."))
            if hit:
                found.add(hit)
                if hit.endswith("/__init__.py"):
                    named_packages.add(hit)
                    main = hit[: -len("__init__.py")] + "__main__.py"
                    if main in self.fileset:
                        found.add(main)

        for target in tuple(found):
            found |= self._ancestors(target)
        walked = None
        if facts["dynamic"]:
            walked = sorted(named_packages)
            for init in named_packages:
                prefix = init[: -len("__init__.py")]
                found.update(
                    other for other in self.files
                    if other.startswith(prefix) and not is_test_module(other)
                    and "/tests/" not in "/" + other[len(prefix):]
                )
        found.discard(path)
        return found, direct, external, walked

    def closure(self, seeds: set[str]) -> set[str]:
        seen = set(seeds)
        queue = deque(seen)
        while queue:
            for target in self.imports.get(queue.popleft(), ()):
                if target not in seen:
                    seen.add(target)
                    queue.append(target)
        return seen


def validate_product(root: Path, canonical_python: Path) -> None:
    """Require explicit, existing inputs; never fall back to this tool's venv."""
    if not root.is_dir() or not canonical_python.is_file():
        raise ValueError("product root and canonical product interpreter must exist")
    version = subprocess.check_output(
        [str(canonical_python), "-B", "-c", "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"],
        cwd=root, text=True,
    ).strip()
    if version != "3.14":
        raise ValueError(f"canonical product interpreter must be Python 3.14, got {version}")


def _site_packages(world: str, canonical_python: Path) -> Path:
    if world == ROOT_WORLD:
        return Path(subprocess.check_output(
            [str(canonical_python), "-B", "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
            text=True,
        ).strip())
    interpreter = world_interpreter(canonical_python, world)
    venv = interpreter.parents[1]
    for candidate in (venv / "Lib" / "site-packages", *sorted(venv.glob("lib/python*/site-packages"))):
        if candidate.is_dir():
            return candidate
    raise FileNotFoundError(f"no site-packages for world {world!r} under {venv}")


def _top_level(dist: metadata.Distribution) -> set[str]:
    declared = dist.read_text("top_level.txt")
    if declared:
        return {line.strip() for line in declared.splitlines() if line.strip()}
    names = set()
    for file in dist.files or ():
        parts = file.parts
        if not parts or parts[0].endswith((".dist-info", ".egg-info")) or parts[0] in ("..", "__pycache__"):
            continue
        if len(parts) == 1:
            if file.suffix in (".py", ".pyd", ".so") :
                names.add(file.name.split(".")[0])
        elif parts[0].isidentifier():
            names.add(parts[0])
    return names


def world_metadata(world: str, canonical_python: Path) -> tuple[dict[str, set[str]], set[str]]:
    """(import name -> distributions, pytest11 plugin distributions) of one world's venv."""
    providers: dict[str, set[str]] = {}
    plugins: set[str] = set()
    for dist in metadata.distributions(path=[str(_site_packages(world, canonical_python))]):
        name = normalize(dist.metadata["Name"])
        for top in _top_level(dist):
            providers.setdefault(top, set()).add(name)
        if any(entry.group == "pytest11" for entry in dist.entry_points):
            plugins.add(name)
    return providers, plugins


def unowned_test_modules(inventory: Path) -> list[str]:
    """Test modules holding a node the ownership inventory lists as unregistered."""
    data = json.loads(inventory.read_text(encoding="utf-8"))
    return sorted({
        node.partition("::")[0]
        for nodes in data.get("unregistered", {}).values() for node in nodes
    })


def build(
    root: Path, *, canonical_python: Path | None = None, files: tuple[str, ...] | None = None, read=None,
    worlds=None, unowned: list[str] | None = None, scanner=scan,
) -> dict:
    """The whole map, deterministic for a given tree and pair of venvs."""
    root = Path(root).resolve()
    if worlds is None:
        if canonical_python is None:
            raise ValueError("canonical_python is required for product world metadata")
        canonical_python = Path(canonical_python).resolve()
        validate_product(root, canonical_python)
        worlds = lambda world: world_metadata(world, canonical_python)
    files = tracked_python(root) if files is None else files
    read = read or (lambda path: (root / path).read_text(encoding="utf-8-sig"))
    graph = Graph(files, read, scanner=scanner)

    modules: dict[str, dict[str, list[str]]] = {
        path: {"tests": [], "providers": [], "production": []} for path in files
    }
    for importer, targets in graph.imports.items():
        for target in targets:
            modules[target][importer_class(importer)].append(importer)
    for row in modules.values():
        for key in row:
            row[key].sort()

    executed: dict[str, set[str]] = {ROOT_WORLD: {p for p in files if world_of_path(p) == ROOT_WORLD}}
    for world, root_path in sorted(WORLD_ROOTS.items()):
        executed[world] = graph.closure({p for p in files if p.startswith(root_path + "/")})

    world_rows = {}
    for world in sorted(executed):
        providers, plugins = worlds(world)
        distributions: dict[str, set[str]] = {}
        unresolved: dict[str, set[str]] = {}
        for path in executed[world]:
            for name in graph.third_party[path]:
                owners = providers.get(name)
                if owners:
                    for owner in owners:
                        distributions.setdefault(owner, set()).add(path)
                else:
                    unresolved.setdefault(name, set()).add(path)
        row = {
            "distributions": {k: sorted(v) for k, v in sorted(distributions.items())},
            "plugins": sorted(plugins),
            "unresolved": {k: sorted(v) for k, v in sorted(unresolved.items())},
        }
        if world != ROOT_WORLD:
            row["executed"] = sorted(executed[world])
        world_rows[world] = row

    return {
        "fixture_providers": list(DECLARED_FIXTURE_PROVIDERS),
        "modules": {path: modules[path] for path in sorted(modules)},
        "opaque": {path: graph.opaque[path] for path in sorted(graph.opaque)},
        "schema_version": SCHEMA_VERSION,
        "unowned_tests": unowned_test_modules(root / OWNERSHIP_INVENTORY_RELATIVE) if unowned is None else sorted(unowned),
        "worlds": world_rows,
    }


def render(value: dict) -> str:
    return json.dumps(value, indent=1, sort_keys=True) + "\n"


# --- BL-163 AP-5 (E1): map freshness at load --------------------------------------
#
# The planner trusts this map for every consumer closure and, through E2, for
# every completeness verdict, so it is regenerated each time it is loaded and
# compared byte for byte; any difference refuses the plan with the stale entries
# named. The cost is the parse, so scans are kept by content and world metadata
# by its venv's distribution listing, in the product's git common directory:
# shared by every lane, and keyed so a hit is never another tree's answer.

# v2 (BL-182 WO-11-B): `scan` reads literals only from import calls and `-m`
# launches. A new name, so a lane on the v1 rule never reads these facts.
CACHE_RELATIVE = Path("gepetto-devinfra/cache/consumer-map-v2.json")
CACHE_SCHEMA = 2
_INTERPRETERS = (("Scripts", "python.exe"), ("bin", "python"), ("bin", "python3"))


def product_interpreter(root: Path) -> Path | None:
    """The root venv interpreter of a product tree, or None."""
    for shape in _INTERPRETERS:
        candidate = Path(root) / ".venv" / Path(*shape)
        if candidate.is_file():
            return candidate
    return None


def cache_path(root: Path) -> Path | None:
    completed = subprocess.run(
        ("git", "-C", str(root), "rev-parse", "--git-common-dir"),
        capture_output=True, text=True, check=False,
    )
    if completed.returncode != 0 or not completed.stdout.strip():
        return None
    return (Path(root) / completed.stdout.strip()).resolve() / CACHE_RELATIVE


def _venv_fingerprint(interpreter: Path) -> str:
    venv = interpreter.parents[1]
    listing = []
    for site in (venv / "Lib" / "site-packages", *sorted(venv.glob("lib/python*/site-packages"))):
        if site.is_dir():
            for entry in sorted(site.iterdir()):
                if entry.name.endswith((".dist-info", ".egg-info")):
                    stat = entry.stat()
                    listing.append(f"{entry.name}:{stat.st_mtime_ns}:{stat.st_size}")
            listing.append(str(site))
    return hashlib.sha256("\n".join(listing).encode("utf-8")).hexdigest()


class ScanCache:
    """Scans by `(path, content)` and world metadata by venv listing (E1 cost)."""

    def __init__(self, path: Path | None) -> None:
        self.path = path
        self.files: dict[str, dict] = {}
        self.world_rows: dict[str, dict] = {}
        self.used: dict[str, dict] = {}
        self.dirty = False
        stamp = f"{sys.version_info.major}.{sys.version_info.minor}"
        try:
            value = json.loads(path.read_text(encoding="utf-8")) if path else None
        except (OSError, ValueError):
            value = None
        if isinstance(value, dict) and value.get("schema") == CACHE_SCHEMA and value.get("python") == stamp:
            self.files = value.get("files", {})
            self.world_rows = value.get("worlds", {})
        self.stamp = stamp

    def scan(self, path: str, source: str) -> dict:
        key = hashlib.sha256(f"{path}\0{source}".encode("utf-8", "surrogatepass")).hexdigest()
        facts = self.files.get(key)
        if facts is None:
            facts = scan(path, source)
            self.dirty = True
        self.used[key] = facts
        return facts

    def worlds(self, root: Path, canonical_python: Path):
        validated = []

        def metadata(world: str):
            interpreter = canonical_python if world == ROOT_WORLD else world_interpreter(canonical_python, world)
            fingerprint = _venv_fingerprint(interpreter)
            row = self.world_rows.get(world)
            if not row or row.get("fingerprint") != fingerprint:
                if not validated:
                    validate_product(root, canonical_python)
                    validated.append(True)
                providers, plugins = world_metadata(world, canonical_python)
                row = {"fingerprint": fingerprint, "plugins": sorted(plugins),
                       "providers": {name: sorted(owners) for name, owners in providers.items()}}
                self.world_rows[world] = row
                self.dirty = True
            return {name: set(owners) for name, owners in row["providers"].items()}, set(row["plugins"])
        return metadata

    def save(self) -> None:
        if not self.dirty or self.path is None:
            return
        value = {"schema": CACHE_SCHEMA, "python": self.stamp, "files": self.used, "worlds": self.world_rows}
        temporary = self.path.with_name(f"{self.path.name}.{uuid.uuid4().hex}.tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(value, sort_keys=True), encoding="utf-8")
            os.replace(temporary, self.path)
        except OSError:
            # Lanes share the file; a concurrent reader can hold it. Losing one
            # save costs the next plan a parse, never a wrong answer.
            with contextlib.suppress(OSError):
                temporary.unlink(missing_ok=True)


def stale_entries(committed: bytes, generated: bytes, *, limit: int = 20) -> list[str]:
    """The differences between the committed and the regenerated map, by entry."""
    try:
        old = json.loads(committed)
    except ValueError:
        return ["the committed map is not JSON"]
    new = json.loads(generated)
    if not isinstance(old, dict):
        return ["the committed map is not an object"]
    found: list[str] = []
    for key in sorted(set(old) | set(new)):
        before, after = old.get(key), new.get(key)
        if before == after:
            continue
        if key == "modules" and isinstance(before, dict):
            for path in sorted(set(before) | set(after)):
                if path not in after:
                    found.append(f"modules: {path} is mapped but no longer tracked")
                elif path not in before:
                    found.append(f"modules: {path} is tracked but not mapped")
                elif before[path] != after[path]:
                    for kind in _CLASSES:
                        was, now = set(before[path].get(kind, ())), set(after[path].get(kind, ()))
                        found.extend(f"modules: {path} lacks {kind} importer {item}" for item in sorted(now - was))
                        found.extend(f"modules: {path} names stale {kind} importer {item}" for item in sorted(was - now))
        elif key == "worlds" and isinstance(before, dict):
            found.extend(
                f"worlds: {world}.{part} differs"
                for world in sorted(set(before) | set(after))
                for part in sorted(set((before.get(world) or {})) | set(after.get(world) or {}))
                if (before.get(world) or {}).get(part) != (after.get(world) or {}).get(part)
            )
        else:
            found.append(f"{key}: differs")
    if not found:
        found.append("the byte form differs (line endings or layout)")
    return found if len(found) <= limit else [*found[:limit], f"... and {len(found) - limit} more"]


_CLASSES = ("tests", "providers", "production")


def freshness_refusals(
    root: Path, *, canonical_python: Path | None = None, worlds=None,
) -> list[str]:
    """E1: [] when the committed map is the map this tree generates, else why not.

    `worlds` replaces the venv metadata reader (a fixture tree has no venvs).
    """
    root = Path(root).resolve()
    cache = ScanCache(cache_path(root))
    if worlds is None:
        python = canonical_python or product_interpreter(root)
        if python is None:
            raise ContractError(
                f"CONSUMER_MAP_UNVERIFIABLE: no product interpreter under {root / '.venv'} "
                "to derive the world metadata the map records"
            )
        worlds = cache.worlds(root, Path(python).resolve())
    committed = (root / CONSUMER_MAP_RELATIVE).read_bytes()
    generated = render(build(root, worlds=worlds, scanner=cache.scan)).encode("utf-8")
    cache.save()
    return [] if generated == committed else stale_entries(committed, generated)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate the product-owned consumer map from explicit product facts.")
    parser.add_argument("--product-root", type=Path, required=True)
    parser.add_argument("--product-python", "--canonical-python", dest="product_python", type=Path, required=True)
    parser.add_argument("--output", type=Path, help="Defaults to the product-owned JSON path.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="Explicitly authorize writing the output.")
    mode.add_argument("--check", action="store_true", help="Compare bytes without writing (the default).")
    args = parser.parse_args(argv)
    try:
        root = args.product_root.resolve()
        output = args.output or root / CONSUMER_MAP_RELATIVE
        raw = render(build(root, canonical_python=args.product_python)).encode("utf-8")
        if args.write:
            output.write_bytes(raw)
            print(f"wrote {output}")
        else:
            committed = output.read_bytes()
            if raw != committed:
                print(f"consumer map differs: {output}; generated={hashlib.sha256(raw).hexdigest()} committed={hashlib.sha256(committed).hexdigest()}", file=sys.stderr)
                return 1
            print(f"consumer map byte-identical: {output}; bytes={len(raw)} sha256={hashlib.sha256(raw).hexdigest()}")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"consumer map unavailable: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
