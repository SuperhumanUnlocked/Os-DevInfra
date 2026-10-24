"""The registered capability Families — one per capability, deliberately.

Each of these roots matched no owner boundary and no Family, so every change
inside them planned `UNMAPPED_CHANGED_PATH` -> GLOBAL. Wave 0 (BL-138 AP-3.2)
registered Registry, Router and runtime Config; wave 1 (AP-3b) adds WorkerBee,
Device Agents and MK; wave 2 (AP-3b WO-6) adds the contracts package. AP-1 and
AP-3b measured the fallback each was paying: 40/733, 67/263 and 55/428 tracked
paths and collected nodes for the wave-1 three, on top of 40/244, 41/195 and
14/80 for wave 0, and 20/552 for contracts.

**Why one Family per capability.** The boundary selects every Family it blocks
on together, so splitting a capability into several Families would multiply
Families without changing one test that executes. Smallest sufficient set is
therefore one each — the same argument `catalog_bootstrap.py` records, and the
same shape: a prefix trigger and a member that selects the module root.

**Why the completeness is structural rather than enumerated.** The trigger is a
prefix and the member selects the directory, so a module or test added under one
of these prefixes later is both triggered and executed the day it lands — with
no catalog edit, and therefore no `CATALOG_CHANGE` broadening for the next AP in
that capability. Enumerating files would have made `complete=True` a claim that
decays silently on the first new file.

**These boundaries are separate on purpose.** One `EC` boundary over all of them
would contain a Registry change by running the Router, WorkerBee and Device
Agent suites too, which is the cost this registration exists to remove. EC is a
set of bounded capabilities, never one boundary.

The known limits, all deliberate and all fail-closed:

  * A prefix trigger can never satisfy the planner's introduced-completeness
    check, which demands an exact trigger. A NEW file under one of these
    prefixes whose path is also *structural* (an `adapter`/`adapters`,
    `contract`/`contracts`, `provider`/`providers` or `route`/`routes` path
    component, or a stem ending in `_adapter`/`_contract`/`_provider`/`_route`)
    still broadens to GLOBAL. `Gepetto/EC/router/api/routes.py` is safe — the
    check reads path components and the stem, and `routes.py` matches neither —
    but a future `Gepetto/EC/router/adapters/` would not be.
  * Evidence about these capabilities that lives OUTSIDE their prefix is not
    covered by the directory member. `Gepetto/tests/test_dto_discipline.py`
    reads five Router API modules and is the reason
    `cross.ui_endpoint_dto_discipline` had to land in the same change: without
    it a Router API edit would become bounded and silently stop running the
    cross-domain DTO oracle.
  * Explicit B-only WIRING selectors declare `tier_b`; mixed ORACLE roots do
    not. Any `live` or `process` exemption still needs its own declaration.
  * **A capability that is also a library needs a second Family.** WorkerBee and
    MK are consumed from outside their roots -- seven MK modules and four
    WorkerBee modules, several by production code in S1, M2, Router,
    persistence and E3. AP-3b measured boundaries-alone losing every one of
    those consumers, so `cross.worker_tool_surface` and
    `cross.governance_library_surface` in `catalog_shared.py` keep the consumed
    API on GLOBAL while the internals stay bounded. Same lesson as
    `cross.ui_endpoint_dto_discipline`, applied before the fact.
  * **Under `Gepetto/EC/contracts/` the structural limit is total, not partial.**
    `contracts` is itself one of the planner's structural path components, so
    *every* ADDED file under this prefix broadens to GLOBAL — not only one named
    `adapters/` or `_provider.py`, as under the other five prefixes. The boundary
    bounds modification of the declaration authority; it never bounds an
    introduction into it. Measured and deliberate: for the package that declares
    the vocabulary everything else projects, a new declaration earning the full
    run is the right default, and the limit is recorded here so it is known
    rather than discovered.
  * **The contracts package is a capability that is also a library**, and by far
    the most consumed one: 8 of its 9 source modules are imported from outside
    the root. Five of the eight are already triggers of existing cross-domain
    Families (`cross.tool_catalog`, `cross.capability_manifest` -- merged into
    `shared.tool_catalog_contract` by BL-147 AP-2 --
    `cross.governance_diagnostics`, `cross.failure_vocabulary`,
    `shared.input_bound_parity`), so the boundary does not cut their consumers
    off. The remaining three — `__init__.py`, `domains/__init__.py` and
    `governance_vocab.py` — carry no Family of their own and their consumers ARE
    lost to this boundary until `cross.contract_declaration_surface` lands in
    `catalog_shared.py` alongside it, same shape as the two families above. Not
    an accepted loss: an ordered one, inside one wave-2 acceptance.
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
from .worlds import pytest_provider_for

PYTEST_PROVIDER = "pytest"

REGISTRY_OWNER = "EC.Registry"
ROUTER_OWNER = "EC.Router"
CONFIG_OWNER = "Gepetto.Config"
WORKERBEE_OWNER = "EC.WorkerBee"
DEVICE_AGENTS_OWNER = "EC.DeviceAgents"
MK_OWNER = "MK"
CONTRACTS_OWNER = "EC.Contracts"
MAINHOST_LIFECYCLE_OWNER = "EC.MainHostLifecycle"
PROFILES_OWNER = "EC.Profiles"

# The one path prefix each boundary owns. Trailing slash: `owner_for_path` does a
# plain `startswith`, and without it a sibling `Gepetto/EC/routerkit/` would be
# silently claimed by this owner.
REGISTRY_PREFIX = "Gepetto/EC/registry/"
ROUTER_PREFIX = "Gepetto/EC/router/"
CONFIG_PREFIX = "Gepetto/config/"
WORKERBEE_PREFIX = "Gepetto/EC/workerbee/"
DEVICE_AGENTS_PREFIX = "Gepetto/EC/device_agents/"
MK_PREFIX = "Gepetto/MK/"
CONTRACTS_PREFIX = "Gepetto/EC/contracts/"
MAINHOST_LIFECYCLE_PREFIX = "Gepetto/EC/mainhost_lifecycle/"
PROFILES_PREFIX = "Gepetto/EC/profiles/"

# The module roots, used as the member selectors. Deliberately the whole tree and
# not `.../tests`: a suite added in a future subpackage is then covered without a
# catalog edit, which is the property `complete=True` rests on.
REGISTRY_ROOT = "Gepetto/EC/registry"
ROUTER_ROOT = "Gepetto/EC/router"
CONFIG_ROOT = "Gepetto/config"
WORKERBEE_ROOT = "Gepetto/EC/workerbee"
DEVICE_AGENTS_ROOT = "Gepetto/EC/device_agents"
MK_ROOT = "Gepetto/MK"
CONTRACTS_ROOT = "Gepetto/EC/contracts"
MAINHOST_LIFECYCLE_ROOT = "Gepetto/EC/mainhost_lifecycle"
PROFILES_ROOT = "Gepetto/EC/profiles"

CAPABILITY_FAMILY_IDS: tuple[str, ...] = (
    "config.runtime_configuration_contract",
    "ec_contracts.declaration_authority",
    "ec_device_agents.target_launch_contract",
    "ec_mainhost_lifecycle.process_lifecycle_authority",
    "ec_profiles.desired_release_convergence",
    "ec_registry.instance_lifecycle_authority",
    "ec_router.runtime_orchestration",
    "ec_workerbee.tool_execution_contract",
    "mk.governance_authority",
)

CAPABILITY_PREFIXES: dict[str, str] = {
    REGISTRY_OWNER: REGISTRY_PREFIX,
    ROUTER_OWNER: ROUTER_PREFIX,
    CONFIG_OWNER: CONFIG_PREFIX,
    WORKERBEE_OWNER: WORKERBEE_PREFIX,
    DEVICE_AGENTS_OWNER: DEVICE_AGENTS_PREFIX,
    PROFILES_OWNER: PROFILES_PREFIX,
    MK_OWNER: MK_PREFIX,
    CONTRACTS_OWNER: CONTRACTS_PREFIX,
    MAINHOST_LIFECYCLE_OWNER: MAINHOST_LIFECYCLE_PREFIX,
}


# Independently verified product markers; only these explicit WIRING selectors
# are wholly T3-only. A directory or mixed selector must never inherit the flag.
TIER_B_WIRING_SELECTORS = frozenset({
    "Gepetto/E3/assessment/tests/test_method_v2_runner.py::test_canonical_or_null_quantization_projects_unchanged",
    "Gepetto/EC/router/tests/test_api_clients.py",
    "Gepetto/EC/router/tests/test_api_profiles.py",
    "Gepetto/EC/router/tests/test_dto_factory.py",
    "Gepetto/M2/tests/test_profiles_api.py",
    "Gepetto/M2/tests/test_worker_discovery.py",
})


def _capability_family(
    family_id: str, owner: str, root: str, prop: str,
    *,
    wiring: tuple[str, ...] = (),
) -> EvidenceFamily:
    """One ORACLE for the partition; `wiring` for the callers outside it.

    BL-138 AP-3c WO-4b, PL ruling 2026-09-03 option B. The registration contract
    used to be "one Family, one member, the module root", and that member carries
    the whole completeness argument: the trigger covers every tracked path under
    the prefix, and the member covers every collected node under it. Nothing about
    that changes here -- the ORACLE is still exactly the root, still exactly one,
    still inside the prefix, and the partition is still proved from it alone.

    What is new is that a capability may also name its CONSUMERS. WO-4 measured
    what the old shape cost: `EC/registry/store.py` is imported by thirteen
    production modules, eight of them outside the Registry, and a bounded plan ran
    244 nodes while nine of its seventeen consumer suites never executed. The
    consumers cannot be ORACLEs -- they prove the module still serves its caller,
    not that the Registry's own property holds -- and they cannot live inside the
    prefix, because anything inside is already covered by the root member and
    naming it again would be a duplicate claim.

    So WIRING members are permitted, must be INDEPENDENT, and must lie OUTSIDE the
    prefix. `test_capability_catalog.py` enforces exactly that, and computes the
    partition from ORACLE members only -- which is stricter than before, because
    foreign coverage now provably cannot prop a partition up. The same split
    `_m2_family` names for M2 and `catalog_scoped._family` for the scoped set.
    """
    return EvidenceFamily(
        schema_version=SCHEMA_VERSION,
        id=family_id,
        property=prop,
        owner=owner,
        evidence_category=EvidenceCategory.PRODUCT,
        # BL-138 AP-10 WO-A. Every Family this module builds is shipped-runtime
        # evidence: each one's triggers and member evidence lie wholly inside the
        # import closure of the launchers in `Gepetto/bin/` and the service table
        # in `EC/bootstrap/facts.py`. Constant rather than a parameter because a
        # per-call value here would be 7 copies of one fact -- and it is not
        # trusted: `tests/test_evidence_category.py` re-derives the category of
        # all 88 Families structurally and fails on any difference.
        observation_scope=ObservationScope.NOT_ASSESSED,
        triggers=(f"{root}/**",),
        edge_quality=EdgeQuality.DERIVABLE_COMPLETE,
        fallback=f"OWNER:{owner}",
        semantic_proof_required=True,
        non_vacuity_required=False,
        members=(
            EvidenceMember(
                f"pytest:{root}",
                PYTEST_PROVIDER,
                MemberRole.ORACLE,
                MemberDerivation.INDEPENDENT,
            ),
            # BL-147 AP-1b: a caller suite under a world root runs in that world
            # (`worlds.pytest_provider_for`); every other caller stays plain pytest.
            *(
                EvidenceMember(
                    f"{pytest_provider_for(selector)[1]}:{selector}",
                    pytest_provider_for(selector)[0],
                    MemberRole.WIRING,
                    MemberDerivation.INDEPENDENT,
                    deselected_markers=("tier_b",) if selector in TIER_B_WIRING_SELECTORS else (),
                )
                for selector in wiring
            ),
        ),
    )


def capability_families() -> tuple[EvidenceFamily, ...]:
    """The registered EC capability Family set."""
    return (
        _capability_family(
            "ec_registry.instance_lifecycle_authority",
            REGISTRY_OWNER,
            REGISTRY_ROOT,
            "The Registry is the single enforcing writer of runtime instance "
            "identity and lifecycle status: membership, transitions, idempotency "
            "and the RUNNING endpoint invariant hold for every write, and the "
            "schema its migrations produce is the one its stores read.",
            # Foreign consumer assertions stay file/class scoped so Registry
            # edits retain their callers without adding foreign-root triggers.
            # Consumers inside the prefix are already covered by the root oracle.
            wiring=(
                "Gepetto/E3/assessment/tests/test_method_v2_runner.py::test_canonical_or_null_quantization_projects_unchanged",
                # BL-157 AP-3A: the Assessment->EC projection proves itself against
                # live intake, generatability and the generated command, so an
                # intake or generator change must re-run it.
                "Gepetto/E3/assessment/tests/test_ec_projection.py",
                "Gepetto/EC/profiles/tests/test_cli.py",
                "Gepetto/EC/profiles/tests/test_provisioning.py",
                "Gepetto/EC/profiles/tests/test_reconcile.py",
                "Gepetto/EC/device_agents/tests/test_qualified_launch.py",
                "Gepetto/EC/router/tests/test_control_reconciliation.py",
                "Gepetto/EC/router/tests/test_host_shutdown.py",
                "Gepetto/EC/router/tests/test_ollama_lifecycle.py",
                "Gepetto/EC/router/tests/test_qualified_launch.py",
                "Gepetto/EC/router/tests/test_readiness_evaluation.py",
                "Gepetto/EC/router/tests/test_refresh_and_availability.py",
                "Gepetto/EC/router/tests/test_restart_matrix.py",
                "Gepetto/EC/router/tests/test_start_gate.py",
                "Gepetto/EC/router/tests/test_stop_resolution.py",
                "Gepetto/persistence/tests/test_recovery.py::TestRegistrySeedWiring",
                "Gepetto/persistence/tests/test_semantic_export_gate.py::TestBindingCompleteness",
                "Gepetto/persistence/tests/test_boot_semantic_emission.py::TestPreflightBoot",
                # BL-152 AP-4 (F152-09). Three reviewed relations into the
                # Registry, each pinned at the class that asserts the relation
                # itself rather than at a suite that merely touches the
                # consumer: the reconciler reads THIS store's authority check,
                # the Router's deploy state is a comparison against THIS
                # launch_schema's `profile_revision`, and the start gate
                # refuses on the generator's own verdict and named field.
                "Gepetto/EC/profiles/tests/test_reconcile_authority.py::TestReconcileAllIsBoundToTheAuthorityRule",
                "Gepetto/EC/router/tests/test_deploy_state.py::TestTheStateReasonMatrix",
                "Gepetto/EC/router/tests/test_deploy_gate.py::TestTheInTaskGate",
                "Gepetto/EC/router/tests/test_api_clients.py",
                "Gepetto/EC/router/tests/test_api_profiles.py",
                "Gepetto/EC/router/tests/test_bootstrap.py",
                "Gepetto/EC/router/tests/test_dto_factory.py",
                "Gepetto/EC/router/tests/test_health.py",
                "Gepetto/EC/router/tests/test_s2_registry.py",
                "Gepetto/EC/workerbee/tests/test_bl077_ap3_profile_contract.py",
                "Gepetto/M2/tests/test_ap10_m2_routing.py",
                "Gepetto/M2/tests/test_bl077_ap2_instance_selection.py",
                "Gepetto/M2/tests/test_bl077_ap3_bundle_contract.py",
                "Gepetto/M2/tests/test_bl077_ap4a_max_tokens_cap.py",
                "Gepetto/M2/tests/test_dynamic_endpoint.py",
                "Gepetto/M2/tests/test_execution_router.py",
                "Gepetto/M2/tests/test_governance_bundle.py",
                "Gepetto/M2/tests/test_m2_execution_integration.py",
                "Gepetto/M2/tests/test_profiles_api.py",
                "Gepetto/M2/tests/test_worker_discovery.py",
            ),
        ),
        _capability_family(
            "ec_router.runtime_orchestration",
            ROUTER_OWNER,
            ROUTER_ROOT,
            "The Router turns runtime configuration and API requests into "
            "deterministic orchestration decisions: profile resolution, launch "
            "and stop transitions, health projection and the UI-facing DTOs it "
            "returns are pure functions of configuration and observed state.",
        ),
        _capability_family(
            "config.runtime_configuration_contract",
            CONFIG_OWNER,
            CONFIG_ROOT,
            "Runtime configuration loading obeys declared precedence, validates "
            "against its schema, and resolves every declared environment key to "
            "one value or a refusal - never to a silent default.",
        ),
        _capability_family(
            "ec_workerbee.tool_execution_contract",
            WORKERBEE_OWNER,
            WORKERBEE_ROOT,
            "WorkerBee projects the canonical tool catalogue into worker calls "
            "and projects worker results back: the schema it exposes, the subset "
            "it filters, the governance fields it strips and the retry semantics "
            "it reports are all functions of the declared catalogue.",
        ),
        _capability_family(
            "ec_device_agents.target_launch_contract",
            DEVICE_AGENTS_OWNER,
            DEVICE_AGENTS_ROOT,
            "The device agent turns a qualified launch request into a target "
            "operation: spec resolution, override validation and failure "
            "reporting are deterministic in the request and the target's "
            "declared specs, and no outcome is unexplained.",
            wiring=(
                "Gepetto/EC/registry/tests/test_generator_vllm.py::TestVerifySpecs",
                "Gepetto/EC/registry/tests/test_generator_tensorrt.py",
                "Gepetto/EC/registry/tests/test_generator_identity.py",
                "Gepetto/EC/profiles/tests/test_cli.py",
                "Gepetto/EC/profiles/tests/test_contracts.py::TestVocabularyStaysInStepWithTheDeployPort",
                "Gepetto/EC/profiles/tests/test_reconcile.py::TestAggregation",
                "Gepetto/EC/router/tests/test_runtime_observation_client.py",
                "Gepetto/EC/router/tests/test_restart_matrix.py",
                "Gepetto/EC/mainhost_lifecycle/tests/test_models.py::TestBl143Parity::test_device_agent_mirror_uses_the_same_presence_values",
            ),
        ),
        _capability_family(
            "ec_profiles.desired_release_convergence",
            PROFILES_OWNER,
            PROFILES_ROOT,
            "The profile reconciler is the single converger of Registry truth "
            "onto devices: the client universe is exactly bindings u EC, a "
            "release that does not fully generate reaches no device, a state "
            "root inside a checkout mutates nothing, and repeating a run on an "
            "unchanged world changes nothing.",
            # These consumers prove reconcile-hook compatibility and campaign
            # isolation, not convergence; they supplement the root oracle.
            wiring=(
                "Gepetto/EC/bootstrap/tests/test_campaign_reconcile.py::TestIsolation",
                "Gepetto/EC/registry/tests/test_tooling_client_fk.py",
                "Gepetto/EC/registry/tests/test_tooling_reconcile_hook.py",
                # BL-152 AP-4 (F152-09). The two consumers of this package's
                # vocabulary and of its one bundle entry. The Registry write
                # hook must report in `ClientSyncStatus` / `ProfileSyncStatus`
                # rather than in prose, and the Router's D6 route must carry
                # the reconciler's verdict verbatim — it has no second deploy
                # implementation to fall back on.
                "Gepetto/EC/registry/tests/test_reconcile_authority.py::TestHookSelection",
                "Gepetto/EC/router/tests/test_client_deploy.py::TestTypedOutcomes",
            ),
        ),
        _capability_family(
            "mk.governance_authority",
            MK_OWNER,
            MK_ROOT,
            "MK governance is the single authority for client identity, "
            "bindings, approvals and their reconstruction: every stored decision "
            "is derivable from its recorded inputs, and the export it produces "
            "reconstructs the state it came from.",
        ),
        _capability_family(
            "ec_contracts.declaration_authority",
            CONTRACTS_OWNER,
            CONTRACTS_ROOT,
            "The contracts package is the single declaration authority for tool, "
            "domain, capability, governance and failure vocabulary: what it "
            "declares is what every adapter, worker and router projects.",
        ),
        _capability_family(
            "ec_mainhost_lifecycle.process_lifecycle_authority",
            MAINHOST_LIFECYCLE_OWNER,
            MAINHOST_LIFECYCLE_ROOT,
            "MainHost lifecycle authority observes physical presence and ownership "
            "as separate axes, serializes mutating operations through one "
            "reclaimable guard, and never mutates on a stale, foreign, or "
            "unverifiable holder.",
            # START still constructs CampaignLock via the bootstrap cutover
            # facade. The lock suite lives outside this prefix and is the
            # evidenced consumer of the promoted guard.
            wiring=(
                "Gepetto/EC/bootstrap/tests/test_campaign.py::TestCampaignLockLifecycle",
                "Gepetto/EC/bootstrap/tests/test_main.py",
                "Gepetto/EC/bootstrap/tests/test_lock.py",
            ),
        ),
    )
