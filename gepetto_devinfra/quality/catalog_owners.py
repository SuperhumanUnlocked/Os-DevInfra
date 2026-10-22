"""Complete-owner residual Families and the E3.DevTools / E3.CommsHarness owners.

A complete owner promises that nothing under its folder is unowned. Naming test
files cannot keep that promise for a file added later, so each such owner has a
residual Family whose one member is the whole folder: every test under it is owned
the moment it exists, and the planner runs it whenever it sweeps the owner
(`catalog.residual_family_ids`). Pytest collects a directory and a file inside it
once, so a sweep pays only for tests no other member already runs.

The residual Family is deliberately NOT a blocking Family of its boundary. The
blocking/peer partition proofs (`TestM2CompletenessPartition`,
`TestS1CompletenessPartition`) measure what the named Families own; a member that
owns everything would make every one of them vacuous. The planner adds it to an
owner sweep on its own account instead.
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
from .repository_policy import RESIDUAL_FAMILY_SUFFIX

DEVTOOLS_OWNER = "E3.DevTools"
DEVTOOLS_PREFIX = "Gepetto/E3/devtools/"
COMMS_HARNESS_OWNER = "E3.CommsHarness"
COMMS_HARNESS_PREFIX = "Gepetto/E3/comms_harness/"

EOL_POLICY_TESTS = "Gepetto/E3/devtools/tests/test_eol_policy.py"
IMPORT_BOUNDARY_TESTS = "Gepetto/E3/devtools/tests/test_import_boundaries.py"
IMPORT_BOUNDARY_CHECKER = "tools/check_import_boundaries.py"

#: owner -> (residual Family id, owned folder). One entry per complete owner whose
#: folder carries pytest evidence; `catalog.require_structural_ownership` refuses a
#: complete owner that has neither this nor a blocking whole-folder member.
RESIDUAL_ROOTS: dict[str, tuple[str, str]] = {
    "M2": ("m2" + RESIDUAL_FAMILY_SUFFIX, "Gepetto/M2"),
    "S1": ("s1" + RESIDUAL_FAMILY_SUFFIX, "Gepetto/EC/file_service"),
    DEVTOOLS_OWNER: ("e3_devtools" + RESIDUAL_FAMILY_SUFFIX, DEVTOOLS_PREFIX.rstrip("/")),
    COMMS_HARNESS_OWNER: ("e3_comms_harness" + RESIDUAL_FAMILY_SUFFIX, COMMS_HARNESS_PREFIX.rstrip("/")),
}

#: The domain each residual's oracle structurally has (`tests/quality/
#: test_evidence_category.py` derives it from what the folder holds), and any
#: trigger beyond the package marker. The devtools folder holds product release
#: oracles beside the two hygiene oracles classified devinfra, so its residual is
#: one oracle over both domains (P6); `.gitattributes` is the EOL oracle's subject.
_RESIDUAL_DOMAIN: dict[str, tuple[EvidenceCategory, ObservationScope, tuple[str, ...]]] = {
    "M2": (EvidenceCategory.PRODUCT, ObservationScope.NOT_ASSESSED, ()),
    "S1": (EvidenceCategory.PRODUCT, ObservationScope.NOT_ASSESSED, ()),
    DEVTOOLS_OWNER: (EvidenceCategory.CROSS, ObservationScope.NOT_ASSESSED, (".gitattributes",)),
    COMMS_HARNESS_OWNER: (EvidenceCategory.DEVINFRA, ObservationScope.REPO_WIDE, ()),
}

DEVTOOLS_HYGIENE_ID = "e3_devtools.repository_hygiene"
OWNER_FAMILY_IDS: tuple[str, ...] = (
    DEVTOOLS_HYGIENE_ID,
    *(family_id for family_id, _root in RESIDUAL_ROOTS.values()),
)


def _oracle(selector: str) -> EvidenceMember:
    return EvidenceMember(
        f"pytest:{selector}", "pytest", MemberRole.ORACLE, MemberDerivation.INDEPENDENT,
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
        # below it imports, so the whole folder is the honest answer. Any other
        # path reaches this Family only through the owner sweep.
        triggers=(f"{root}/__init__.py", *extra),
        edge_quality=EdgeQuality.EXPLICIT,
        fallback=f"OWNER:{owner}",
        semantic_proof_required=True,
        non_vacuity_required=False,
        members=(_oracle(root),),
    )


def owner_families() -> tuple[EvidenceFamily, ...]:
    return (
        # The two product hygiene oracles. A node may be owned twice, so they stay
        # members of `dev.consumer_map_parity` / `dev.ownership_ratchet` as well;
        # those Families keep carrying the repository-wide triggers.
        EvidenceFamily(
            schema_version=SCHEMA_VERSION,
            id=DEVTOOLS_HYGIENE_ID,
            property="Tracked text keeps its declared line endings and no production module crosses a declared import boundary.",
            owner=DEVTOOLS_OWNER,
            # Derived, not chosen: both oracles are classified devinfra, and both
            # read the tracked tree.
            evidence_category=EvidenceCategory.DEVINFRA,
            observation_scope=ObservationScope.REPO_WIDE,
            triggers=(EOL_POLICY_TESTS, IMPORT_BOUNDARY_TESTS, IMPORT_BOUNDARY_CHECKER),
            edge_quality=EdgeQuality.EXPLICIT,
            fallback=f"OWNER:{DEVTOOLS_OWNER}",
            semantic_proof_required=True,
            non_vacuity_required=False,
            members=(_oracle(EOL_POLICY_TESTS), _oracle(IMPORT_BOUNDARY_TESTS)),
        ),
        *(residual_family(owner) for owner in sorted(RESIDUAL_ROOTS)),
    )
