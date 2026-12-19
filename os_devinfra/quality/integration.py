"""Plan, execute, assemble, and validate evidence for one prepared candidate."""

from __future__ import annotations

from .repository_policy import product_catalog, PRODUCT, DEVINFRA

import argparse
import os
import hashlib
import json
import shutil
import stat
import subprocess  # noqa: F401 - the tests' git seam (`integration.subprocess.run`)
import sys
import time
import traceback
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path
from typing import Any, Mapping, Self, Sequence

from .catalog import (
    FULL_PYTEST_PROVIDER,
    PYTEST_PROVIDER,
    EvidenceCatalog,
    candidate_catalog,
)
from .contracts import (
    SCHEMA_VERSION,
    Attestation,
    ChangeKind,
    ChangeSet,
    EvidencePlan,
    ExecutionContext,
    GateLevel,
    MemberRef,
    PlanLifecycle,
    PlanReason,
    PrivilegeLevel,
    ProviderBatch,
    ProviderOutcome,
    ReasonCode,
    member_is_bound,
)
from .execution import (
    EXIT_ERROR,
    ExecutionReceipt,
    PhaseClock,
    ProviderRun,
    TimeoutDecision,
    _BatchProgress,
    accept_batch_timeout,
    _batch_basis,
    _batch_identity,
    _publish_receipt,
    _bounded_diagnostic,
    _utc_now,
    _write_atomic,
    assemble_receipt,
    block_on_state_drift,
    bounded_git,
    build_provider_invocation,
    catalog_digest_causes,
    context_field_diff,
    emit_result_block,
    family_domains,
    full_pytest_deselected,
    mint_run_id,
    provider_launch,
    provider_timeout,
    receipt_blocks,
    record_timing,
    recheck_world_environment,
    require_world_coverage,
    run_bounded,
    node_addressed_batch,
    planned_workers,
    run_bracketed_batch,
    worker_policy_line,
    world_batch_context,
)
from .gate_environment import admit_gate_environment
from .gate_timing import STORE_BLOCKED, BatchReport, close_run, comparable_walls, plan_seconds
from .identity import (
    ContractError,
    canonical_json,
    parse_contract_json,
    digest_payload,
    require_schema,
    strict_object,
    validate_digest,
)
from .member_coverage import (
    PYTEST_FAMILY_PROVIDERS,
    T3_TEMP_ROOT,
    lane_key,
    node_trace_path,
    prepare_node_trace,
    provider_environment,
    t3_artifact_name,
)
from .planner import (
    changed_executable_tests,
    changed_surface_paths,
    committed_consumer_map,
    eligible_for_omission,
    omissible_family_ids,
    plan_development,
    plan_notes,
    require_plan_completeness,
    supplemental_only_family_ids,
)
from .source import collect_development_changeset
from .t3_cleanup import (
    KIND_BUNDLE,
    KIND_PLAN,
    KIND_RECEIPT,
    KIND_TEMP,
    CleanupError,
    common_directory,
    contain_attempt,
    packaged_powershell,
    packaged_powershell_warning,
    produce,
    require_registered_receipt,
)
from .temp_root import (
    binds_t3_run,
    binds_temp_root,
    pinned_t3_run,
    pinned_temp_root,
    resolve_temp_root,
)
from .world_environment import world_environment_check
from .worlds import WORLD_PROVIDERS, DependencyDeltas, production_dependency_deltas

#: The per-batch basetemp root `T3_TEMP_ROOT` (`member_coverage`), one of
#: `execution.STATE_TEMP_ROOTS`, also holds the batch's node trace group.
#: A T3 pytest-family batch runs `-n auto`, although its context states
#: `serialized=True` (which at T3 means the run control, not the workers). The
#: plan line and the execution line both read the policy from this one value.
T3_PARALLEL_PYTEST = True
#: BL-147 AP-4 WO-4-D (PL R3), BL-206 AP-A3. A T3 basetemp is TRANSIENT on PASS
#: (removed once the receipt is published). Otherwise it is its run's until the
#: run's terminal cleanup (`t3_cleanup`): RELEASED removes it, an ABORTED run's
#: stays until the next T3. No T3 batch prunes another run's basetemp.


def t3_basetemp(plan: EvidencePlan, batch: ProviderBatch) -> Path:
    """`<temp root>/gepetto-t3/lane-<id>[-elevated]/<run16>-<batch token>`.

    `<temp root>` is `temp_root.resolve_temp_root()` (BL-203); `<run16>` is the
    bound T3 run's (`temp_root.pinned_t3_run`, BL-206 AP-A3), so no two runs share
    a basetemp. Refused without a bound run. `plan` names the batch's plan; the
    run locks exactly one.
    """
    del plan
    return (
        resolve_temp_root()
        / T3_TEMP_ROOT
        / lane_key(batch.required_context)
        / t3_artifact_name(batch)
    )


def _clear_readonly_and_retry(func: Any, path: str, exc: BaseException) -> None:
    """`rmtree` `onexc`: Git writes its object files read-only on Windows (BL-203).

    Only a refused `unlink`/`rmdir` of an entry rmtree itself reached inside the
    tree is retried, after clearing that entry's own read-only bit; the chmod
    never follows a link, so a link's target is never altered. A file with
    more than one hard link is skipped: NTFS keeps the read-only bit per file,
    not per name, so clearing it would alter the other names, which may lie
    outside the tree (a local `git clone` hard-links its objects). Anything
    else stays best effort, as `ignore_errors=True` was.
    """
    if func not in (os.unlink, os.rmdir) or not isinstance(exc, PermissionError):
        return
    try:
        if os.lstat(path).st_nlink > 1:
            return
        os.chmod(path, stat.S_IWRITE, follow_symlinks=False)
        func(path)
    except OSError:
        pass


def _remove_basetemp(target: Path) -> None:
    """Remove one basetemp tree, read-only entries included.

    rmtree removes a symlink or junction inside the tree as a link and never
    descends into it, and refuses a `target` that is itself a link.
    """
    shutil.rmtree(target, onexc=_clear_readonly_and_retry)


def retire_t3_basetemp(plan: EvidencePlan, receipt: ExecutionReceipt) -> None:
    """TRANSIENT on PASS: the batch's basetemp goes once its receipt is published."""
    if not receipt.provider_result.passed:
        return
    batch = next((item for item in plan.batches if item.id == receipt.batch_id), None)
    if batch is None:
        return
    target = t3_basetemp(plan, batch)
    _remove_basetemp(target)
    if target.exists():
        print(f"[WARN] T3 basetemp retained (not removable): {target}", file=sys.stderr)

#: The dev-lanes run control state, in the git common dir. Named here as well
#: as in the controller because the two arrive independently and must agree -
#: a T3 batch that authorized itself against a file the controller no longer
#: writes would be proving nothing.
CONTROL_STATE_FILENAME = "gepetto-run-state.json"


def _default_runner(argv: tuple[str, ...], cwd: Path) -> ProviderRun:
    """Run T3 evidence without inheriting a foreign development-gate policy.

    Unbounded, for direct callers only: `execute_integration_batch` launches
    through the shared bounded `provider_launch` (BL-147 AP-5, PL R6).
    """
    return run_bounded(
        argv, cwd, env=provider_environment(cwd, inherit_addopts=False), timeout=None,
    )


#: The untouched default. `_default_runner` stays this module's replaceable seam:
#: when a caller has replaced it, the replacement runs; otherwise the bounded
#: launch with the batch's timeout does.
_BOUNDED_DEFAULT = _default_runner


class IntegrationPolicy(str, Enum):
    OFF = "off"
    REQUIRE_FULL_PYTEST = "require_full_pytest"

    @classmethod
    def parse(cls, value: Any) -> Self:
        try:
            return cls(value)
        except (TypeError, ValueError) as error:
            raise ContractError(
                f"unknown integration policy {value!r}; expected {[item.value for item in cls]}"
            ) from error


# The T3 context is built entirely inside this module (`_catalog`, `:543`), so
# only these three fields can be moved by a caller; everything else is fixed.
# A digest mismatch therefore has exactly four possible causes -- these three
# and genuine catalog content drift -- and the message names which one it is.
INTEGRATION_CONTEXT_ARGUMENTS: Mapping[str, str] = {
    "execution_owner": "--execution-owner",
    "interpreter_identity": "the interpreter this module was launched with",
    "worktree_identity": "--repo-root",
}


def _candidate(value: str) -> str:
    # The shape path stays distinct from the supplied-vs-live mismatch below: a
    # 12-hex prefix (the abbreviated sha an operator reads off a git log) is a
    # malformed input, while a well-formed 64-hex value that simply is not the
    # live candidate is a staleness question. Collapsing the two sent an operator
    # hunting for drift when the real fault was a truncated paste.
    if not isinstance(value, str):
        raise ContractError(
            "candidate fingerprint must be 64 lowercase hex characters; "
            f"got {type(value).__name__}"
        )
    if len(value) != 64 or any(character not in "0123456789abcdef" for character in value):
        raise ContractError("\n".join((
            "candidate fingerprint must be 64 lowercase hex characters",
            f"  supplied: {value!r}",
            f"  length:   {len(value)} (expected 64)",
        )))
    return value


def integration_identity(candidate_fingerprint: str, catalog_digest: str) -> str:
    """Bind the exact prepared candidate to the current semantic catalog."""
    return digest_payload(
        "integration-identity-v1",
        {
            "candidate_fingerprint": _candidate(candidate_fingerprint),
            "catalog_digest": validate_digest(catalog_digest, field="integration catalog digest"),
            "schema_version": SCHEMA_VERSION,
        },
    )


def candidate_fingerprint(root: Path) -> str:
    """Recompute the staged candidate with the same canonical form as dev-lanes."""
    completed = bounded_git(root.resolve(), "ls-files", "--stage")
    if completed.returncode != 0:
        raise ContractError(f"cannot read prepared candidate index: {completed.stderr.strip()}")
    lines = []
    for raw in completed.stdout.splitlines():
        text = raw.strip()
        if text:
            parts = text.split(maxsplit=3)
            if len(parts) != 4:
                raise ContractError(f"malformed staged candidate entry {text!r}")
            lines.append(f"{parts[0]} {parts[1]} {parts[3]}")
    material = "\n".join(sorted(lines)).encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def _all_pytest_references(catalog: EvidenceCatalog) -> tuple[MemberRef, ...]:
    return tuple(sorted(
        {
            MemberRef(family.id, member.id)
            for family in catalog.families
            for member in family.members
            if member.required and member.provider == PYTEST_PROVIDER
            and catalog.declaration(family.id,"member",member.id).world == PRODUCT
        },
        key=lambda item: (item.family_id, item.member_id),
    ))


def _full_batch(
    catalog: EvidenceCatalog, omitted: tuple[str, ...] = ()
) -> ProviderBatch:
    """The policy batch, minus any Family 6.7 permits this candidate to omit.

    BL-138 AP-10 WO-B. `omitted` reduces BOTH halves at once and that is the
    point: the members it drops stop being claimed, and their selectors become
    the batch's `deselected_selectors`, from which `build_provider_invocation`
    builds `--deselect` arguments. Binding fewer members while running the same
    command would save nothing and weaken the attestation, which 6.7 forbids.
    """
    dropped = frozenset(omitted)
    references = tuple(
        reference for reference in _all_pytest_references(catalog)
        if reference.family_id not in dropped
    )
    if not references:
        raise ContractError("Full-pytest policy has no ordinary pytest evidence to bind")
    deselected = tuple(sorted({
        selector
        for family_id in dropped
        for member in catalog.family(family_id).members
        if member.required and catalog.declaration(family_id,"member",member.id).world==PRODUCT
        for selector in catalog.declaration(family_id,"member",member.id).product_selectors
    }))
    pending = ProviderBatch(
        SCHEMA_VERSION,
        "batch:pending",
        FULL_PYTEST_PROVIDER,
        references,
        catalog.provider_context(FULL_PYTEST_PROVIDER),
        deselected,
    )
    return replace(pending, id=_batch_identity(pending))


def _tool_policy_references(catalog,omitted=()):
    return tuple(sorted({MemberRef(f.id,m.id) for f in catalog.families for m in f.members
        if f.id not in omitted and m.required and m.provider==PYTEST_PROVIDER
        and catalog.declaration(f.id,'member',m.id).world==DEVINFRA},key=lambda r:(r.family_id,r.member_id)))


def _tool_policy_batch(catalog,omitted):
    references=_tool_policy_references(catalog,omitted)
    if not references:return None
    pending=ProviderBatch(SCHEMA_VERSION,'batch:pending',PYTEST_PROVIDER,references,catalog.provider_context(PYTEST_PROVIDER))
    return replace(pending,id=_batch_identity(pending))


def _world_policy_batch(catalog: EvidenceCatalog, provider: str) -> ProviderBatch:
    """BL-147 AP-1b. The Full-pytest policy's counterpart in a dependency world.

    The policy batch binds the complete ordinary-pytest catalog and runs in the
    root world, which `--ignore`s every world root (PL R2). This batch binds the
    complete catalog of one world's provider, so a T3 under the policy still
    executes the world's tree whether or not the candidate touched it.
    """
    references = tuple(sorted(
        {
            MemberRef(family.id, member.id)
            for family in catalog.families
            for member in family.members
            if member.required and member.provider == provider
        },
        key=lambda item: (item.family_id, item.member_id),
    ))
    if not references:
        raise ContractError(f"Full-pytest policy has no {provider!r} world evidence to bind")
    pending = ProviderBatch(
        SCHEMA_VERSION, "batch:pending", provider, references,
        catalog.provider_context(provider),
    )
    return replace(pending, id=_batch_identity(pending))


def plan_integration(
    changeset: ChangeSet,
    catalog: EvidenceCatalog,
    candidate_fingerprint: str,
    *,
    policy: IntegrationPolicy = IntegrationPolicy.OFF,
    lock_deltas: DependencyDeltas | None = None,
    product_root: Path | None = None,
) -> EvidencePlan:
    """Bind the shared T3 selection to the verified executing export."""
    from .planner import _bind_selection
    return _bind_selection(_select_integration(
        changeset, catalog, candidate_fingerprint, policy=policy,
        lock_deltas=lock_deltas, product_root=product_root,
    ))


def _select_integration(
    changeset: ChangeSet,
    catalog: EvidenceCatalog,
    candidate_fingerprint: str,
    *,
    policy: IntegrationPolicy = IntegrationPolicy.OFF,
    lock_deltas: DependencyDeltas | None = None,
    product_root: Path | None = None,
    consumers=None,
):
    """Translate existing impact semantics into a fresh candidate-bound T3 plan.

    `lock_deltas` (BL-147 AP-4 WO-4-D, PL R1): the candidate's world dependency
    deltas, passed to the architecture plan; None plans any world lock GLOBAL.
    `product_root` selects the candidate-owned consumer map; absent stays fail-closed.
    """
    if not isinstance(policy, IntegrationPolicy):
        raise ContractError("policy must be an IntegrationPolicy")
    from .planner import _select_architecture
    from .qualification import _Selection
    architecture = _select_architecture(
        changeset, catalog, lock_deltas=lock_deltas, product_root=product_root,
        lifecycle=PlanLifecycle.INTEGRATION, consumers=consumers,
    )
    catalog = product_catalog(catalog)
    triggered_family_ids = architecture.triggered_family_ids
    batches = list(architecture.batches)
    reasons = list(architecture.reasons)
    omitted: tuple[str, ...] = ()
    if policy is IntegrationPolicy.REQUIRE_FULL_PYTEST:
        # 6.7 proportionality. Computed from what the candidate SELECTED, so a
        # path no Family claims has already broadened to GLOBAL and put every
        # category back in the reached set before this line is read.
        # Reach is a question about SURFACES, so a Family selected only by a
        # `**/<glob>` trigger -- the ownership ratchet on every `test_*.py` --
        # is excluded from it. It still runs; it simply does not make a product
        # candidate a devinfra one.
        reached = frozenset(architecture.family_ids) - supplemental_only_family_ids(
            catalog, changeset
        )
        omitted = omissible_family_ids(catalog, reached)
        batches = [
            batch for batch in batches
            if batch.provider not in (PYTEST_PROVIDER, FULL_PYTEST_PROVIDER, *WORLD_PROVIDERS)
        ]
        tool_policy=_tool_policy_batch(catalog,omitted)
        if tool_policy is not None:batches.append(tool_policy)
        batches.append(_full_batch(catalog, omitted))
        batches.extend(_world_policy_batch(catalog, provider) for provider in sorted(WORLD_PROVIDERS))
        if omitted:
            # Recorded, not inferred: a plan that simply bound fewer members
            # would look like a plan built against a smaller catalog.
            reasons.extend(
                PlanReason(ReasonCode.DEVINFRA_ONLY_OMITTED, family_id)
                for family_id in omitted
            )
    selection = _Selection(
        requested_gate=GateLevel.T3,
        lifecycle=PlanLifecycle.INTEGRATION,
        source_identity=integration_identity(candidate_fingerprint, catalog.digest),
        catalog_digest=catalog.digest,
        family_ids=architecture.family_ids,
        triggered_family_ids=triggered_family_ids,
        reasons=tuple(sorted(reasons, key=lambda item: item.sort_key())),
        batches=tuple(batches),
        secondary_reasons=architecture.secondary_reasons,
        lock_deltas=architecture.lock_deltas,
    )
    # E2 again on what T3 will run: the policy rewrite above replaced batches.
    consumers = committed_consumer_map(product_root) if consumers is None else consumers
    return require_plan_completeness(
        selection, catalog, consumers,
        changed_surface_paths(changeset),
        product_root=product_root,
        # BL-182 WO-8-B (PL R3): a changed test module's own nodes run at T3 too.
        changed_tests=changed_executable_tests(
            catalog, consumers, (entry.path for entry in changeset.entries if entry.kind is not ChangeKind.DELETED)),
    )


def validate_integration_plan(
    plan: EvidencePlan,
    catalog: EvidenceCatalog,
    candidate_fingerprint: str,
    *,
    policy: IntegrationPolicy,
) -> None:
    """Validate T3 architecture and the independently selected acceptance policy."""
    if not isinstance(policy, IntegrationPolicy):
        raise ContractError("policy must be an IntegrationPolicy")
    if not isinstance(plan, EvidencePlan):
        raise ContractError("integration validation requires an EvidencePlan")
    if plan.lifecycle is not PlanLifecycle.INTEGRATION or plan.requested_gate is not GateLevel.T3:
        raise ContractError("integration validation requires an INTEGRATION/T3 EvidencePlan")
    if plan.catalog_digest != catalog.digest:
        raise ContractError("\n".join((
            "integration plan catalog digest does not match live catalog",
            f"  plan: {plan.catalog_digest}",
            f"  live: {catalog.digest}",
            *catalog_digest_causes(
                plan, catalog, arguments=INTEGRATION_CONTEXT_ARGUMENTS
            ),
        )))
    expected_identity = integration_identity(candidate_fingerprint, catalog.digest)
    if plan.source_identity != expected_identity:
        raise ContractError("integration plan is stale or foreign to the prepared candidate")
    catalog = product_catalog(catalog)
    selected = set(plan.family_ids)
    for family_id in selected:
        catalog.family(family_id)
    # BL-138 AP-10. 6.7 proportionality, re-verified rather than trusted. The
    # plan records what it omitted; this recomputes whether each of those was
    # ever ELIGIBLE -- devinfra, bounded observation scope, every required member
    # on the plain pytest provider, and narrowable without touching retained
    # evidence. Whether the candidate reached product only is the planner's
    # decision, exactly as Family selection is; whether the Family could be
    # dropped at all is checked again here, so a forged plan cannot omit
    # arbitrary evidence and still validate.
    omitted = {
        reason.affected_surface for reason in plan.reasons
        if reason.code is ReasonCode.DEVINFRA_ONLY_OMITTED
    }
    ineligible = sorted(omitted - set(eligible_for_omission(catalog)))
    if ineligible:
        raise ContractError(
            f"integration plan omits evidence 6.7 does not permit it to omit "
            f"{ineligible}"
        )
    if omitted and policy is not IntegrationPolicy.REQUIRE_FULL_PYTEST:
        raise ContractError("evidence may only be omitted under the Full-pytest policy")
    selected -= omitted
    # D26 applies identically at T3: a candidate diff that touches tooling
    # triggers those Families, and one that does not leaves their marker-exempt
    # evidence unclaimed. The policy batch below still binds and executes the
    # complete catalog, so acceptance loses nothing -- provenance only decides
    # what the plan is obliged to prove.
    expected = {
        (family_id, member.id): member.provider
        for family_id in selected
        for member in catalog.family(family_id).members
        if member_is_bound(member, family_triggered=plan.triggered(family_id), gate=GateLevel.T3)
    }
    covered: dict[tuple[str, str], str] = {}
    full_batches = tuple(batch for batch in plan.batches if batch.provider == FULL_PYTEST_PROVIDER)
    if len(full_batches) > 1:
        raise ContractError("integration plan contains multiple Full-pytest batches")
    all_pytest = {
        (item.family_id, item.member_id) for item in _all_pytest_references(catalog)
        if item.family_id not in omitted
    }
    all_world = {
        (family.id, member.id): member.provider
        for family in catalog.families
        for member in family.members
        if member.required and member.provider in WORLD_PROVIDERS
        and family.id not in omitted
    }
    all_tool={(r.family_id,r.member_id) for r in _tool_policy_references(catalog,omitted)}
    # D24. T3's Full-pytest run deselects less than a development one -- it must,
    # because the policy batch binds the complete catalog -- but "less" is not
    # "nothing", and a member carrying a marker this lifecycle still drops would
    # be attested by a run that never executed it.
    integration_dropped = full_pytest_deselected(PlanLifecycle.INTEGRATION)
    undeselectable = {
        (family.id, member.id)
        for family in catalog.families
        for member in family.members
        if member.required and set(member.deselected_markers) & integration_dropped
    }
    for batch in plan.batches:
        if batch.id != _batch_identity(batch):
            raise ContractError(f"integration batch {batch.id!r} has invalid identity")
        if batch.required_context != catalog.provider_context(batch.provider):
            raise ContractError(f"integration batch {batch.id!r} has a foreign context")
        for reference in batch.members:
            key = (reference.family_id, reference.member_id)
            if batch.provider == FULL_PYTEST_PROVIDER:
                if key not in all_pytest:
                    raise ContractError("Full pytest may bind only catalogued ordinary pytest evidence")
                if key in expected and expected[key] != PYTEST_PROVIDER:
                    raise ContractError("Full pytest cannot satisfy non-pytest evidence")
                if key in undeselectable:
                    raise ContractError(
                        f"Full pytest cannot attest member {key!r}: the integration run "
                        f"deselects {sorted(integration_dropped)}"
                    )
            elif policy is IntegrationPolicy.REQUIRE_FULL_PYTEST and batch.provider==PYTEST_PROVIDER and key in all_tool:
                pass
            elif (
                batch.provider in WORLD_PROVIDERS
                and policy is IntegrationPolicy.REQUIRE_FULL_PYTEST
            ):
                if all_world.get(key) != batch.provider:
                    raise ContractError(
                        f"world policy batch may bind only catalogued {batch.provider!r} evidence"
                    )
            else:
                if key not in expected or expected[key] != batch.provider:
                    raise ContractError(f"integration batch has unauthorized member {key!r}")
            if key in covered:
                raise ContractError(f"integration member {key!r} is covered more than once")
            covered[key] = batch.provider
    missing = {
        key for key, provider in expected.items()
        if key not in covered
        or (covered[key] == FULL_PYTEST_PROVIDER and provider != PYTEST_PROVIDER)
    }
    if missing:
        raise ContractError(f"integration plan is missing required evidence {sorted(missing)}")
    require_world_coverage(plan)
    if policy is IntegrationPolicy.REQUIRE_FULL_PYTEST:
        actual_tool={key for key,provider in covered.items() if provider==PYTEST_PROVIDER and key in all_tool}
        if actual_tool!=all_tool:raise ContractError("tool policy batch does not bind complete catalog coverage")
        if not full_batches:
            raise ContractError("integration acceptance policy requires Full pytest")
        actual_full = {
            (item.family_id, item.member_id) for item in full_batches[0].members
        }
        if actual_full != all_pytest:
            raise ContractError("policy Full-pytest batch does not bind complete catalog coverage")
        # The other half of 6.7's coupling, enforced at validation and not only
        # at planning: an omission must REDUCE EXECUTION. A batch that binds
        # fewer members while running the same command saves nothing and attests
        # less, so the narrowing has to be exactly the omitted evidence -- no
        # more, which would delete retained evidence, and no less, which would
        # leave it running unattributed.
        expected_narrowing = {
            selector
            for family_id in omitted
            for member in catalog.family(family_id).members
            if member.required and catalog.declaration(family_id,"member",member.id).world==PRODUCT
            for selector in catalog.declaration(family_id,"member",member.id).product_selectors
        }
        if set(full_batches[0].deselected_selectors) != expected_narrowing:
            raise ContractError(
                "policy Full-pytest batch narrowing does not match the omitted "
                f"evidence: {sorted(set(full_batches[0].deselected_selectors) ^ expected_narrowing)}"
            )


@dataclass(frozen=True, slots=True)
class IntegrationBundle:
    """Transient exact-once receipts for one candidate-bound T3 plan."""

    schema_version: int
    policy: IntegrationPolicy
    plan_digest: str
    catalog_digest: str
    candidate_identity: str
    receipts: tuple[ExecutionReceipt, ...]
    bundle_digest: str

    def __post_init__(self) -> None:
        require_schema(self.schema_version, contract="IntegrationBundle")
        if not isinstance(self.policy, IntegrationPolicy):
            raise ContractError("integration_bundle.policy must be IntegrationPolicy")
        for field in ("plan_digest", "catalog_digest", "candidate_identity"):
            validate_digest(getattr(self, field), field=f"integration_bundle.{field}")
        if not isinstance(self.receipts, tuple) or not all(
            isinstance(item, ExecutionReceipt) for item in self.receipts
        ):
            raise ContractError("integration_bundle.receipts must be ExecutionReceipt values")
        batch_ids = tuple(item.batch_id for item in self.receipts)
        if len(batch_ids) != len(set(batch_ids)):
            raise ContractError("integration bundle contains duplicate batch receipts")
        validate_digest(self.bundle_digest, field="integration_bundle.bundle_digest")
        if self.bundle_digest != digest_payload("integration-bundle-v1", self._payload()):
            raise ContractError("bundle_digest does not match integration bundle content")

    def _payload(self) -> dict[str, Any]:
        return {
            "candidate_identity": self.candidate_identity,
            "catalog_digest": self.catalog_digest,
            "plan_digest": self.plan_digest,
            "policy": self.policy.value,
            "receipts": [item.to_dict() for item in sorted(
                self.receipts, key=lambda value: value.batch_id
            )],
            "schema_version": self.schema_version,
        }

    @classmethod
    def create(
        cls,
        *,
        plan: EvidencePlan,
        policy: IntegrationPolicy,
        receipts: tuple[ExecutionReceipt, ...],
    ) -> Self:
        ordered = tuple(sorted(receipts, key=lambda value: value.batch_id))
        payload = {
            "candidate_identity": plan.source_identity,
            "catalog_digest": plan.catalog_digest,
            "plan_digest": plan.plan_digest,
            "policy": policy.value,
            "receipts": [item.to_dict() for item in ordered],
            "schema_version": SCHEMA_VERSION,
        }
        return cls(
            SCHEMA_VERSION,
            policy,
            plan.plan_digest,
            plan.catalog_digest,
            plan.source_identity,
            ordered,
            digest_payload("integration-bundle-v1", payload),
        )

    def to_dict(self) -> dict[str, Any]:
        return self._payload() | {"bundle_digest": self.bundle_digest}

    @classmethod
    def from_dict(cls, value: Any) -> Self:
        item = strict_object(
            value,
            required=(
                "schema_version", "policy", "plan_digest", "catalog_digest",
                "candidate_identity", "receipts", "bundle_digest",
            ),
            contract="IntegrationBundle",
        )
        if not isinstance(item["receipts"], list):
            raise ContractError("integration_bundle.receipts must be an array")
        return cls(
            require_schema(item["schema_version"], contract="IntegrationBundle"),
            IntegrationPolicy.parse(item["policy"]),
            validate_digest(item["plan_digest"], field="integration_bundle.plan_digest"),
            validate_digest(item["catalog_digest"], field="integration_bundle.catalog_digest"),
            validate_digest(item["candidate_identity"], field="integration_bundle.candidate_identity"),
            tuple(ExecutionReceipt.from_dict(value) for value in item["receipts"]),
            validate_digest(item["bundle_digest"], field="integration_bundle.bundle_digest"),
        )


@binds_temp_root
@binds_t3_run
def execute_integration_batch(
    *,
    plan: EvidencePlan,
    catalog: EvidenceCatalog,
    candidate_fingerprint: str,
    policy: IntegrationPolicy,
    batch_id: str,
    actual_context: ExecutionContext,
    lane_root: Path,
    canonical_python: Path,
    powershell_path: Path,
    candidate_probe=None,
    runner=None,
    timing: bool = True,
    timing_db: Path | None = None,
    run_id: str = "",
    timing_stream=None,
    state_lane_root: Path | None = None,
    state_temp_base: Path | None = None,
    receipt_output: Path | None = None,
    provider_timeout_override: TimeoutDecision | None = None,
    started_utc: str = "",
    world_environment=None,
) -> ExecutionReceipt:
    """Execute one T3 batch and invalidate it on any candidate mutation.

    ``timing`` records the same L1 provider wall the development gate records
    (BL-138 AP-6). T3 is where the 594-622 s figure came from and where a trend
    is worth most; it is captured through the identical, equally powerless path
    -- diagnostic only, and unable to change this receipt or its outcome.

    Every batch runs inside the development executor's `StateBracket`
    (`execution.run_bracketed_batch`) over `state_lane_root` (default:
    `lane_root`) and `state_temp_base` (default: `temp_root.resolve_temp_root()`,
    which also refuses an invalid configured root before anything is written). Drift
    or a failed snapshot is EXECUTION_ERROR, recorded in `receipt.state_drift`,
    and the CLI reports the batch BLOCKED. Not switchable.

    `run_id` is the controller run the batch belongs to, bound for the call
    (`temp_root.binds_t3_run`): the basetemp and node trace are that run's own,
    and a call without one is refused before anything is written (BL-206 AP-A3).

    `world_environment` (BL-206 AP-B6) is the batch's Verify check, already run
    once by the CLI before the batch; it runs again in `probe_after`, and a
    refusal is EXECUTION_ERROR (`execution.recheck_world_environment`). None runs
    no check: only a direct caller that runs no real provider passes None.
    """
    phases = PhaseClock()
    with phases.phase("validate"):
        validate_integration_plan(
            plan, catalog, candidate_fingerprint, policy=policy
        )
        batch = next((item for item in plan.batches if item.id == batch_id), None)
        if batch is None:
            raise ContractError(f"batch {batch_id!r} is not authorized by the T3 plan")
        if actual_context != batch.required_context:
            raise ContractError("\n".join((
                "actual execution context does not match T3 batch context",
                *context_field_diff(
                    batch.required_context,
                    actual_context,
                    expected_label="required",
                    actual_label="actual",
                    arguments=INTEGRATION_CONTEXT_ARGUMENTS,
                ),
            )))
    from .contracts import executed_tool_identity
    if executed_tool_identity(lane_root) != (plan.tool_revision, plan.export_content_identity):
        raise ContractError("EXECUTED_EXPORT_MISMATCH: T3 plan/executed identity")
    probe = candidate_probe or (lambda: globals()["candidate_fingerprint"](lane_root))
    with phases.phase("probe_before"):
        before = _candidate(probe())
        if integration_identity(before, catalog.digest) != plan.source_identity:
            raise ContractError("T3 plan is stale before provider execution")
    # BL-203: the one temp root of this call, resolved at entry by
    # @binds_temp_root (which refused an invalid one before anything ran) and
    # pinned, so the trace, basetemp, store and refusal below all agree.
    temp_base = resolve_temp_root()
    pytest_basetemp = t3_basetemp(plan, batch)
    pytest_basetemp.parent.mkdir(parents=True, exist_ok=True)
    invocation = build_provider_invocation(
        plan=plan,
        batch=batch,
        actual_context=actual_context,
        lane_root=lane_root,
        canonical_python=canonical_python,
        powershell_path=powershell_path,
        parallel_pytest=T3_PARALLEL_PYTEST,
        pytest_basetemp=pytest_basetemp,
        catalog=catalog,
    )
    prepare_node_trace(plan, batch)
    walls = comparable_walls(
        gate=GateLevel.T3.value, provider=batch.provider, catalog_digest=plan.catalog_digest,
        basis=_batch_basis(plan, batch), path=timing_db, product_root=lane_root,
    ) if timing else ()
    bound = provider_timeout_override or provider_timeout(
        plan, batch, GateLevel.T3, path=timing_db, product_root=lane_root,
    )
    stream = sys.stderr if timing_stream is None else timing_stream
    if timing:  # the live report; a quiet run writes nothing to stderr (BL-206 AP-A2)
        print(worker_policy_line(GateLevel.T3.value, batch, invocation, inherit_addopts=False), file=stream)
    progress = _BatchProgress(
        node_trace_path(plan, batch) if batch.provider in PYTEST_FAMILY_PROVIDERS else None,
        f"{batch.id} {batch.provider}", len(batch.members), stream,
        gate=GateLevel.T3.value,
        domains=sorted(set(family_domains(catalog, batch).values())),
        provider=batch.provider,
        plan_seconds=plan_seconds(walls),
        live=timing,
    )
    batch_started_utc = _utc_now()
    with progress:
        # BL-147 AP-4 R1: the development executor's bracket, the same callable,
        # around every T3 batch whatever its provider. This batch's basetemp lives
        # under the declared `gepetto-t3` root, so it is named as its own entry --
        # exactly, as its node trace is; a sibling batch's basetemp stays drift.
        # BL-147 AP-5 (PL R6): the same bounded launch as well.
        run = run_bracketed_batch(
            batch=batch,
            lane_root=lane_root,
            launch=provider_launch(
                invocation, batch, lane_root,
                runner if runner is not None else (
                    None if globals()["_default_runner"] is _BOUNDED_DEFAULT
                    else globals()["_default_runner"]
                ),
                inherit_addopts=False, timeout=bound, canonical_python=canonical_python,
            ),
            progress=progress,
            state_lane_root=state_lane_root or lane_root,
            state_temp_base=temp_base,
            own=(node_trace_path(plan, batch).name,),
            own_entries=(f"{T3_TEMP_ROOT}/{pytest_basetemp.parent.name}/{pytest_basetemp.name}",),
            own_root=T3_TEMP_ROOT,
            lane=lane_key(batch.required_context),
            phases=phases,
            outcome_batch=node_addressed_batch(batch, catalog),
        )
        outcome, reason = run.outcome, run.reason
        wall_seconds, state_drift = run.wall_seconds, run.state_drift
        # The source check stays this executor's own (PL R6: a finding, not AP-5).
        with phases.phase("probe_after", progress):
            probe_error = ""
            try:
                after = _candidate(probe())
            except Exception as error:
                after = ""
                probe_error = (
                    f"post-execution candidate validation error: {type(error).__name__}: {error}"
                )
            if not after or integration_identity(after, catalog.digest) != plan.source_identity:
                outcome = ProviderOutcome.EXECUTION_ERROR
                reason = "; ".join(item for item in (
                    reason, probe_error or "prepared candidate changed during provider execution",
                ) if item)
            outcome, reason = recheck_world_environment(world_environment, outcome, reason)
        outcome, reason = block_on_state_drift(outcome, reason, state_drift)
        receipt = assemble_receipt(
        catalog=catalog,
            plan=plan, batch=batch, invocation=invocation,
            execution_context=actual_context, outcome=outcome, raw=run.detail,
            reason=reason, state_drift=state_drift, phases=phases,
            output=receipt_output, lane_root=lane_root, progress=progress,
        )
    if timing:
        report = record_timing(
            plan=plan, batch=batch, catalog=catalog, actual_context=actual_context,
            invocation=invocation, receipt=receipt, gate=GateLevel.T3, run_id=run_id,
            wall_seconds=wall_seconds, phases=phases,
            batch_started_utc=batch_started_utc, plan_value=plan_seconds(walls),
            stream=stream, timing_db=timing_db, timing_output=receipt_output,
            lane_root=lane_root, started_utc=started_utc,
        )
        warning = t3_timing_warning(report, run_id, batch.id)
        if warning:
            print(warning, file=sys.stderr)
    return receipt


#: The store reasons under which `record_batch` inserted nothing (gate_timing).
_TIMING_NOT_STORED_REASONS = frozenset({"store unavailable"})


def t3_timing_warning(report: BatchReport | None, run_id: str, batch_id: str) -> str:
    """The one line a T3 batch prints when its timing was not stored; '' otherwise.

    BL-206 AP-A3: never a condition for the batch, its cleanup or a later run,
    and never a synthetic value -- the line says what is missing and why.
    """
    if report is None:
        return (f"[WARN] T3_TIMING_NOT_CAPTURED run={run_id} batch={batch_id}: "
                "no timing observation was produced (see the line above); nothing was stored")
    if report.status == STORE_BLOCKED or report.reason in _TIMING_NOT_STORED_REASONS:
        return (f"[WARN] T3_TIMING_STORE_UNAVAILABLE run={run_id} batch={batch_id}: "
                f"{report.reason}; this batch's timing was not stored")
    return ""


def validate_integration_bundle(
    *,
    plan: EvidencePlan,
    catalog: EvidenceCatalog,
    candidate_fingerprint: str,
    policy: IntegrationPolicy,
    bundle: IntegrationBundle,
) -> tuple[Attestation, ...]:
    """Require fresh exact-once PASS evidence for every T3 ProviderBatch."""
    validate_integration_plan(plan, catalog, candidate_fingerprint, policy=policy)
    if not isinstance(bundle, IntegrationBundle):
        raise ContractError("integration evidence must be an IntegrationBundle")
    if (
        bundle.policy is not policy
        or bundle.plan_digest != plan.plan_digest
        or bundle.catalog_digest != catalog.digest
        or bundle.candidate_identity != plan.source_identity
    ):
        raise ContractError("integration bundle is stale or foreign to plan/catalog/candidate/policy")
    batches = {batch.id: batch for batch in plan.batches}
    receipts = {receipt.batch_id: receipt for receipt in bundle.receipts}
    if set(receipts) != set(batches):
        raise ContractError(
            "integration bundle batch coverage mismatch: "
            f"missing={sorted(set(batches) - set(receipts))}, "
            f"extra={sorted(set(receipts) - set(batches))}"
        )
    accepted: list[Attestation] = []
    for batch_id in sorted(batches):
        batch = batches[batch_id]
        receipt = receipts[batch_id]
        if (
            receipt.tool_revision != plan.tool_revision
            or receipt.export_content_identity != plan.export_content_identity
            or receipt.plan_digest != plan.plan_digest
            or receipt.catalog_digest != catalog.digest
            or receipt.source_identity != plan.source_identity
            or receipt.provider != batch.provider
            or receipt.execution_context != batch.required_context
        ):
            raise ContractError(f"receipt for batch {batch_id!r} has a foreign binding")
        if receipt.provider_result.outcome is not ProviderOutcome.PASS:
            raise ContractError(f"integration batch {batch_id!r} did not PASS")
        expected_members = {(item.family_id, item.member_id) for item in batch.members}
        actual_members = {
            (item.family_id, item.member_id) for item in receipt.attestations
        }
        if actual_members != expected_members:
            raise ContractError(f"receipt for batch {batch_id!r} has missing/fabricated members")
        if any(item.outcome is not ProviderOutcome.PASS for item in receipt.attestations):
            raise ContractError("only PASS attestations satisfy integration evidence")
        accepted.extend(receipt.attestations)
    return tuple(sorted(accepted, key=lambda item: (item.family_id, item.member_id)))


def _json_object(path: Path) -> Mapping[str, Any]:
    try:
        value = parse_contract_json(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ContractError(f"cannot load integration contract {path}: {error}") from error
    if not isinstance(value, Mapping):
        raise ContractError(f"integration contract {path} must contain an object")
    return value


def _catalog(root: Path, execution_owner: str) -> EvidenceCatalog:
    canonical = Path(sys.executable).resolve()
    context = ExecutionContext(
        lane_id="integration",
        worktree_identity=str(root.resolve()),
        privilege=PrivilegeLevel.STANDARD,
        interpreter_identity=(
            f"{canonical}|{sys.version_info.major}.{sys.version_info.minor}"
        ),
        execution_owner=execution_owner,
        serialized=True,
        target_identity=None,
    )
    # BL-182 R1: the integration catalog is the candidate's, from one inventory.
    return candidate_catalog(context, root.resolve(), canonical)


def _actual_privilege() -> PrivilegeLevel:
    """Measure the current process privilege; never accept a caller claim."""
    if sys.platform != "win32":
        return PrivilegeLevel.STANDARD
    try:
        import ctypes

        elevated = bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError) as error:
        raise ContractError(f"cannot determine current execution privilege: {error}") from error
    return PrivilegeLevel.ELEVATED if elevated else PrivilegeLevel.STANDARD


def _actual_context(
    root: Path,
    execution_owner: str,
) -> ExecutionContext:
    canonical = Path(sys.executable).resolve()
    return ExecutionContext(
        lane_id="integration",
        worktree_identity=str(root.resolve()),
        privilege=_actual_privilege(),
        interpreter_identity=(
            f"{canonical}|{sys.version_info.major}.{sys.version_info.minor}"
        ),
        execution_owner=execution_owner,
        serialized=True,
        target_identity=None,
    )


def _fresh_candidate(root: Path, expected: str) -> str:
    current = candidate_fingerprint(root)
    if current != expected:
        raise ContractError("prepared candidate fingerprint changed during T3 operation")
    return current


def _control_directory(root: Path) -> Path:
    """The Git common dir that holds the controller's slot, and with it every
    T3 producer's registration. BL-206 AP-A3: the one resolver producers,
    cleaner and controller state share (`revisions.common_directory`)."""
    try:
        return common_directory(root)
    except CleanupError as error:
        raise ContractError(f"cannot resolve run control state directory: {error}") from error


def _require_integration_state(
    root: Path, candidate: str, policy: IntegrationPolicy,
) -> Mapping[str, Any]:
    """Read the controller's active slot; never accept a caller projection."""
    state = _json_object(_control_directory(root) / CONTROL_STATE_FILENAME)
    payload = state.get("integrate")
    if not isinstance(payload, dict):
        payload = {}
    found = {
        "schema_version": state.get("schema_version"),
        "operation_kind": state.get("operation_kind"),
        "phase": state.get("phase"),
        "candidate": payload.get("candidate"),
        "policy": payload.get("policy"),
    }
    expected = {
        "schema_version": SCHEMA_VERSION,
        "operation_kind": "integrate",
        "phase": "INTEGRATING",
        "candidate": candidate,
        "policy": policy.value,
    }
    mismatches = [field for field, value in expected.items() if found[field] != value]
    if mismatches:
        raise ContractError(
            f"dev-lanes run control state does not authorize T3 operation: {mismatches}"
        )
    from .contracts import validate_tool_identity
    binding = state.get('devinfra')
    if not isinstance(binding, dict) or set(binding) != {'source_root', 'revision', 'export_identity'}:
        raise ContractError('RUN_BINDING_MISSING: T3 authority requires tool binding')
    validate_tool_identity(binding['revision'], binding['export_identity'])
    if not isinstance(binding['source_root'], str) or not Path(binding['source_root']).is_absolute():
        raise ContractError('RUN_BINDING_INVALID: bound source repository must be absolute')
    return state


def _require_prepared_candidate(
    root: Path, candidate: str, policy: IntegrationPolicy, *,
    run_id: str | None, execution_owner: str, master_ref: str,
) -> Mapping[str, Any]:
    """Admit plan creation only from the exact live controller preparation.

    The run id is correlation, not a capability: every fact is re-read from
    the existing active slot and Git. Pure plan construction stays usable by
    contract tests; this check precedes its invocation at the production entry.
    """
    state = _require_integration_state(root, candidate, policy)
    payload = state["integrate"]
    if policy is not IntegrationPolicy.REQUIRE_FULL_PYTEST:
        raise ContractError("T3 planning requires the production Full-pytest policy")
    if not run_id or state.get("run_id") != run_id:
        raise ContractError("T3 planning requires the active controller run_id")
    if payload.get("execution_owner") != execution_owner:
        raise ContractError("T3 planning execution_owner differs from the active run")
    lane = payload.get("lane")
    if not isinstance(lane, str) or Path(lane).resolve() != root.resolve():
        raise ContractError("T3 planning worktree differs from the active run lane")
    if payload.get("plan") is not None:
        raise ContractError("T3 planning cannot replace the plan already locked by this run")
    hashes = state.get("state_hashes")
    if not isinstance(hashes, dict):
        raise ContractError("T3 preparation has no recorded state_hashes")

    def ref_sha(ref: str) -> str:
        completed = bounded_git(root, "rev-parse", "--verify", "--end-of-options", ref)
        if completed.returncode != 0 or not completed.stdout.strip():
            raise ContractError(f"T3 prepared state cannot resolve {ref!r}")
        return completed.stdout.strip()

    for field, ref in (
        ("head", "HEAD"),
        ("target_tip", "refs/heads/" + str(payload.get("branch", ""))),
        ("return_tip", "refs/heads/" + str(payload.get("return_branch", ""))),
    ):
        if not hashes.get(field) or hashes[field] != ref_sha(ref):
            raise ContractError(f"T3 prepared state drift: {field}")
    if ref_sha(master_ref) != hashes["head"]:
        raise ContractError("T3 planning base differs from the prepared master")
    if hashes.get("index_state") != "MERGING" or ref_sha("MERGE_HEAD") != hashes["target_tip"]:
        raise ContractError("T3 planning requires the recorded prepared merge")
    unmerged = bounded_git(root, "ls-files", "--unmerged")
    if unmerged.returncode != 0 or unmerged.stdout.strip():
        raise ContractError("T3 planning requires an unconflicted prepared index")
    _fresh_candidate(root, candidate)
    return state


def _require_locked_plan(
    root: Path, plan: EvidencePlan, candidate: str, policy: IntegrationPolicy,
    run_id: str,
) -> Mapping[str, Any]:
    """Prove execution is inside the dev-lanes serialized run control state, and
    that the state is the invocation's own run (BL-206 AP-A3): a late command of
    an earlier run is refused under a later run that locked the same plan."""
    state = _require_integration_state(root, candidate, policy)
    if not run_id or state.get("run_id") != run_id:
        raise ContractError(
            f"RUN_BINDING_MISMATCH: this T3 command belongs to run {run_id or '(none)'}, "
            f"the control state is run {state.get('run_id')}; nothing was produced")
    if (state['devinfra']['revision'], state['devinfra']['export_identity']) != (plan.tool_revision, plan.export_content_identity):
        raise ContractError('RUN_BINDING_MISMATCH: T3 state/plan identity')
    record = state["integrate"].get("plan")
    if not isinstance(record, dict):
        record = {}
    mismatches = [
        field for field in ("plan_digest", "catalog_digest")
        if record.get(field) != getattr(plan, field)
    ]
    if mismatches:
        raise ContractError(
            f"dev-lanes run control state does not authorize T3 operation: {mismatches}"
        )
    return state


def _cli(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    fingerprinting = subparsers.add_parser("fingerprint")
    fingerprinting.add_argument("--repo-root", required=True, type=Path)
    for name in ("plan", "execute", "assemble", "validate"):
        command = subparsers.add_parser(name)
        command.add_argument("--repo-root", required=True, type=Path)
        command.add_argument("--candidate", required=True)
        command.add_argument("--execution-owner", required=True)
        command.add_argument(
            "--policy",
            required=True,
            choices=tuple(item.value for item in IntegrationPolicy),
        )
    planning = subparsers.choices["plan"]
    planning.add_argument("--master-ref", required=True)
    planning.add_argument("--output", required=True, type=Path)
    execution = subparsers.choices["execute"]
    execution.add_argument("--plan", required=True, type=Path)
    execution.add_argument("--batch", required=True)
    execution.add_argument("--powershell", required=True, type=Path)
    execution.add_argument("--output", required=True, type=Path)
    # E1: the controller's one timeout decision for this batch invocation.
    execution.add_argument("--timeout-decision")
    assembly = subparsers.choices["assemble"]
    assembly.add_argument("--plan", required=True, type=Path)
    assembly.add_argument("--receipt", action="append", default=[], type=Path)
    assembly.add_argument("--output", required=True, type=Path)
    validation = subparsers.choices["validate"]
    validation.add_argument("--plan", required=True, type=Path)
    validation.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--run-id")
    try:
        arguments = parser.parse_args(argv)
    except SystemExit as usage_error:
        return emit_result_block(
            "BLOCKED", int(usage_error.code or 2), mint_run_id(), ""
        )
    run_id = arguments.run_id or mint_run_id()
    # A supplied --run-id means a wrapper composed this run and speaks last, so
    # it owns the block; two blocks back to back read as two runs. Same handshake
    # as execution.py's own _cli -- dev-lanes.ps1 is the wrapper on the T3 paths.
    owned_by_wrapper = bool(arguments.run_id)
    started = time.monotonic()
    started_utc = _utc_now()
    receipt_path = ""
    try:
        if arguments.command != "fingerprint":
            # BL-206: every T3 gate operation, before fingerprint, catalog or
            # provider sees the caller's environment. `fingerprint` is a value
            # query whose stdout contract stays exactly one line.
            admit_gate_environment(f"T3 {arguments.command}")
        if arguments.command in ("plan", "execute", "assemble") and not arguments.run_id:
            # BL-206 AP-A3: a T3 producer acts for exactly one controller run,
            # and derives every path from it; no minted id stands in.
            raise ContractError(f"T3 {arguments.command} requires --run-id (the controller run); "
                                "nothing was produced")
        if arguments.command == "execute":
            # BL-206 AP-A3 (PL ruling, Option A): before any claim or spawn, so
            # every process of this attempt ends with this executor.
            contain_attempt()
        root = arguments.repo_root.resolve()
        os.environ["OS_DEVINFRA_PRODUCT_ROOT"] = str(root)
        if arguments.command == "fingerprint":
            # Deliberately blockless. This subcommand is a value query, not
            # a gate: dev-lanes.ps1's Get-CandidateFingerprint requires stdout to
            # be exactly one line matching ^[0-9a-f]{64}$ and refuses `prepare`
            # otherwise. A D8 block would be four extra lines and break that.
            print(candidate_fingerprint(root))
            return 0
        supplied_candidate = _candidate(arguments.candidate)
        live_candidate = candidate_fingerprint(root)
        if supplied_candidate != live_candidate:
            # Both values are well-formed 64-hex, so only printing them apart
            # tells an operator whether the worktree moved or the wrong 64-hex
            # value was pasted -- CANDIDATE_IDENTITY and the fingerprint are
            # indistinguishable by shape.
            raise ContractError("\n".join((
                "prepared candidate fingerprint changed before T3 operation",
                f"  supplied (--candidate): {supplied_candidate}",
                f"  live (recomputed):      {live_candidate}",
                "  a CANDIDATE_IDENTITY value is also 64 hex; pass the "
                "fingerprint, not the plan's source identity",
            )))
        from .contracts import executed_tool_identity
        actual_tool = executed_tool_identity(root)
        policy = IntegrationPolicy.parse(arguments.policy)
        catalog = _catalog(root, arguments.execution_owner)
        if arguments.command == "plan":
            authority = _require_prepared_candidate(
                root, live_candidate, policy, run_id=arguments.run_id,
                execution_owner=arguments.execution_owner, master_ref=arguments.master_ref,
            )
            changeset = collect_development_changeset(
                root, catalog.digest, base_ref=arguments.master_ref
            )
            plan = plan_integration(
                changeset, catalog, live_candidate, policy=policy,
                lock_deltas=production_dependency_deltas(root), product_root=root,
            )

            def plan_authority() -> str:
                current_authority = _require_prepared_candidate(
                    root, live_candidate, policy, run_id=arguments.run_id,
                    execution_owner=arguments.execution_owner, master_ref=arguments.master_ref,
                )
                if current_authority != authority:
                    raise ContractError("integration authority changed during T3 planning")
                return run_id

            # BL-206 AP-A3: written under the plan path's claim, after the run's
            # authority is re-proven while it is held (t3_cleanup.produce).
            with produce(root, KIND_PLAN, arguments.output, plan_authority,
                         common=_control_directory(root)):
                _write_atomic(
                    arguments.output, canonical_json(plan.to_dict()) + b"\n", root
                )
            print(f"PLAN_DIGEST={plan.plan_digest}")
            print(f"CATALOG_DIGEST={plan.catalog_digest}")
            print(f"CANDIDATE_IDENTITY={plan.source_identity}")
            for batch in sorted(plan.batches, key=lambda item: item.id):
                context = batch.required_context
                print(
                    f"BATCH={batch.id} PROVIDER={batch.provider} "
                    f"PRIVILEGE={context.privilege.value} "
                    f"SERIALIZED={str(context.serialized).lower()} "
                    f"WORKERS={planned_workers(batch.provider, parallel_pytest=T3_PARALLEL_PYTEST)} "
                    f"TARGET={context.target_identity or '-'}"
                )
            # BL-182 WO-8-B (PL R3/R5): what this plan states without changing it.
            for line in plan_notes(catalog, committed_consumer_map(root), changeset, root):
                print("[NOTE] " + line, file=sys.stderr)
        elif arguments.command == "execute":
            plan = EvidencePlan.from_dict(_json_object(arguments.plan))
            if actual_tool != (plan.tool_revision, plan.export_content_identity):
                raise ContractError("EXECUTED_EXPORT_MISMATCH: T3 operation/plan identity")
            _require_locked_plan(root, plan, live_candidate, policy, run_id)
            decided = None
            if arguments.timeout_decision is not None:
                decided_batch = next(
                    (item for item in plan.batches if item.id == arguments.batch), None,
                )
                if decided_batch is None:
                    raise ContractError(f"batch {arguments.batch!r} is not authorized by the T3 plan")
                decided = accept_batch_timeout(
                    arguments.timeout_decision, plan, decided_batch, GateLevel.T3,
                )
            executed = next((item for item in plan.batches if item.id == arguments.batch), None)
            if executed is None:
                raise ContractError(f"batch {arguments.batch!r} is not authorized by the T3 plan")

            # BL-206 AP-A3 (PL ruling on WO-206-A3b4, residual (iii)): named, not refused.
            packaged = packaged_powershell(arguments.powershell, os.environ.get("PATH"))
            if packaged:
                print(packaged_powershell_warning(run_id, executed.id, packaged), file=sys.stderr)

            # BL-206 AP-B6 (F206-15): the candidate's Verify accepts the world
            # environments this batch executes before any claim, temp path or
            # provider of the batch exists. The environment is the canonical
            # interpreter's own root, not the merge worktree, which has no venv:
            # every interpreter the batch runs is derived from that root.
            world_environment = world_environment_check(
                executed.provider, root, Path(sys.executable).resolve(),
                arguments.powershell.resolve(),
            )
            if world_environment is not None:
                world_environment("before")

            def locked_run() -> str:
                _require_locked_plan(root, plan, live_candidate, policy, run_id)
                return run_id

            # BL-206 AP-A3: the batch's temp paths and its receipt are produced
            # under their claims, each re-authorized while held (t3_cleanup.produce).
            # One binding for all of it: this invocation's run and one resolved
            # temp root, from the claim through both retirements.
            common = _control_directory(root)
            with pinned_temp_root(resolve_temp_root()), pinned_t3_run(run_id), \
                    produce(root, KIND_TEMP, t3_basetemp(plan, executed), locked_run,
                         batch_id=executed.id, common=common), \
                    produce(root, KIND_RECEIPT, arguments.output, locked_run,
                            batch_id=executed.id, common=common):
                receipt = execute_integration_batch(
                    plan=plan,
                    catalog=catalog,
                    candidate_fingerprint=live_candidate,
                    policy=policy,
                    batch_id=arguments.batch,
                    # BL-147 AP-1b: a world batch runs its world's measured interpreter.
                    actual_context=world_batch_context(
                        plan, arguments.batch,
                        _actual_context(root, arguments.execution_owner),
                        Path(sys.executable).resolve(),
                    ),
                    lane_root=root,
                    canonical_python=Path(sys.executable).resolve(),
                    powershell_path=arguments.powershell.resolve(),
                    run_id=run_id,
                    receipt_output=arguments.output,
                    started_utc=started_utc,
                    provider_timeout_override=decided,
                    world_environment=world_environment,
                )
                _publish_receipt(arguments.output, receipt, plan, root, catalog=catalog)
                retire_t3_basetemp(plan, receipt)
            receipt_path = str(arguments.output)
            # BL-147 AP-5 (PL R1): T3 records its gate total too. There is no
            # wrapper stopwatch on this path, so it is this invocation's own
            # wall, accumulated per run id over the run's `execute` calls.
            close_run(run_id, time.monotonic() - started, accumulate=True, product_root=root)
            # RECEIPT_DIGEST/OUTCOME stay exactly as they were -- T3 consumers
            # already parse them; the D8 block is added alongside, not instead.
            print(f"RECEIPT_DIGEST={receipt.receipt_digest}")
            print(f"OUTCOME={receipt.provider_result.outcome.value}")
            if receipt.state_drift:
                # BL-147 AP-4 R1, as the development CLI does: a refusal with a
                # receipt that names why, never a red test.
                print("[BLOCKED] state bracket drift:", file=sys.stderr)
                for entry in receipt.state_drift[:50]:
                    print("  " + _bounded_diagnostic(entry), file=sys.stderr)
                return emit_result_block(
                    "BLOCKED", 2, run_id, receipt_path, suppressed=owned_by_wrapper
                )
            if receipt_blocks(receipt):
                # BL-147 AP-5 (PL R5): timeout, provider error or candidate change.
                print("[BLOCKED] provider did not complete; see the receipt", file=sys.stderr)
                return emit_result_block(
                    "BLOCKED", 2, run_id, receipt_path, suppressed=owned_by_wrapper
                )
            if receipt.provider_result.outcome is not ProviderOutcome.PASS:
                return emit_result_block(
                    "FAIL", 1, run_id, receipt_path,
                    suppressed=owned_by_wrapper,
                )
        elif arguments.command == "assemble":
            plan = EvidencePlan.from_dict(_json_object(arguments.plan))
            if actual_tool != (plan.tool_revision, plan.export_content_identity):
                raise ContractError("EXECUTED_EXPORT_MISMATCH: T3 operation/plan identity")
            _require_locked_plan(root, plan, live_candidate, policy, run_id)
            # BL-206 AP-A3: only receipts this run's own producer registered for
            # a batch of the locked plan, and still claims, are read at all.
            common = _control_directory(root)
            planned = tuple(item.id for item in plan.batches)
            receipts = []
            for path in arguments.receipt:
                registered = require_registered_receipt(common, run_id, path, planned)
                value = ExecutionReceipt.from_dict(_json_object(path))
                if value.batch_id != registered:
                    raise ContractError(f"receipt {path} names batch {value.batch_id!r}, registered "
                                        f"for {registered!r}; no bundle was produced")
                receipts.append(value)
            bundle = IntegrationBundle.create(
                plan=plan, policy=policy, receipts=tuple(receipts)
            )
            attestations = validate_integration_bundle(
                plan=plan,
                catalog=catalog,
                candidate_fingerprint=live_candidate,
                policy=policy,
                bundle=bundle,
            )
            _fresh_candidate(root, live_candidate)

            def bundle_run() -> str:
                _require_locked_plan(root, plan, live_candidate, policy, run_id)
                return run_id

            with produce(root, KIND_BUNDLE, arguments.output, bundle_run,
                         common=_control_directory(root)):
                _write_atomic(
                    arguments.output, canonical_json(bundle.to_dict()) + b"\n", root
                )
            print(f"BUNDLE_DIGEST={bundle.bundle_digest}")
            print(f"PASS: {len(attestations)} candidate-bound T3 attestations")
        else:
            plan = EvidencePlan.from_dict(_json_object(arguments.plan))
            if actual_tool != (plan.tool_revision, plan.export_content_identity):
                raise ContractError("EXECUTED_EXPORT_MISMATCH: T3 operation/plan identity")
            bundle = IntegrationBundle.from_dict(_json_object(arguments.bundle))
            attestations = validate_integration_bundle(
                plan=plan,
                catalog=catalog,
                candidate_fingerprint=live_candidate,
                policy=policy,
                bundle=bundle,
            )
            _fresh_candidate(root, live_candidate)
            print(f"PASS: {len(attestations)} candidate-bound T3 attestations")
        return emit_result_block(
            "PASS", 0, run_id, receipt_path, suppressed=owned_by_wrapper
        )
    except (ContractError, OSError) as error:
        print("[BLOCKED] " + _bounded_diagnostic("failing_nodes=unavailable; omitted_nodes=0\n" + str(error)), file=sys.stderr)
        return emit_result_block(
            "BLOCKED", 2, run_id, "", suppressed=owned_by_wrapper
        )
    except Exception as error:
        # A defect here is not a verdict about the candidate. The traceback is
        # preserved so the failure can be reported rather than guessed at.
        print(_bounded_diagnostic(f"{type(error).__name__}: {error}; failing_nodes=unavailable; omitted_nodes=0\n" + traceback.format_exc()), file=sys.stderr)
        return emit_result_block(
            "ERROR", EXIT_ERROR, run_id, receipt_path,
            suppressed=owned_by_wrapper,
        )


if __name__ == "__main__":
    raise SystemExit(_cli())
