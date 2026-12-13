"""Complete-owner residual Families and the E3.DevTools / E3.CommsHarness owners.

A complete owner promises that nothing under its folder is unowned. Naming test
files cannot keep that promise for a file added later, so each such owner has a
residual Family whose one member is the whole folder: every test under it is owned
the moment it exists, and the planner runs it whenever it sweeps the owner
(`catalog.residual_family_ids`). Pytest collects a directory and a file inside it
once, so a sweep pays only for tests no other member already runs.

The residual Family is deliberately NOT a blocking Family of its boundary. The
blocking/peer partition (measured for S1 by `TestS1CompletenessPartition`) is
what the named Families own; a member that owns everything would make it vacuous. The planner adds it to an
owner sweep on its own account instead.
"""

from __future__ import annotations

from .contracts import (
    SCHEMA_VERSION,
    EdgeQuality,
    EvidenceCategory,
    EvidenceFamily,
    ObservationScope,
)
from .repository_policy import RESIDUAL_FAMILY_SUFFIX

DEVTOOLS_OWNER = "E3.DevTools"
DEVTOOLS_PREFIX = "os_organism/E3/devtools/"
COMMS_HARNESS_OWNER = "E3.CommsHarness"
COMMS_HARNESS_PREFIX = "os_organism/E3/comms_harness/"
#: Static UI root (Node suites); pytest evidence since BL-163 AP-5 WO-5-B, the
#: product's external-consumer ledger under `tests/`.
UI_OWNER = "EC.UI"
UI_ROOT = "os_organism/EC/ui"

IMPORT_BOUNDARY_CHECKER = "tools/check_import_boundaries.py"

#: BL-205 WO-X-7a (PL ruling 2): the documents a program reads as input, so that
#: a change to their bytes changes what the system does. Exact repository paths;
#: each entry is ruled by the PL one by one, with its consumer, the invariant it
#: protects and the evidence. Not a place for documents a test merely reads.
#: `planner.is_documentation` plans a listed document like code, as source and as
#: target of a change; the hygiene Family keeps its line-ending protection (PL
#: ruling 11). Empty by PL ruling 10 (2026-12-13): the Assessment instrument
#: documents (Judge rubrics, repository case READMEs) select no test; the terminal
#: T3 runs the Assessment world in full whatever changed.
SYSTEM_CRITICAL_DOCUMENTS: tuple[str, ...] = ()
#: Documentation by exact repository-root path although not Markdown (PL ruling 12).
#: Legal review and release integrity do not run through test selection.
ROOT_DOCUMENTATION: frozenset[str] = frozenset({"LICENSE", "NOTICE"})


#: Every path the EOL policy declares a line ending for: the `eol=` rules of the
#: root `.gitattributes`, the hooks folder (`.githooks/.gitattributes`:
#: `* text eol=lf`), and the two files that declare the policy. Kept equal to the
#: `eol=` patterns of the product's `.gitattributes` files, except `*.md`:
#: documentation selects no test (BL-205 PL rulings 2 and 11); a system-critical
#: document keeps its exact trigger.
EOL_POLICY_SURFACE: tuple[str, ...] = (
    *(f"**/*.{ext}" for ext in (
        "py", "json", "jsonl", "yaml", "yml", "sh", "bash", "ps1", "cmd", "bat",
    )),
    ".githooks/**", ".gitattributes", ".githooks/.gitattributes",
    *SYSTEM_CRITICAL_DOCUMENTS,
)

#: owner -> (residual Family id, owned folder). One entry per complete owner whose
#: folder carries pytest evidence; `catalog.require_structural_ownership` refuses a
#: complete owner that has neither this nor a blocking whole-folder member.
RESIDUAL_ROOTS: dict[str, tuple[str, str]] = {
    "M2": ("m2" + RESIDUAL_FAMILY_SUFFIX, "os_organism/M2"),
    "S1": ("s1" + RESIDUAL_FAMILY_SUFFIX, "os_organism/EC/file_service"),
    DEVTOOLS_OWNER: ("e3_devtools" + RESIDUAL_FAMILY_SUFFIX, DEVTOOLS_PREFIX.rstrip("/")),
    COMMS_HARNESS_OWNER: ("e3_comms_harness" + RESIDUAL_FAMILY_SUFFIX, COMMS_HARNESS_PREFIX.rstrip("/")),
    UI_OWNER: ("ec_ui" + RESIDUAL_FAMILY_SUFFIX, UI_ROOT),
}

#: The domain each residual's oracle structurally has (`tests/quality/
#: test_evidence_category.py` derives it from what the folder holds), and any
#: trigger beyond the package marker.
_RESIDUAL_DOMAIN: dict[str, tuple[EvidenceCategory, ObservationScope, tuple[str, ...]]] = {
    "M2": (EvidenceCategory.PRODUCT, ObservationScope.NOT_ASSESSED, ()),
    "S1": (EvidenceCategory.PRODUCT, ObservationScope.NOT_ASSESSED, ()),
    DEVTOOLS_OWNER: (EvidenceCategory.PRODUCT, ObservationScope.NOT_ASSESSED, ()),
    # BL-205 WO-3-G (PL E-12, R5): the harness's production modules, which only
    # its own folder's tests exercise; `e3.comms_harness_capture` triggers them
    # too, but as a self-test Family it is no Product evidence.
    COMMS_HARNESS_OWNER: (EvidenceCategory.DEVINFRA, ObservationScope.REPO_WIDE, tuple(
        f"{COMMS_HARNESS_PREFIX}{name}.py" for name in ("capture", "diff", "measure", "run_battery", "tokenize")
    )),
    UI_OWNER: (EvidenceCategory.PRODUCT, ObservationScope.NOT_ASSESSED, ()),
}

DEVTOOLS_HYGIENE_ID = "e3_devtools.repository_hygiene"
MASTER_GUARD_HOOKS_ID = "e3_devtools.master_guard_hooks"
OWNER_FAMILY_IDS: tuple[str, ...] = (
    DEVTOOLS_HYGIENE_ID,
    MASTER_GUARD_HOOKS_ID,
    *(family_id for family_id, _root in RESIDUAL_ROOTS.values()),
)


def residual_family(owner: str) -> EvidenceFamily:
    family_id, root = RESIDUAL_ROOTS[owner]
    category, scope, extra = _RESIDUAL_DOMAIN[owner]
    return EvidenceFamily(
        schema_version=SCHEMA_VERSION,
        id=family_id,
        property=f"Every test under {root}/ is owned by its complete owner {owner} and runs whenever that owner is swept, including a test added after the catalog was written.",
        owner=owner,
        evidence_category=category,
        observation_scope=scope,
        # The package's own `__init__.py`: an edit there changes how every test
        # below it imports, so the whole folder is the honest answer. Beyond the
        # declared extras (`_RESIDUAL_DOMAIN`), any other path reaches this
        # Family only through the owner sweep.
        triggers=(f"{root}/__init__.py", *extra),
        edge_quality=EdgeQuality.EXPLICIT,
        fallback=f"OWNER:{owner}",
        semantic_proof_required=True,
        non_vacuity_required=False,
        members=(),
    )


def owner_families() -> tuple[EvidenceFamily, ...]:
    return (
        # The two product hygiene oracles: line endings over every path the EOL
        # policy declares, and the import-boundary baseline, which a new import
        # in any Python module can break.
        EvidenceFamily(
            schema_version=SCHEMA_VERSION,
            id=DEVTOOLS_HYGIENE_ID,
            property="Tracked text keeps its declared line endings and no production module crosses a declared import boundary.",
            owner=DEVTOOLS_OWNER,
            evidence_category=EvidenceCategory.PRODUCT,
            observation_scope=ObservationScope.NOT_ASSESSED,
            triggers=(
                IMPORT_BOUNDARY_CHECKER,
                *EOL_POLICY_SURFACE,
            ),
            edge_quality=EdgeQuality.EXPLICIT,
            fallback=f"OWNER:{DEVTOOLS_OWNER}",
            semantic_proof_required=True,
            non_vacuity_required=False,
            members=(),
        ),
        # The master guard in the tracked hooks, proven on their own bytes.
        EvidenceFamily(
            schema_version=SCHEMA_VERSION,
            id=MASTER_GUARD_HOOKS_ID,
            property="A direct commit on master is refused, break-glass is refused without a reason and audited with one, and lane commits and the prepared merge source pass the guard.",
            owner=DEVTOOLS_OWNER,
            evidence_category=EvidenceCategory.PRODUCT,
            observation_scope=ObservationScope.NOT_ASSESSED,
            triggers=(".githooks/**",),
            edge_quality=EdgeQuality.EXPLICIT,
            fallback=f"OWNER:{DEVTOOLS_OWNER}",
            semantic_proof_required=True,
            non_vacuity_required=False,
            members=(),
        ),
        *(residual_family(owner) for owner in sorted(RESIDUAL_ROOTS)),
    )
