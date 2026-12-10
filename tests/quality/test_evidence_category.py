"""The guard that keeps `evidence_category` and `observation_scope` honest.

`master.md` 6.1 requires the evidence category to be **structurally derived and
catalog-validated, never a free-form label**. The catalog declares it, because a
plan must be able to read it without an import graph; this module is what makes
the declaration a measurement. It re-derives every Family from the repository
and refuses any difference.

BL-147 AP-2 (D-1) moved the derivation from a Family's whole surface -- every
trigger and member path -- to the paths its ORACLE runs. P5: the domain follows
the protected property's oracle. A path of another domain that must re-run the
Family is a trigger, a reach edge, and no longer paints the Family `cross`; that
is how thirteen fail-closed `cross` labels became their oracles' domains without
losing a single trigger.

6.7 treats observation scope differently, and deliberately: it is **declared**,
and automated detection may only **refute** a claim, never grant one.
Over-declaring `REPO_WIDE` costs an omission and is harmless; under-declaring is
what the detector below catches.
"""

from __future__ import annotations

from tests.product_reference import reference

import ast
import re
import subprocess
from collections import defaultdict, deque
from functools import cache
from pathlib import Path

import pytest

from os_devinfra.quality import (
    EvidenceCategory,
    ExecutionContext,
    MemberRole,
    ObservationScope,
    PrivilegeLevel,
)
from os_devinfra.quality.catalog_devinfra import P6_CROSS_FAMILIES
from os_devinfra.quality.consumer_map import Graph
from os_devinfra.quality.contracts import selector_path
from os_devinfra.quality.worlds import WORLD_ROOTS
from tests.catalog_support import offline_catalog


# --------------------------------------------------------------------------- #
# Step 0 -- entry roots, read out of the repository's own declarations.
#
# Nothing is hand-listed. A root is a `-m <module>` / `<module>:app` /
# `from <module>` literal inside a file that launches or drives something: the
# shipped `os_organism/bin/` wrappers and the runtime's own managed-service table for
# the product side, the gate drivers under `tools/` for the devinfra side.
# Release-level `bin/` entries (BL-205 M1, PL ruling 2026-12-08) declare product.
# --------------------------------------------------------------------------- #
# BL-162 AP-3 (WO-3-C2, PL ruling): the release tools `tools/release/*.ps1` ship
# inside every release and run product code in production -- the manifest
# reader and the bootstrap's port and lock probes, by subprocess -- so they
# declare product roots, not devinfra ones.
PRODUCT_DECLARERS = ("bin/*", "os_organism/bin/*", "os_organism/EC/bootstrap/facts.py",
                     "os_organism/EC/bootstrap/spawn.py", "tools/release/*.ps1",
                     "os_organism/Epoptis/**/*.ps1")
# Gate entry points are DevInfra; the observation reporter protects product truth.
DEVINFRA_DECLARERS = (":(glob)tools/*.ps1",)

# Oracle location is not ownership: retained release tests live beside gate tests.
# These declarations name the implementation whose property each oracle protects.
PROTECTED_SUBJECTS = {
    "os_organism/E3/comms_harness/battery.json": ("D", ("os_organism/E3/comms_harness/run_battery.py",)),
    "os_organism/E3/comms_harness/README.md": ("D", ("os_organism/E3/comms_harness/capture.py",)),
    "os_organism/E3/devtools/tests/test_eol_policy.py": ("P", (".gitattributes",)),
    "os_organism/E3/devtools/tests/test_import_boundaries.py": ("P", ("pyproject.toml",)),
    'os_organism/E3/comms_harness/__init__.py': ("D", ("os_organism/E3/comms_harness/capture.py",)),
    'os_organism/E3/comms_harness/capture.py': ("D", ("os_organism/E3/comms_harness/capture.py",)),
    'os_organism/E3/comms_harness/diff.py': ("D", ("os_organism/E3/comms_harness/capture.py",)),
    'os_organism/E3/comms_harness/measure.py': ("D", ("os_organism/E3/comms_harness/capture.py",)),
    'os_organism/E3/comms_harness/run_battery.py': ("D", ("os_organism/E3/comms_harness/capture.py",)),
    'os_organism/E3/comms_harness/tokenize.py': ("D", ("os_organism/E3/comms_harness/capture.py",)),
    'os_organism/E3/comms_harness/tests/__init__.py': ("D", ("os_organism/E3/comms_harness/capture.py",)),

    "os_organism/E3/comms_harness/tests/test_comms_harness.py": ("D", ("os_organism/E3/comms_harness/capture.py",)),
    "os_organism/E3/comms_harness/tests/test_run_battery.py": ("D", ("os_organism/E3/comms_harness/run_battery.py",)),
    "os_organism/E3/devtools/tests/test_release_materialize.py": (
        "P", ("tools/release/materialize.ps1",),
    ),
    "os_organism/E3/devtools/tests/test_release_activate.py": (
        "P", ("tools/release/activate.ps1", "tools/release/switch-back.ps1"),
    ),
}
_MODULE_REF = re.compile(r"""(?:-m["']?[,\s]+["']?|from\s+)((?:os_organism|os_devinfra)\.[A-Za-z0-9_.]+)""")
_APP_REF = re.compile(r"""((?:os_organism|os_devinfra)\.[A-Za-z0-9_.]+):app""")


def _git(*arguments: str) -> list[str]:
    completed = subprocess.run(
        ["git", *arguments], cwd=str(reference().root),
        capture_output=True, text=True, check=True,
    )
    return [
        line.strip().replace("\\", "/")
        for line in completed.stdout.splitlines() if line.strip()
    ]


def _read(path: str) -> str:
    try:
        source = (Path(__file__).resolve().parents[2] / path[len("devinfra/"):]) if path.startswith("devinfra/") else reference().root / path
        return source.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


@pytest.fixture(scope="module")
def tracked() -> tuple[str, ...]:
    # Tracked plus non-ignored untracked: the development snapshot's view
    # (`source.collect_development_changeset`), so a Family whose evidence is a
    # new, not yet committed module is judged on that module (BL-147 AP-4 WO-4-C).
    listed = set(_git("ls-files")) | set(_git("ls-files", "--others", "--exclude-standard"))
    return tuple(sorted(path for path in listed if (reference().root / path).is_file()))


@pytest.fixture(scope="module")
def catalog():
    return offline_catalog(ExecutionContext(
        lane_id="1", worktree_identity="wt", privilege=PrivilegeLevel.STANDARD,
        interpreter_identity="py", execution_owner="EX1", serialized=False,
    ))


def _is_test(path: str) -> bool:
    return "/tests/" in path or path.rsplit("/", 1)[-1].startswith("test_")


class _Graph:
    """The engine's import parser (`consumer_map.Graph`), read through its import
    statements alone (`direct`): what a module imports, not what it names.

    One parser for the planner's map and these guards (BL-163 AP-5): a second
    one here could only ever disagree with the map the planner trusts. DevInfra
    files carry a `devinfra/` prefix; their own imports resolve inside it.
    """

    def __init__(self, tracked: tuple[str, ...]) -> None:
        self.files = tuple(
            path for path in tracked
            if path.endswith(".py") and "device_agents/.venv" not in path
        )
        self.fileset = set(self.files)
        self._graph = Graph(self.files, _read)
        self.imports: dict[str, set[str]] = self._graph.direct

    def _path_of(self, module: str) -> str | None:
        parts = module.split(".")
        return self._graph._path_of(parts) or self._graph._path_of(["devinfra", *parts])

    def closure(self, seeds: set[str], *, skip_tests: bool = True) -> set[str]:
        seen = {seed for seed in seeds if seed}
        queue = deque(seen)
        while queue:
            for target in self.imports.get(queue.popleft(), ()):
                if target in seen or (skip_tests and _is_test(target)):
                    continue
                seen.add(target)
                queue.append(target)
        return seen


@pytest.fixture(scope="module")
def graph(tracked) -> _Graph:
    return _Graph(tracked)


def _entry_roots(patterns: tuple[str, ...]) -> dict[str, list[str]]:
    roots: dict[str, list[str]] = defaultdict(list)
    tool=Path(__file__).resolve().parents[2]
    for pattern in patterns:
        if patterns==DEVINFRA_DECLARERS:
            declarers=('devinfra/'+path.relative_to(tool).as_posix() for path in tool.glob(pattern.removeprefix(':(glob)')) if path.is_file())
        else:declarers=_git('ls-files','--',pattern)
        for declarer in declarers:
            source=_read(declarer)
            for module in set(_MODULE_REF.findall(source))|set(_APP_REF.findall(source)):
                roots[module].append(declarer)
    return dict(roots)


@pytest.fixture(scope="module")
def regions(graph: _Graph):
    """(product, devinfra, product_declarers, devinfra_declarers) path sets."""
    def seeds(roots: dict[str, list[str]]) -> set[str]:
        found = set()
        for module in roots:
            hit = graph._path_of(module)
            if hit:
                found.add(hit)
                if hit.endswith("/__init__.py"):
                    main = hit[: -len("__init__.py")] + "__main__.py"
                    if main in graph.fileset:
                        found.add(main)
        return found

    product_roots = _entry_roots(PRODUCT_DECLARERS)
    devinfra_roots = _entry_roots(DEVINFRA_DECLARERS)
    assert product_roots and devinfra_roots, "both entry-root sets must be non-empty"
    return (
        graph.closure(seeds(product_roots)),
        graph.closure(seeds(devinfra_roots)),
        {f for files in product_roots.values() for f in files},
        {f for files in devinfra_roots.values() for f in files},
    )


@pytest.fixture(scope="module")
def role_of(tracked, graph: _Graph, regions):
    """`path -> 'P' | 'D' | 'X'`, the two-stage rule of BL-138 AP-10 WO-1.

    Stage 1 is import reach: a non-test module by its membership in the two
    closures, a test file by the regions its own imports reach, an entry-root
    declarer by the side it declares. Stage 2 is containment: whatever stage 1
    leaves open takes the role of the nearest ancestor directory holding a
    stage-1-classified NON-TEST file. Tests are excluded as containment drivers
    on purpose -- they are evidence, not machinery, and one test importing across
    the boundary would otherwise repaint a whole subsystem.
    """
    product, devinfra, product_declarers, devinfra_declarers = regions

    def stage_one(path: str) -> str | None:
        if path in devinfra_declarers and path in product_declarers:
            return "X"
        if path in devinfra_declarers:
            return "D"
        if path in product_declarers:
            return "P"
        if not path.endswith(".py"):
            return None
        reach = graph.closure({path}, skip_tests=False) if _is_test(path) else {path}
        in_product, in_devinfra = bool(reach & product), bool(reach & devinfra)
        if in_product and in_devinfra:
            return "X"
        return "P" if in_product else "D" if in_devinfra else None

    settled = {path: role for path in tracked if (role := stage_one(path))}
    by_directory: dict[str, set[str]] = defaultdict(set)
    for path, role in settled.items():
        if path.endswith(".py") and _is_test(path):
            continue
        parts = path.split("/")
        for depth in range(len(parts)):
            by_directory["/".join(parts[:depth])].add(role)

    cache: dict[str, str] = {}

    def resolve(path: str) -> str:
        if path in cache:
            return cache[path]
        role = settled.get(path)
        if role is None:
            role = "U"
            parts = path.split("/")
            for depth in range(len(parts) - 1, -1, -1):
                found = by_directory.get("/".join(parts[:depth]))
                if found:
                    role = next(iter(found)) if len(found) == 1 else "X"
                    break
        cache[path] = role
        return role

    return resolve


#: Ancestors that contain both regions. A path whose only classified container is
#: one of these has no tree of its own to belong to.
MIXED_ROOTS = frozenset({"", "os_organism"})
_REFERENCE = re.compile(r"os_organism(?:[./][A-Za-z0-9_]+)+")


@pytest.fixture(scope="module")
def oracle_role(tracked, graph: _Graph, regions, role_of):
    """`path -> 'P' | 'D' | 'A' | 'X' | 'U'` for a path an ORACLE runs (BL-147 AP-2, D-1).

    Three rules, in order:

    1. **A declared dependency world is its own domain.** A path under a
       `worlds.WORLD_ROOTS` root is `A` -- the Assessment world is launched by
       the Test Center but never imported by it (P15), so no import closure can
       reach it and no containment rule may claim it.
    2. **A non-test module, or an entry-root declarer, keeps `role_of`.**
    3. **A test file, or any other non-module path, is the domain of the tree it
       sits in** -- the nearest ancestor holding a classified non-test file.
       Tests prove the tree they live in; which foreign modules they import to do
       it is reach, not domain (the comms harness imports M2 to measure it and
       stays tooling). Where the only such ancestor is a mixed root -- the file
       has no tree of its own, like `os_organism/tests/test_dto_discipline.py` or
       `os_organism/smoke_test.ps1` -- it is classified by the repository modules
       and paths it REFERENCES (imports, dotted module names, `os_organism/...`
       path literals). That is D-1's "classify `os_organism/tests/*.py` by imports",
       widened to references because the DTO guard reads its subjects with `ast`
       rather than importing them.
    """
    _product, _devinfra, product_declarers, devinfra_declarers = regions
    declarers = product_declarers | devinfra_declarers
    containers: dict[str, set[str]] = defaultdict(set)
    for path in tracked:
        if _is_test(path):
            continue
        role = role_of(path)
        if role in ("P", "D", "X"):
            parts = path.split("/")
            for depth in range(len(parts)):
                containers["/".join(parts[:depth])].add(role)

    def referenced(path: str) -> set[str]:
        roles: set[str] = set()
        for reference in _REFERENCE.findall(_read(path)):
            if "/" in reference:
                target = reference if reference in tracked else None
            else:
                target = graph._path_of(reference)
            # A file naming itself (its own header `FilePath:`) says nothing
            # about what it belongs to.
            if target and target != path and not _is_test(target):
                roles.add(role_of(target))
        return roles

    def resolve(path: str) -> str:
        if path.startswith('devinfra/'):
            physical=Path(__file__).resolve().parents[2]/path[len('devinfra/'):]
            assert physical.is_file(),physical
            return 'D'
        if path in PROTECTED_SUBJECTS:
            domain, subjects = PROTECTED_SUBJECTS[path]
            assert all((reference().root / subject).is_file() for subject in subjects), subjects
            return domain
        for root in WORLD_ROOTS.values():
            if path == root or path.startswith(root + "/"):
                return "A"
        if not _is_test(path) and (path.endswith(".py") or path in declarers):
            return role_of(path)
        parts = path.split("/")
        for depth in range(len(parts) - 1, -1, -1):
            anchor = "/".join(parts[:depth])
            found = containers.get(anchor)
            if not found:
                continue
            if anchor in MIXED_ROOTS:
                roles = referenced(path)
                return roles.pop() if len(roles) == 1 else "X"
            return next(iter(found)) if len(found) == 1 else "X"
        return "U"

    return resolve


def _oracle_paths(family, tracked: tuple[str, ...], *, all_members=False) -> set[str]:
    """The evidence a Family's ORACLE members run, directories expanded.

    WIRING proves the Family is wired to its callers and NON_VACUITY that it
    cannot pass empty; neither is the protected property, so neither moves the
    domain. A Family with no ORACLE at all -- only an optional diagnostic -- is
    judged by its required members, and failing those by every member.
    """
    oracles = (
        [member for member in family.members if member.role is MemberRole.ORACLE]
        or [member for member in family.members if member.required]
        or list(family.members)
    )
    if all_members:
        oracles = family.members
    from os_devinfra.quality.repository_policy import maintained_location, DEVINFRA
    from tests.catalog_support import fixture_projections
    resolved = fixture_projections()
    found: set[str] = set()
    for member in oracles:
        # BL-182 WO-4-C: a DYNAMIC member's id is a physical prefix (plus `#<slot>`),
        # not its selector; it runs exactly its resolved projection.
        projection = resolved.get((family.id, member.id))
        if projection is not None:
            targets = tuple(selector.partition("::")[0] for selector in projection.product_selectors)
        else:
            targets = (selector_path(member.id),)
        world,physical=maintained_location(member.id.partition(":")[2])
        if world==DEVINFRA:
            tool=Path(__file__).resolve().parents[2]
            path=tool/physical.partition('::')[0]
            if path.is_file(): found.add('devinfra/'+path.relative_to(tool).as_posix())
            elif path.is_dir(): found.update('devinfra/'+p.relative_to(tool).as_posix() for p in path.rglob('*.py'))
            continue
        for target in targets:
            if target in tracked or (reference().root/target).is_file(): found.add(target)
            else: found.update(path for path in tracked if path.startswith(target+'/'))
    return found


DERIVED = {
    "P": EvidenceCategory.PRODUCT,
    "D": EvidenceCategory.DEVINFRA,
    "A": EvidenceCategory.ASSESSMENT,
}


def _derive(family, tracked, oracle_role) -> EvidenceCategory:
    # BL-147 AP-3. `cross` cannot come out of the oracle rule -- a P6 oracle is
    # ONE oracle, so its paths have one role -- and it can no longer come out of
    # a mixed surface either. It is declared, per Family and with its reason, in
    # `P6_CROSS_FAMILIES`.
    if family.id in P6_CROSS_FAMILIES:
        return EvidenceCategory.CROSS
    roles = {oracle_role(path) for path in _oracle_paths(family, tracked)}
    if len(roles) == 1:
        return DERIVED.get(roles.pop(), EvidenceCategory.CROSS)
    return EvidenceCategory.CROSS


class TestEvidenceCategoryIsDerivedNotLabelled:
    """6.1: structurally derived and catalog-validated, never a free-form label.

    The catalog carries the value so a plan can read it in constant time; this is
    what stops that value from becoming an opinion. It re-derives every Family
    from the repository and refuses any difference, in either direction.
    """

    def test_every_declared_category_matches_the_structural_derivation(
        self, catalog, tracked, oracle_role
    ):
        mismatches = [
            (family.id, family.evidence_category.value, derived.value)
            for family in catalog.families
            if (derived := _derive(family, tracked, oracle_role)) is not family.evidence_category
        ]
        assert mismatches == [], (
            "declared evidence_category differs from the structural derivation "
            f"for {len(mismatches)} Families: {mismatches}"
        )
        # Moving an oracle does not redefine the property it must protect.
        anchors = {
            "dev.release_tooling": EvidenceCategory.PRODUCT,
            "epoptis.dependency_reporting": EvidenceCategory.PRODUCT,
            "epoptis.real_observation_contract": EvidenceCategory.PRODUCT,
            "dev.quality_engine_core": EvidenceCategory.DEVINFRA,
            "dev.lane_provenance": EvidenceCategory.DEVINFRA,
        }
        assert {fid: catalog.family(fid).evidence_category for fid in anchors} == anchors, (
            "protected-property domain changed; matching oracle and declaration "
            "does not authorize reclassification"
        )


class TestObservationScopeIsDeclaredAndPaired:
    """6.7: the scope is declared, and only a devinfra or (since BL-147 AP-2,
    D-3) an assessment Family's scope can decide an omission."""

    def test_a_bounded_claim_outside_devinfra_is_refused_at_construction(self, catalog):
        from dataclasses import replace

        from os_devinfra.quality import ContractError

        product = next(
            family for family in catalog.families
            if family.evidence_category is EvidenceCategory.PRODUCT
        )
        with pytest.raises(ContractError, match="must declare 'not_assessed'"):
            replace(product, observation_scope=ObservationScope.BOUNDED)

    def test_a_devinfra_family_may_not_leave_its_scope_unassessed(self, catalog):
        from dataclasses import replace

        from os_devinfra.quality import ContractError

        devinfra = next(
            family for family in catalog.families
            if family.evidence_category is EvidenceCategory.DEVINFRA
        )
        with pytest.raises(ContractError, match="must declare an observation scope"):
            replace(devinfra, observation_scope=ObservationScope.NOT_ASSESSED)

    def test_an_assessment_family_may_not_leave_its_scope_unassessed(self, catalog):
        """D-3: validated like devinfra, so an assessment omission (AP-4) can
        only ever rest on a declared scope."""
        from dataclasses import replace

        from os_devinfra.quality import ContractError

        assessment = next(
            family for family in catalog.families
            if family.evidence_category is EvidenceCategory.ASSESSMENT
        )
        with pytest.raises(ContractError, match="must declare an observation scope"):
            replace(assessment, observation_scope=ObservationScope.NOT_ASSESSED)


# --------------------------------------------------------------------------- #
# The refuting detector.
#
# Patterns are deliberately narrow: each one is a way of reading the repository
# itself, not merely of touching the filesystem. A `parents[4]` that resolves
# `tools/lane-exec.ps1` is not repo-wide observation and must not be flagged, or
# the detector would refute all fourteen BOUNDED claims and be useless. What is
# flagged is collection over a scope the family does not own, enumeration of
# tracked files, and recursive walking.
# --------------------------------------------------------------------------- #
REPO_WIDE_PATTERNS: dict[str, re.Pattern[str]] = {
    # drives pytest over a scope wider than a single named file
    "COLLECT": re.compile(
        r"--collect-only|_FULL_PYTEST_SCOPE|\bGATE_SCOPE\b|\bpytest\.main\("
    ),
    # enumerates what the repository tracks
    "GITLS": re.compile(r"ls-files"),
    # walks a tree rather than listing one directory
    "WALK": re.compile(r"\.rglob\(|os\.walk\(|\.glob\(\s*[\"']\*\*"),
}


@cache
def _observation_inputs(tracked: tuple[str, ...]):
    tool = Path(__file__).resolve().parents[2]
    files = set(tracked)
    for directory in ("tests", "os_devinfra"):
        files.update("devinfra/" + p.relative_to(tool).as_posix()
                     for p in (tool / directory).rglob("*.py"))
    return _Graph(tuple(sorted(files))), files


def _observation_universe(family, graph: _Graph, tracked: tuple[str, ...]) -> set[str]:
    """Real oracle sources, imported test helpers and ancestor conftests."""
    graph, files = _observation_inputs(tracked)
    evidence = _oracle_paths(family, tracked, all_members=True)
    universe = set(evidence)
    queue = list(evidence)
    while queue:
        path = queue.pop()
        additions = {p for p in graph.imports.get(path, ()) if _is_test(p)}
        parts = path.split("/")
        additions.update("/".join(parts[:depth - 1] + ["conftest.py"])
                         for depth in range(len(parts), 0, -1))
        for candidate in additions & files - universe:
            universe.add(candidate)
            queue.append(candidate)
    return universe


def _fixture_builder_lines(path: str, source: str) -> set[int]:
    # PL ruling WO-4-D2: only these disposable export builders are exempt.
    # All other functions in this helper remain observable, including new ones.
    if path != "devinfra/tests/process_support.py":
        return set()
    builders = {"initialize_revision_fixture", "install_tool_export"}
    return {line for node in ast.parse(source).body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name in builders
            for line in range(node.lineno, node.end_lineno + 1)}


def refute(family, graph: _Graph, tracked: tuple[str, ...], read=_read) -> list[str]:
    """Evidence that a Family's oracle reads the whole repository.

    Returns `file:line` hits. An empty list is NOT a proof of boundedness -- 6.7
    says detection may refute a declaration and never grant one -- so nothing in
    this module ever promotes a `REPO_WIDE` declaration to `BOUNDED`.
    """
    hits: list[str] = []
    for path in sorted(_observation_universe(family, graph, tracked)):
        source = read(path)
        excluded = _fixture_builder_lines(path, source)
        for number, line in enumerate(source.splitlines(), 1):
            if number in excluded:
                continue
            for name, pattern in REPO_WIDE_PATTERNS.items():
                if pattern.search(line):
                    hits.append(f"{name} {path}:{number} {line.strip()[:80]}")
    return hits


class TestObservationScopeRefutation:
    def test_no_bounded_declaration_can_be_refuted(self, catalog, graph, tracked):
        """The live assertion. A Family that starts collecting or enumerating
        the repository fails here until its declaration is corrected."""
        refuted = {
            family.id: refute(family, graph, tracked)[:4]
            for family in catalog.families
            if family.observation_scope is ObservationScope.BOUNDED
        }
        offenders = {fid: hits for fid, hits in refuted.items() if hits}
        assert offenders == {}, (
            "these Families declare a BOUNDED observation scope and their own "
            f"evidence reads the repository: {offenders}"
        )
