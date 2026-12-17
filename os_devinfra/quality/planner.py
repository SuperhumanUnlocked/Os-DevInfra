"""Deterministic development-only Evidence Planner."""

from __future__ import annotations

from .repository_policy import product_catalog, PRODUCT, RESIDUAL_FAMILY_SUFFIX, maintained_location
from typing import Any

import functools
import json
import re
import subprocess
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

from .catalog import FULL_PYTEST_PROVIDER, PYTEST_PROVIDER, EvidenceCatalog, residual_family_ids
from .catalog_owners import ROOT_DOCUMENTATION, SYSTEM_CRITICAL_DOCUMENTS
from .catalog_devinfra import (
    CONSUMER_MAP_DATA, ELEVATED_PYTEST_PROVIDER,
)
from .contracts import (
    ChangeKind,
    ChangeSet,
    CommittedChangeSet,
    EdgeQuality,
    EvidenceCategory,
    EvidenceFamily,
    EvidencePlan,
    GateLevel,
    MemberRef,
    MemberRole,
    ObservationScope,
    PlanLifecycle,
    PlanReason,
    ProviderBatch,
    ReasonCode,
    SnapshotArea,
    SnapshotEntry,
    member_is_bound,
    TRIGGER_DEPENDENT_MARKERS,
    trigger_matches,
    selector_path,
)
from ..devtools.dep_surface import DEVICE_AGENT_WORLD, ROOT_WORLD as ROOT_WORLD_FILES
from .consumer_map import freshness_refusals
from .identity import ContractError, digest_payload
from .qualification import _Selection
from .worlds import (
    DEPENDENCY_CLI_TOOLS,
    PYPROJECT_DEPENDENCY_SECTIONS,
    PYPROJECT_TOOL_CHECK_SECTIONS,
    GIT_TIMEOUT_SECONDS,
    ROOT_WORLD,
    WORLD_CONTRACT_FAMILIES,
    WORLD_DEPENDENCY_FILES,
    WORLD_PROVIDERS,
    WORLD_ROOTS,
    DependencyDeltas,
    world_of_dependency_file,
    world_of_selector,
)

_GLOBAL_TEST_INFRA = frozenset({
    "pyproject.toml", "pytest.ini", "conftest.py", ".gitignore", ".gitattributes",
})
_STRUCTURAL_COMPONENTS = frozenset({
    "adapter", "adapters", "contract", "contracts", "provider", "providers",
    "route", "routes",
})

# D26 conservative sweep, the fail-closed core of provenance. Provenance decides
# what to skip by trusting Family triggers; a catalog change can move a trigger, so
# it forces every Family that carries marker-exempt evidence to count as TRIGGERED
# and pay full price. `_CATALOG_MODULE` is a logical prefix: in a Product candidate
# it matches the consumer map `os_organism/E3/quality/catalog_consumers.json`. The
# planning machinery is the DevInfra export's own code (`os_devinfra/quality/`),
# which no Product candidate holds; it changes only by activating a new export
# (BL-205 WO-X-7b, E-3), so no candidate path forces the sweep.
_CATALOG_MODULE = "os_organism/E3/quality/catalog"
_SWEEP_FORCING_REASONS = frozenset({ReasonCode.CATALOG_CHANGE})


@dataclass(frozen=True, slots=True)
class _Surface:
    path: str
    kind: ChangeKind
    introduced: bool
    #: On the old path of a rename: the path it moved to (BL-182 WO-8-B, PL R1).
    renamed_to: str | None = None

    def sort_key(self) -> tuple[str, str, bool]:
        return (self.path, self.kind.value, self.introduced)


def _optional_diagnostic_only(family: EvidenceFamily) -> bool:
    """Explicit non-blocking diagnostics are not an evidence-bearing mapping."""
    return bool(family.members) and all(
        not member.required and member.role is MemberRole.DIAGNOSTIC
        for member in family.members
    )


def _surfaces(changeset: ChangeSet | CommittedChangeSet) -> tuple[_Surface, ...]:
    surfaces: dict[tuple[str, str, bool], _Surface] = {}
    for entry in changeset.entries:
        current = _Surface(
            entry.path,
            entry.kind,
            entry.kind in (ChangeKind.ADDED, ChangeKind.RENAMED, ChangeKind.UNTRACKED),
        )
        surfaces[current.sort_key()] = current
        if entry.old_path is not None:
            old = _Surface(entry.old_path, ChangeKind.DELETED, False, entry.path)
            surfaces[old.sort_key()] = old
    return tuple(sorted(surfaces.values(), key=lambda item: item.sort_key()))


def _exact_trigger(trigger: str, path: str) -> bool:
    return not trigger.endswith("/**") and trigger == path


def is_documentation(path: str) -> bool:
    """Whether a changed path is documentation, which selects no test (PL ruling 2).

    The one classification every planning decision asks (selection, provenance,
    the empty-plan allowance, T3 reach); there is no second exception rule. A
    `*.md` path is documentation unless it is on the system-critical list; a
    listed document is planned like code. Asked per surface, so it holds for the
    source and the target of a rename or move alike: a listed document cannot
    leave qualification by being renamed, and a functional file renamed to `.md`
    keeps its old path's rules through the deleted source surface. The suffix is
    matched exactly: `README.MD` is not documentation and is planned like code.
    """
    if path in ROOT_DOCUMENTATION:
        return True
    return path.endswith(".md") and path not in SYSTEM_CRITICAL_DOCUMENTS


def _scoped_conftest(catalog: EvidenceCatalog, path: str) -> set[str] | None:
    """Derive the complete affected pytest set; opaque/ancestor selectors broaden.

    Families remain indivisible, preserving the existing plan/member contract.
    Complete ownership is required; this does not infer ownership from test names.
    """
    if not path.endswith("/conftest.py"):
        return None
    directory = path.rsplit("/", 1)[0]
    owner = catalog.owner_for_path(path)
    boundary = catalog.boundary(owner) if owner is not None else None
    if boundary is None or not boundary.complete:
        return None
    affected = set()
    for family in catalog.families:
        for member in family.members:
            if not member.required or member.provider not in ("pytest", "pytest_elevated"):
                continue
            prefix = "pytest:" if member.provider == "pytest" else "pytest-elevated:"
            if not member.id.startswith(prefix):
                return None
            selector = selector_path(member.id)
            if (
                not selector or selector.startswith(("/", "-"))
                or any(part in ("", ".", "..") for part in selector.split("/"))
                or any(char in selector for char in "\\:*?[]")
            ):
                return None
            if directory.startswith(selector + "/"):
                return None
            if selector == directory or selector.startswith(directory + "/"):
                if (
                    family.owner != owner
                    or catalog.owner_for_path(selector + "/") != owner
                    or family.id not in boundary.blocking_family_ids
                ):
                    return None
                affected.add(family.id)
    # An explicit consumer outside the derived subtree is evidence against
    # containment; do not discard it merely because the filename is conftest.
    if any(
        family.id not in affected and path in family.triggers
        for family in catalog.families
    ):
        return None
    return affected or None


def _contained_conftest_owner(catalog: EvidenceCatalog, path: str) -> str | None:
    """The complete owner a nested conftest the scoped derivation left is contained by.

    BL-147 AP-1. A conftest acts on the tests under its own directory, so a
    complete owner whose boundary holds that whole directory already executes
    every node the file can reach: completeness is exactly the promise that
    nothing collected under the prefix is unowned. Before this rule such a
    conftest went GLOBAL by filename alone -- measured, `os_organism/M2/tests/
    conftest.py` swept 96 Families under a boundary proven complete.

    Fail-closed on everything else: the root conftest (no directory), a
    directory under no owner or an incomplete one, another owner's prefix
    nested inside the directory, and a Family outside the owner's blocking set
    that names the file -- each leaves the surface to `_special_global_reason`.
    """
    if not path.endswith("/conftest.py"):
        return None
    if _special_global_reason(path) is not ReasonCode.GLOBAL_TEST_INFRA_CHANGE:
        return None
    owner = catalog.owner_for_path(path)
    boundary = catalog.boundary(owner) if owner is not None else None
    if boundary is None or not boundary.complete:
        return None
    directory = path.rsplit("/", 1)[0] + "/"
    if any(
        other.owner != owner and prefix.startswith(directory)
        for other in catalog.owner_boundaries
        for prefix in other.path_prefixes
    ):
        return None
    # A `**/<glob>` trigger names a kind of file, not this one (see
    # `_bounds_surface`): the ENV-registration scan matches every `.py`,
    # conftests included, and claims none of them (BL-147 AP-4 WO-4-C).
    if any(
        family.id not in boundary.blocking_family_ids and _bounds_surface(family, path)
        for family in catalog.families
    ):
        return None
    return owner


def _bounds_surface(family: "EvidenceFamily", path: str) -> bool:
    """Whether this Family's match ANSWERS the mapping question for `path`.

    An exact or `<prefix>/**` trigger is a statement about a place, so a Family
    carrying one maps the surface and the planner may stop looking. A `**/<glob>`
    trigger is a statement about a KIND of file wherever it lives; it adds a
    Family that has something to prove, and settles nothing about ownership.
    """
    return any(
        trigger_matches(trigger, path) and not trigger.startswith("**/")
        for trigger in family.triggers
    )


def _structural(path: str) -> bool:
    if path.startswith("os_organism/E3/quality/"):
        return True
    components = path.split("/")
    stem = components[-1].removesuffix(".py").lower()
    return bool(
        _STRUCTURAL_COMPONENTS.intersection(component.lower() for component in components)
        or stem.endswith(("_adapter", "_contract", "_provider", "_route"))
        or stem.startswith(("adapter_", "contract_", "provider_", "route_"))
    )


# --- BL-147 AP-4 R2: the declared reason precedence ---------------------------
#
# Several reasons can match one surface. The plan records exactly one of them as
# the surface's primary reason (AC5) -- the highest in this table -- and the rest
# as `EvidencePlan.secondary_reasons`, which are diagnostic and move nothing. The
# order is data, not the order of the `if`s in `plan_development`: the loop
# collects every reason a surface earns and `resolve_primary` alone decides.
#
# Each code carries the plan shape it produces. Every GLOBAL code precedes every
# code that can produce anything else, which is what makes a secondary reason
# shape-free BY CONSTRUCTION rather than by care: whenever a lower code loses, the
# winner is already GLOBAL, and GLOBAL subsumes containment. `_rank_table`
# refuses a table that breaks this, and the tests prove the table both ways.

SHAPE_GLOBAL = "GLOBAL"
SHAPE_CONTAINMENT_OR_GLOBAL = "CONTAINMENT_OR_GLOBAL"
SHAPE_OMISSION = "OMISSION"

#: Highest precedence first. Specific-to-general: what the catalog itself or the
#: planning machinery changed, then what a declaration names as global, then what
#: is structurally new, then what nothing owns, then containment.
REASON_PRECEDENCE: tuple[tuple[ReasonCode, str], ...] = (
    (ReasonCode.CATALOG_CHANGE, SHAPE_GLOBAL),
    (ReasonCode.SHARED_GLOBAL_SURFACE, SHAPE_GLOBAL),
    (ReasonCode.GLOBAL_TEST_INFRA_CHANGE, SHAPE_GLOBAL),
    (ReasonCode.STRUCTURAL_EXPANSION, SHAPE_GLOBAL),
    (ReasonCode.UNKNOWN_SEMANTIC_OWNER, SHAPE_GLOBAL),
    (ReasonCode.UNMAPPED_CHANGED_PATH, SHAPE_GLOBAL),
    (ReasonCode.INCOMPLETE_EDGE, SHAPE_CONTAINMENT_OR_GLOBAL),
    # T3 only, and never on a path: its surface is the omitted Family's id.
    (ReasonCode.DEVINFRA_ONLY_OMITTED, SHAPE_OMISSION),
)


def _rank_table(table: tuple[tuple[ReasonCode, str], ...]) -> dict[ReasonCode, int]:
    codes = [code for code, _ in table]
    if len(codes) != len(set(codes)) or set(codes) != set(ReasonCode):
        raise ContractError("reason precedence must rank every ReasonCode exactly once")
    shapes = [shape for _, shape in table]
    if any(shape not in (SHAPE_GLOBAL, SHAPE_CONTAINMENT_OR_GLOBAL, SHAPE_OMISSION) for shape in shapes):
        raise ContractError("reason precedence names an unknown plan shape")
    first_other = next(i for i, shape in enumerate(shapes) if shape != SHAPE_GLOBAL)
    if SHAPE_GLOBAL in shapes[first_other:]:
        raise ContractError(
            "reason precedence ranks a non-GLOBAL code above a GLOBAL one; a "
            "secondary reason could then change the plan shape"
        )
    return {code: rank for rank, code in enumerate(codes)}


_REASON_RANK = _rank_table(REASON_PRECEDENCE)


def resolve_primary(codes: Iterable[ReasonCode]) -> tuple[ReasonCode, tuple[ReasonCode, ...]]:
    """The primary reason and the secondaries, highest first, by the table alone."""
    ordered = sorted(set(codes), key=_REASON_RANK.__getitem__)
    if not ordered:
        raise ContractError("no reason to resolve")
    return ordered[0], tuple(ordered[1:])


@dataclass(frozen=True, slots=True)
class _Candidate:
    """One reason a surface earned, and the effect it has if it is primary.

    `owner` None is the GLOBAL fallback; a name is containment by that owner
    (which still broadens to GLOBAL after the loop if its boundary is incomplete).
    `bounded` (BL-147 AP-4 WO-4-C) is neither: the surface's Families and its
    consumer closure ARE its evidence -- INCOMPLETE_EDGE resolved by closure.
    """

    code: ReasonCode
    owner: str | None = None
    bounded: bool = False
    #: PL R4: domain-GLOBAL -- every Family of this evidence domain.
    domain: EvidenceCategory | None = None


# --- BL-147 AP-4 R3: the classes of `os_organism/E3/quality/**` -----------------
#
# Until AP-4 any path under the quality package was SHARED_GLOBAL_SURFACE before
# a trigger was read, so every AP of BL-147 planned GLOBAL for editing a test.
# GLOBAL is now kept for what changes gate semantics: the catalog. Tests are
# bounded to the Families that name them. Anything else under the package -- a
# new module, or one not classified here -- stays GLOBAL (`SHARED_GLOBAL_SURFACE`).
# The machinery class is gone with the machinery's move into the DevInfra export
# (BL-205 WO-X-7b, E-3): no Product candidate holds those modules. The catalog digest is fed by the export's own modules
# (`os_devinfra/quality/worlds.py`, `os_devinfra/devtools/dep_surface.py`), which
# no Product candidate holds, so no candidate path is digest-bound (WO-X-7a).

QUALITY_ROOT = "os_organism/E3/quality/"
QUALITY_TESTS_ROOT = "os_organism/E3/quality/tests/"

QUALITY_CATALOG = "CATALOG"
QUALITY_BOUNDED = "BOUNDED"
QUALITY_UNKNOWN = "UNKNOWN"

#: BL-147 AP-4 WO-4-C (design §1 #3). Modules that cannot alter a receipt or a
#: selection: `gate_timing.py` records durations into a diagnostic store after
#: the verdict is fixed (FACT_SHEET §5). Bounded like a test module.
_QUALITY_BOUNDED_MODULES = frozenset({"os_organism/E3/quality/gate_timing.py"})


def _catalog_module(path: str) -> bool:
    return path.startswith(_CATALOG_MODULE) and (
        path == f"{_CATALOG_MODULE}.py"
        or path.startswith(f"{_CATALOG_MODULE}/")
        or path.startswith(f"{_CATALOG_MODULE}_")
    )


def quality_surface_class(path: str) -> str | None:
    """R3's class for a path under the quality package; None outside it."""
    if not path.startswith(QUALITY_ROOT):
        return None
    if _catalog_module(path):
        return QUALITY_CATALOG
    if path.startswith(QUALITY_TESTS_ROOT) and not path.endswith("/conftest.py"):
        return QUALITY_BOUNDED
    if path in _QUALITY_BOUNDED_MODULES:
        return QUALITY_BOUNDED
    return QUALITY_UNKNOWN


def _special_global_reasons(path: str) -> tuple[ReasonCode, ...]:
    """Every path-declared GLOBAL reason for `path`, highest first."""
    # `CATALOG_CHANGE` named one file, from when the catalog was one file.
    # It has been `catalog.py` plus `catalog_devinfra`/`catalog_scoped`/
    # `catalog_shared` for several APs, and those modules are where Family
    # triggers and marker declarations actually live -- so an edit to them was
    # reported as an ordinary shared-surface change. Harmless while every GLOBAL
    # plan swept everything; not harmless once D26 lets a plan skip evidence on
    # the strength of a trigger, because the file that defines the trigger would
    # be the one change that never forces the sweep.
    codes = []
    quality = quality_surface_class(path)
    if quality == QUALITY_CATALOG:
        codes.append(ReasonCode.CATALOG_CHANGE)
    elif quality == QUALITY_UNKNOWN:
        codes.append(ReasonCode.SHARED_GLOBAL_SURFACE)
    if path in _GLOBAL_TEST_INFRA or path.endswith("/conftest.py"):
        codes.append(ReasonCode.GLOBAL_TEST_INFRA_CHANGE)
    return tuple(sorted(codes, key=_REASON_RANK.__getitem__))


def _special_global_reason(path: str) -> ReasonCode | None:
    """The primary path-declared GLOBAL reason, if any."""
    codes = _special_global_reasons(path)
    return codes[0] if codes else None


def _member_covers(family: EvidenceFamily, path: str) -> bool:
    """Whether a required pytest member of `family` executes the file at `path`."""
    for member in family.members:
        if not member.required or not member.id.startswith(("pytest:", "pytest-elevated:")):
            continue
        selector = selector_path(member.id)
        if path == selector or path.startswith(selector + "/"):
            return True
    return False


def _quality_bounded(
    catalog: EvidenceCatalog, surface: _Surface, triggered: set[str],
    gate: GateLevel = GateLevel.T1,
) -> tuple[list[_Candidate], list[EvidenceFamily]]:
    """R3: a bounded quality surface selects the quality Families naming it.

    Named means a trigger matching the path or a required member executing it.
    Their declared edge is deliberately not consulted: `dev.quality_engine_core`
    and `dev.quality_catalog` declare INCOMPLETE/GLOBAL because the machinery and
    the catalog can change what every trigger means, and those two paths keep
    their GLOBAL through `_special_global_reasons`. For a test module the
    Families that name it are the evidence that bounds it.

    Fail-closed: nothing naming it is SHARED_GLOBAL_SURFACE; a new file keeps
    the STRUCTURAL_EXPANSION rule every other surface has.
    """
    path = surface.path
    # Named = a bounding (non-`**/`) trigger or an executing member. A `**/<glob>`
    # Family proves something about a kind of file and names none of them: on its
    # own it would bound every quality `.py` (BL-147 AP-4 WO-4-C). It joins the
    # selection as a supplement once something real names the path.
    families = [
        family for family in catalog.families
        if _bounds_surface(family, path)
        or (
            _member_covers(family, path)
            and any(
                member_is_bound(member, family_triggered=family.id in triggered, gate=gate)
                for member in family.members
            )
        )
    ]
    if not families:
        return [_Candidate(ReasonCode.SHARED_GLOBAL_SURFACE)], []
    families += [
        family for family in catalog.families
        if family not in families
        and any(trigger_matches(trigger, path) for trigger in family.triggers)
    ]
    introduced_complete = any(
        family.edge_quality in (EdgeQuality.EXPLICIT, EdgeQuality.DERIVABLE_COMPLETE)
        and any(_exact_trigger(trigger, path) for trigger in family.triggers)
        for family in families
    )
    if surface.introduced and _structural(path) and not introduced_complete:
        return [_Candidate(ReasonCode.STRUCTURAL_EXPANSION)], []
    return [], families


# --- BL-147 AP-4 WO-4-C: the consumer map (design §3, PL R1/R3) --------------
#
# A Family bounds the surface it names. It says nothing about the modules that
# IMPORT that surface, and until this map the planner's only stand-in for those
# consumers was GLOBAL: every cross/INCOMPLETE fallback planned the whole
# catalog, and a complete edge silently ran none of its importers' tests (F-C).
# `catalog_consumers.json` is the generated answer to "who runs this file",
# derived from source by `consumer_map.py` and regenerated against the tree each
# time the planner loads it (E1, `committed_consumer_map`). A `catalog_`
# file: regenerating it is a CATALOG_CHANGE, exactly like editing a trigger --
# unless the measured diff is confined to test modules' own edges (BL-160 AP-3,
# F160-01, `ConsumerMapDelta` below).
#
# The closure of a surface s is one hop (P1):
#   (a) every Family that runs a test module importing s;
#   (b) every Family with a selector under the directory of a `conftest.py`
#       importing s, and, through any other fixture provider, (a)-(c) of that
#       provider's own importers;
#   (c) the bounding Families of each production importer outside s's owner;
#   (w) every Family of a dependency world whose executed module set holds s
#       (F-B: the Assessment world runs 136 modules outside its tree).
# A consumer nothing runs is a HOLE. Holes and absence are never guessed
# around: the surface keeps whatever broadening it had without the map.

def consumer_map_path(product_root: Path) -> Path:
    """The committed map belongs to the explicit product candidate, not this tool."""
    return Path(product_root).resolve() / CONSUMER_MAP_DATA
CONSUMER_MAP_SCHEMA = 1
_CONSUMER_CLASSES = ("production", "providers", "tests")
_PYTEST_LIKE_PROVIDERS = frozenset({PYTEST_PROVIDER, ELEVATED_PYTEST_PROVIDER, *WORLD_PROVIDERS})


@dataclass(frozen=True, slots=True)
class ConsumerMap:
    """The committed consumer map, read-only. `available=False` knows nothing."""

    modules: Mapping[str, Mapping[str, tuple[str, ...]]] = field(default_factory=dict)
    executed: Mapping[str, frozenset[str]] = field(default_factory=dict)
    distributions: Mapping[str, Mapping[str, tuple[str, ...]]] = field(default_factory=dict)
    plugins: Mapping[str, frozenset[str]] = field(default_factory=dict)
    #: Test modules the ownership inventory declares unregistered: consumers no
    #: gate runs by declaration (the live smokes), never a hole.
    unowned: frozenset[str] = frozenset()
    available: bool = True
    #: BL-206 AP-B5 (AC16 2e): set only by `committed_consumer_map`, after E1
    #: proved the map equals what the tree generates. A map built any other way
    #: may still be used, but it never proves a dependency change confined.
    fresh: bool = False

    @classmethod
    def unavailable(cls) -> "ConsumerMap":
        return cls(available=False)

    @classmethod
    def from_dict(cls, value: object) -> "ConsumerMap":
        if not isinstance(value, dict) or value.get("schema_version") != CONSUMER_MAP_SCHEMA:
            raise ContractError("consumer map has an unsupported schema")
        raw_modules, raw_worlds = value.get("modules"), value.get("worlds")
        if not isinstance(raw_modules, dict) or not isinstance(raw_worlds, dict):
            raise ContractError("consumer map lacks modules or worlds")
        modules = {}
        for path, row in raw_modules.items():
            if not isinstance(row, dict) or sorted(row) != sorted(_CONSUMER_CLASSES) or not all(
                isinstance(items, list) and all(isinstance(item, str) for item in items)
                for items in row.values()
            ):
                raise ContractError(f"consumer map row {path!r} is malformed")
            modules[path] = {key: tuple(items) for key, items in row.items()}
        executed, distributions, plugins = {}, {}, {}
        for world, row in raw_worlds.items():
            if world != ROOT_WORLD and world not in WORLD_PROVIDERS.values():
                raise ContractError(f"consumer map names unknown world {world!r}")
            if not isinstance(row, dict):
                raise ContractError(f"consumer map world {world!r} is malformed")
            if world != ROOT_WORLD:
                executed[world] = frozenset(row.get("executed", ()))
            distributions[world] = {
                name: tuple(files) for name, files in row.get("distributions", {}).items()
            }
            plugins[world] = frozenset(row.get("plugins", ()))
        unowned = value.get("unowned_tests", [])
        if not isinstance(unowned, list) or not all(isinstance(item, str) for item in unowned):
            raise ContractError("consumer map unowned_tests is malformed")
        return cls(modules, executed, distributions, plugins, frozenset(unowned), True)


# --- BL-160 AP-3 (F160-01): a map diff confined to the `tests` class -----------
#
# PL R3 stands for `production` and `providers` edges: they move the closure of
# some other surface, which is what a catalog edit does. A `tests` edge only
# says which test module imports what -- evidence for a surface, never its
# reach -- and the test module that moved it is itself in the change set and
# planned by its owner. So a diff made of nothing else plans what that test
# file already plans, and E1 still proves the regenerated map equals the tree
# when it is loaded. The planner cannot see the base map, so the caller
# measures the diff (`production_consumer_map_delta`, as `worlds.dependency_
# deltas` for locks); without a measured delta the map stays CATALOG_CHANGE.


@dataclass(frozen=True, slots=True)
class ConsumerMapDelta:
    """What moved in `catalog_consumers.json` between base and worktree.

    `tests_only`: every difference is a test module's own edge -- an entry in a
    row's `tests` list, the test module's own (importer-less) row, or its entry
    in a world's `executed`/`distributions`/`unresolved`/`opaque` data.
    `test_modules`: those test modules; each must be in the change set.
    """

    tests_only: bool
    test_modules: frozenset[str] = frozenset()


def _is_test_module(path: str, providers: frozenset[str]) -> bool:
    """The generator's `importer_class` rule, read from the map's own data;
    `test_consumer_map.py` pins the two spellings equal."""
    return path.rsplit("/", 1)[-1].startswith("test_") and path not in providers


def _split_test_edges(value: Mapping) -> tuple[object, frozenset[tuple]]:
    """(the map with every test-module edge removed, those edges as tuples)."""
    providers = frozenset(value.get("fixture_providers", ()))
    test = functools.partial(_is_test_module, providers=providers)
    edges: set[tuple] = set()
    modules = {}
    for path, row in value.get("modules", {}).items():
        edges.update(("tests", path, importer) for importer in row.get("tests", ()))
        rest = {key: items for key, items in row.items() if key != "tests"}
        if test(path) and not any(rest.values()):
            edges.add(("row", path, path))
            continue
        modules[path] = rest
    opaque = {}
    for path, reached in value.get("opaque", {}).items():
        if test(path):
            edges.add(("opaque", json.dumps(reached, sort_keys=True), path))
        else:
            opaque[path] = reached
    worlds = {}
    for world, row in value.get("worlds", {}).items():
        kept = dict(row)
        if "executed" in row:
            edges.update(("executed", world, path) for path in row["executed"] if test(path))
            kept["executed"] = [path for path in row["executed"] if not test(path)]
        for key in ("distributions", "unresolved"):
            filtered = {}
            for name, files in row.get(key, {}).items():
                edges.update((key, f"{world}:{name}", path) for path in files if test(path))
                remaining = [path for path in files if not test(path)]
                if remaining:
                    filtered[name] = remaining
            kept[key] = filtered
        worlds[world] = kept
    rest = {key: item for key, item in value.items() if key not in ("modules", "opaque", "worlds")}
    return rest | {"modules": modules, "opaque": opaque, "worlds": worlds}, frozenset(edges)


def consumer_map_delta_between(old: bytes | None, new: bytes | None) -> ConsumerMapDelta:
    """Pure: base and worktree bytes of the map -> the delta. No I/O."""
    if old is None or new is None:
        return ConsumerMapDelta(False)
    try:
        before, after = json.loads(old), json.loads(new)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return ConsumerMapDelta(False)
    if not isinstance(before, dict) or not isinstance(after, dict):
        return ConsumerMapDelta(False)
    left, left_edges = _split_test_edges(before)
    right, right_edges = _split_test_edges(after)
    if left != right:
        return ConsumerMapDelta(False)
    return ConsumerMapDelta(
        True, frozenset(edge[2] for edge in left_edges ^ right_edges),
    )


def production_consumer_map_delta(root: Path, *, base: str = "HEAD") -> ConsumerMapDelta | None:
    """What `plan_worktree` passes; None (map stays CATALOG_CHANGE) on any failure.

    `base` is HEAD for the reason `worlds.dependency_deltas` gives: the change
    set is the index and worktree against HEAD.
    """
    path = CONSUMER_MAP_DATA
    try:
        shown = subprocess.run(
            ("git", "-C", str(root), "show", f"{base}:{path}"),
            capture_output=True, check=False, timeout=GIT_TIMEOUT_SECONDS,
        )
        target = root / Path(path)
        new = target.read_bytes() if target.is_file() else None
    except (OSError, subprocess.TimeoutExpired):
        return None
    return consumer_map_delta_between(shown.stdout if shown.returncode == 0 else None, new)


def _test_only_map_families(
    catalog: EvidenceCatalog, path: str, delta: ConsumerMapDelta | None,
    changed_paths: frozenset[str],
) -> list[EvidenceFamily] | None:
    """The complete exact-trigger Families of a tests-only map diff, else None.

    Possibly none: E1 has already proven the map equal to the tree, so a
    tests-only diff needs no Family of its own.
    """
    if (
        path != CONSUMER_MAP_DATA or delta is None or not delta.tests_only
        or not delta.test_modules <= changed_paths
    ):
        return None
    families = [
        family for family in catalog.families
        if family.edge_quality in (EdgeQuality.EXPLICIT, EdgeQuality.DERIVABLE_COMPLETE)
        and any(_exact_trigger(trigger, path) for trigger in family.triggers)
    ]
    return families


@functools.lru_cache(maxsize=1)
def committed_consumer_map(product_root: Path | None) -> ConsumerMap:
    """Read only the explicit candidate's map; absent or unreadable fails closed.

    E1 (BL-163 AP-5): a map that is there is trusted only once it equals what the
    single parser derives from the tree (`consumer_map.freshness_refusals`); a
    stale one refuses the plan, naming the entries. Verified once per root per
    process, as the planner reads it once per plan.
    """
    if product_root is None:
        return ConsumerMap.unavailable()
    try:
        loaded = ConsumerMap.from_dict(json.loads(consumer_map_path(product_root).read_text(encoding="utf-8")))
    except (OSError, UnicodeError, ValueError, TypeError, AttributeError, ContractError):
        return ConsumerMap.unavailable()
    stale = freshness_refusals(Path(product_root))
    if stale:
        raise ContractError(
            "CONSUMER_MAP_STALE: the committed map is not what the tree generates; "
            "regenerate it with `python -m os_devinfra.quality.consumer_map --write`:\n  "
            + "\n  ".join(stale)
        )
    return replace(loaded, fresh=True)


@dataclass(frozen=True, slots=True)
class _Closure:
    families: frozenset[str]
    #: None, or the first reason the closure cannot be trusted.
    hole: str | None = None
    #: Whether any consumer was found at all.
    consumed: bool = False
    #: (w) The dependency worlds' Families: a reach edge, selected whatever the
    #: rest of the closure says (PL R2) -- a hole elsewhere never drops it.
    reach: frozenset[str] = frozenset()


def _runs(family: EvidenceFamily, path: str) -> bool:
    """Whether a required pytest-family member of `family` executes `path`."""
    if hasattr(family,"product_node_selectors"):
        return any(selector.partition("::")[0]==path or path.startswith(selector.partition("::")[0]+"/") for selector in family.product_node_selectors)
    return any(
        member.required and member.provider in _PYTEST_LIKE_PROVIDERS
        and (selector_path(member.id) == path or path.startswith(selector_path(member.id) + "/"))
        for member in family.members
    )


def _runs_under(family: EvidenceFamily, directory: str) -> bool:
    if hasattr(family,"product_node_selectors"):
        return any(selector.partition("::")[0]==directory or selector.partition("::")[0].startswith(directory+"/") or directory.startswith(selector.partition("::")[0]+"/") for selector in family.product_node_selectors)
    return any(
        member.required and member.provider in _PYTEST_LIKE_PROVIDERS
        and (
            selector_path(member.id) == directory
            or selector_path(member.id).startswith(directory + "/")
            or directory.startswith(selector_path(member.id) + "/")
        )
        for member in family.members
    )


def _named_first(running: set[str]) -> set[str]:
    """A residual Family runs a consumer only when no named Family does.

    It selects its owner's whole folder, so letting it answer for a consumer that a
    named Family already runs would turn every bounded plan touching that folder
    into a folder sweep.
    """
    named = {family_id for family_id in running if not family_id.endswith(RESIDUAL_FAMILY_SUFFIX)}
    return named or running


# --- BL-206 AP-B5 (AC16): world-confined dependency changes -------------------
#
# In a world other than the root one, a moved pytest plugin of that world and a
# package nothing resolves (package rules 1 and 5) plan that world's Families
# plus its declared cross-world contracts instead of GLOBAL -- only in a
# DEVELOPMENT plan, and only when every clause below holds for the whole change
# set. A clause that fails, or cannot be decided, leaves today's GLOBAL. The root
# world and the imported-package rule are untouched.

#: Clause a: dependency files whose presence in a change set rules confinement out.
_CONFINEMENT_EXCLUDED_FILES = frozenset((*ROOT_WORLD_FILES, *DEVICE_AGENT_WORLD))


def world_confinement(
    catalog: EvidenceCatalog,
    consumers: ConsumerMap,
    changeset: ChangeSet | CommittedChangeSet,
    lock_deltas: DependencyDeltas | None,
    world: str,
    *,
    gate: GateLevel = GateLevel.T1,
) -> tuple[str, ...]:
    """Why a dependency change of `world` is not proven confined; () when it is.

    Each entry names its clause (AC16 2a-2e). Reads nothing: the change set, the
    deltas with the root inventory `worlds.dependency_deltas` supplies, the
    verified consumer map and the catalog are the whole evidence.
    """
    root = WORLD_ROOTS.get(world)
    if world == ROOT_WORLD or root is None:
        return (f"{world!r} is not a confinable dependency world",)
    failures: list[str] = []
    paths = {path for entry in changeset.entries
             for path in (entry.path, getattr(entry, "old_path", None)) if path}
    # 2a. No root or Device dependency file, and not the world's interpreter pin.
    excluded = sorted(paths & (_CONFINEMENT_EXCLUDED_FILES | {f"{root}/.python-version"}))
    if excluded:
        failures.append("2a: the change set holds " + ", ".join(excluded))
    # 2b. Nothing the world moved is a root package, and the shared set is unchanged.
    files = set(WORLD_DEPENDENCY_FILES[world])
    entries = () if lock_deltas is None else tuple(e for e in lock_deltas.packages if e[0] in files)
    names = {entry[1] for entry in entries}
    if lock_deltas is None:
        failures.append("2b: no dependency deltas")
    elif lock_deltas.root_packages is None:
        failures.append("2b: the root package inventory is missing, incomplete or ambiguous")
    else:
        inventory = lock_deltas.root_packages
        lock = WORLD_DEPENDENCY_FILES[world][1]
        entering = {e[1] for e in entries if e[0] == lock and (e[2] is None) != (e[3] is None)}
        if names & inventory:
            failures.append("2b: moved packages are in the root lock: " + ", ".join(sorted(names & inventory)))
        if entering & inventory:
            failures.append("2b: the shared package set changes: " + ", ".join(sorted(entering & inventory)))
    # 2c. A moved plugin of the world is neither pytest nor a root plugin.
    world_plugins = consumers.plugins.get(world, frozenset()) if consumers.available else frozenset()
    root_plugins = consumers.plugins.get(ROOT_WORLD, frozenset()) if consumers.available else frozenset()
    runner = sorted(n for n in names if n == "pytest" or (n in world_plugins and n in root_plugins))
    if runner:
        failures.append("2c: moved runner or root plugin: " + ", ".join(runner))
    # 2d. A gate-bound member of the world's provider declares the whole world
    # root among its product selectors (B5-07: never its id); its contracts exist.
    view = product_catalog(catalog)
    if not any(
        WORLD_PROVIDERS.get(member.provider) == world
        and member_is_bound(member, family_triggered=True, gate=gate)
        and root in _declared_selectors(catalog, family.id, member.id)
        for family in view.families for member in family.members
    ):
        failures.append(f"2d: no gate-bound {world} member declares the whole world root {root}")
    contracts = WORLD_CONTRACT_FAMILIES.get(world)
    if not contracts or not contracts <= {family.id for family in view.families}:
        failures.append(f"2d: the {world} contract Families are not all in the catalog")
    # 2e. Consumer data available, verified fresh and complete for both worlds;
    # no root-world module imports into the world.
    if not consumers.available:
        failures.append("2e: the consumer map is unavailable")
    elif not consumers.fresh:
        failures.append("2e: the consumer map is not verified fresh")
    elif not (world in consumers.executed and world in consumers.plugins and world in consumers.distributions
              and ROOT_WORLD in consumers.plugins and ROOT_WORLD in consumers.distributions):
        failures.append(f"2e: the consumer map lacks the {world} or root world data")
    else:
        inbound = sorted(
            f"{importer} -> {path}"
            for path, row in consumers.modules.items() if path.startswith(root + "/")
            for importers in row.values() for importer in importers
            if not importer.startswith(root + "/")
        )
        if inbound:
            failures.append(f"2e: root-world imports into {world}: " + ", ".join(inbound[:3])
                            + (f" (+{len(inbound) - 3})" if len(inbound) > 3 else ""))
    return tuple(failures)


def _declared_selectors(catalog: Any, family_id: str, member_id: str) -> tuple[str, ...]:
    """Clause 2d (B5-07): the member's declared product selectors. A dynamic member
    id is only the common physical prefix of its selectors (`proof_slots._physical`),
    so it never proves coverage; a declaration that cannot be read proves nothing."""
    try:
        return tuple(catalog.declaration(family_id, "member", member_id).product_selectors)
    except (AttributeError, ContractError):
        return ()


#: The primary codes a non-root world's package surface carries when the confined
#: rule did not hold for it: rule 1 and rule 5 as before AC16.
_UNCONFINED_PACKAGE_CODES = frozenset({ReasonCode.GLOBAL_TEST_INFRA_CHANGE, ReasonCode.UNMAPPED_CHANGED_PATH})
#: Lead of the AC16 diagnostic line when it cannot be computed (B5-06).
WORLD_DEPENDENCY_NOTE_UNAVAILABLE = "AC16 world dependency note unavailable: "


def world_dependency_plan_notes(
    plan: Any, failures: Mapping[str, tuple[str, ...]] | None = None,
) -> tuple[str, ...]:
    """BL-206 AP-B5 (AC16, B5-05): what a DEVELOPMENT plan shows about the package
    surfaces of each non-root world, read from the plan alone -- its lifecycle,
    primary reasons and batches. Nothing is recomputed. A plan records no rule
    per surface, so a bounded world surface is never called confined: the
    imported-package rule bounds the same way. `failures` are the clauses decided
    from the very inputs the plan was selected from (qualification only); without
    them the note says the plan does not record the clause."""
    if plan.lifecycle is not PlanLifecycle.DEVELOPMENT:
        return ()
    is_global = any(batch.provider == FULL_PYTEST_PROVIDER for batch in plan.batches)
    notes = []
    for world in sorted(WORLD_ROOTS):
        files = set(WORLD_DEPENDENCY_FILES[world])
        surfaces = {
            reason.affected_surface: reason.code for reason in plan.reasons
            if reason.affected_surface.partition("#")[0] in files
            and not reason.affected_surface.partition("#")[2].startswith("[")
            and "#" in reason.affected_surface
        }
        if not surfaces:
            continue
        unconfined = sorted(surface for surface, code in surfaces.items() if code in _UNCONFINED_PACKAGE_CODES)
        if unconfined:
            why = "; ".join((failures or {}).get(world, ())) or "the plan does not record which clause failed"
            listed = ", ".join(unconfined[:3]) + (f" (+{len(unconfined) - 3})" if len(unconfined) > 3 else "")
            notes.append(f"{world} dependency change not confined, so its plugin or unresolved packages plan "
                         f"GLOBAL (AC16): {listed}; {why}")
        elif is_global:
            notes.append(f"{world} dependency change: every package surface of it is bounded, and the plan is "
                         "GLOBAL through other surfaces, so the confined rule (AC16) decides nothing here")
        else:
            notes.append(f"{world} dependency change bounded to the {world} world: every package surface of it "
                         "is INCOMPLETE_EDGE; the plan does not record whether the confined rule (AC16) or the "
                         "imported-package rule bounded each one")
    return tuple(notes)


def world_dependency_notes_isolated(compute: Callable[[], tuple[str, ...]]) -> tuple[str, ...]:
    """B5-06: the AC16 note is print-only. Any failure of it, of any type, becomes
    one bounded line; the other notes, the execution and the verdict are untouched."""
    try:
        return tuple(compute())
    except Exception as error:  # noqa: BLE001 - a note never decides a batch
        first = (str(error).splitlines() or [""])[0]
        text = " ".join(f"{type(error).__name__}: {first}".split())
        return (WORLD_DEPENDENCY_NOTE_UNAVAILABLE + "".join(c if c.isprintable() else "?" for c in text)[:300],)


def world_family_ids(catalog: EvidenceCatalog, world: str) -> frozenset[str]:
    """The Families a dependency world runs: those with a member of its provider."""
    return frozenset(
        family.id for family in catalog.families
        if any(member.required and WORLD_PROVIDERS.get(member.provider) == world
               for member in family.members)
    )


def consumer_closure(
    catalog: EvidenceCatalog, consumers: ConsumerMap, path: str,
) -> _Closure:
    """The Families that run the consumers of `path` (section comment above)."""
    if not consumers.available:
        return _Closure(frozenset(), "the consumer map is unavailable")
    reach = frozenset(
        family_id
        for world, executed in consumers.executed.items()
        if path in executed and world_of_selector(path) != world
        for family_id in world_family_ids(catalog, world)
    )
    row = consumers.modules.get(path)
    if row is None:
        return _Closure(frozenset(), "absent from the consumer map", reach=reach)
    owner = catalog.owner_for_path(path)
    found: set[str] = set()
    consumed = False
    visited: set[str] = set()
    pending = [(path, row)]
    while pending:
        _source, current = pending.pop()
        for test in current["tests"]:
            if hasattr(catalog,"source") and not catalog.is_product_consumer(test): continue
            consumed = True
            running = _named_first({family.id for family in catalog.families if _runs(family, test)})
            if not running and test not in consumers.unowned:
                return _Closure(frozenset(), f"no Family runs consumer {test!r}", reach=reach)
            found |= running
        for provider in current["providers"]:
            if hasattr(catalog,"source") and not catalog.is_product_consumer(provider): continue
            consumed = True
            if provider in visited:
                continue
            visited.add(provider)
            if provider.rsplit("/", 1)[-1] == "conftest.py":
                directory = provider.rsplit("/", 1)[0]
                running = _named_first({f.id for f in catalog.families if _runs_under(f, directory)})
                if not running and not all(
                    module in consumers.unowned for module in consumers.modules
                    if module.startswith(directory + "/")
                    and module.rsplit("/", 1)[-1].startswith("test_")
                ):
                    return _Closure(frozenset(), f"no Family runs under provider {provider!r}", reach=reach)
                found |= running
                continue
            nested = consumers.modules.get(provider)
            if nested is None:
                return _Closure(frozenset(), f"provider {provider!r} is absent from the map", reach=reach)
            pending.append((provider, nested))
        for importer in current["production"]:
            if hasattr(catalog,"source") and not catalog.is_product_consumer(importer): continue
            if owner is not None and catalog.owner_for_path(importer) == owner:
                continue
            consumed = True
            bounding = {
                family.id for family in catalog.families if _bounds_surface(family, importer)
            }
            if not bounding:
                return _Closure(frozenset(), f"no Family bounds importer {importer!r}", reach=reach)
            found |= bounding
    return _Closure(frozenset(found | reach), None, consumed or bool(reach), reach)


# --- BL-163 AP-5 (E2): plan completeness ----------------------------------------
#
# The closure above SELECTS. This CHECKS what was selected, from the map and the
# plan's batches, and refuses a plan that leaves out a consumer of a file it
# changes -- so a selection defect is a refused plan, not a quietly narrow gate.
#
#   CONSUMER_NOT_RUN      a product test module that uses a changed module --
#                         imports it, imports a fixture provider that does, or
#                         lives under a conftest that does (or under a changed
#                         conftest) -- is run by no batch;
#   IMPORTER_NOT_BOUNDED  a production module outside the changed module's owner
#                         imports it, and no selected Family bounds the importer
#                         (the one production hop of rule (c));
#   WORLD_NOT_RUN         a dependency world executes the changed module and the
#                         plan runs nothing in that world.
#
# Partial selectors and Tier-B declarations require source/world-bound actual
# collection: every eligible consumer node must be covered. Whole-file ordinary
# coverage avoids collection. Full pytest covers eligible root-world nodes. Declared
# unowned consumers (the live smokes) and DevInfra-world modules are no gate's.


# --- BL-182 WO-8-B (PL R1-R3): a changed executable test module ----------------
#
# A test module's own Families are the ones whose members execute it, read from
# the candidate's catalog (tags for cohort Families, factory members for the rest) -- never a
# hand-kept trigger list. Only for a module nothing else uses (R2): a conftest, a
# fixture provider, a helper or a test module another test imports keeps the
# rules it had, and so does every module when the map is not available (R7).


def _fixture_providers(consumers: ConsumerMap) -> frozenset[str]:
    return frozenset(provider for row in consumers.modules.values() for provider in row["providers"])


def executable_test_families(
    catalog: Any, consumers: ConsumerMap, path: str,
) -> frozenset[str] | None:
    """The Families that execute the changed Product test module `path`, or None.

    None: not a Product `test_*.py`, a declared-unowned module, a module anything
    imports or a fixture provider (R2), an unavailable map, or nothing runs it --
    the path keeps today's rules. A named Family wins over the owner residual
    (`_named_first`); a module no named Family runs is its residual's (R1).
    """
    name = path.rsplit("/", 1)[-1]
    if not (name.startswith("test_") and name.endswith(".py")) or not hasattr(catalog, "source"):
        return None
    if catalog.world_for_candidate_path(path) != PRODUCT or not consumers.available or path in consumers.unowned:
        return None
    row = consumers.modules.get(path)
    if row is not None and any(row[key] for key in _CONSUMER_CLASSES):
        return None
    if path in _fixture_providers(consumers):
        return None
    running = _named_first({family.id for family in catalog.families if _runs(family, path)})
    return frozenset(running) or None


def changed_executable_tests(
    catalog: Any, consumers: ConsumerMap, paths: Iterable[str],
) -> frozenset[str]:
    """The changed paths R1 plans by their executing Families (R3 checks their nodes)."""
    view = product_catalog(catalog)
    return frozenset(path for path in paths if executable_test_families(view, consumers, path) is not None)


def unbound_new_production_files(
    catalog: Any, changeset: ChangeSet | CommittedChangeSet, product_root: Path | None = None,
) -> tuple[str, ...]:
    """BL-182 WO-8-B (PL R5): new Product production modules that no Family binds.

    An introduced path -- added, untracked, or the new path of a rename -- of a
    Product `.py` module that is no test module, conftest or `tests/` file, and
    that no Family's bounding (non-`**/`) trigger names. Selection is unchanged:
    the file plans as before. It is reported because the commit after it is where
    its importees' closures stop at it (F184-12).

    BL-205 WO-3-G (PL E-13): a pure package marker is not reported -- an
    `__init__.py` whose introduced bytes `_is_package_marker`. It declares no
    behavior for a Family to prove. Bytes that cannot be read for the entry
    (dirty plan without `product_root`, unreadable or digest-mismatched file,
    failed `git show`) are reported: the exemption fails closed.
    """
    view: Any = product_catalog(catalog)
    found = set()
    for entry in changeset.entries:
        if entry.kind not in (ChangeKind.ADDED, ChangeKind.UNTRACKED, ChangeKind.RENAMED):
            continue
        path = entry.path
        name = path.rsplit("/", 1)[-1]
        if (not path.endswith(".py") or name.startswith("test_") or name == "conftest.py"
                or "/tests/" in "/" + path or view.world_for_candidate_path(path) != PRODUCT):
            continue
        if any(_bounds_surface(family, path) for family in view.families):
            continue
        if name == "__init__.py":
            source = _introduced_bytes(changeset, entry, product_root)
            if source is not None and _is_package_marker(source):
                continue
        found.add(path)
    return tuple(sorted(found))


def _introduced_bytes(
    changeset: ChangeSet | CommittedChangeSet, entry: Any, product_root: Path | None,
) -> bytes | None:
    """The bytes the changeset introduces at `entry.path`, or None if they cannot be had.

    Read as `comment_only_paths` reads a planned version (`_planned_bytes`).
    Committed: the tip's blob. Dirty: the entry's own area under `product_root` --
    the index blob for a staged entry, the worktree file otherwise -- admitted only
    if it still has the entry's content digest.
    """
    if isinstance(changeset, CommittedChangeSet):
        root, tip_revision = Path(changeset.repository), changeset.tip_commit
    elif product_root is None or entry.content_digest is None:
        return None
    else:
        root, tip_revision = Path(product_root), None
    try:
        raw = _planned_bytes(root, entry, tip_revision)
    except (ContractError, OSError):
        return None
    if tip_revision is not None:
        return raw
    from .identity import digest_content
    return raw if digest_content(raw) == entry.content_digest else None


def _is_package_marker(source: bytes) -> bool:
    """PL E-13: an optional docstring, then nothing or exactly `__version__ = "<str>"`.

    Any other statement, target shape or value -- imports, calls, defs, classes,
    `__path__`/`__all__`/other names, attribute or subscript targets, augmented,
    annotated or chained assignments, a non-`str` literal -- is not a marker, and
    neither is source that does not parse.
    """
    import ast
    try:
        body = ast.parse(source).body
    except (SyntaxError, ValueError):
        return False
    if body and _is_str_constant(body[0]):
        body = body[1:]
    if not body:
        return True
    if len(body) != 1 or not isinstance(body[0], ast.Assign):
        return False
    statement = body[0]
    return (
        len(statement.targets) == 1
        and isinstance(statement.targets[0], ast.Name)
        and statement.targets[0].id == "__version__"
        and isinstance(statement.value, ast.Constant)
        and type(statement.value.value) is str
    )


def _is_str_constant(statement: Any) -> bool:
    import ast
    return (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant)
            and type(statement.value.value) is str)


def plan_notes(
    catalog: Any, consumers: ConsumerMap, changeset: ChangeSet | CommittedChangeSet, product_root: Path | None,
) -> tuple[str, ...]:
    """What a plan over `changeset` states without changing it (BL-182 WO-8-B, PL R3/R5).

    A changed test module R1 plans whose every collected node is `tier_b` runs at
    T3 only (read from the candidate's own collection, as E2 reads it); a new
    production module no Family binds is named for a Family before T3. Printed by
    the batch and T3 plan commands and carried by the qualification result; never
    a plan or receipt field. A collection refusal refuses, as in E2.
    """
    view = product_catalog(catalog)
    notes = []
    if isinstance(changeset, CommittedChangeSet):
        # BL-182 OD5 R7: the range is in no digest but the identity, so it is stated.
        notes.append(committed_range_note(changeset))
    changed = (entry.path for entry in changeset.entries if entry.kind is not ChangeKind.DELETED)
    tests = sorted(changed_executable_tests(view, consumers, changed))
    if tests and product_root is not None:
        from .consumer_nodes import collect_consumers
        canonical = view.provider_context(PYTEST_PROVIDER).interpreter_identity.partition("|")[0]
        collected = collect_consumers(product_root, canonical, set(tests))
        for test in tests:
            found = collected.get(test, ())
            if found and all("tier_b" in node.markers for node in found):
                notes.append(f"changed test module {test}: every node of it is tier_b, so it runs at T3, "
                             "not at T1/T2 (PL R3)")
    notes.extend(f"unbound new production file {path}: no Family binds it; the plan is unchanged, "
                 "and a Family must name it before T3 (PL R5)"
                 for path in unbound_new_production_files(catalog, changeset, product_root))
    return tuple(notes)


def committed_range_note(changeset: CommittedChangeSet) -> str:
    """The one spelling of a committed range in notes, batch results and lane-exec."""
    return f"committed range: base={changeset.base_commit} tip={changeset.tip_commit} (OD5)"


#: Lead of every T3-only evidence note (BL-206 AP-B2, AC12).
T3_EVIDENCE_NOTE = "T3-only evidence"
#: A pytest argument PowerShell passes through unquoted; anything else is quoted.
_PWSH_BARE = re.compile(r"[\w./:\-\[\]+=]+")


def _pwsh_argument(text: str) -> str:
    return text if _PWSH_BARE.fullmatch(text) else "'" + text.replace("'", "''") + "'"


def _evidence_world(provider: str, repository_world: str) -> str:
    """The world a member's nodes are collected in: `root`, `assessment`, `node`, or `devinfra`."""
    from .node_test import NODE_TEST_PROVIDER
    if repository_world != PRODUCT:
        return repository_world
    if provider == NODE_TEST_PROVIDER:
        return "node"
    return WORLD_PROVIDERS.get(provider, ROOT_WORLD)


def t3_evidence_notes(catalog: EvidenceCatalog, plan: EvidencePlan, inventory: Any) -> tuple[str, ...]:
    """The evidence of a T1/T2 plan's selected Families that only T3 runs (BL-206 AP-B2).

    Two kinds, one line each, in one format:

        T3-only member family=<F> provider=<P> world=<W> nodes=<n> | <pytest arguments>
        T3-only tier_b family=<F> provider=<P> world=<W> nodes=<n> | <pytest arguments> -m tier_b

    `member`: a required member the plan's gate defers to T3 (`member_is_bound`
    holds at T3, not at the plan's gate), with its selectors exactly as the provider
    takes them. `tier_b`: per Family, provider and world, the `tier_b` nodes inside
    the members the gate does run, which T1/T2 deselect by `-m "not tier_b"`; the
    selectors of the members holding them plus `-m tier_b` run exactly those
    nodes. After `| ` stands a PowerShell-ready pytest argument tail (the T0 form is
    in the Quality FACT_SHEET). A GLOBAL plan (Full pytest substituted) states
    counts per provider and world only; T3 runs all of it.

    `inventory` is the candidate inventory the plan's catalog was built from
    (`catalog.candidate_inventory`); nothing is collected here. Print-only: no
    plan, receipt, digest, selection or exit code reads it. A T3 or integration
    plan states nothing.
    """
    from .member_coverage import selector_matches_nodeid
    if plan.lifecycle is not PlanLifecycle.DEVELOPMENT or plan.requested_gate not in (GateLevel.T1, GateLevel.T2):
        return ()
    if inventory is None:
        return (f"{T3_EVIDENCE_NOTE} unavailable: the plan's candidate inventory is not in this process",)
    gate = plan.requested_gate
    triggered = set(plan.triggered_family_ids)
    pytest_providers = {PYTEST_PROVIDER, ELEVATED_PYTEST_PROVIDER, *WORLD_PROVIDERS}
    nodes_of: dict[str, list[tuple[str, bool]]] = {}
    for node in inventory.python:
        nodes_of.setdefault(node.world, []).append((node.nodeid, node.tier_b))
    for rows in nodes_of.values():
        rows.sort()
    keys_of = {world: [nodeid for nodeid, _b in rows] for world, rows in nodes_of.items()}

    def selected(world: str, selectors) -> dict[str, bool]:
        """nodeid -> tier_b of every inventory node of `world` the selectors pick."""
        import bisect
        rows, keys, found = nodes_of.get(world, []), keys_of.get(world, []), {}
        for selector in selectors:
            index = bisect.bisect_left(keys, selector)
            while index < len(keys) and keys[index].startswith(selector):
                if selector_matches_nodeid(selector, keys[index]):
                    found[keys[index]] = rows[index][1]
                index += 1
        return found

    deferred: list[tuple[str, str, str, frozenset[str] | None, tuple[str, ...]]] = []
    inside: dict[tuple[str, str, str], tuple[set[str], set[str]]] = {}
    for family_id in sorted(plan.family_ids):
        family_triggered = family_id in triggered
        for member in sorted(catalog.family(family_id).members, key=lambda item: item.id):
            declaration = catalog.declaration(family_id, "member", member.id)
            world = _evidence_world(member.provider, declaration.world)
            selectors = tuple(sorted(declaration.product_selectors))
            at_gate = member_is_bound(member, family_triggered=family_triggered, gate=gate)
            if not at_gate and member_is_bound(member, family_triggered=family_triggered, gate=GateLevel.T3):
                # Node test files and DevInfra-world nodes are not Python inventory nodes of the candidate.
                picked = frozenset(selected(world, selectors)) if world in nodes_of else None
                deferred.append((family_id, member.provider, world, picked, selectors))
            elif at_gate and member.provider in pytest_providers and declaration.world == PRODUCT:
                tier_b = {nodeid for nodeid, is_b in selected(world, selectors).items() if is_b}
                if tier_b:
                    group = inside.setdefault((family_id, member.provider, world), (set(), set()))
                    group[0].update(selectors)
                    group[1].update(tier_b)

    if any(batch.provider == FULL_PYTEST_PROVIDER for batch in plan.batches):
        # Members are counted per Family-member; nodes are distinct per provider
        # and world, since one node may be selected by members of several Families.
        counts: dict[tuple[str, str], list[int]] = {}
        deferred_nodes: dict[tuple[str, str], set[str]] = {}
        for _family, provider, world, picked, _selectors in deferred:
            counts.setdefault((provider, world), [0, 0, 0])[0] += 1
            deferred_nodes.setdefault((provider, world), set()).update(picked or ())
        for key, nodes in deferred_nodes.items():
            counts[key][1] = len(nodes)
        b_nodes: dict[tuple[str, str], set[str]] = {}
        for (_family, provider, world), (_selectors, nodes) in inside.items():
            b_nodes.setdefault((provider, world), set()).update(nodes)
        for key, nodes in b_nodes.items():
            counts.setdefault(key, [0, 0, 0])[2] = len(nodes)
        if not counts:
            return (f"{T3_EVIDENCE_NOTE} (GLOBAL plan): none in the selected Families",)
        return tuple(
            f"{T3_EVIDENCE_NOTE} (GLOBAL plan, counts only) provider={provider} world={world} "
            f"deferred_members={members} member_nodes={member_nodes} tier_b_nodes_in_run_members={b_count}; "
            "the terminal T3 runs all of it"
            for (provider, world), (members, member_nodes, b_count) in sorted(counts.items()))

    def line(kind: str, family_id: str, provider: str, world: str, count, arguments) -> str:
        return (f"T3-only {kind} family={family_id} provider={provider} world={world} "
                f"nodes={'?' if count is None else count} | " + " ".join(arguments))

    lines = [line("member", family_id, provider, world, None if picked is None else len(picked),
                  [_pwsh_argument(s) for s in selectors])
             for family_id, provider, world, picked, selectors in deferred]
    lines += [line("tier_b", family_id, provider, world, len(nodes),
                   [*(_pwsh_argument(s) for s in sorted(selectors)), "-m", "tier_b"])
              for (family_id, provider, world), (selectors, nodes) in sorted(inside.items())]
    return tuple(lines) or (f"{T3_EVIDENCE_NOTE}: none in the selected Families",)


def _test_module_under(consumers: ConsumerMap, directory: str) -> list[str]:
    return [
        module for module in consumers.modules
        if module.startswith(directory + "/") and module.rsplit("/", 1)[-1].startswith("test_")
    ]


def _consumer_tests(consumers: ConsumerMap, path: str) -> set[str]:
    """Test modules that use `path`: direct, through providers, under a conftest."""
    found: set[str] = set()
    if path.rsplit("/", 1)[-1] == "conftest.py":
        found.update(_test_module_under(consumers, path.rsplit("/", 1)[0]))
    visited = {path}
    pending = [path]
    while pending:
        row = consumers.modules.get(pending.pop())
        if row is None:
            continue
        found.update(row["tests"])
        for provider in row["providers"]:
            if provider in visited:
                continue
            visited.add(provider)
            if provider.rsplit("/", 1)[-1] == "conftest.py":
                found.update(_test_module_under(consumers, provider.rsplit("/", 1)[0]))
            else:
                pending.append(provider)
    return found


def _python_tree(raw: bytes) -> tuple[str, str] | None:
    """(source encoding, location-free AST dump), or None when `raw` does not parse."""
    import ast
    import io
    import tokenize
    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
        tree = ast.parse(raw.decode(encoding))
    except (SyntaxError, UnicodeError, LookupError, ValueError):
        return None
    # Docstrings are Constant nodes, so a docstring edit still differs here.
    return encoding, ast.dump(tree, include_attributes=False)


def _planned_bytes(root: Path, entry: SnapshotEntry, tip_revision: str | None) -> bytes:
    """The planned version of `entry.path`: the tip's blob, else the index blob for a
    staged entry, else the worktree file. Raises `ContractError` or `OSError`."""
    from .source import _git
    if tip_revision is not None:
        return _git(root, "show", f"{tip_revision}:{entry.path}")
    if entry.area is SnapshotArea.INDEX:
        return _git(root, "show", f":{entry.path}")
    return (root / entry.path).read_bytes()


def comment_only_paths(changeset: ChangeSet | CommittedChangeSet, product_root: Path | None) -> frozenset[str]:
    """Changed `.py` paths whose every planned version has the base's syntax tree (F178-03).

    Fail-closed: anything but a plain modification (add, delete, rename, untracked,
    mode change), planned bytes that no longer match the snapshot digest or do not
    differ from the base at all, a parse failure, a changed source encoding or a
    changed line-ending style keeps the path.
    """
    if product_root is None:
        return frozenset()
    from .identity import digest_content
    from .source import _git
    root = Path(product_root)
    tip_revision: str | None = None
    if isinstance(changeset, CommittedChangeSet):
        # BL-182 OD5 R6: the base is the range base, the planned version the tip.
        root = Path(changeset.repository)
        base_revision, tip_revision = changeset.base_commit, changeset.tip_commit
    else:
        base_revision = changeset.head_identity
    entries: dict[str, list[SnapshotEntry]] = {}
    for entry in changeset.entries:
        entries.setdefault(entry.path, []).append(entry)
        if entry.old_path is not None:
            entries.setdefault(entry.old_path, []).append(entry)
    found = set()
    for path, versions in entries.items():
        if not path.endswith(".py") or any(
            entry.kind is not ChangeKind.MODIFIED or entry.old_path is not None for entry in versions
        ):
            continue
        try:
            listing = _git(root, "ls-tree", "-z", base_revision, "--", path)
            base = _git(root, "show", f"{base_revision}:{path}")
            planned = [_planned_bytes(root, entry, tip_revision) for entry in versions]
        except (ContractError, OSError):
            continue
        base_mode = listing.split(b" ", 1)[0].decode("ascii", errors="replace")
        base_tree = _python_tree(base)
        if base_tree is None or any(
            entry.file_mode != base_mode or digest_content(raw) != entry.content_digest
            or raw == base or (b"\r\n" in raw) != (b"\r\n" in base) or _python_tree(raw) != base_tree
            for entry, raw in zip(versions, planned)
        ):
            continue
        found.add(path)
    return frozenset(found)


def changed_surface_paths(changeset: ChangeSet | CommittedChangeSet) -> frozenset[str]:
    """Every path a changeset touches, a rename's old path included."""
    return frozenset(surface.path for surface in _surfaces(changeset))


def plan_completeness_refusals(
    plan: EvidencePlan, catalog: EvidenceCatalog, consumers: ConsumerMap,
    changed_paths: Iterable[str], *, product_root: Path | None = None,
    changed_tests: Iterable[str] = (),
) -> list[str]:
    """E2: what `plan` leaves out of the map's consumers of `changed_paths`.

    `changed_tests` (BL-182 WO-8-B, PL R3): changed test modules planned by their
    executing Families; each of their own gate-runnable nodes must run, or the plan
    refuses CHANGED_TEST_NOT_RUN. A tier_b node is deferred at T1/T2 as everywhere
    in E2, so a wholly tier_b module is stated, not refused.
    """
    if not consumers.available:
        return []
    changed_paths = tuple(changed_paths)
    changed_tests = tuple(sorted(set(changed_tests)))
    catalog = product_catalog(catalog)
    bindings = []
    full: list[ProviderBatch] = []
    worlds: set[str] = set()
    for batch in plan.batches:
        if batch.provider == FULL_PYTEST_PROVIDER:
            full.append(batch)
        worlds.add(WORLD_PROVIDERS.get(batch.provider, ROOT_WORLD))
        for reference in batch.members:
            declaration = catalog.declaration(reference.family_id, "member", reference.member_id)
            if declaration.world == PRODUCT:
                bindings.extend((selector, batch) for selector in declaration.product_selectors)
    excluded = {
        declaration.physical for declaration in catalog.repository_selectors
        if declaration.kind == "full_pytest_exclusion"
    }

    from .member_coverage import selector_matches_nodeid
    declarations = [
        (family.id, member, selector)
        for family in catalog.families for member in family.members if member.required
        for selector in catalog.declaration(family.id, 'member', member.id).product_selectors
    ]
    tests = {test for path in set(changed_paths) for test in _consumer_tests(consumers, path)
             if test not in consumers.unowned and catalog.world_for_candidate_path(test) == PRODUCT}
    tests |= set(changed_tests)

    def same_file(selector, test):
        base = selector.partition('::')[0]
        return base == test or test.startswith(base.rstrip('/') + '/')

    def right_world(batch, test):
        return WORLD_PROVIDERS.get(batch.provider, ROOT_WORLD) == (world_of_selector(test) or ROOT_WORLD)

    def whole(test):
        return (any('::' not in selector and same_file(selector, test) and right_world(batch, test)
                    and not any(selector_matches_nodeid(drop, test) for drop in batch.deselected_selectors)
                    for selector, batch in bindings)
                or (world_of_selector(test) is None and test not in excluded and any(
                    not any(selector_matches_nodeid(drop, test) for drop in batch.deselected_selectors)
                    for batch in full)))

    # Whole-file A coverage needs no collection. Partial selectors and every
    # B declaration need independent node/marker truth, never a label exemption.
    inspect = {test for test in tests if
               any('tier_b' in m.deselected_markers and same_file(s, test) for _, m, s in declarations)
               or (not whole(test) and any(same_file(s, test) for s, _ in bindings))
               or any(same_file(drop, test) for batch in plan.batches for drop in batch.deselected_selectors)}
    collected, collection_error = {}, None
    if inspect:
        try:
            if product_root is None or getattr(plan, 'requested_gate', None) not in tuple(GateLevel):
                raise ContractError('explicit product root and gate required')
            from .consumer_nodes import collect_consumers
            canonical = catalog.provider_context(PYTEST_PROVIDER).interpreter_identity.partition('|')[0]
            collected = collect_consumers(product_root, canonical, inspect)
        except ContractError as error:
            collection_error = str(error)

    def node_runs(node, test):
        for selector, batch in bindings:
            if not right_world(batch, test) or not selector_matches_nodeid(selector, node.nodeid):
                continue
            if any(selector_matches_nodeid(drop, node.nodeid) for drop in batch.deselected_selectors):
                continue
            if batch.provider == FULL_PYTEST_PROVIDER:
                from .execution import full_pytest_deselected
                if node.markers & full_pytest_deselected(plan.lifecycle):
                    continue
            return True
        if world_of_selector(test) is None and test not in excluded:
            from .execution import full_pytest_deselected
            return any(not node.markers & full_pytest_deselected(plan.lifecycle)
                       and not any(selector_matches_nodeid(drop, node.nodeid) for drop in batch.deselected_selectors)
                       for batch in full)
        return False

    def node_deferred(node):
        # Existing E3 exclusions name tool SELF-TEST nodes inside mixed product
        # files; require_honest_exclusions already forbids hiding product proof.
        if any(selector_matches_nodeid(selector, node.nodeid) for selector in excluded):
            return True
        if plan.requested_gate in (GateLevel.T1, GateLevel.T2) and 'tier_b' in node.markers:
            return True
        owners = [(fid, m) for fid, m, s in declarations
                  if selector_matches_nodeid(s, node.nodeid)]
        return bool(owners) and bool(node.markers & set(TRIGGER_DEPENDENT_MARKERS)) and all(
            bool(set(m.deselected_markers) & node.markers & set(TRIGGER_DEPENDENT_MARKERS))
            and not member_is_bound(m, family_triggered=fid in plan.triggered_family_ids,
                                    gate=plan.requested_gate) for fid, m in owners)

    selected = [catalog.family(family_id) for family_id in plan.family_ids
                if any(family.id == family_id for family in catalog.families)]
    refusals: list[str] = []
    for path in sorted(set(changed_paths)):
        if path not in consumers.modules and not path.endswith("/conftest.py"):
            continue
        for test in sorted(_consumer_tests(consumers, path)):
            # By path, never by projection: a test module whose Family left the
            # product view would otherwise read as a DevInfra self-test, and the
            # check would excuse the very defect it exists to find. Importers keep
            # the catalog's reading -- the comms harness's capture modules are tool
            # code that only a self-test Family bounds.
            if test in consumers.unowned or catalog.world_for_candidate_path(test) != PRODUCT:
                continue
            if test in inspect:
                if collection_error:
                    refusals.append(f"CONSUMER_CLASSIFICATION_REFUSED: {test}: {collection_error}")
                    continue
                nodes = collected[test]
                contradictory = any('tier_b' in m.deselected_markers
                    and selector_matches_nodeid(s, n.nodeid) and 'tier_b' not in n.markers
                    for _, m, s in declarations for n in nodes)
                if contradictory:
                    refusals.append(f"CONSUMER_CLASSIFICATION_CONTRADICTORY: {test}")
                    continue
                missing = [n.nodeid for n in nodes if not node_deferred(n) and not node_runs(n, test)]
                if missing:
                    refusals.append(f"CONSUMER_NOT_RUN: {test} uses {path} (missing {missing[0]})")
            elif not whole(test):
                refusals.append(f"CONSUMER_NOT_RUN: {test} uses {path}")
        owner = catalog.owner_for_path(path)
        for importer in consumers.modules.get(path, {}).get("production", ()):
            if not catalog.is_product_consumer(importer):
                continue
            if owner is not None and catalog.owner_for_path(importer) == owner:
                continue
            if (world_of_selector(importer) or ROOT_WORLD) == ROOT_WORLD and full:
                continue
            if not any(_bounds_surface(family, importer) for family in selected):
                refusals.append(f"IMPORTER_NOT_BOUNDED: {importer} imports {path}")
        for world, executed in sorted(consumers.executed.items()):
            if path in executed and world_of_selector(path) != world and world not in worlds:
                refusals.append(f"WORLD_NOT_RUN: the {world} world executes {path}")
    for test in changed_tests:
        if test in inspect:
            if collection_error:
                refusals.append(f"CHANGED_TEST_NOT_RUN: {test}: {collection_error}")
                continue
            missing = [n.nodeid for n in collected.get(test, ()) if not node_deferred(n) and not node_runs(n, test)]
            if missing:
                refusals.append(f"CHANGED_TEST_NOT_RUN: {test} (missing {missing[0]})")
        elif not whole(test):
            refusals.append(f"CHANGED_TEST_NOT_RUN: {test}")
    return refusals


def require_plan_completeness(
    plan: EvidencePlan, catalog: EvidenceCatalog, consumers: ConsumerMap,
    changed_paths: Iterable[str], *, product_root: Path | None = None,
    changed_tests: Iterable[str] = (),
) -> EvidencePlan:
    """Refuse the plan with every consumer it leaves out named (E2)."""
    refusals = plan_completeness_refusals(plan, catalog, consumers, changed_paths, product_root=product_root,
                                          changed_tests=changed_tests)
    if refusals:
        raise ContractError("PLAN_INCOMPLETE:\n  " + "\n  ".join(refusals))
    return plan


def supplemental_only_family_ids(
    catalog: EvidenceCatalog, changeset: ChangeSet | CommittedChangeSet
) -> frozenset[str]:
    """Families this changeset selects WITHOUT touching a surface they map.

    A `**/<glob>` trigger adds a Family that has something to prove about a kind
    of file; it says nothing about where that file belongs. The ownership ratchet
    is the case that matters: it triggers on every `test_*.py` in the repository,
    so without this a product candidate touching its own test module would be
    read as reaching devinfra and could never omit anything -- which is nearly
    every real candidate, and would make 6.7 dead letter.

    Selected and executed all the same. Only the question "which categories does
    this candidate reach" excludes them, because that question is about surfaces.
    """
    surfaces = _surfaces(changeset)
    supplemental = set()
    for family in catalog.families:
        matched = [
            surface for surface in surfaces
            if surface.path not in catalog.irrelevant_surfaces
            and not is_documentation(surface.path)
            and any(trigger_matches(trigger, surface.path) for trigger in family.triggers)
        ]
        if matched and not any(
            _bounds_surface(family, surface.path) for surface in matched
        ):
            supplemental.add(family.id)
    return frozenset(supplemental)


def omissible_family_ids(
    catalog: EvidenceCatalog, reached_family_ids: "frozenset[str] | set[str] | tuple[str, ...]"
) -> tuple[str, ...]:
    """The Families `master.md` 6.7 permits a candidate to omit. Fail-closed.

    6.7 lets T3 drop devinfra-only supplemental evidence when the candidate
    reaches neither devinfra nor a cross-category dependency. Three conditions,
    all necessary, and every one of them a refusal rather than a permission:

    1. **The candidate reaches product only.** Measured from what the change
       actually selected, not from the paths: a path that triggers no Family
       broadens to GLOBAL and selects all of them, so an unmapped or shared
       surface puts devinfra back in the reached set and no omission survives.
       There is deliberately no path-to-category map -- categories live on
       Families, and a surface no Family claims is exactly the surface whose
       category is unknown.
    2. **The Family is `devinfra` and its observation scope is `BOUNDED`.**
       The declaration is refutable by `tests/test_evidence_category.py`,
       never granted by it. An oracle that observes the whole repository is
       not devinfra-only, regardless of its imports.
    3. **Full pytest can narrow every required selector.** Plain pytest
       members qualify. An elevated duplicate of an ordinary selector also
       qualifies: a product-only reach does not select this devinfra Family or
       its elevated batch, and deselecting the shared selector removes the
       remaining ordinary execution. Unpaired elevated and other providers
       remain ineligible. Selector overlap with retained evidence is checked
       independently below; no privilege evidence is substituted or transferred.
    """
    reached = {
        catalog.family(family_id).evidence_category for family_id in reached_family_ids
    }
    # Fail closed on an EMPTY reach as firmly as on a devinfra one. A candidate
    # that reaches no Family has not been shown to be product-only -- it has been
    # shown to be unclassified, which 6.7 treats as `cross`. Measured the hard
    # way: while `.txt` counted as documentation, a drill candidate consisting of
    # one `.txt` file skipped every surface, reached nothing, and was read as
    # product-only.
    if not reached or reached - {EvidenceCategory.PRODUCT}:
        return ()
    return eligible_for_omission(catalog)


def eligible_for_omission(catalog: EvidenceCatalog) -> tuple[str, ...]:
    """Closure and selector-narrowing checks, independent of any candidate.

    Split out for `validate_integration_plan`: the validator holds a plan, not a
    changeset, so it cannot recompute what the candidate reached -- but it can
    and must recompute whether each Family the plan claims to have omitted was
    ever eligible to be. Without that, a forged plan could omit anything and the
    policy batch would still validate.
    """
    catalog=product_catalog(catalog)
    candidates = {
        family.id for family in catalog.families
        if family.evidence_category is EvidenceCategory.DEVINFRA
        and family.observation_scope is ObservationScope.BOUNDED
        and _full_pytest_can_narrow(family)
    }
    return _narrowable(catalog, candidates)


def _full_pytest_can_narrow(family: EvidenceFamily) -> bool:
    """Allow an unreached elevated duplicate only when its ordinary selector leaves too."""
    required = tuple(member for member in family.members if member.required)
    # Supplemental matches are excluded from product reach but still execute.
    # A paired elevated member therefore needs surface-bound triggers; otherwise
    # its separate batch could remain after Full pytest deselects the selector.
    if any(member.provider != PYTEST_PROVIDER for member in required) and any(
        trigger.startswith("**/") for trigger in family.triggers
    ):
        return False
    ordinary = {
        member.id.partition(":")[2] for member in required
        if member.provider == PYTEST_PROVIDER
    }
    return all(
        member.provider == PYTEST_PROVIDER
        or (
            member.provider == ELEVATED_PYTEST_PROVIDER
            and member.id.partition(":")[2] in ordinary
        )
        for member in required
    )


def _selectors(catalog: EvidenceCatalog, family_ids: "set[str]") -> dict[str, set[str]]:
    return {
        family_id: {
            ('devinfra/' if catalog.declaration(family_id,'member',member.id).world!=PRODUCT else '')+selector
            for member in catalog.family(family_id).members if member.required
            for selector in catalog.declaration(family_id,'member',member.id).product_selectors
        } for family_id in family_ids
    }



def _overlaps(one: str, other: str) -> bool:
    """Whether two pytest selectors can pick up the same node.

    `--deselect` matches by node-id prefix, so a file selector swallows every
    node selector inside that file. Symmetric on purpose: it does not matter
    which side is broader, only that deselecting one would remove the other.
    """
    return (
        one == other
        or one.startswith(other + "::") or other.startswith(one + "::")
        or one.startswith(other + "/") or other.startswith(one + "/")
    )


def _narrowable(catalog: EvidenceCatalog, candidates: "set[str]") -> tuple[str, ...]:
    """The candidates whose omission can actually be executed, by fixed point.

    6.7 allows an omission only if the invocation narrows correspondingly, and
    the narrowing is `--deselect` over the omitted members' selectors. A selector
    matches by prefix, so deselecting a Family that names a whole file also
    removes any node inside that file which a RETAINED Family still binds --
    leaving that Family claimed and unexecuted. Measured on this catalog before
    the rule existed: omitting `dev.lifecycle_drill_surface` deleted nine nodes
    of `test_lifecycle_drills.py` belonging to `dev.master_guard_hooks` and
    `dev.dependency_surface_preflight`, both `cross` and both retained.
    Unnarrowable therefore means no omission, per 6.7, and the Family stays.

    A fixed point rather than one pass because dropping a Family moves it into
    the retained set, which can make a second Family unnarrowable in turn.
    """
    omitted = set(candidates)
    while True:
        retained = {
            selector
            for family_id, selectors in _selectors(
                catalog, {family.id for family in catalog.families} - omitted
            ).items()
            for selector in selectors
        }
        blocked = {
            family_id
            for family_id, selectors in _selectors(catalog, omitted).items()
            if any(
                _overlaps(selector, other)
                for selector in selectors for other in retained
            )
        }
        if not blocked:
            return tuple(sorted(omitted))
        omitted -= blocked


def _batch_id(
    provider: str,
    references: tuple[MemberRef, ...],
    context: object,
    deselected: tuple[str, ...] = (),
) -> str:
    # BL-138 AP-10 WO-B. The narrowing enters the identity only when there IS
    # one. A batch that deselects nothing is the batch that existed before this
    # WO, and giving it a new id would move every batch id in the catalog for a
    # field it does not use. When a narrowing exists it is identity-bearing: two
    # batches binding the same members but running different amounts of evidence
    # are not the same batch, and a receipt must not be reusable across them.
    payload = {
        "context": context.to_dict(),
        "members": [reference.to_dict() for reference in references],
        "provider": provider,
    }
    if deselected:
        payload["deselected"] = list(deselected)
    identity = digest_payload("provider-batch-selection-v1", payload)
    return f"batch:{identity.partition(':')[2][:20]}"


def _batches(
    catalog: EvidenceCatalog,
    family_ids: set[str],
    triggered_family_ids: set[str],
    *,
    full_pytest_substitution: bool,
    gate: GateLevel = GateLevel.T1,
) -> tuple[ProviderBatch, ...]:
    grouped: dict[tuple[str, bytes], list[MemberRef]] = {}
    contexts: dict[tuple[str, bytes], object] = {}
    for family_id in sorted(family_ids):
        family = catalog.family(family_id)
        triggered = family_id in triggered_family_ids
        for member in sorted(family.members, key=lambda item: item.id):
            # D26. A Family the GLOBAL fallback swept in was not pointed at by
            # anything; its marker-exempt evidence is therefore not claimed by
            # this plan at all -- not executed and not attested. Skipping it here
            # is what makes the claim and the execution the same set. Every other
            # member is bound exactly as before.
            if not member_is_bound(member, family_triggered=triggered, gate=gate):
                continue
            # D24. Substitution is a superset argument: the full run is allowed
            # to stand in for a member because it executes that member too. A
            # member whose marker the full run deselects breaks that argument --
            # the superset no longer contains it -- so it is exempted and stays
            # an ordinary pytest batch that really runs it. Never silently folded
            # in: the difference between GLOBAL costing one full run and GLOBAL
            # costing one full run plus a small standard batch is the difference
            # between attesting and pretending.
            substitutable = (
                member.provider == PYTEST_PROVIDER
                and not (set(member.deselected_markers) & (
                    {"live"} if gate is GateLevel.T3 else {"live", "process", "tier_b"}
                ))
                and catalog.declaration(family.id,"member",member.id).world == PRODUCT
            )
            provider = (
                FULL_PYTEST_PROVIDER
                if full_pytest_substitution and substitutable
                else member.provider
            )
            context = catalog.provider_context(provider)
            context_key = digest_payload("execution-context-v1", context.to_dict()).encode("ascii")
            key = (provider, context_key, catalog.declaration(family.id,"member",member.id).world)
            grouped.setdefault(key, []).append(MemberRef(family.id, member.id))
            contexts[key] = context

    batches = []
    for key in sorted(grouped):
        provider = key[0]
        references = tuple(sorted(
            set(grouped[key]), key=lambda item: (item.family_id, item.member_id)
        ))
        context = contexts[key]
        batches.append(ProviderBatch(
            schema_version=1,
            id=_batch_id(provider, references, context),
            provider=provider,
            members=references,
            required_context=context,
        ))
    return tuple(sorted(batches, key=lambda item: item.id))


#: The Families that answer a moved dependency-check CLI tool or a pyproject
#: edit confined to periodic-check tool configuration (design §5.3 rule 4).
PERIODIC_CHECK_FAMILIES: tuple[str, ...] = ("dev.dependency_surface_preflight",)


def plan_worktree(
    root: Path, catalog: EvidenceCatalog, *, base_ref: str = "master",
    notes: list[str] | None = None,
) -> EvidencePlan:
    """The development planning entry point for a live worktree (PL R1, WO-4-D).

    Snapshot, world dependency deltas, plan -- so no development caller can
    forget the deltas and silently plan a lock move GLOBAL, or narrower than its
    packages resolve. Deltas that cannot be computed are passed as None (F-A).
    """
    from .source import collect_development_changeset
    from .worlds import production_dependency_deltas

    changeset = collect_development_changeset(root, catalog.digest, base_ref=base_ref)
    return plan_development(
        changeset, catalog, lock_deltas=production_dependency_deltas(root),
        consumer_delta=production_consumer_map_delta(root), product_root=root, notes=notes,
    )


def plan_committed_range(
    root: Path, catalog: EvidenceCatalog, *, base: str, tip: str,
    notes: list[str] | None = None,
) -> EvidencePlan:
    """BL-182 OD5: plan committed work B -> T straight from git (R1, R6).

    The tree is clean and HEAD is `tip`, so the worktree bytes the dependency
    and consumer-map deltas read are the tip's; their base is the range base,
    never HEAD. The range is collected again after the deltas, so a tree that
    moved while they were read refuses instead of planning a mixture.
    """
    from .source import collect_committed_changeset, committed_source_identity
    from .worlds import production_dependency_deltas

    changeset = collect_committed_changeset(root, catalog.digest, base=base, tip=tip)
    lock_deltas = production_dependency_deltas(root, base=changeset.base_commit)
    consumer_delta = production_consumer_map_delta(root, base=changeset.base_commit)
    if committed_source_identity(root, catalog.digest, base=base, tip=tip) != changeset.development_identity:
        raise ContractError("COMMITTED_RANGE_MOVED: the range changed while it was planned")
    return plan_development(
        changeset, catalog, lock_deltas=lock_deltas,
        consumer_delta=consumer_delta, product_root=root, notes=notes,
    )


def package_surface(dependency_file: str, package: str) -> str:
    """The surface a moved package is reported on: `uv.lock#pydantic`."""
    return f"{dependency_file}#{package}"


def domain_family_ids(catalog: EvidenceCatalog, category: EvidenceCategory) -> frozenset[str]:
    """domain-GLOBAL(D): every Family whose evidence domain is D (PL R4)."""
    return frozenset(
        family.id for family in catalog.families if family.evidence_category is category
    )


def plan_development(
    changeset: ChangeSet | CommittedChangeSet,
    catalog: EvidenceCatalog,
    *,
    lock_deltas: DependencyDeltas | None = None,
    consumers: ConsumerMap | None = None,
    product_root: Path | None = None,
    consumer_delta: ConsumerMapDelta | None = None,
    notes: list[str] | None = None,
) -> EvidencePlan:
    """Plan T1/T2 using development marker policy.

    `notes` (BL-206 AP-B5, PL E38): a list the caller passes to receive the AC16
    line, with the failed clauses decided from the very inputs this plan was made
    from -- change set, deltas, consumer map -- so no batch recomputes them. Never
    a plan field; isolated like B5-06, so it never changes or stops the plan.

    B5-08: the selection receives exactly the caller's arguments either way. The
    map for the note is read after the plan exists, inside the isolated
    computation -- the same cached `committed_consumer_map` the selection read
    when it was given none -- so a failure to load it is the bounded note line.
    The clauses are decided at the plan's binding gate (`lifecycle_binding_gate`), the
    gate the selection decided them at.
    """
    plan = _plan_architecture(
        changeset, catalog, lock_deltas=lock_deltas, consumers=consumers,
        product_root=product_root, consumer_delta=consumer_delta,
    )
    if notes is not None:
        def world_notes() -> tuple[str, ...]:
            noted = committed_consumer_map(product_root) if consumers is None else consumers
            gate = lifecycle_binding_gate(plan.lifecycle)
            return world_dependency_plan_notes(plan, {
                world: world_confinement(catalog, noted, changeset, lock_deltas, world, gate=gate)
                for world in WORLD_ROOTS
            })

        notes.extend(world_dependency_notes_isolated(world_notes))
    return plan


def lifecycle_binding_gate(lifecycle: PlanLifecycle) -> GateLevel:
    """The gate a plan of `lifecycle` binds member evidence at: T3 for an
    integration plan, T1 for every development plan, whatever gate it requests."""
    return GateLevel.T3 if lifecycle is PlanLifecycle.INTEGRATION else GateLevel.T1


def _bind_selection(selection: _Selection) -> EvidencePlan:
    # The existing factory must still measure the verified selected export.
    # No tool identity can be supplied through the selection arguments.
    if type(selection) is not _Selection:
        raise ContractError("binding requires an internal selection")
    return EvidencePlan.create(**_Selection._arguments(selection))


def _plan_architecture(
    changeset: ChangeSet | CommittedChangeSet,
    catalog: EvidenceCatalog,
    *,
    lock_deltas: DependencyDeltas | None = None,
    consumers: ConsumerMap | None = None,
    product_root: Path | None = None,
    consumer_delta: ConsumerMapDelta | None = None,
    lifecycle: PlanLifecycle = PlanLifecycle.DEVELOPMENT,
) -> EvidencePlan:
    return _bind_selection(_select_architecture(
        changeset, catalog, lock_deltas=lock_deltas, consumers=consumers,
        product_root=product_root, consumer_delta=consumer_delta, lifecycle=lifecycle,
    ))


def _select_architecture(
    changeset: ChangeSet | CommittedChangeSet,
    catalog: EvidenceCatalog,
    *,
    lock_deltas: DependencyDeltas | None = None,
    consumers: ConsumerMap | None = None,
    product_root: Path | None = None,
    consumer_delta: ConsumerMapDelta | None = None,
    lifecycle: PlanLifecycle = PlanLifecycle.DEVELOPMENT,
) -> _Selection:
    """Select architecture evidence using the destination lifecycle's policy.

    `lock_deltas` (BL-147 AP-4 WO-4-C): what moved in the world dependency files
    (`worlds.dependency_deltas`). A world lock in the change set without it plans
    GLOBAL; with it, every moved package resolves to the Families of its
    importers in that world (design §5.3, PL R4). `consumers`: the consumer map;
    None reads the committed `catalog_consumers.json` under explicit `product_root`; no root fails closed. `consumer_delta`
    (BL-160 AP-3, F160-01): what moved in that map; a tests-only diff plans its
    parity Family instead of CATALOG_CHANGE, and None keeps CATALOG_CHANGE.
    """
    if not isinstance(changeset, (ChangeSet, CommittedChangeSet)):
        raise ContractError("planner requires a ChangeSet or a CommittedChangeSet")
    if not isinstance(lifecycle, PlanLifecycle):
        raise ContractError("architecture planning requires a PlanLifecycle")
    binding_gate = lifecycle_binding_gate(lifecycle)
    if not isinstance(catalog, EvidenceCatalog):
        raise ContractError("planner requires a validated EvidenceCatalog")
    if changeset.catalog_digest != catalog.digest:
        raise ContractError("ChangeSet catalog_digest does not match planning catalog content")
    if lock_deltas is not None and not isinstance(lock_deltas, DependencyDeltas):
        raise ContractError("planner lock_deltas must be DependencyDeltas")
    consumers = committed_consumer_map(product_root) if consumers is None else consumers
    if not isinstance(consumers, ConsumerMap):
        raise ContractError("planner consumers must be a ConsumerMap")
    if consumer_delta is not None and not isinstance(consumer_delta, ConsumerMapDelta):
        raise ContractError("planner consumer_delta must be a ConsumerMapDelta")

    catalog = product_catalog(catalog)
    selected: set[str] = set()
    affected_owners: set[str] = set()
    reasons: set[PlanReason] = set()
    global_fallback = False
    # A surface whose primary INCOMPLETE_EDGE was resolved by its own Families
    # plus its consumer closure (bounded), or by a whole evidence domain.
    incomplete_resolved = False

    surfaces = _surfaces(changeset)
    # F178-03 (PL: documentation changes trigger no test runs). Development only:
    # a T3 candidate keeps every changed path, so acceptance never narrows on it.
    if lifecycle is PlanLifecycle.DEVELOPMENT:
        commentary = comment_only_paths(changeset, product_root)
        surfaces = tuple(surface for surface in surfaces if surface.path not in commentary)
    # Provenance is measured against the raw changed paths, deliberately outside
    # the selection loop below: that loop short-circuits on globally-broadening
    # surfaces before it ever looks at a trigger, and a path that broadens the
    # gate can still be the very path a Family names. `os_organism/E3/quality/
    # execution.py` is exactly that -- SHARED_GLOBAL_SURFACE and a trigger of
    # dev.gate_evidence_verified.
    triggered: set[str] = {
        family.id
        for family in catalog.families
        for surface in surfaces
        if surface.path not in catalog.irrelevant_surfaces
        and not is_documentation(surface.path)
        and any(trigger_matches(trigger, surface.path) for trigger in family.triggers)
    }

    changed_paths = frozenset(surface.path for surface in surfaces)
    secondary: set[PlanReason] = set()

    def evaluate(
        surface: _Surface,
    ) -> tuple[list[_Candidate], list[EvidenceFamily], frozenset[str]]:
        """Every reason `surface` earns, the Families it maps, and its consumer closure.

        R2: every rule adds the reasons it finds to `candidates` and the
        Families it would select to `selections`; nothing decides until
        `resolve_primary` has seen them all.
        """
        path = surface.path
        test_only_map = _test_only_map_families(catalog, path, consumer_delta, changed_paths)
        if test_only_map is not None:
            # F160-01: only test modules' own edges moved, and every one of those
            # test modules is in this change set -- no closure moved.
            return [], test_only_map, frozenset()
        special = list(_special_global_reasons(path))
        dependency = world_of_dependency_file(path)
        if dependency is not None and dependency[1] == "lock" and lock_deltas is None:
            # F-A (PL R4). A lock move with no package resolution is a move of
            # an unknown package set: it may never plan fewer Families than the
            # resolution would, so until the resolution is in the plan it is GLOBAL.
            special.append(ReasonCode.UNMAPPED_CHANGED_PATH)
        if (
            dependency is not None and dependency[1] == "pyproject" and lock_deltas is not None
            and not lock_deltas.changed_sections(path)
            - PYPROJECT_DEPENDENCY_SECTIONS - PYPROJECT_TOOL_CHECK_SECTIONS
        ):
            # Design §1 #4b, section-aware: only package requirements and
            # periodic-check tool configuration moved. Packages resolve below;
            # tool configuration is its triggers' (`dev.dependency_surface_
            # preflight`). `[tool.pytest*]`, `[build-system]`, any other or
            # unknown section keeps GLOBAL_TEST_INFRA_CHANGE.
            special = [code for code in special if code is not ReasonCode.GLOBAL_TEST_INFRA_CHANGE]
        special = sorted(set(special), key=_REASON_RANK.__getitem__)
        candidates = [_Candidate(code) for code in special]
        selections: list[EvidenceFamily] = []
        # BL-182 WO-8-B (PL R1/R2): a changed executable test module is planned by
        # the Families that execute it, at T1 and without reading their edges.
        executing = None if special or surface.kind is ChangeKind.DELETED else (
            executable_test_families(catalog, consumers, path))
        closure = None if special else consumer_closure(catalog, consumers, path)
        usable = closure is not None and closure.hole is None

        if not special and quality_surface_class(path) == QUALITY_BOUNDED:
            found, selections = _quality_bounded(catalog, surface, triggered, binding_gate)
            candidates.extend(found)
        else:
            matching = tuple(
                family for family in catalog.families
                if any(trigger_matches(trigger, path) for trigger in family.triggers)
            )
            # BL-138 AP-10 WO-B. A `**/<glob>` trigger says "this Family has
            # something to prove about any file named like that", NOT "this Family
            # maps this path". The distinction is load-bearing: without it the
            # ownership ratchet, whose trigger matches every `test_*.py` in the
            # repository, would answer the mapping question for all of them and
            # DISPLACE the owner's evidence. Measured before the split existed:
            # `os_organism/M2/tests/test_profiles.py` planned `['dev.ownership_ratchet']`
            # alone, having silently dropped the M2 containment it used to get.
            #
            # Supplemental Families are therefore selected on their own merits and
            # then stood down: the surface carries on to its real owner exactly as if
            # they had not matched.
            supplemental = tuple(
                family for family in matching if not _bounds_surface(family, path)
            )
            bounding = tuple(family for family in matching if family not in supplemental)

            def _account(family: EvidenceFamily) -> _Candidate | None:
                """None when the Family's edge bounds the surface; else why not."""
                if family.edge_quality in (EdgeQuality.EXPLICIT, EdgeQuality.DERIVABLE_COMPLETE):
                    return None
                if family.owner == "Shared" or family.fallback == "GLOBAL":
                    # WO-4-C (design §3.2, PL R1). The fallback stood in for the
                    # surface's consumers; the map now names them. A hole, an
                    # absent row or an unavailable map keeps the old answer.
                    if usable and family.owner != "Shared":
                        return _Candidate(ReasonCode.INCOMPLETE_EDGE, bounded=True)
                    return _Candidate(ReasonCode.SHARED_GLOBAL_SURFACE)
                boundary = catalog.boundary(family.owner)
                if boundary is None:
                    return _Candidate(ReasonCode.UNKNOWN_SEMANTIC_OWNER)
                if boundary.complete:
                    return _Candidate(ReasonCode.INCOMPLETE_EDGE, family.owner)
                # PL R4: an incomplete path whose domain a Family declares widens
                # to that domain, not to every domain.
                return _Candidate(
                    ReasonCode.INCOMPLETE_EDGE, domain=family.evidence_category,
                )

            for family in supplemental:
                found = _account(family)
                if found is None:
                    selections.append(family)
                else:
                    candidates.append(found)
                    if found.bounded:
                        selections.append(family)

            if executing is not None:
                # Their members run every node of it the gate runs (R3 checks
                # exactly that). A Family whose trigger names the module still
                # joins (the two declared extras, PL R4); kind-of-file Families
                # stood down above as supplements. No reason: the path asks for
                # nothing above T1, and any other path keeps its own (R2).
                triggered.update(executing)
                selections.extend(family for family in catalog.families
                                  if family.id in executing or family in bounding)
                return candidates, selections, (
                    frozenset() if closure is None else closure.families if usable else closure.reach)

            owner = catalog.owner_for_path(path)
            owner_boundary = catalog.boundary(owner) if owner is not None else None
            owner_complete = owner_boundary is not None and owner_boundary.complete
            # Design §1 #9: a structural file introduced under a complete owner
            # is contained by it -- unless the structural component is the
            # owner's own prefix (`os_organism/EC/contracts/`): a new contract there
            # is consumed outside the owner, which is what completeness does not
            # promise, so it keeps STRUCTURAL_EXPANSION.
            contains_structural = owner_complete and not any(
                path.startswith(prefix) and _structural(prefix.rstrip("/"))
                for prefix in owner_boundary.path_prefixes
            )
            if bounding:
                introduced_complete = any(
                    family.edge_quality in (EdgeQuality.EXPLICIT, EdgeQuality.DERIVABLE_COMPLETE)
                    and any(_exact_trigger(trigger, path) for trigger in family.triggers)
                    for family in bounding
                )
                structural = (
                    surface.introduced and _structural(path) and not introduced_complete
                )
                if structural and contains_structural:
                    # Design §1 #9. A structural file introduced under a complete
                    # owner is contained by that owner: completeness is the
                    # promise that nothing under its prefix is unowned, and a new
                    # file has no committed importers to miss.
                    candidates.append(_Candidate(ReasonCode.INCOMPLETE_EDGE, owner))
                    structural = False
                elif structural:
                    candidates.append(_Candidate(ReasonCode.STRUCTURAL_EXPANSION))
                for family in bounding:
                    found = _account(family)
                    if found is not None:
                        candidates.append(found)
                        if found.bounded:
                            selections.append(family)
                    elif not structural:
                        # A structural expansion sweeps; its bounding Families
                        # still report why they could not bound, never select.
                        selections.append(family)
            else:
                if surface.introduced and _structural(path):
                    candidates.append(
                        _Candidate(ReasonCode.INCOMPLETE_EDGE, owner) if contains_structural
                        else _Candidate(ReasonCode.STRUCTURAL_EXPANSION)
                    )
                if owner_complete:
                    candidates.append(_Candidate(ReasonCode.INCOMPLETE_EDGE, owner))
                elif usable and closure.consumed:
                    # Design §2 rule 2: no Family names the file, but every
                    # consumer of it is run by one -- the closure IS its evidence.
                    candidates.append(_Candidate(ReasonCode.INCOMPLETE_EDGE, bounded=True))
                elif owner is not None:
                    candidates.append(_Candidate(ReasonCode.INCOMPLETE_EDGE, owner))
                else:
                    candidates.append(_Candidate(ReasonCode.UNMAPPED_CHANGED_PATH))

        if special:
            # A path-declared GLOBAL surface selects nothing on its own account;
            # its trigger matches above only report, as secondaries.
            selections = []
        if closure is None:
            return candidates, selections, frozenset()
        return candidates, selections, closure.families if usable else closure.reach

    def account(
        label: str,
        candidates: list[_Candidate],
        selections: list[EvidenceFamily],
        closure: frozenset[str],
    ) -> None:
        nonlocal global_fallback, incomplete_resolved
        for family in selections:
            deferred_b = binding_gate is not GateLevel.T3 and any(
                member.required for member in family.members
            ) and all("tier_b" in member.deselected_markers
                      for member in family.members if member.required)
            if not deferred_b and not _optional_diagnostic_only(family) and not any(
                member_is_bound(member, family_triggered=True, gate=binding_gate)
                for member in family.members
            ):
                raise ContractError(f"mapping {label!r} selects zero executable members in {family.id!r}")
            selected.add(family.id)
        # PL R1: the consumer closure applies to EVERY surface. Its Families were
        # pointed at by this change -- a consumer of a changed file -- so they
        # count as triggered and their marker-exempt evidence is claimed.
        selected.update(closure)
        triggered.update(closure)
        if not candidates:
            return
        primary, others = resolve_primary(candidate.code for candidate in candidates)
        reasons.add(PlanReason(primary, label))
        secondary.update(PlanReason(code, label) for code in others)
        # Only the primary acts. The table guarantees a losing code never
        # outranks GLOBAL, so this is the shape the union of effects had.
        for candidate in candidates:
            if candidate.code is not primary:
                continue
            if candidate.bounded:
                incomplete_resolved = True
            elif candidate.domain is not None:
                incomplete_resolved = True
                domain = domain_family_ids(catalog, candidate.domain)
                selected.update(domain)
            elif candidate.owner is None:
                global_fallback = True
            else:
                affected_owners.add(candidate.owner)

    confinement: dict[str, bool] = {}

    def confined(world: str) -> bool:
        """AC16: decided once per plan and world; DEVELOPMENT plans only (MUST 3)."""
        if world == ROOT_WORLD or lifecycle is not PlanLifecycle.DEVELOPMENT:
            return False
        if world not in confinement:
            confinement[world] = not world_confinement(
                catalog, consumers, changeset, lock_deltas, world, gate=binding_gate,
            )
        return confinement[world]

    def confined_family_ids(world: str) -> frozenset[str]:
        return world_family_ids(catalog, world) | WORLD_CONTRACT_FAMILIES[world]

    def resolve_package(dependency_file: str, world: str, package: str) -> None:
        """Design §5.3 as ruled (PL R4); first match wins, fail-closed."""
        label = package_surface(dependency_file, package)
        # Rule 1. The runner itself, or anything that plugs into it, changes what
        # every test means.
        if package == "pytest" or package in consumers.plugins.get(world, frozenset()):
            if confined(world):
                # AC16: a plugin of another world, proven confined to it.
                account(label, [_Candidate(ReasonCode.INCOMPLETE_EDGE, bounded=True)], [],
                        confined_family_ids(world))
                return
            account(label, [_Candidate(ReasonCode.GLOBAL_TEST_INFRA_CHANGE)], [], frozenset())
            return
        imported = consumers.distributions.get(world, {}) if consumers.available else {}
        importers = imported.get(package)
        if importers and world==ROOT_WORLD and hasattr(catalog,"source"):
            importers=tuple(path for path in importers if catalog.is_product_consumer(path))
        if not importers and world_of_dependency_file(dependency_file)[1] == "lock":
            # PL R2 (WO-4-D). A package nothing imports resolves through its DIRECT
            # dependents that moved in the same lock diff -- `pydantic-core` with
            # `pydantic` -- and only when every such parent is itself imported.
            # No moved parent, or one nothing imports: rule 5, GLOBAL.
            parents = lock_deltas.moved_parents(dependency_file, package)
            if parents and all(imported.get(parent) for parent in parents):
                importers = tuple(sorted({f for parent in parents for f in imported[parent]}))
        if importers:
            # Rule 2. The files that import it, planned as if modified.
            candidates = [_Candidate(ReasonCode.INCOMPLETE_EDGE, bounded=True)]
            if world == ROOT_WORLD:
                selections: list[EvidenceFamily] = []
                closure: set[str] = set()
                for importer in importers:
                    triggered.update(
                        family.id for family in catalog.families
                        if any(trigger_matches(trigger, importer) for trigger in family.triggers)
                    )
                    found, chosen, extra = evaluate(_Surface(importer, ChangeKind.MODIFIED, False))
                    candidates.extend(found)
                    selections.extend(chosen)
                    closure |= extra
                account(label, candidates, selections, frozenset(closure))
            else:
                # Another world's venv moved: only that world's Families run in it.
                account(label, candidates, [], world_family_ids(catalog, world))
            return
        if package in DEPENDENCY_CLI_TOOLS and any(f.id in PERIODIC_CHECK_FAMILIES for f in catalog.families):
            # Rule 4. A declared tool nothing imports: its periodic checks.
            account(
                label, [_Candidate(ReasonCode.INCOMPLETE_EDGE, bounded=True)], [],
                frozenset(f for f in PERIODIC_CHECK_FAMILIES if any(item.id==f for item in catalog.families)),
            )
            return
        # Rule 5, and PL R4: transitive-only, unimported or unresolvable.
        if confined(world):
            # AC16: in another world, proven confined to it, the world's evidence.
            account(label, [_Candidate(ReasonCode.INCOMPLETE_EDGE, bounded=True)], [],
                    confined_family_ids(world))
            return
        account(label, [_Candidate(ReasonCode.UNMAPPED_CHANGED_PATH)], [], frozenset())

    for surface in surfaces:
        # Pre-emptive classifications. Each is a proof about the surface, not a
        # reason to broaden, so none of them enters the precedence competition:
        # documentation, a declared irrelevance, a conftest whose affected pytest
        # set is derived, and a conftest whose directory a complete owner holds
        # entirely. The last one is what GLOBAL_TEST_INFRA_CHANGE means by its
        # absence -- "a conftest not proven contained" -- which is why it is
        # decided before that code is. Documentation is decided first, before any
        # Family, owner or UNMAPPED rule (PL ruling 2).
        if is_documentation(surface.path):
            continue
        if surface.path in catalog.irrelevant_surfaces:
            continue

        old_name = surface.path.rsplit("/", 1)[-1]
        if surface.renamed_to is not None and old_name.startswith("test_") and old_name.endswith(".py") and (
            executable_test_families(catalog, consumers, surface.renamed_to) is not None
        ):
            # PL R1: a test module's rename is planned like its new path, which is a
            # surface of its own; an unpaired delete keeps the rules below (the owner
            # sweep). A production module renamed anywhere keeps its own rules (R2).
            continue

        if surface.path.endswith("/conftest.py"):
            # A kind-of-file Family (`**/<glob>`) still has something to prove
            # about a conftest the rules below contain: PL R3's consumer-map
            # parity runs on every `.py` change, these included.
            kind_of_file = {
                family.id for family in catalog.families
                if not _bounds_surface(family, surface.path)
                and any(trigger_matches(t, surface.path) for t in family.triggers)
            }
            scoped = _scoped_conftest(catalog, surface.path)
            if scoped is not None:
                selected.update(scoped | kind_of_file)
                triggered.update(scoped | kind_of_file)
                continue
            contained = _contained_conftest_owner(catalog, surface.path)
            if contained is not None:
                affected_owners.add(contained)
                selected.update(kind_of_file)
                reasons.add(PlanReason(ReasonCode.INCOMPLETE_EDGE, surface.path))
                continue

        account(surface.path, *evaluate(surface))

        dependency = world_of_dependency_file(surface.path)
        if dependency is not None and lock_deltas is not None:
            for package in sorted(lock_deltas.moved(surface.path)):
                resolve_package(surface.path, dependency[0], package)

    if not global_fallback and affected_owners:
        for owner in sorted(affected_owners):
            boundary = catalog.boundary(owner)
            if boundary is None or not boundary.complete:
                global_fallback = True
                break

    # The conservative sweep, evaluated once the reasons are known: if the catalog
    # moved, no trigger is trustworthy enough to skip on, so every Family carrying
    # marker-exempt evidence counts as TRIGGERED and its matrix runs.
    if any(reason.code in _SWEEP_FORCING_REASONS for reason in reasons):
        triggered |= {
            family.id for family in catalog.families
            if any(member.required and set(member.deselected_markers) & set(TRIGGER_DEPENDENT_MARKERS)
                   for member in family.members)
        }

    if global_fallback:
        selected = {family.id for family in catalog.families}
        level = GateLevel.T2
    elif affected_owners:
        for owner in sorted(affected_owners):
            boundary = catalog.boundary(owner)
            if boundary is None or not boundary.complete:
                raise ContractError(f"known owner {owner!r} has no complete containment boundary")
            if not any(
                member_is_bound(member, family_triggered=family_id in triggered, gate=binding_gate)
                for family_id in boundary.blocking_family_ids
                for member in catalog.family(family_id).members
            ):
                raise ContractError(f"owner mapping {owner!r} selects zero executable members")
            selected.update(boundary.blocking_family_ids)
            selected.update(boundary.peer_family_ids)
            # The owner's residual Family runs every test under its folder, so a
            # test no Family names yet is still executed.
            selected.update(residual_family_ids(catalog, owner))
        level = GateLevel.T2
    elif incomplete_resolved:
        level = GateLevel.T2
    else:
        level = GateLevel.T1

    triggered &= selected
    if lifecycle is PlanLifecycle.INTEGRATION:
        level = GateLevel.T3

    def select(selected: set[str], triggered: set[str]) -> _Selection:
        batches = _batches(catalog, selected, triggered, full_pytest_substitution=global_fallback, gate=level)
        if not batches and not (
            level in (GateLevel.T1, GateLevel.T3) and selected
            and all(_optional_diagnostic_only(catalog.family(family_id)) for family_id in selected)
        ) and any(
            surface.path not in catalog.irrelevant_surfaces
            and not is_documentation(surface.path)
            for surface in surfaces
        ):
            raise ContractError("non-documentation mapping selects zero executable members")
        return _Selection(
            requested_gate=level,
            lifecycle=lifecycle,
            source_identity=changeset.development_identity,
            catalog_digest=catalog.digest,
            family_ids=tuple(sorted(selected)),
            triggered_family_ids=tuple(sorted(triggered)),
            reasons=tuple(sorted(reasons, key=lambda item: item.sort_key())),
            batches=batches,
            secondary_reasons=tuple(sorted(secondary, key=lambda item: item.sort_key())),
            lock_deltas=() if lock_deltas is None else lock_deltas.describe(changed_paths),
        )

    selection = select(selected, triggered)
    changed_tests = changed_executable_tests(
        catalog, consumers, (surface.path for surface in surfaces if surface.kind is not ChangeKind.DELETED))
    if changed_tests:
        # PL R7 (WO-8-B): a changed test module whose executing Families leave some of
        # its own nodes unrun -- an untagged node beside tagged ones -- expands to its
        # owner's residual, once; never a silently narrower plan. Still incomplete, or
        # any other refusal: E2 below refuses as it always did.
        refusals = plan_completeness_refusals(selection, catalog, consumers, changed_paths,
                                              product_root=product_root, changed_tests=changed_tests)
        short = {test for test in changed_tests
                 if f"CHANGED_TEST_NOT_RUN: {test}" in refusals
                 or any(r.startswith(f"CHANGED_TEST_NOT_RUN: {test} (missing ") for r in refusals)}
        residuals = {family_id for test in short
                     for family_id in residual_family_ids(catalog, catalog.owner_for_path(test) or "")}
        if not refusals:
            return selection
        if len(short) == len(refusals) and residuals - selected:
            selection = select(selected | residuals, triggered)
    # E2 at plan time, not at acceptance: an incomplete plan is refused before a
    # single batch spends time, and every entry point (T1/T2 here, T3 through
    # `plan_integration`) passes this one check.
    return require_plan_completeness(selection, catalog, consumers, changed_paths, product_root=product_root,
                                     changed_tests=changed_tests)
