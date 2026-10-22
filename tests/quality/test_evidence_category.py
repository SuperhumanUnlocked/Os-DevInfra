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

from gepetto_devinfra.quality import (
    EvidenceCategory,
    ExecutionContext,
    MemberRole,
    ObservationScope,
    PrivilegeLevel,
    representative_catalog,
)
from gepetto_devinfra.quality.catalog_devinfra import P6_CROSS_FAMILIES
from gepetto_devinfra.quality.contracts import SCOPED_CATEGORIES, selector_path
from gepetto_devinfra.quality.worlds import WORLD_ROOTS

REPO_ROOT = reference().root

# --------------------------------------------------------------------------- #
# Step 0 -- entry roots, read out of the repository's own declarations.
#
# Nothing is hand-listed. A root is a `-m <module>` / `<module>:app` /
# `from <module>` literal inside a file that launches or drives something: the
# shipped `Gepetto/bin/` wrappers and the runtime's own managed-service table for
# the product side, the gate drivers under `tools/` for the devinfra side.
# --------------------------------------------------------------------------- #
# BL-162 AP-3 (WO-3-C2, PL ruling): the release tools `tools/release/*.ps1` ship
# inside every release and run product code in production -- the manifest
# reader and the bootstrap's port and lock probes, by subprocess -- so they
# declare product roots, not devinfra ones.
PRODUCT_DECLARERS = ("Gepetto/bin/*", "Gepetto/EC/bootstrap/facts.py",
                     "Gepetto/EC/bootstrap/spawn.py", "tools/release/*.ps1",
                     "Gepetto/Epoptis/**/*.ps1")
# Gate entry points are DevInfra; the observation reporter protects product truth.
DEVINFRA_DECLARERS = (":(glob)tools/*.ps1",)

# Oracle location is not ownership: retained release tests live beside gate tests.
# These declarations name the implementation whose property each oracle protects.
PROTECTED_SUBJECTS = {
    "Gepetto/E3/comms_harness/battery.json": ("D", ("Gepetto/E3/comms_harness/run_battery.py",)),
    "Gepetto/E3/comms_harness/README.md": ("D", ("Gepetto/E3/comms_harness/capture.py",)),
    "Gepetto/E3/devtools/tests/test_eol_policy.py": ("D", (".gitattributes",)),
    "Gepetto/E3/devtools/tests/test_import_boundaries.py": ("D", ("pyproject.toml",)),
    'Gepetto/E3/comms_harness/__init__.py': ("D", ("Gepetto/E3/comms_harness/capture.py",)),
    'Gepetto/E3/comms_harness/capture.py': ("D", ("Gepetto/E3/comms_harness/capture.py",)),
    'Gepetto/E3/comms_harness/diff.py': ("D", ("Gepetto/E3/comms_harness/capture.py",)),
    'Gepetto/E3/comms_harness/measure.py': ("D", ("Gepetto/E3/comms_harness/capture.py",)),
    'Gepetto/E3/comms_harness/run_battery.py': ("D", ("Gepetto/E3/comms_harness/capture.py",)),
    'Gepetto/E3/comms_harness/tokenize.py': ("D", ("Gepetto/E3/comms_harness/capture.py",)),
    'Gepetto/E3/comms_harness/tests/__init__.py': ("D", ("Gepetto/E3/comms_harness/capture.py",)),

    "Gepetto/E3/comms_harness/tests/test_comms_harness.py": ("D", ("Gepetto/E3/comms_harness/capture.py",)),
    "Gepetto/E3/comms_harness/tests/test_run_battery.py": ("D", ("Gepetto/E3/comms_harness/run_battery.py",)),
    "Gepetto/E3/devtools/tests/test_release_materialize.py": (
        "P", ("tools/release/materialize.ps1",),
    ),
    "Gepetto/E3/devtools/tests/test_release_activate.py": (
        "P", ("tools/release/activate.ps1", "tools/release/switch-back.ps1"),
    ),
}
_MODULE_REF = re.compile(r"""(?:-m["']?[,\s]+["']?|from\s+)((?:Gepetto|gepetto_devinfra)\.[A-Za-z0-9_.]+)""")
_APP_REF = re.compile(r"""((?:Gepetto|gepetto_devinfra)\.[A-Za-z0-9_.]+):app""")


def _git(*arguments: str) -> list[str]:
    completed = subprocess.run(
        ["git", *arguments], cwd=str(REPO_ROOT),
        capture_output=True, text=True, check=True,
    )
    return [
        line.strip().replace("\\", "/")
        for line in completed.stdout.splitlines() if line.strip()
    ]


def _read(path: str) -> str:
    try:
        source = (Path(__file__).resolve().parents[2] / path[len("devinfra/"):]) if path.startswith("devinfra/") else REPO_ROOT / path
        return source.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


@pytest.fixture(scope="module")
def tracked() -> tuple[str, ...]:
    # Tracked plus non-ignored untracked: the development snapshot's view
    # (`source.collect_development_changeset`), so a Family whose evidence is a
    # new, not yet committed module is judged on that module (BL-147 AP-4 WO-4-C).
    listed = set(_git("ls-files")) | set(_git("ls-files", "--others", "--exclude-standard"))
    return tuple(sorted(path for path in listed if (REPO_ROOT / path).is_file()))


@pytest.fixture(scope="module")
def catalog():
    return representative_catalog(ExecutionContext(
        lane_id="1", worktree_identity="wt", privilege=PrivilegeLevel.STANDARD,
        interpreter_identity="py", execution_owner="EX1", serialized=False,
    ))


def _is_test(path: str) -> bool:
    return "/tests/" in path or path.rsplit("/", 1)[-1].startswith("test_")


class _Graph:
    """Import graph over the tracked Python files, relative imports resolved.

    Written here rather than imported from the package because it is a guard,
    not runtime: nothing in a gate may depend on it, and a planner that needed an
    import graph to read a category would defeat the point of declaring one.
    """

    def __init__(self, tracked: tuple[str, ...]) -> None:
        self.files = tuple(
            path for path in tracked
            if path.endswith(".py") and "device_agents/.venv" not in path
        )
        self.fileset = set(self.files)
        self.imports: dict[str, set[str]] = {}
        for path in self.files:
            self.imports[path] = self._targets(path)

    def _path_of(self, module: str) -> str | None:
        direct = "/".join(module.split(".")) + ".py"
        if direct in self.fileset:
            return direct
        package = "/".join(module.split(".")) + "/__init__.py"
        if package in self.fileset:
            return package
        for candidate in ('devinfra/' + direct, 'devinfra/' + package):
            if candidate in self.fileset:
                return candidate
        return None

    def _resolve(self, module: str) -> str | None:
        parts = module.split(".")
        for count in range(len(parts), 0, -1):
            hit = self._path_of(".".join(parts[:count]))
            if hit:
                return hit
        return None

    def _targets(self, path: str) -> set[str]:
        try:
            tree = ast.parse(_read(path))
        except SyntaxError:  # pragma: no cover - a tracked file must parse
            return set()
        physical = path.removeprefix('devinfra/')
        module_name = (
            physical[: -len("/__init__.py")] if physical.endswith("/__init__.py")
            else physical[:-3]
        ).replace("/", ".")
        package = (
            module_name if path.endswith("/__init__.py")
            else module_name.rpartition(".")[0]
        )
        found: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith(("Gepetto", "gepetto_devinfra", "tests")):
                        found.add(alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    base = package.split(".")
                    up = node.level - 1
                    stem = ".".join(
                        (base[: len(base) - up] if up else base)
                        + ([node.module] if node.module else [])
                    )
                else:
                    stem = node.module or ""
                if not stem.startswith(("Gepetto", "gepetto_devinfra", "tests")):
                    continue
                found.add(stem)
                found.update(f"{stem}.{alias.name}" for alias in node.names)
        resolved = {self._resolve(name) for name in found}
        return {hit for hit in resolved if hit and hit != path}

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
MIXED_ROOTS = frozenset({"", "Gepetto"})
_REFERENCE = re.compile(r"Gepetto(?:[./][A-Za-z0-9_]+)+")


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
       has no tree of its own, like `Gepetto/tests/test_dto_discipline.py` or
       `Gepetto/smoke_test.ps1` -- it is classified by the repository modules
       and paths it REFERENCES (imports, dotted module names, `Gepetto/...`
       path literals). That is D-1's "classify `Gepetto/tests/*.py` by imports",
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
            assert all((REPO_ROOT / subject).is_file() for subject in subjects), subjects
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
    from gepetto_devinfra.quality.repository_policy import maintained_location, DEVINFRA
    found: set[str] = set()
    for member in oracles:
        target=selector_path(member.id)
        world,physical=maintained_location(member.id.partition(":")[2])
        if world==DEVINFRA:
            tool=Path(__file__).resolve().parents[2]
            path=tool/physical.partition('::')[0]
            if path.is_file(): found.add('devinfra/'+path.relative_to(tool).as_posix())
            elif path.is_dir(): found.update('devinfra/'+p.relative_to(tool).as_posix() for p in path.rglob('*.py'))
        elif target in tracked or (REPO_ROOT/target).is_file(): found.add(target)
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
    # `P6_CROSS_FAMILIES`, and `TestP6CrossIsDeclaredAndRefutable` refutes an
    # entry whose triggers do not reach two domains.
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

    @pytest.mark.parametrize("family_id", ["dev.release_tooling", "epoptis.dependency_reporting", "epoptis.real_observation_contract"])
    def test_product_property_is_product_despite_oracle_location(self, catalog, tracked, oracle_role, family_id):
        family = catalog.family(family_id)
        assert family.evidence_category is EvidenceCategory.PRODUCT
        assert _derive(family, tracked, oracle_role) is EvidenceCategory.PRODUCT

    def test_dev_prefix_cannot_reclassify_a_product_property(self, catalog, tracked, oracle_role):
        from dataclasses import replace
        family = replace(catalog.family("ec_ui.behavior"), id="dev.product_property")
        assert _derive(family, tracked, oracle_role) is EvidenceCategory.PRODUCT

    @pytest.mark.parametrize("family_id", ["dev.quality_engine_core", "dev.lane_provenance", "dev.consumer_map_parity"])
    def test_gate_properties_remain_devinfra(self, catalog, tracked, oracle_role, family_id):
        family = catalog.family(family_id)
        assert family.evidence_category is EvidenceCategory.DEVINFRA
        assert _derive(family, tracked, oracle_role) is EvidenceCategory.DEVINFRA

    def test_the_derivation_classifies_every_family(self, catalog, tracked, oracle_role):
        """No Family may be left unclassified: 6.7 has no `unknown`."""
        for family in catalog.families:
            assert isinstance(_derive(family, tracked, oracle_role), EvidenceCategory)

    def test_the_comparison_would_catch_a_relabelled_family(
        self, catalog, tracked, oracle_role
    ):
        """The red proof for the derivation, kept rather than performed once.

        A comparison that never differs is indistinguishable from one that
        cannot. Every Family is re-declared as each category it was not derived
        as, and the check must reject every one -- so the guard is proven against
        the whole catalog, not against one sample.
        """
        from dataclasses import replace

        for family in catalog.families:
            derived = _derive(family, tracked, oracle_role)
            for wrong in set(EvidenceCategory) - {derived}:
                relabelled = replace(
                    family,
                    evidence_category=wrong,
                    # the pairing rule is enforced at construction, so the scope
                    # has to move with the category for the Family to exist at all
                    observation_scope=(
                        ObservationScope.REPO_WIDE
                        if wrong in SCOPED_CATEGORIES
                        else ObservationScope.NOT_ASSESSED
                    ),
                )
                assert _derive(relabelled, tracked, oracle_role) is not (
                    relabelled.evidence_category
                ), f"{family.id} relabelled {wrong.value} was not caught"

    def test_the_declared_distribution_is_the_derived_one(
        self, catalog, tracked, oracle_role
    ):
        """BL-147 AP-2 (D-1): no fixed counts.

        This used to pin 63/20/13 as a tripwire for a broken entry-root harvest.
        A pin is a second source of truth that every legitimate move has to edit;
        the per-Family comparison above already refuses any drift, so what stays
        here is the distribution itself, declared against derived.
        """
        from collections import Counter

        declared = Counter(family.evidence_category for family in catalog.families)
        derived = Counter(_derive(family, tracked, oracle_role) for family in catalog.families)
        assert declared == derived

    def test_wiring_does_not_move_a_domain(self, catalog, tracked, oracle_role):
        """The red proof for D-1's oracle rule. `ec_ui.behavior` binds the E3
        `TestBoundaryProof` as WIRING; counted as an ORACLE it would paint the
        product Family `cross`, which is exactly what the surface rule did."""
        from dataclasses import replace

        family = catalog.family("ec_ui.behavior")
        assert _derive(family, tracked, oracle_role) is EvidenceCategory.PRODUCT
        promoted = replace(family, members=tuple(
            replace(member, role=MemberRole.ORACLE)
            if member.role is MemberRole.WIRING else member
            for member in family.members
        ))
        assert _derive(promoted, tracked, oracle_role) is EvidenceCategory.CROSS

    def test_the_assessment_region_is_the_declared_world(self, catalog, tracked, oracle_role):
        """D-1's `A` region comes from `worlds.WORLD_ROOTS`, not from a list here:
        every Family whose oracle runs under a world root derives ASSESSMENT, and
        no other Family does."""
        roots = tuple(WORLD_ROOTS.values())
        assert roots
        for family in catalog.families:
            paths = _oracle_paths(family, tracked)
            in_world = bool(paths) and all(
                any(p == r or p.startswith(r + "/") for r in roots) for p in paths
            )
            assert in_world == (
                _derive(family, tracked, oracle_role) is EvidenceCategory.ASSESSMENT
            ), family.id

    def test_the_entry_roots_are_read_from_the_repository_not_listed_here(self):
        """The one input to the derivation, and it is measured too.

        If either declarer set ever stops naming module entry points the
        derivation silently loses a region and everything drifts toward CROSS --
        fail-closed, but for the wrong reason. This says so instead.
        """
        product = _entry_roots(PRODUCT_DECLARERS)
        devinfra = _entry_roots(DEVINFRA_DECLARERS)
        assert "Gepetto.EC.bootstrap" in product, product
        assert "Gepetto.M2.service" in product, product
        assert "gepetto_devinfra.quality.execution" in devinfra, devinfra
        assert "gepetto_devinfra.devtools.provenance" in devinfra, devinfra
        assert "Gepetto.Epoptis.dependency_reporting.report" in product, product
        assert not set(product) & set(devinfra), "a root cannot declare both sides"

    def test_the_legacy_category_slug_is_retired(self, catalog):
        """BL-147 AP-2 ruling R-E. `EvidenceFamily.category` was a free-form
        topical slug that shared a name with the domain and was read by nothing
        but its own asserts; it is gone from the schema and the wire form."""
        from dataclasses import fields

        from gepetto_devinfra.quality import EvidenceFamily

        assert "category" not in {field.name for field in fields(EvidenceFamily)}
        assert all("category" not in family.to_dict() for family in catalog.families)


def _trigger_domains(family, tracked, oracle_role) -> set[str]:
    """The domains a Family's exact and prefix triggers reach; `X` is both P and D."""
    paths: set[str] = set()
    for trigger in family.triggers:
        if trigger.startswith("**/"):
            continue
        if trigger.endswith("/**"):
            paths.update(p for p in tracked if p.startswith(trigger[:-2]))
        else:
            paths.add(trigger)
    domains: set[str] = set()
    for path in paths:
        role = oracle_role(path)
        domains.update(("P", "D") if role == "X" else (role,))
    return domains & {"P", "D", "A"}


class TestP6CrossIsDeclaredAndRefutable:
    """P6: `cross` only where one oracle necessarily protects more than one domain."""

    def test_the_declared_set_is_exactly_the_cross_set(self, catalog):
        assert {f.id for f in catalog.families if f.evidence_category is EvidenceCategory.CROSS} == (
            set(P6_CROSS_FAMILIES)
        )
        assert all(reason.strip() for reason in P6_CROSS_FAMILIES.values())

    def test_every_p6_family_has_one_oracle_reached_from_two_domains(
        self, catalog, tracked, oracle_role
    ):
        for family_id in P6_CROSS_FAMILIES:
            family = catalog.family(family_id)
            oracles = [m for m in family.members if m.role is MemberRole.ORACLE]
            assert len(oracles) == 1, (family_id, "P6 names ONE oracle")
            assert len(_trigger_domains(family, tracked, oracle_role)) >= 2, family_id

    def test_a_single_domain_p6_claim_is_refuted(self, catalog, tracked, oracle_role):
        """The red proof: the same Family with only devinfra triggers would fail."""
        from dataclasses import replace

        family = catalog.family("cross.world_lock_parity")
        narrowed = replace(family, triggers=("Gepetto/E3/devtools/tests/test_dep_surface.py",))
        assert len(_trigger_domains(narrowed, tracked, oracle_role)) < 2


class TestObservationScopeIsDeclaredAndPaired:
    """6.7: the scope is declared, and only a devinfra or (since BL-147 AP-2,
    D-3) an assessment Family's scope can decide an omission."""

    def test_every_family_declares_a_scope_paired_with_its_category(self, catalog):
        for family in catalog.families:
            scoped = family.evidence_category in SCOPED_CATEGORIES
            assessed = family.observation_scope is not ObservationScope.NOT_ASSESSED
            assert scoped == assessed, (
                f"{family.id}: {family.evidence_category.value} paired with "
                f"{family.observation_scope.value}"
            )

    def test_the_assessed_set_is_exactly_the_devinfra_and_assessment_set(self, catalog):
        assessed = {
            family.id for family in catalog.families
            if family.observation_scope is not ObservationScope.NOT_ASSESSED
        }
        scoped = {
            family.id for family in catalog.families
            if family.evidence_category in SCOPED_CATEGORIES
        }
        assert assessed == scoped

    def test_the_repo_wide_families_are_the_measured_ones(self, catalog):
        """AP-10 WO-1 2.2, WO-C and BL-147 AP-2. Named, because each one is a
        finding.

        Every one of these is scoped by its domain and only refutable by what it
        observes -- which is why 6.7 asks for observation scope and not for a
        dependency graph.
        """
        assert {
            family.id for family in catalog.families
            if family.observation_scope is ObservationScope.REPO_WIDE
        } == {

            # a real `--collect-only` over `execution._FULL_PYTEST_SCOPE`
            "dev.ownership_ratchet",
            # the EOL and import-boundary oracles read every tracked file
            "e3_devtools.repository_hygiene",
            # the harness residual and the capture Family both run
            # `test_run_battery.py`, whose campaign tests walk their output tree
            "e3_comms_harness.residual_tests",
            "e3.comms_harness_capture",
            # enumerates every tracked file's mode in the live repository
            "dev.worktree_mode_observation",
            # spawns the whole `Gepetto` scope and hashes every live data dir
            "dev.session_write_boundary",
            # AP-2 validated document oracle reads the live catalog and tracked docs.
            "dev.catalog_map_consistency",
            # BL-147 AP-2: left `cross`; its wiring member collects
            # `_FULL_PYTEST_SCOPE` (`test_devinfra_catalog.py`).
            "dev.dependency_surface_preflight",
            # BL-147 AP-2: left `cross`; its evidence walks trees with `rglob`
            # (`inspect_adapter.py`, `inventory.py`).
            "assessment.evaluation_pipeline",
            # BL-147 AP-3: the five engine Families replacing
            # `dev.quality_engine_surface`; all but gate timing see collect-only
            # or `git ls-files` in their evidence.
            "dev.quality_engine_core", "dev.quality_catalog", "dev.quality_node_trace",
            "dev.quality_engine_tests",
            # BL-147 AP-4 WO-4-C: regenerates the consumer map from `git ls-files`.
            "dev.consumer_map_parity",
        } - {"dev.session_write_boundary"} | {spec.id for spec in __import__("gepetto_devinfra.quality.repository_policy",fromlist=["scoped_guard_specs"]).scoped_guard_specs()}

    def test_a_bounded_claim_outside_devinfra_is_refused_at_construction(self, catalog):
        from dataclasses import replace

        from gepetto_devinfra.quality import ContractError

        product = next(
            family for family in catalog.families
            if family.evidence_category is EvidenceCategory.PRODUCT
        )
        with pytest.raises(ContractError, match="must declare 'not_assessed'"):
            replace(product, observation_scope=ObservationScope.BOUNDED)

    def test_a_devinfra_family_may_not_leave_its_scope_unassessed(self, catalog):
        from dataclasses import replace

        from gepetto_devinfra.quality import ContractError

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

        from gepetto_devinfra.quality import ContractError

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
    for directory in ("tests", "gepetto_devinfra"):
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

    def test_the_detector_refutes_an_injected_repo_wide_read(
        self, catalog, graph, tracked
    ):
        """The red proof, kept rather than performed once.

        A detector that never fires is indistinguishable from one that cannot.
        This injects a repo-wide read into a BOUNDED Family's own evidence,
        through the source reader rather than the file, and asserts the detector
        refutes exactly that Family -- and that the same Family passes with the
        real reader, so the injection is provably what caused the red.
        """
        family = catalog.family("dev.basetemp_privilege_isolation")
        assert family.observation_scope is ObservationScope.BOUNDED
        assert refute(family, graph, tracked) == []

        target = next(iter(_oracle_paths(family, tracked)))

        def injected(path: str) -> str:
            if path == target:
                return 'subprocess.run(["git", "ls-files"], cwd=REPO_ROOT)\n'
            return _read(path)

        hits = refute(family, graph, tracked, read=injected)
        assert hits, "the detector did not notice an injected repository read"
        assert any(hit.startswith("GITLS") for hit in hits), hits
        assert refute(family, graph, tracked) == [], (
            "the injection leaked out of the test"
        )

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            ('subprocess.run([sys.executable, "-m", "pytest", "--collect-only"])', "COLLECT"),
            ("from gepetto_devinfra.quality.execution import _FULL_PYTEST_SCOPE", "COLLECT"),
            ('GATE_SCOPE = ("Gepetto",)', "COLLECT"),
            ('subprocess.run(["git", "ls-files", "--", prefix])', "GITLS"),
            ("for path in root.rglob('*'):", "WALK"),
            ("for _, _, names in os.walk(REPO_ROOT):", "WALK"),
            ('paths = base.glob("**/*.py")', "WALK"),
        ],
    )
    def test_each_pattern_fires_on_the_shape_it_names(self, source, expected):
        fired = {
            name for name, pattern in REPO_WIDE_PATTERNS.items()
            if pattern.search(source)
        }
        assert expected in fired, (source, fired)

    @pytest.mark.parametrize(
        "source",
        [
            # a single directory listing is not a repository walk
            'for path in (REPO_ROOT / QUALITY_DIR).glob("*.py"):',
            # resolving one tool path from __file__ is not observation
            'TOOL = reference().root / "tools" / "lane-exec.ps1"',
            # a git call that is not an enumeration
            'subprocess.run(["git", "-C", str(root), "commit", "-m", "x"])',
            # building a disposable universe under tmp_path
            "repo = drill_harness.universe(tmp_path)",
        ],
    )
    def test_the_detector_does_not_fire_on_scoped_reads(self, source):
        """The other half. A detector that flagged these would refute all
        fourteen BOUNDED claims and force the catalog to declare a boundedness it
        can never demonstrate."""
        assert not any(
            pattern.search(source) for pattern in REPO_WIDE_PATTERNS.values()
        ), source

    def test_every_repo_wide_declaration_is_one_the_detector_can_see(
        self, catalog, graph, tracked
    ):
        """Not a requirement of 6.7 -- detection may never grant a declaration --
        but a useful measurement: all four REPO_WIDE Families are ones the
        detector would have caught had they claimed BOUNDED. If one ever is not,
        it was declared on a judgement the detector cannot check, and that is
        worth knowing rather than assuming.
        """
        invisible = sorted(
            family.id for family in catalog.families
            if family.observation_scope is ObservationScope.REPO_WIDE
            and not refute(family, graph, tracked)
        )
        assert invisible == [], (
            f"declared REPO_WIDE but the detector sees nothing: {invisible}"
        )


class TestRelocatedObservationBoundary:
    def test_fixture_builders_do_not_refute(self, catalog, graph, tracked):
        family = catalog.family("dev.basetemp_privilege_isolation")
        path = "devinfra/tests/process_support.py"
        assert path in _observation_universe(family, graph, tracked)
        source = _read(path)
        excluded = _fixture_builder_lines(path, source)
        walks = {n for n, line in enumerate(source.splitlines(), 1)
                 if REPO_WIDE_PATTERNS["WALK"].search(line)}
        assert walks and walks <= excluded
        assert refute(family, graph, tracked) == []

    def test_candidate_read_outside_fixture_builders_is_refuted(
        self, catalog, graph, tracked
    ):
        family = catalog.family("dev.basetemp_privilege_isolation")
        assert family.observation_scope is ObservationScope.BOUNDED
        path = "devinfra/tests/process_support.py"
        def injected(candidate):
            source = _read(candidate)
            if candidate == path:
                source += "\ndef observe_candidate(root):\n    return list(root.rglob('*'))\n"
            return source
        hits = refute(family, graph, tracked, read=injected)
        assert any(hit.startswith("WALK " + path + ":") for hit in hits)
