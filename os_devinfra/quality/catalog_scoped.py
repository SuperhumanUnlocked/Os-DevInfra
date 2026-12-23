"""E3-owned Families whose trigger is a path prefix rather than named files."""

from __future__ import annotations

from .catalog_devinfra import (
    ANY_PYTHON_MODULE,
    DEPENDENCY_CONTRACT_TRIGGERS,
    DEV_LANES_HARNESS,
    DRILL_HARNESS,
    DRILL_TREE,
    QUALITY_EXECUTION,
    QUALITY_INTEGRATION,
)
from .catalog_owners import IMPORT_BOUNDARY_CHECKER
from .contracts import (
    SCHEMA_VERSION,
    EdgeQuality,
    EvidenceCategory,
    EvidenceFamily,
    EvidenceMember,
    MemberDerivation,
    MemberRole,
    ObservationScope,
)
from .worlds import ASSESSMENT_PYTEST_PROVIDER, WORLD_MEMBER_PREFIXES

PYTEST_PROVIDER = "pytest"

# The lockfiles, derived from the one dependency-contract set rather than
# restated: filtered, so a world added to `dep_surface` arrives here too and
# cannot be forgotten. Only the locks — see the comment on the Family below.
LOCKFILES: tuple[str, ...] = tuple(
    path for path in DEPENDENCY_CONTRACT_TRIGGERS if path.rsplit("/", 1)[-1] == "uv.lock"
)

# BL-138 AP-10 WO-C. The drill tree, split by what its evidence OBSERVES.
#
# These modules build disposable Git universes and run a separately verified
# DevInfra export; synthetic product roots contain markers/oracles, not engine
# copies. `test_mirror_parity` checks the actual fixture export's completeness,
# isolated imports and missing-dependency/integrity refusals. The drills observe
# their disposable orchestration state, not maintained product runtime state.
#
# `test_write_boundary.py` is the exception and the reason for the split. It
# spawns the whole `os_organism` scope in a subprocess and hashes every file under
# `os_organism/**/data/` -- it observes EVERY session, repo-wide. Measured at AP-10
# WO-1: one directory member held both properties, and that single file made the
# whole Family cross-category, blocking 2098 s of drill evidence from ever being
# omitted under master.md 6.7.
WRITE_BOUNDARY_MODULE ="os_organism/E3/tests/test_write_boundary.py"
# BL-147 AP-3. The guard is the executor's per-batch state bracket now
# (`execution.StateBracket`); what this Family binds is the evidence that the
# bracket decides a batch -- a planted write BLOCKS it (the oracle), and a clean
# batch still PASSES (non-vacuity: a bracket refusing everything would satisfy
# the oracle alone).
WRITE_BOUNDARY_ORACLE = f"{WRITE_BOUNDARY_MODULE}::TestTheBracketBlocksAWrite"
WRITE_BOUNDARY_SENTINEL = f"{WRITE_BOUNDARY_MODULE}::TestACleanBatchPasses"

# BL-147 AP-3 SPLIT of `dev.lifecycle_drill_surface` (census 5.3). One Family per
# drill module, each triggered by the controller scripts whose verbs it drives
# (`Cmd-*` definitions: prepare/verify/abort/release/integrate in
# `dev-lanes.integrate.ps1`, assign/sync/retire/park in `dev-lanes.lifecycle.ps1`,
# recover, selfcheck and status in their own scripts, target gates in
# `dev-lanes.preflight.ps1`), plus what every drill shares: the entry script, the
# core module, the drill harness and its own module. The five modules that
# `dev.integration_candidate_state_machine` used to bind additionally keep that
# Family's reach -- `dev_lanes_harness.py` and `quality/integration.py` -- so the
# NARROW of that Family loses no trigger path any of them had.
_DRILL_COMMON: tuple[str, ...] = (
    "tools/dev-lanes.ps1", "tools/dev-lanes.core.ps1", DRILL_HARNESS,
)
_STATE_MACHINE_REACH: tuple[str, ...] = (DEV_LANES_HARNESS, QUALITY_INTEGRATION)
_SCRIPT = "tools/dev-lanes.{}.ps1".format
DRILL_FAMILIES: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    (
        "dev.drill_t3_orchestration",
        "os_organism/E3/tests/test_t3_orchestration_drills.py",
        "An integrate run moves through start, the elevated hand-off and continue, and is recovered or aborted, exactly as the controller declares",
        (_SCRIPT("integrate"), _SCRIPT("preflight"), _SCRIPT("status"), _SCRIPT("recover"),
         *_STATE_MACHINE_REACH, QUALITY_EXECUTION),
    ),
    (
        "dev.drill_assign_sync",
        "os_organism/E3/tests/test_assign_sync_drills.py",
        "Assign and sync (prepare and finalize) move a lane only from a guarded branch state to its declared successor, and refuse every other",
        (_SCRIPT("lifecycle"), _SCRIPT("integrate"), _SCRIPT("preflight"), _SCRIPT("status"),
         _SCRIPT("recover")),
    ),
    (
        "dev.drill_retire_recover",
        "os_organism/E3/tests/test_retire_recover_drills.py",
        "Retire removes only a merged, published lane, and recover returns an interrupted lane to a valid predecessor state",
        (_SCRIPT("lifecycle"), _SCRIPT("recover"), _SCRIPT("integrate"), _SCRIPT("status")),
    ),
    (
        "dev.drill_control_state",
        "os_organism/E3/tests/test_control_state_drills.py",
        "The lane control state is acquired, bound, aborted, recovered and reported only through its declared discriminated states",
        (_SCRIPT("integrate"), _SCRIPT("preflight"), _SCRIPT("recover"), _SCRIPT("status"),
         *_STATE_MACHINE_REACH),
    ),
    (
        "dev.drill_lifecycle_status",
        "os_organism/E3/tests/test_lifecycle_drills.py",
        "Status and the target gates report every lane's freshness, upstream and retirement eligibility truthfully, block on a stale or foreign target, and mutate nothing",
        (_SCRIPT("status"), _SCRIPT("preflight"), _SCRIPT("integrate"), _SCRIPT("lifecycle"),
         *_STATE_MACHINE_REACH),
    ),
    (
        "dev.drill_park",
        "os_organism/E3/tests/test_park_drills.py",
        "Park applies its policy before fetching, detaches at origin/master, continues a pending close and hands a parked lane to retire",
        (_SCRIPT("lifecycle"), _SCRIPT("integrate"), _SCRIPT("recover"), *_STATE_MACHINE_REACH),
    ),
    (
        "dev.drill_selfcheck",
        "os_organism/E3/tests/test_selfcheck_drills.py",
        "Selfcheck agrees with an independent plain-Git model of every lane, reports an injected disagreement, and mutates nothing",
        (_SCRIPT("selfcheck"), _SCRIPT("status"), _SCRIPT("lifecycle"), _SCRIPT("recover"),
         *_STATE_MACHINE_REACH),
    ),
    (
        "dev.drill_harness",
        "os_organism/E3/tests/test_drill_harness.py",
        "The drill harness builds disposable lanes that mirror only the declared modules of the live lane and writes nothing back to it",
        (),
    ),
)
_DRILL_PROPERTY_TAIL = (
    ", in disposable repositories built under tmp_path from a partial mirror of the "
    "lane root, observing nothing outside that mirror and never touching live lane state."
)


# BL-147 AP-2 (R-A). The product modules the comms harness imports
# (`check_import_boundaries` E3->EC/M2/MK edges), as exact reach triggers for the
# same reason: the harness measures product traffic and a product edit can break
# it, but it protects the harness's own capture fidelity -- DEVINFRA.
COMMS_HARNESS_PRODUCT_IMPORTS: tuple[str, ...] = (
    "os_organism/EC/contracts/tool_catalog.py",
    "os_organism/EC/contracts/tool_failure_contract.py",
    "os_organism/EC/file_service/adapters/mcp_adapter.py",
    "os_organism/EC/workerbee/tool_schema.py",
    "os_organism/M2/policy/worker_policy.py",
    "os_organism/M2/service.py",
    "os_organism/MK/governance/store.py",
)

_REPORTING_ROOT = "os_organism/Epoptis/dependency_reporting"
# BL-138 AP-7b. The modules in this package that read the live host, named one by
# one. `probes` resolves argv[0] through PATH/PATHEXT and spawns it, `worlds`
# reads `*.dist-info/METADATA` straight off an environment, `runtimes` locates a
# declared interpreter. The reporting Family already triggers the whole package;
# this one is about how those three read, not about what the report says.
OBSERVATION_MODULES: tuple[str, ...] = (
    f"{_REPORTING_ROOT}/probes.py",
    f"{_REPORTING_ROOT}/runtimes.py",
    f"{_REPORTING_ROOT}/worlds.py",
)

# The stdlib-only `test_justification` package is owned by the reporting Family
# through its tests: its one test module is `dependency_reporting/tests/
# test_test_justification.py`, which that Family's root member runs. Named module
# by module, not by prefix, so the package's FACT_SHEET.md and disposition.json
# keep their own classification.
_JUSTIFICATION_ROOT = "os_organism/Epoptis/test_justification"
TEST_JUSTIFICATION_MODULES: tuple[str, ...] = tuple(
    f"{_JUSTIFICATION_ROOT}/{name}.py"
    for name in ("__init__", "archives", "history", "lines", "observe", "render", "report", "suspicion")
)

# BL-138 AP-10 WO-E: the master-guard drills, in their own module so that the
# hook Family and the omissible drill surface are separately deselectable.
HOOK_DRILLS = "os_organism/E3/tests/test_hook_drills.py"

# The `dependency_reporting` tests are claimed as one directory member, not node
# by node. That is sound only while the directory holds no `live` node: D21's
# provider runs with `-m "not live"`, and a directory member cannot exclude a
# file, so a `live` node inside it would credit the member with evidence the run
# never produced. Today the package carries no `live` node at all, so the member
# set and the executed set are the same set, and a test written later is covered
# the day it lands, with no enumeration to maintain.


def _member(
    selector: str,
    role: MemberRole = MemberRole.ORACLE,
    *,
    deselected_markers: tuple[str, ...] = (),
) -> EvidenceMember:
    return EvidenceMember(
        f"{PYTEST_PROVIDER}:{selector}",
        PYTEST_PROVIDER,
        role,
        MemberDerivation.INDEPENDENT,
        deselected_markers=deselected_markers,
    )


def _family(
    family_id: str,
    property: str,
    trigger_prefix: str,
    selectors: tuple[str, ...],
    *,
    process_selectors: tuple[str, ...] = (),
    process_non_vacuity: tuple[str, ...] = (),
    non_vacuity: tuple[str, ...] = (),
    non_vacuity_required: bool = False,
    extra_triggers: tuple[str, ...] = (),
    wiring: tuple[str, ...] = (),
    # BL-147 AP-1b. Selectors the Assessment dependency world executes -- same
    # ORACLE role, a different interpreter (`worlds.py`).
    assessment_selectors: tuple[str, ...] = (),
    # Mixed protected domains require an explicit category at every call.
    evidence_category: EvidenceCategory,
    observation_scope: ObservationScope = ObservationScope.NOT_ASSESSED,
    fallback: str = "OWNER:E3",
) -> EvidenceFamily:
    """`selectors` are the Family's own oracles; `wiring` its callers.

    BL-138 AP-3c WO-4, the same split `_m2_family` names for M2. A scoped Family
    covers a directory, and a suite that lives outside it and imports the module
    proves the module still serves that caller -- WIRING. Calling it an ORACLE of
    the directory's property would overstate what it checks.

    The parameter was `consumers=` until AP-X-4, which is the same concept under
    a second name: `_m2_family` and `_capability_family` both spell it `wiring`,
    and all three build `MemberRole.WIRING` members. One concept reading as two
    is how a reader concludes the scoped set does something the other two do not.

    BL-138 AP-10 WO-C added `process_non_vacuity`: a `process`-marked member whose
    role is NON_VACUITY rather than ORACLE. It exists for
    `dev.session_write_boundary`, whose sentinel half proves the guard would
    notice -- evidence `non_vacuity_required` demands and that no ORACLE slot can
    honestly hold.
    """
    return EvidenceFamily(
        schema_version=SCHEMA_VERSION,
        id=family_id,
        property=property,
        owner="E3",
        triggers=(f"{trigger_prefix}/**", *extra_triggers),
        evidence_category=evidence_category,
        observation_scope=observation_scope,
        edge_quality=EdgeQuality.DERIVABLE_COMPLETE,
        fallback=fallback,
        semantic_proof_required=True,
        non_vacuity_required=non_vacuity_required,
        members=(
            *(_member(selector) for selector in selectors),
            *(
                EvidenceMember(
                    f"{WORLD_MEMBER_PREFIXES[ASSESSMENT_PYTEST_PROVIDER]}:{selector}",
                    ASSESSMENT_PYTEST_PROVIDER,
                    MemberRole.ORACLE,
                    MemberDerivation.INDEPENDENT,
                )
                for selector in assessment_selectors
            ),
            *(_member(selector, MemberRole.WIRING) for selector in wiring),
            *(_member(selector, MemberRole.NON_VACUITY) for selector in non_vacuity),
            *(
                _member(selector, deselected_markers=("process",))
                for selector in process_selectors
            ),
            *(
                _member(
                    selector, MemberRole.NON_VACUITY, deselected_markers=("process",)
                )
                for selector in process_non_vacuity
            ),
        ),
    )


def _drill_family(
    family_id: str, module: str, prop: str, scripts: tuple[str, ...]
) -> EvidenceFamily:
    """One drill module as one Family (BL-147 AP-3), `process`-marked evidence."""
    return EvidenceFamily(
        schema_version=SCHEMA_VERSION,
        id=family_id,
        property=prop + _DRILL_PROPERTY_TAIL,
        owner="E3",
        evidence_category=EvidenceCategory.DEVINFRA,
        # Drills observe disposable orchestration state using a separately
        # verified tool export; test_mirror_parity checks that export's actual
        # module completeness, isolated imports and fail-closed integrity.
        observation_scope=ObservationScope.BOUNDED,
        triggers=tuple(dict.fromkeys((module, *_DRILL_COMMON, *scripts))),
        # D26: marker-exempt evidence needs a complete edge, and the triggers are
        # exactly what the module drives.
        edge_quality=EdgeQuality.DERIVABLE_COMPLETE,
        fallback="OWNER:E3",
        semantic_proof_required=True,
        non_vacuity_required=False,
        members=(_member(module, deselected_markers=("process",)),),
    )


def scoped_families() -> tuple[EvidenceFamily, ...]:
    """The prefix-triggered Families, with deliberately different evidence shapes.

    The drill Family enumerates the modules under its prefix rather than selecting the
    directory whole, and pays a real price for it: a drill written later is NOT covered
    until it is named, so it costs a `CATALOG_CHANGE` sweep instead of a T1. That price
    is bought deliberately (BL-138 AP-10 WO-C). A directory member cannot exclude a
    file, and one file under this prefix -- `test_write_boundary.py` -- observes every
    test session repo-wide rather than the mirrored lane the drills observe. While one
    member covered both, the Family's evidence was repo-wide and the tree could never be
    omitted from a T3 that reaches no devinfra surface. BL-182 WO-11-B retired the
    committed partition test (`TestDrillTreePartition`): an unnamed drill is no longer
    caught by a committed test, so name a new drill module when adding it. The
    persistence Family keeps the directory-level shape,
    for the reason the drill Family used to have and on the same evidence: that tree
    carries no marker at all and no repo-wide observer (§ the Family below). The
    reporting Family enumerates its modules instead, because that directory also holds a
    `live`-marked host smoke that must never be pulled into a routine gate.

    Since D21 the provider does carry marker deselection (`-m "not live"`), which
    changed what enumeration has to protect against: not the smoke being pulled IN,
    but a member being credited for tests silently dropped OUT. Hence D22-b -- the
    one module that mixes live and offline tests is named test by test, so this
    Family attests exactly what it executes.

    The hook Family triggers on the whole `.githooks` directory -- a hook added later is
    covered without a catalog edit -- but enumerates node ids, because the drill module it
    draws from also holds the target-integrity and dependency-surface drills, which prove
    nothing about hook behaviour and would triple a hook-only gate for no evidence.

    The assessment and comms-harness Families (BL-138 AP-3b wave 2) take the directory
    shape for the same reason the drill and persistence ones do, and are entitled to it
    for the same measured reason: neither tree carries a single `live` or `process` node,
    so a directory member attests exactly what it executes. Both are leaves -- no code
    outside either tree imports it -- so neither needs a library-surface Family in
    `catalog_shared.py`, unlike the bounded capabilities registered in WO-6.

    A prefix trigger can never satisfy the planner's introduced-completeness check, which
    demands an exact trigger. A newly added path that is also structural (an `adapters` /
    `contracts` / `providers` / `routes` component) therefore still broadens to GLOBAL --
    name new directories under these prefixes accordingly.
    """
    return (
        _family(
            "assessment.evaluation_pipeline",
            "The assessment pipeline turns declared evals into recorded, scored, comparable baselines: discovery, adapter projection, scoring and inventory are one contract.",
            "os_organism/E3/assessment",
            # BL-138 AP-3b wave 2. `assessment.contracts` in `catalog.py` names
            # three files of this tree explicitly and covers only their nodes (37
            # of 191 when measured then; the tree has grown since, F158-11); the
            # rest matched no Family at all, so every edit here planned
            # `UNMAPPED_CHANGED_PATH` -> GLOBAL. Directory member, not an
            # enumeration, for the reason the drill and persistence Families give:
            # an eval or adapter added later is covered the day it lands, with no
            # catalog edit and therefore no `CATALOG_CHANGE` broadening. Safe to
            # take that shape here because the tree carries NO marker at all --
            # no node `live` or `process` (re-checked BL-158 AP-X) -- so this member
            # attests exactly what it executes, which is what forced
            # `epoptis.dependency_reporting` to enumerate instead.
            (),
            # BL-147 AP-4 WO-4-C (design §5.4). The blanket root `uv.lock` trigger
            # and the nine hand-kept product reach triggers are gone. A lock move
            # reaches this Family through the package rule -- only when a moved
            # package is imported by what the Assessment world executes -- and a
            # product edit through the consumer map's world reach.
            extra_triggers=(),
            # BL-147 AP-2 (R-A). Was CROSS by the two-region fail-closed default
            # (BL-138 AP-10 WO-A). The oracle runs in the Assessment world and
            # asserts Assessment behaviour; the product modules it consumes are
            # reach triggers above, not a second protected domain (P6).
            # REPO_WIDE: the refutation detector sees tree walks (`rglob`) in its
            # evidence (`inspect_adapter.py`, `inventory.py`).
            evidence_category=EvidenceCategory.ASSESSMENT,
            observation_scope=ObservationScope.REPO_WIDE,
        ),
        _family(
            "e3.comms_harness_capture",
            "The comms harness captures, tokenizes and diffs a real S1/M2/worker exchange without changing what it observes.",
            "os_organism/E3/comms_harness",
            # BL-138 AP-3b wave 2. All 106 nodes were unowned and all 11 tracked
            # files unmapped. Registered here rather than by widening the fenced
            # `E3` boundary to a fourth prefix: it needs no boundary, no
            # `FENCED_BOUNDARIES` edit and no completeness claim, and it delivers
            # the same bounded plan. Measured a leaf -- nothing outside this tree
            # imports it; it is a consumer of M2, MK, S1 and contracts, never a
            # producer -- so it needs no library-surface Family either. No marker
            # on any of its 106 nodes.
            ("os_organism/E3/comms_harness",),
            extra_triggers=COMMS_HARNESS_PRODUCT_IMPORTS,
            # BL-147 AP-2 (R-A). Was CROSS by the two-region fail-closed default.
            # Offline measurement tooling (BL-123 phase A): its property is
            # capture fidelity, a dev-tooling property. Where
            # `tests/test_comms_harness.py` protects product it already does so
            # as a member of `m2.component_journey` and `m2.worker_policy_actions`.
            # REPO_WIDE: the detector refutes BOUNDED (its campaign tests walk a
            # tree), and a detector may refute a scope, never grant one.
            evidence_category=EvidenceCategory.DEVINFRA,
            observation_scope=ObservationScope.REPO_WIDE,
            # The tree has its own complete owner.
            fallback="OWNER:E3.CommsHarness",
        ),
        *(_drill_family(*spec) for spec in DRILL_FAMILIES),
        _family(
            "dev.session_write_boundary",
            "No test session writes outside its basetemp: the executor brackets every batch of every provider with a snapshot of the declared state roots -- every os_organism/**/data directory by logical content and the three %TEMP% quality roots by entry -- and BLOCKS a batch that changed one, or whose snapshot could not be taken.",
            # The same prefix the drill Families' modules live under: every edit
            # there could introduce a stray write, so it re-runs the proof that
            # the bracket still decides. `execution.py` is where the bracket is.
            "os_organism/E3/tests",
            (WRITE_BOUNDARY_ORACLE,),
            non_vacuity=(WRITE_BOUNDARY_SENTINEL,),
            non_vacuity_required=True,
            extra_triggers=(QUALITY_EXECUTION,),
            # BL-147 AP-3 NARROW. The child replica that ran the whole `os_organism`
            # scope (~280 s, `process`) is retired; both members are unmarked unit
            # proofs over declared roots under their own tmp_path. BOUNDED: they
            # observe only that tmp_path -- the repo-wide observation is the
            # bracket itself, which runs in every batch and is not evidence
            # anyone can omit.
            evidence_category=EvidenceCategory.DEVINFRA,
            observation_scope=ObservationScope.BOUNDED,
        ),
        _family(
            "dev.master_guard_hooks",
            "Repository hooks enforce the master guard for real, report activation in self-test mode, and write audit evidence only when they are not self-testing.",
            ".githooks",
            (),
            # Every member of this Family drives a real hook through a real shell,
            # so the whole set carries `process` (D26/E2 marked the drill tree).
            # BL-138 AP-10 WO-E. One module, not node ids inside a module
            # another Family binds whole: while they sat inside
            # `test_lifecycle_drills.py`, no T3 could omit the drill surface
            # without deleting this Family's evidence too, because
            # `--deselect` matches by node-id prefix.
            # BL-163 AP-4 (F163-08). A DevInfra self-test only: the product
            # obligation is `e3_devtools.master_guard_hooks`, the hook bytes are
            # the product EOL guard's, and pre-push runs for real in BL-176's
            # TestMasterPushGuard. What stays is the dev-lanes self-test mode and
            # its positive control, which nothing else proves.
            process_selectors=(HOOK_DRILLS,),
            # BL-138 AP-10 WO-E keeps the drill tree as a trigger although this
            # Family names only one module inside it: `drill_harness.py` is
            # shared, so losing that would be a real reduction in what a harness
            # change re-proves.
            extra_triggers=(DRILL_TREE,),
            # BL-147 AP-2 (R-A). Was CROSS only because `.githooks/**` sits at the
            # repository root (BL-138 AP-10 WO-A). The hooks guard lane/master
            # discipline -- a Test Center property. BOUNDED: the drills build
            # disposable repositories; the refutation detector finds no read.
            evidence_category=EvidenceCategory.DEVINFRA,
            observation_scope=ObservationScope.BOUNDED,
        ),
        # BL-194 AP B1-L9. The Database Guard package (inventory, read-only
        # acquisition, schema and reference conformity, backup evidence) owned no
        # Family: every edit there planned INCOMPLETE_EDGE through the incomplete
        # `os_organism/Epoptis/` boundary -> GLOBAL, and the planner noted each new
        # production file as unbound. Prefix trigger and a C6 root slot over its one
        # test directory (`catalog_slots`), the shape `persistence.*` and
        # `epoptis.dependency_reporting` use: a test written later is a member the
        # day it lands, with no catalog edit. Measured before choosing the root
        # slot: the package's tests carry no `live`, `process` or `tier_b` marker,
        # so the member attests exactly what it executes. A new module still
        # plans CATALOG_CHANGE (a prefix trigger never satisfies the introduced-
        # completeness check); an import edge into another tree reaches through
        # the consumer map as before.
        _family(
            "epoptis.database_reporting",
            "The Database Guard reads only the own instance's declared stores, strictly read-only and bounded: the inventory binds the own target and opens nothing; an acquisition re-applies the binding, holds one read transaction and discards facts on any change; schema, reference and backup evidence never read as conformity when they could not be established.",
            "os_organism/Epoptis/database_reporting",
            (),
            # The package protects product observation truth over the persistence
            # stores; its reach into `os_organism/persistence` is the consumer map's.
            evidence_category=EvidenceCategory.PRODUCT,
            observation_scope=ObservationScope.NOT_ASSESSED,
        ),
        _family(
            "epoptis.dependency_reporting",
            "Dependency observation, declaration loading, world state, and rendering stay contract-bound and free of observation interference; a lockfile change re-proves declaration truth, lock currency, environment population and interpreter conformity in every uv world, and proves nothing about the consumer impact of the versions it moved.",
            "os_organism/Epoptis/dependency_reporting",
            # One directory, holding every test in the package. The package carries
            # no `live` node, so the root member claims all of them and nothing it
            # triggers is left unrun.
            (),
            # The lockfiles, exactly — one per uv world, not the whole dependency-
            # contract set. This Family answers "do the worlds still read consistently", and a
            # lock is the file that decides that: `test_world_state.py` checks lock
            # currency, environment population and interpreter conformity, and
            # `test_declarations.py` checks declaration truth against the real
            # worlds. `pyproject.toml` and `.python-version` are carried by
            # `dev.dependency_surface_preflight`; naming them here too would claim
            # evidence this Family does not hold.
            # The `test_justification` modules: tested only from this Family's
            # test directory.
            extra_triggers=(*LOCKFILES, *TEST_JUSTIFICATION_MODULES),
            # The reporter protects product observation truth; lockfiles are reach triggers.
            evidence_category=EvidenceCategory.PRODUCT,
            observation_scope=ObservationScope.NOT_ASSESSED,
        ),
        # The prefix holds cross-language fixtures and their Python tests, no
        # runtime code. The Rust Guard (`observer/src/source_reporting`) reads the
        # same fixtures but stays outside: no provider runs Cargo, so claiming it
        # here would narrow a Rust change to tests that never execute it.
        # The import-boundary checker is an exact trigger: the domain test loads it
        # by path, so the consumer map has no edge from it. The other producer,
        # `os_organism/persistence/cli.py`, is imported and reaches through the map.
        _family(
            "epoptis.source_reporting",
            "Structural evidence stays traceable to its source revision, and missing evidence stays visible: the Python owners still produce the output and domain mapping recorded in the fixtures the native Guard reads.",
            "os_organism/Epoptis/source_reporting",
            (),
            extra_triggers=(IMPORT_BOUNDARY_CHECKER,),
            evidence_category=EvidenceCategory.PRODUCT,
            observation_scope=ObservationScope.NOT_ASSESSED,
        ),
        EvidenceFamily(
            schema_version=SCHEMA_VERSION,
            id="epoptis.observer_control",
            property="Governed Observer actions preserve target binding, request integrity, bounded execution and refusal/result semantics.",
            owner="E3",
            evidence_category=EvidenceCategory.PRODUCT,
            observation_scope=ObservationScope.NOT_ASSESSED,
            triggers=(
                "os_organism/EC/file_service/adapters/http_endpoints_ops_observer.py",
                "os_organism/EC/file_service/dtos/ui/observer.py",
                "os_organism/EC/file_service/observer_control_executor.py",
            ),
            edge_quality=EdgeQuality.INCOMPLETE,
            fallback="GLOBAL",
            semantic_proof_required=True,
            non_vacuity_required=False,
            members=(),
        ),
        # BL-133 AP-4.5 WO-3. The shared persistence framework — the one engine
        # over all three managed DBs (registry, governance, access) — owned no
        # Family at all. Every change under it planned `UNMAPPED_CHANGED_PATH`
        # and fell closed to GLOBAL; that is what the WO-2 gate did, and what
        # every persistence WO would have kept doing.
        #
        # Directory-level, like the drill Family and unlike the reporting one.
        # The reason enumeration exists is D22-b: a member must not be credited
        # for tests a marker deselection silently drops. This tree carries no
        # `live` and no `process` marker; its one `pytestmark` is a proof-slot
        # mark (`test_sqlite_floor_and_wal.py`), and its `tier_b` nodes leave
        # T1/T2 only by the declared `-m "not tier_b"` and run at T3. So no
        # marker drops a node outside the gate's own rule, and the directory
        # selector buys what enumeration cannot: a persistence test written
        # later is covered the moment it lands, with no catalog edit and
        # therefore no CATALOG_CHANGE gate to pay for it.
        _family(
            "persistence.managed_database_lifecycle",
            "The managed-database lifecycle stays contract-bound end to end: migrations apply linearly, one transaction per file, and never below the SQLite version floor; bootstrap, identity and classification read a DB without mutating it; seed and baseline round-trip only through the export gate; snapshot and recovery restore a verified DB under the MK resilience policy; and every framework connection carries the floor, the FK pragma and the WAL journal mode that the single-file copy paths depend on.",
            "os_organism/persistence",
            (),
            # BL-178 WO-1h-A (F180-06): `setup.ps1` creates the dev store layout.
            # `test_state_root.py` runs it (`-ConfigOnly`) in a sandbox bundle and checks
            # that it creates exactly one `var/data/<role>` per `STORE_ROLES` (a `tier_b`
            # test, so T3). Without this trigger an edit to it plans UNMAPPED (GLOBAL).
            extra_triggers=("os_organism/setup.ps1",),
            # BL-138 AP-10 WO-A. `os_organism/persistence/` lies wholly inside the shipped-runtime import
            # closure -- the bootstrap spawns `-m os_organism.persistence`.
            evidence_category=EvidenceCategory.PRODUCT,
        ),
        # BL-138 AP-7b. What the reporting Family above could not say.
        #
        # Its evidence is how an observation is PROCESSED -- what the report says
        # about it. The act of observing was real all along (`host_observation_cache`
        # takes the first call per worker and replays the rest) and asserted
        # nowhere, which is the BL-085 shape exactly: if PATH resolution broke,
        # every probe would return `spawned=False`, every row would read
        # `unknown`, the report would render, and those tests would pass.
        #
        # DERIVABLE_COMPLETE, like every scoped Family: the mapping from these
        # three modules to the four classes that prove them is complete and
        # stated. Explicit triggers rather than a prefix -- a `**` here would
        # duplicate the reporting Family's own trigger on every edit.
        EvidenceFamily(
            schema_version=SCHEMA_VERSION,
            id="epoptis.real_observation_contract",
            property=(
                "The reporter's readings of the live host are proved against it "
                "rather than against a transcript: argv is resolved through the "
                "real PATH before it is spawned, a process that never started is "
                "typed apart from one that exited non-zero, installed metadata is "
                "parsed from the environment's own `*.dist-info` and agrees with "
                "an independent reader, a declared interpreter is located on the "
                "real filesystem, and the cache three offline suites replay is a "
                "cache of a real observation and not a fake."
            ),
            owner="E3",
            evidence_category=EvidenceCategory.PRODUCT,
            observation_scope=ObservationScope.NOT_ASSESSED,
            triggers=OBSERVATION_MODULES,
            edge_quality=EdgeQuality.DERIVABLE_COMPLETE,
            fallback="OWNER:E3",
            semantic_proof_required=True,
            non_vacuity_required=True,
            members=(),
        ),
        # BL-168 F168-21. The ENV-registration scan reads every production `.py`
        # (`config/tests/test_env_architecture.py::_production_python`), but its
        # owner `config.runtime_configuration_contract` triggers on
        # `os_organism/config/**` only: a direct read added anywhere else first failed
        # at T3. One node, selected by any `.py` change. The `**/` trigger is
        # supplemental (`planner._bounds_surface`): it adds this node to a plan and
        # maps nothing, so the rest of the config suite stays out of unrelated
        # plans and every surface keeps its own owner.
        EvidenceFamily(
            schema_version=SCHEMA_VERSION,
            id="config.direct_env_registration",
            property=(
                "Every direct runtime-environment read in production Python is "
                "registered with its reason in `os_organism/config/env_registry.py`, "
                "and a dynamic read occurs only in canonical source assembly, so a "
                "new read anywhere is refused by the change that adds it."
            ),
            owner="E3",
            # The oracle lives under `os_organism/config/tests/`: product evidence.
            evidence_category=EvidenceCategory.PRODUCT,
            observation_scope=ObservationScope.NOT_ASSESSED,
            triggers=(ANY_PYTHON_MODULE,),
            edge_quality=EdgeQuality.DERIVABLE_COMPLETE,
            fallback="OWNER:E3",
            semantic_proof_required=True,
            non_vacuity_required=False,
            members=(),
        ),
    )
