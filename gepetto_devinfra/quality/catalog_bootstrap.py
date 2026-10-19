"""The EC.Bootstrap Family — one Family, deliberately.

`Gepetto/EC/bootstrap/` matched no owner boundary and no Family, so every change
to it planned `UNMAPPED_CHANGED_PATH` -> GLOBAL 58/58 (BL-085 AP-1, E-1). This
module is the registration that ends that.

**Why one Family and not several.** The catalog's S1/M2 Families each name a
distinct behavioural property and enumerate the files that prove it, because
those domains have many properties over many modules. The bootstrap module has
one property worth gating -- that the start decision core turns facts and
observations into a deterministic, classified plan -- proven by one cohesive
suite that runs in a tenth of a second. Splitting it would multiply Families
without changing a single test that executes, and the boundary would still
select all of them together. Smallest sufficient set is therefore one.

**Why the completeness is structural rather than enumerated.** The trigger is a
prefix and the member selects the module directory, so a module or test added
under `Gepetto/EC/bootstrap/` later is both triggered and executed the day it
lands -- with no catalog edit, and therefore no `CATALOG_CHANGE` broadening for
the next bootstrap AP. Enumerating files would have made `complete=True` a claim
that decays silently on the first new file; here it cannot decay, which is what
lets the boundary carry `complete=True` honestly.

Two known limits, both deliberate and both fail-closed:

  * A prefix trigger can never satisfy the planner's introduced-completeness
    check, which demands an exact trigger. A NEW file under this prefix whose
    path is also *structural* (an `adapter`/`adapters`, `contract`/`contracts`,
    `provider`/`providers` or `route`/`routes` component, or a stem ending in
    `_adapter`/`_contract`/`_provider`/`_route`) still broadens to GLOBAL. The
    bootstrap module avoids those names for exactly this reason; keep it that
    way when adding files.
  * The member carries no marker deselection, because the bootstrap suite is
    pure unit evidence with no `live` or `process` cases. If one is ever added,
    it must be declared here -- an undeclared marked test would be dropped by a
    substituting run and silently attested as passed.
"""

from __future__ import annotations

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

PYTEST_PROVIDER = "pytest"

BOOTSTRAP_OWNER = "EC.Bootstrap"

# The one path prefix the boundary owns. Trailing slash: `owner_for_path` does a
# plain `startswith`, and without it a sibling `Gepetto/EC/bootstrapper/` would
# be silently claimed by this owner.
BOOTSTRAP_PREFIX = "Gepetto/EC/bootstrap/"

# The module root, used as the member selector. Deliberately the whole tree and
# not `.../tests`: a suite added in a future subpackage is then covered without
# a catalog edit, which is the property `complete=True` rests on.
BOOTSTRAP_ROOT = "Gepetto/EC/bootstrap"

BOOTSTRAP_TESTS = "Gepetto/EC/bootstrap/tests"

# BL-160 AP-3 (F160-02). The one path outside the prefix this Family maps: the
# campaign spawns Caddy on it and exports exactly the keys it dereferences
# (`facts._CADDY_ENV`), which `tests/test_facts.py` proves against the file's
# `{$GEPETTO_*}` placeholders. An exact trigger, so it never widens the prefix
# claim; the boundary stays the prefix. `ec_ui.runtime` maps it too, for the
# UI cache-revalidation header its Node oracle reads from the same file.
CADDYFILE = "Gepetto/EC/caddy/Caddyfile"

# The modules that read the live OS: TCP state and the process table (`probes`),
# PATH and App Execution Alias resolution (`spawn`), pid liveness and the
# process-instance marker (`lock`). Named one by one rather than as the package
# root -- the boundary already has a Family triggering the whole tree, and a
# second `**` trigger would make every bootstrap edit bind both member sets for
# no additional evidence.
OS_READING_MODULES: tuple[str, ...] = (
    "Gepetto/EC/bootstrap/lock.py",
    "Gepetto/EC/bootstrap/probes.py",
    "Gepetto/EC/bootstrap/spawn.py",
)

# BL-138 AP-7b. Five seams, two members each, one job apiece.
#
# ORACLE      = the class, which always keeps at least one host-independent
#               node, so the member can never report only SKIPPED.
# NON_VACUITY = the `*Live` class, host-guarded to the last node, so a host that
#               cannot answer refuses instead of passing quietly.
REAL_OBSERVATION_SEAMS: tuple[tuple[str, str, str], ...] = (
    # module, ORACLE class, NON_VACUITY class
    (
        "test_real_observation.py",
        "TestPortUsabilityIsMeasuredNotAsserted",
        "TestPortUsabilityLive",
    ),
    (
        "test_convergence_regression.py",
        "TestProcessAncestry",
        "TestProcessAncestryLive",
    ),
    (
        "test_preflight.py",
        "TestEnvironmentPresenceMeansLaunchable",
        "TestEnvironmentPresenceLive",
    ),
    (
        "test_terminal_launch.py",
        "TestTerminalResolution",
        "TestTerminalResolutionLive",
    ),
    (
        "test_spawn.py",
        "TestPersistenceDryRunArgvIsReal",
        "TestPersistenceDryRunArgvLive",
    ),
)

# Catalog order, which is sorted by id -- `test_declared_family_ids_match_the_catalog`
# compares this tuple to the built catalog position for position.
BOOTSTRAP_FAMILY_IDS: tuple[str, ...] = (
    "ec_bootstrap.real_observation_contract",
    "ec_bootstrap.start_decision_core",
)

REAL_OBSERVATION_PROPERTY = (
    "Every reading of the live OS this package makes -- TCP state, the process "
    "table and its parent chain, PATH and App Execution Alias resolution, pid "
    "liveness, environment presence and the argv of the persistence dry-run -- "
    "is proved against the real host rather than an injected transcript of it: "
    "the parse matches what the tool actually emits, and a value the observation "
    "calls present is one the system can actually use."
)


def _real_observation_members() -> tuple[EvidenceMember, ...]:
    members: list[EvidenceMember] = []
    for module, oracle, non_vacuity in REAL_OBSERVATION_SEAMS:
        for selector, role in (
            (oracle, MemberRole.ORACLE),
            (non_vacuity, MemberRole.NON_VACUITY),
        ):
            members.append(
                EvidenceMember(
                    f"{PYTEST_PROVIDER}:{BOOTSTRAP_TESTS}/{module}::{selector}",
                    PYTEST_PROVIDER,
                    role,
                    MemberDerivation.INDEPENDENT,
                )
            )
    return tuple(members)


def bootstrap_families() -> tuple[EvidenceFamily, ...]:
    """The EC.Bootstrap-owned Family set: the start decision, and how it looks.

    Two Families with deliberately opposite shapes. `start_decision_core`
    triggers the whole tree and binds one whole-tree member, which is what
    `complete=True` rests on: a suite added in a future subpackage is covered the
    day it lands, with no catalog edit. `real_observation_contract` enumerates,
    because what it holds is not "these tests ran" but "the live half of them
    ran", and a directory member cannot express that.

    The second Family adds no node to any run -- every selector it names is
    already inside `pytest:Gepetto/EC/bootstrap`. What it adds is a name for the
    property and, through its NON_VACUITY members, the ability to refuse.

    Roles are the design, not decoration. The ORACLE member carries the whole
    class, which always holds at least one host-independent node, so it can never
    report only SKIPPED -- and would therefore pass on a host where every live
    half skipped. The NON_VACUITY member carries the `*Live` class, host-guarded
    to the last node: a host that cannot answer makes it report only SKIPPED and
    `require_bound_member_coverage` refuses, loudly, instead of attesting a
    property nothing proved.

    **That refusal is the build order for plan-time applicability (E3).** PL
    deferred it because zero members need it today: every gate runs on one
    Windows host with Windows Terminal and PowerShell 7, and all sixteen
    host-guarded nodes really execute (measured: 0 skipped). The first visible
    refusal of a NON_VACUITY member on a non-Windows or tool-less host is the
    signal to implement it -- not a reason to have implemented it early.

    **Explorer-parent activation stays `manual-only`.** The seam is the identity
    of the parent process: a pytest node runs under the parent it was given, and
    manufacturing the other one means `explorer.exe <lnk>` -- a detached,
    window-owning spawn with no in-band result. It is a launch, not a read. Both
    substitutes are named here rather than left implicit. The structural proxy is
    `TestTerminalResolutionLive`, which distinguishes the zero-byte APPEXECLINK
    reparse point from the ordinary PE image the resolver yields -- what
    `CreateProcess` accepts from any parent, and what it does not. The
    operator-facing one is BL-085's in-pane marker: the `[bootstrap]` lines
    `capture.note` writes, which `campaign` reads back as "pane never ran its
    script".
    """
    return (
        EvidenceFamily(
            schema_version=SCHEMA_VERSION,
            id="ec_bootstrap.start_decision_core",
            property=(
                "The MainHost bootstrap turns service facts, preflight results and "
                "injected observations into a deterministic, classified start plan: "
                "port classes, per-service actions and the campaign verdict are pure "
                "functions of their inputs, and no outcome is unexplained."
            ),
            owner=BOOTSTRAP_OWNER,
            # BL-138 AP-10 WO-A: shipped-runtime evidence -- `EC/bootstrap` is
            # the entry the `Gepetto/bin/` launchers execute. Re-derived and
            # checked by `tests/test_evidence_category.py`, never trusted here.
            evidence_category=EvidenceCategory.PRODUCT,
            observation_scope=ObservationScope.NOT_ASSESSED,
            triggers=(f"{BOOTSTRAP_ROOT}/**", CADDYFILE),
            edge_quality=EdgeQuality.DERIVABLE_COMPLETE,
            fallback=f"OWNER:{BOOTSTRAP_OWNER}",
            semantic_proof_required=True,
            non_vacuity_required=False,
            members=(
                EvidenceMember(
                    f"pytest:{BOOTSTRAP_ROOT}",
                    PYTEST_PROVIDER,
                    MemberRole.ORACLE,
                    MemberDerivation.INDEPENDENT,
                ),
                # Consumer assertions belong to the producer, not its directory.
                *(
                    EvidenceMember(f"pytest:{selector}", PYTEST_PROVIDER,
                        MemberRole.WIRING, MemberDerivation.INDEPENDENT)
                    for selector in (
                        "Gepetto/EC/mainhost_lifecycle/tests/test_controller.py",
                        "Gepetto/EC/mainhost_lifecycle/tests/test_inventory.py",
                        "Gepetto/EC/mainhost_lifecycle/tests/test_operations.py",
                        "Gepetto/EC/mainhost_lifecycle/tests/test_win_process.py",
                    )
                ),
            ),
        ),
        EvidenceFamily(
            schema_version=SCHEMA_VERSION,
            id="ec_bootstrap.real_observation_contract",
            property=REAL_OBSERVATION_PROPERTY,
            owner=BOOTSTRAP_OWNER,
            # BL-138 AP-10 WO-A: shipped-runtime evidence -- `EC/bootstrap` is
            # the entry the `Gepetto/bin/` launchers execute. Re-derived and
            # checked by `tests/test_evidence_category.py`, never trusted here.
            evidence_category=EvidenceCategory.PRODUCT,
            observation_scope=ObservationScope.NOT_ASSESSED,
            triggers=OS_READING_MODULES,
            edge_quality=EdgeQuality.EXPLICIT,
            fallback=f"OWNER:{BOOTSTRAP_OWNER}",
            semantic_proof_required=True,
            non_vacuity_required=True,
            members=_real_observation_members(),
        ),
    )
