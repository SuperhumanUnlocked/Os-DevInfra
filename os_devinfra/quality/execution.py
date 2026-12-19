"""Execute only catalog-validated DEVELOPMENT provider batches."""

from __future__ import annotations

from .repository_policy import product_catalog, PRODUCT, DEVINFRA

import argparse
import hashlib
import json
import locale
import sqlite3
import re
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Self, Sequence

from .catalog import (
    FULL_PYTEST_PROVIDER,
    PYTEST_PROVIDER,
    EvidenceCatalog,
    candidate_catalog,
    candidate_inventory,
)
from .catalog_cohorts import catalog_notices
from .world_environment import world_environment_check
from .catalog_devinfra import ELEVATED_PYTEST_PROVIDER
from .catalog_shared import POWERSHELL_SMOKE_PROVIDER
from .contracts import (
    DESELECTABLE_MARKERS,
    executed_tool_identity,
    validate_tool_identity,
    SCHEMA_VERSION,
    Attestation,
    MemberRef,
    EvidencePlan,
    ExecutionContext,
    GateLevel,
    PlanLifecycle,
    PrivilegeLevel,
    ProviderBatch,
    ProviderOutcome,
    ProviderResult,
    member_is_bound,
)
from .gate_environment import admit_gate_environment
from .gate_timing import (
    BatchReport,
    BatchTiming,
    StoreLocationUnresolved,
    allocate_durations,
    basis_fingerprint,
    comparable_walls,
    fold_durations,
    plan_seconds,
    record_batch,
    render,
    store_path,
)
from .identity import (
    ContractError,
    canonical_json,
    parse_contract_json,
    digest_payload,
    require_schema,
    require_text,
    strict_object,
    validate_digest,
)
from .member_coverage import (
    PYTEST_FAMILY_PROVIDERS,
    LiveProgress,
    enforce_bound_member_coverage,
    require_ownership_census,
    load_live_progress,
    load_node_trace,
    lane_key,
    node_trace_path,
    prepare_node_trace,
    provider_environment,
    product_provider_environment,
    trace_plugin_argv,
    trace_retirement_candidates,
    retire_node_trace,
)
from .source import collect_committed_changeset, collect_development_changeset, committed_source_identity
from .node_test import (
    NODE_TEST_PROVIDER,
    node_environment,
    node_result,
    node_selectors,
    resolve_node_runtime,
)
from .temp_root import binds_temp_root, resolve_temp_root
from .worlds import (
    WORLD_MEMBER_PREFIXES,
    WORLD_PROVIDERS,
    WORLD_ROOTS,
    split_interpreter_identity,
    world_interpreter,
)

_PYTEST_PROVIDERS = frozenset({PYTEST_PROVIDER, ELEVATED_PYTEST_PROVIDER, *WORLD_PROVIDERS})
# Member-id prefix per pytest provider (BL-147 AP-1b: a world carries its own).
_PYTEST_MEMBER_PREFIX: dict[str, str] = {
    PYTEST_PROVIDER: "pytest",
    ELEVATED_PYTEST_PROVIDER: "pytest-elevated",
    **WORLD_MEMBER_PREFIXES,
}
# D21 (2026-08-19) inverted the polarity: default-INCLUDE the package, and name
# what leaves instead of naming what enters. An enumerated scope silently omits
# every tree added after it was written -- the omission is invisible precisely
# because nothing fails. One entry cannot go stale.
_FULL_PYTEST_SCOPE = ("os_organism",)

# The declared exclusions, and the only mechanism allowed to make one. Marker
# deselection, not path surgery, so a test added anywhere is excluded the day it
# lands. `live` touches the real host (network, installed tools) and has no place
# in any gate. `process` (D24) is the other kind entirely: real, wanted evidence
# that spawns a shell/git matrix per case and costs minutes, so a substituting
# development run drops it -- and planning keeps those members OUT of the
# substitution instead, on their own standard batch, so they still execute.
#
# Integration is the opposite trade: T3 buys candidate acceptance once, and its
# policy Full-pytest batch binds the complete catalog, so it deselects nothing it
# is asked to attest. The lifecycle therefore chooses the expression.
_FULL_PYTEST_DESELECTED_MARKERS: dict[PlanLifecycle, tuple[str, ...]] = {
    PlanLifecycle.DEVELOPMENT: DESELECTABLE_MARKERS,
    PlanLifecycle.INTEGRATION: ("live",),
}


def full_pytest_deselected(lifecycle: PlanLifecycle) -> frozenset[str]:
    """Markers a Full-pytest run of this lifecycle drops and cannot attest."""
    if not isinstance(lifecycle, PlanLifecycle):
        raise ContractError("full-pytest deselection requires a PlanLifecycle")
    return frozenset(_FULL_PYTEST_DESELECTED_MARKERS[lifecycle])


def _full_pytest_deselect_argv(lifecycle: PlanLifecycle) -> tuple[str, ...]:
    markers = _FULL_PYTEST_DESELECTED_MARKERS[lifecycle]
    return ("-m", " and ".join(f"not {marker}" for marker in markers))
_SUPPORTED_PROVIDERS = frozenset(
    _PYTEST_PROVIDERS | {FULL_PYTEST_PROVIDER, POWERSHELL_SMOKE_PROVIDER, NODE_TEST_PROVIDER}
)


@dataclass(frozen=True, slots=True)
class ProviderInvocation:
    """A deterministic command derived solely from an authorized batch."""

    batch_id: str
    provider: str
    argv: tuple[str, ...]
    identity: str
    runtime_identity: tuple[str, str] | None = None

    @classmethod
    def create(
        cls,
        *,
        plan: EvidencePlan,
        batch: ProviderBatch,
        actual_context: ExecutionContext,
        argv: tuple[str, ...],
        runtime_identity: tuple[str, str] | None = None,
    ) -> Self:
        if not argv or not all(isinstance(item, str) and item for item in argv):
            raise ContractError("provider invocation argv must be non-empty strings")
        identity = digest_payload(
            "provider-invocation-v1",
            {
                "argv": list(argv),
                "batch_id": batch.id,
                "context": actual_context.to_dict(),
                "plan_digest": plan.plan_digest,
                "provider": batch.provider,
                **({"node_runtime": list(runtime_identity)} if runtime_identity else {}),
            },
        )
        return cls(batch.id, batch.provider, argv, identity, runtime_identity)


RECEIPT_SCHEMA_VERSION = 2


def require_receipt_schema(value):
    if type(value) is not int or value != RECEIPT_SCHEMA_VERSION:
        raise ContractError(f"unsupported ExecutionReceipt schema_version {value}; supported=[2]; verified tool binding required")
    return value


@dataclass(frozen=True, slots=True)
class ExecutionReceipt:
    """Versioned transient result for exactly one authorized ProviderBatch."""

    schema_version: int
    plan_digest: str
    catalog_digest: str
    source_identity: str
    batch_id: str
    provider: str
    invocation_identity: str
    execution_context: ExecutionContext
    provider_result: ProviderResult
    attestations: tuple[Attestation, ...]
    receipt_digest: str
    tool_revision: str
    export_content_identity: str
    # BL-147 AP-3. What the session state bracket saw change outside the batch's
    # basetemp (`execute_plan_batch`). Empty on a clean batch; non-empty entries
    # make the batch BLOCKED and can never sit beside a PASS.
    state_drift: tuple[str, ...] = ()
    # BL-147 AP-5 (PL R2). The measured phases of this batch, in order, as
    # (phase, start offset us, duration us). Carried in the digest only when
    # present, so a receipt without phases keeps the digest it always had.
    phases: tuple[tuple[str, int, int], ...] = ()

    def __post_init__(self) -> None:
        require_receipt_schema(self.schema_version)
        validate_tool_identity(self.tool_revision, self.export_content_identity)
        for field in ("plan_digest", "catalog_digest", "source_identity"):
            validate_digest(getattr(self, field), field=f"execution_receipt.{field}")
        for field in ("batch_id", "provider", "invocation_identity"):
            require_text(getattr(self, field), field=f"execution_receipt.{field}")
        if not isinstance(self.execution_context, ExecutionContext):
            raise ContractError("execution_receipt.execution_context must be ExecutionContext")
        if not isinstance(self.provider_result, ProviderResult):
            raise ContractError("execution_receipt.provider_result must be ProviderResult")
        if not isinstance(self.attestations, tuple) or not all(
            isinstance(item, Attestation) for item in self.attestations
        ):
            raise ContractError("execution_receipt.attestations must be a tuple of Attestation")
        result = self.provider_result
        if (result.batch_id, result.provider, result.invocation_identity) != (
            self.batch_id, self.provider, self.invocation_identity,
        ):
            raise ContractError("provider result is not bound to its execution receipt")
        keys: set[tuple[str, str]] = set()
        for attestation in self.attestations:
            key = (attestation.family_id, attestation.member_id)
            if key in keys:
                raise ContractError("execution receipt contains duplicate member attestations")
            keys.add(key)
            if (
                attestation.plan_digest != self.plan_digest
                or attestation.catalog_digest != self.catalog_digest
                or attestation.source_identity != self.source_identity
                or attestation.batch_id != self.batch_id
                or attestation.provider != self.provider
                or attestation.invocation_identity != self.invocation_identity
                or attestation.execution_context != self.execution_context
                or attestation.outcome is not result.outcome
            ):
                raise ContractError("attestation is not exactly bound to its execution receipt")
        if not isinstance(self.state_drift, tuple) or not all(
            isinstance(entry, str) and entry for entry in self.state_drift
        ):
            raise ContractError("execution_receipt.state_drift must be a tuple of non-empty strings")
        if self.state_drift and result.outcome is ProviderOutcome.PASS:
            raise ContractError("a receipt carrying state drift cannot record PASS")
        if not isinstance(self.phases, tuple) or not all(
            isinstance(item, tuple) and len(item) == 3
            and isinstance(item[0], str) and item[0]
            and all(type(value) is int and value >= 0 for value in item[1:])
            for item in self.phases
        ):
            raise ContractError(
                "execution_receipt.phases must be (phase, start_us, us) with non-negative integers"
            )
        validate_digest(self.receipt_digest, field="execution_receipt.receipt_digest")
        if self.receipt_digest != digest_payload("execution-receipt-v2", self._payload()):
            raise ContractError("receipt_digest does not match execution receipt content")

    def _payload(self) -> dict[str, Any]:
        payload = {
            "attestations": [item.to_dict() for item in sorted(
                self.attestations, key=lambda value: (value.family_id, value.member_id)
            )],
            "batch_id": self.batch_id,
            "catalog_digest": self.catalog_digest,
            "execution_context": self.execution_context.to_dict(),
            "invocation_identity": self.invocation_identity,
            "plan_digest": self.plan_digest,
            "provider": self.provider,
            "provider_result": self.provider_result.to_dict(),
            "schema_version": self.schema_version,
            "tool_revision": self.tool_revision,
            "export_content_identity": self.export_content_identity,
            "source_identity": self.source_identity,
            "state_drift": list(self.state_drift),
        }
        if self.phases:
            payload["phases"] = _phases_to_list(self.phases)
        return payload

    @classmethod
    def create(
        cls,
        *,
        plan: EvidencePlan,
        batch: ProviderBatch,
        invocation: ProviderInvocation,
        execution_context: ExecutionContext,
        provider_result: ProviderResult,
        attestations: tuple[Attestation, ...],
        state_drift: tuple[str, ...] = (),
        phases: tuple[tuple[str, int, int], ...] = (),
        product_root: Path | None = None,
    ) -> Self:
        actual = executed_tool_identity(product_root)
        if actual != (plan.tool_revision, plan.export_content_identity):
            raise ContractError("EXECUTED_EXPORT_MISMATCH: receipt/plan/executed identity")
        ordered = tuple(sorted(
            attestations, key=lambda value: (value.family_id, value.member_id)
        ))
        payload = {
            "attestations": [item.to_dict() for item in ordered],
            "batch_id": batch.id,
            "catalog_digest": plan.catalog_digest,
            "execution_context": execution_context.to_dict(),
            "invocation_identity": invocation.identity,
            "plan_digest": plan.plan_digest,
            "provider": batch.provider,
            "provider_result": provider_result.to_dict(),
            "schema_version": RECEIPT_SCHEMA_VERSION,
            "tool_revision": actual[0],
            "export_content_identity": actual[1],
            "source_identity": plan.source_identity,
            "state_drift": list(state_drift),
        }
        if phases:
            payload["phases"] = _phases_to_list(tuple(phases))
        return cls(
            RECEIPT_SCHEMA_VERSION, plan.plan_digest, plan.catalog_digest, plan.source_identity,
            batch.id, batch.provider, invocation.identity, execution_context,
            provider_result, ordered, digest_payload("execution-receipt-v2", payload),
            *actual, tuple(state_drift), tuple(phases),
        )

    def to_dict(self) -> dict[str, Any]:
        return self._payload() | {"receipt_digest": self.receipt_digest}

    @classmethod
    def from_dict(cls, value: Any) -> Self:
        if isinstance(value, Mapping) and "schema_version" in value:
            require_receipt_schema(value["schema_version"])
        required = (
            "schema_version", "plan_digest", "catalog_digest", "source_identity",
            "batch_id", "provider", "invocation_identity", "execution_context",
            "provider_result", "attestations", "receipt_digest", "state_drift",
            "tool_revision", "export_content_identity",
        )
        if isinstance(value, Mapping) and "phases" in value:
            required += ("phases",)
        item = strict_object(value, required=required, contract="ExecutionReceipt")
        if not isinstance(item["attestations"], list):
            raise ContractError("execution_receipt.attestations must be an array")
        if not isinstance(item["state_drift"], list):
            raise ContractError("execution_receipt.state_drift must be an array")
        return cls(
            require_receipt_schema(item["schema_version"]),
            validate_digest(item["plan_digest"], field="execution_receipt.plan_digest"),
            validate_digest(item["catalog_digest"], field="execution_receipt.catalog_digest"),
            validate_digest(item["source_identity"], field="execution_receipt.source_identity"),
            require_text(item["batch_id"], field="execution_receipt.batch_id"),
            require_text(item["provider"], field="execution_receipt.provider"),
            validate_digest(item["invocation_identity"], field="execution_receipt.invocation_identity"),
            ExecutionContext.from_dict(item["execution_context"]),
            ProviderResult.from_dict(item["provider_result"]),
            tuple(Attestation.from_dict(value) for value in item["attestations"]),
            validate_digest(item["receipt_digest"], field="execution_receipt.receipt_digest"),
            item["tool_revision"],
            item["export_content_identity"],
            tuple(item["state_drift"]),
            _phases_from_list(item.get("phases", [])),
        )


def _phases_to_list(phases: tuple[tuple[str, int, int], ...]) -> list[dict[str, Any]]:
    return [{"phase": name, "start_us": start, "us": seconds} for name, start, seconds in phases]


def _phases_from_list(value: Any) -> tuple[tuple[str, int, int], ...]:
    if not isinstance(value, list):
        raise ContractError("execution_receipt.phases must be an array")
    out = []
    for item in value:
        entry = strict_object(item, required=("phase", "start_us", "us"),
                              contract="ExecutionReceipt.phase")
        out.append((entry["phase"], entry["start_us"], entry["us"]))
    return tuple(out)


def _batch_identity(batch: ProviderBatch) -> str:
    # BL-138 AP-10 WO-B. The narrowing enters the identity only when there IS
    # one. A batch that deselects nothing is the batch that existed before this
    # WO, and giving it a new id would move every batch id in the catalog for a
    # field it does not use. When a narrowing exists it is identity-bearing: two
    # batches binding the same members but running different amounts of evidence
    # are not the same batch, and a receipt must not be reusable across them.
    payload = {
        "context": batch.required_context.to_dict(),
        "members": [item.to_dict() for item in sorted(
            batch.members, key=lambda value: (value.family_id, value.member_id)
        )],
        "provider": batch.provider,
    }
    if batch.deselected_selectors:
        payload["deselected"] = list(batch.deselected_selectors)
    identity = digest_payload("provider-batch-selection-v1", payload)
    return f"batch:{identity.partition(':')[2][:20]}"


# --- D8 terminal result contract ------------------------------------------
# Every terminal path of this module -- success, failure, refusal, and crash
# alike -- ends in exactly one of these blocks. Before D8 the module printed
# nothing at all on PASS or FAIL (exit 1 was silent), so the wrapper's last
# line was a *non-terminal* progress line and operators read it as the verdict.
#
# Four short lines, each standing alone: Windows PowerShell 5.1 hard-wraps a
# child's output mid-phrase, so no reader may depend on two facts sharing a
# line. The exit code and the receipt are the machine truth; the block is how
# a human and a log scraper reach them without parsing prose.
_RESULT_PASS = "PASS"
_RESULT_FAIL = "FAIL"
_RESULT_BLOCKED = "BLOCKED"
_RESULT_ERROR = "ERROR"

#: A crash is not a test failure. `ERROR` needs an exit code of its own, or an
#: unexpected exception would be indistinguishable from a red batch (exit 1).
EXIT_ERROR = 3

# Which caller-supplied argument feeds each ExecutionContext field. The context
# is an input to the catalog digest, so a wrong argument surfaces as "catalog
# digest mismatch" -- an argument error dressed as catalog drift. Naming the
# argument turns a dead end into a fix.
DEVELOPMENT_CONTEXT_ARGUMENTS: Mapping[str, str] = {
    "execution_owner": "--execution-owner",
    # A world batch derives its interpreter from this argument (`worlds.py`).
    "interpreter_identity": "--canonical-python",
    "lane_id": "--lane",
    "privilege": "--privilege",
    "serialized": "--serialized",
    "target_identity": "--target-identity",
    "worktree_identity": "--lane-root",
}


def mint_run_id() -> str:
    """A fresh identity for one standalone run; never empty."""
    return f"run:{uuid.uuid4().hex}"


def emit_result_block(
    result: str,
    exit_code: int,
    run_id: str,
    receipt_path: str = "",
    *,
    stream: Any = None,
    suppressed: bool = False,
) -> int:
    """Print the D8 block and hand back the exit code, so callers can `return`.

    Exactly one block per run reaches the operator. When a wrapper supplied the
    run identity it is also the process that speaks last, so it owns the block
    and this module stays quiet rather than printing a second, identical copy -
    two blocks back to back read as two runs. Invoked directly, nothing else
    will speak, so the block is printed here. Either way every terminal path
    goes through this function and the exit code is unchanged.
    """
    if suppressed:
        return exit_code
    target = sys.stdout if stream is None else stream
    print(f"RESULT={result}", file=target)
    print(f"EXIT_CODE={exit_code}", file=target)
    print(f"RUN_ID={run_id}", file=target)
    print(f"RECEIPT_PATH={receipt_path}", file=target)
    return exit_code


def context_field_diff(
    expected: ExecutionContext | None,
    actual: ExecutionContext | None,
    *,
    expected_label: str = "plan",
    actual_label: str = "actual",
    arguments: Mapping[str, str] | None = None,
) -> tuple[str, ...]:
    """One line per differing field, naming both values and, optionally, the argument.

    Both sides are already `to_dict()`-able contracts, so the diff is exhaustive
    by construction rather than a hand-maintained list -- a field added to
    ExecutionContext later is reported without touching this code.
    """
    if expected is None or actual is None:
        return ()
    expected_fields = expected.to_dict()
    actual_fields = actual.to_dict()
    lines = []
    for field in sorted(set(expected_fields) | set(actual_fields)):
        expected_value = expected_fields.get(field)
        actual_value = actual_fields.get(field)
        if expected_value == actual_value:
            continue
        argument = (arguments or {}).get(field)
        suffix = f"  [{argument}]" if argument else ""
        lines.append(
            f"  {field}: {expected_label}={expected_value!r} "
            f"{actual_label}={actual_value!r}{suffix}"
        )
    return tuple(lines)


def catalog_digest_causes(
    plan: EvidencePlan,
    catalog: EvidenceCatalog,
    *,
    arguments: Mapping[str, str] | None = None,
) -> tuple[str, ...]:
    """Separate 'you passed a different argument' from 'the catalog content moved'.

    The execution context is folded into the catalog digest through the provider
    contexts, so six caller arguments and the privilege label can each produce a
    digest mismatch that looks exactly like semantic drift. The plan carries the
    context it was built against (`batch.required_context`), so the two are
    directly comparable and the real cause can be named.
    """
    causes: list[str] = []
    seen: set[str] = set()
    for batch in plan.batches:
        try:
            live_context = catalog.provider_context(batch.provider)
        except ContractError:
            line = f"  provider {batch.provider!r} is not offered by the live catalog"
            if line not in seen:
                seen.add(line)
                causes.append(line)
            continue
        for line in context_field_diff(
            batch.required_context,
            live_context,
            expected_label="plan",
            actual_label="supplied",
            arguments=arguments,
        ):
            if line not in seen:
                seen.add(line)
                causes.append(line)
    if causes:
        # Indented one level under their heading, so the enumerated causes read
        # as the answer to it rather than as more top-level facts.
        return (
            "  supplied execution inputs that differ from the plan's:",
            *(f"  {line}" for line in causes),
            "  -> an argument mismatch, not catalog drift: correct the argument above",
        )
    return (
        "  every supplied execution input matches the plan's; "
        "the catalog content itself changed",
    )


def validate_development_plan(plan: EvidencePlan, catalog: EvidenceCatalog) -> None:
    """Bind a syntactically valid plan to the complete live catalog."""
    if not isinstance(plan, EvidencePlan):
        raise ContractError("execution requires a validated EvidencePlan")
    if not isinstance(catalog, EvidenceCatalog):
        raise ContractError("execution requires a validated EvidenceCatalog")
    if plan.lifecycle is not PlanLifecycle.DEVELOPMENT:
        raise ContractError("development execution accepts DEVELOPMENT plans only")
    if plan.requested_gate not in (GateLevel.T1, GateLevel.T2):
        raise ContractError("development execution accepts T1/T2 plans only")
    if plan.catalog_digest != catalog.digest:
        raise ContractError("\n".join((
            "plan catalog digest does not match live catalog content",
            f"  plan: {plan.catalog_digest}",
            f"  live: {catalog.digest}",
            *catalog_digest_causes(
                plan, catalog, arguments=DEVELOPMENT_CONTEXT_ARGUMENTS
            ),
        )))
    catalog = product_catalog(catalog)
    selected = set(plan.family_ids)
    for family_id in selected:
        catalog.family(family_id)
    # D26. The plan's completeness claim, member by member, read through the
    # provenance the plan itself recorded. A swept Family's marker-exempt
    # evidence is outside the claim, so it is neither expected here nor allowed
    # in a batch below -- both directions of "never attest what did not run".
    expected = {
        (family_id, member.id)
        for family_id in selected
        for member in catalog.family(family_id).members
        if member_is_bound(member, family_triggered=plan.triggered(family_id), gate=plan.requested_gate)
    }
    if not expected and any(
        member.required for family_id in selected for member in catalog.family(family_id).members
    ):
        raise ContractError("development plan selects zero gate-admitted required members")
    actual: set[tuple[str, str]] = set()
    for batch in plan.batches:
        if batch.provider not in _SUPPORTED_PROVIDERS:
            raise ContractError(f"unsupported provider {batch.provider!r}")
        if batch.id != _batch_identity(batch):
            raise ContractError(f"batch {batch.id!r} has invalid deterministic identity")
        if batch.required_context != catalog.provider_context(batch.provider):
            raise ContractError(f"batch {batch.id!r} context does not match live provider context")
        for reference in batch.members:
            key = (reference.family_id, reference.member_id)
            if key in actual:
                raise ContractError(f"member reference {key!r} appears in multiple batches")
            actual.add(key)
            if reference.family_id not in selected:
                raise ContractError(f"batch references unselected Family {reference.family_id!r}")
            family = catalog.family(reference.family_id)
            member = next((item for item in family.members if item.id == reference.member_id), None)
            if member is None or not member.required:
                raise ContractError(f"batch references unknown or optional member {key!r}")
            if not member_is_bound(member, family_triggered=plan.triggered(reference.family_id),
                                   gate=plan.requested_gate):
                raise ContractError(
                    f"batch {batch.id!r} binds marker-exempt member {reference.member_id!r} "
                    f"of Family {reference.family_id!r}, which this plan records as swept "
                    "rather than triggered; a plan may not execute evidence it does not claim"
                )
            if batch.provider == FULL_PYTEST_PROVIDER:
                if catalog.declaration(family.id,"member",member.id).world != PRODUCT:
                    raise ContractError("Full pytest cannot substitute a DevInfra oracle")
                if member.provider != PYTEST_PROVIDER:
                    raise ContractError("Full pytest may substitute only ordinary pytest members")
                # D24's binding invariant, enforced where the plan is bound rather
                # than where it is built: a substituted run that deselects this
                # member's marker would report PASS on thousands of other tests
                # and attest evidence it never executed. The planner keeps such
                # members on their own batch; a hand-written or stale plan that
                # does not is refused here instead of quietly thinning.
                dropped = sorted(
                    set(member.deselected_markers)
                    & full_pytest_deselected(plan.lifecycle)
                )
                if dropped:
                    raise ContractError(
                        f"batch {batch.id!r} substitutes member {reference.member_id!r} into a "
                        f"Full-pytest run that deselects {dropped}; it would be attested "
                        "without executing"
                    )
            elif batch.provider != member.provider:
                raise ContractError(f"provider mismatch for member reference {key!r}")
    if actual != expected:
        raise ContractError(
            "plan batches do not exactly cover required evidence: "
            f"missing={sorted(expected - actual)}, extra={sorted(actual - expected)}"
        )
    require_world_coverage(plan)


def require_world_coverage(plan: EvidencePlan) -> None:
    """BL-147 AP-1b, PL R2: an ignored world root is run by the same plan.

    Full pytest runs in the root world and `--ignore`s every declared world root,
    because the root interpreter cannot even collect a tree whose imports it does
    not carry. That ignore is only honest as a derived consequence: a plan holding
    a Full-pytest batch must also hold, for each world, a batch of that world's
    provider selecting the whole root. Otherwise the ignore would drop evidence
    without any claim noticing, and this refuses the plan instead.
    """
    if not any(batch.provider == FULL_PYTEST_PROVIDER for batch in plan.batches):
        return
    for world, root in sorted(WORLD_ROOTS.items()):
        covered = any(
            WORLD_PROVIDERS.get(batch.provider) == world
            and any(
                _selector(item.member_id, _PYTEST_MEMBER_PREFIX[batch.provider]) == root
                for item in batch.members
            )
            for batch in plan.batches
        )
        if not covered:
            raise ContractError(
                f"Full pytest ignores world root {root!r} but no {world!r} world batch "
                "of this plan selects it; its evidence would silently not run"
            )


def measure_world_identity(root_python: Path, provider: str) -> str:
    """The interpreter identity a world batch actually runs under, measured.

    The path is derived exactly as the catalog derives it (`worlds.py`); the
    version is asked of the interpreter itself, never assumed. A world venv that
    is missing, broken or at another minor version therefore fails closed -- here,
    or at the context equality `execute_plan_batch` enforces.
    """
    world = WORLD_PROVIDERS.get(provider)
    if world is None:
        raise ContractError(f"provider {provider!r} is not a dependency-world provider")
    python = world_interpreter(root_python, world)
    if not python.is_file():
        raise ContractError(
            f"the {world!r} world interpreter is not provisioned: {python} "
            f"(operator: `uv sync --locked` in {WORLD_ROOTS[world]})"
        )
    try:
        completed = subprocess.run(
            [str(python), "-c", "import sys; print(sys.version_info[0], sys.version_info[1])"],
            capture_output=True, text=True, timeout=120, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ContractError(f"the {world!r} world interpreter did not answer: {error}") from error
    words = completed.stdout.split()
    if completed.returncode != 0 or len(words) != 2 or not all(w.isdigit() for w in words):
        raise ContractError(
            f"the {world!r} world interpreter did not report a version: "
            f"rc={completed.returncode} out={completed.stdout.strip()!r}"
        )
    return f"{python}|{words[0]}.{words[1]}"


def world_batch_context(
    plan: EvidencePlan, batch_id: str, actual_context: ExecutionContext, root_python: Path
) -> ExecutionContext:
    """The measured context for one batch: a world batch runs its world's interpreter."""
    batch = next((item for item in plan.batches if item.id == batch_id), None)
    if batch is None or batch.provider not in WORLD_PROVIDERS:
        return actual_context
    return replace(
        actual_context,
        interpreter_identity=measure_world_identity(root_python, batch.provider),
    )


def _selector(member_id: str, prefix: str) -> str:
    marker = prefix + ":"
    if not member_id.startswith(marker) or len(member_id) == len(marker):
        raise ContractError(f"member {member_id!r} is invalid for provider prefix {prefix!r}")
    return member_id[len(marker):]


def _selector_path(selector: str) -> str:
    return selector.partition("::")[0].replace("\\", "/")


def node_addressed_batch(batch: ProviderBatch, catalog: EvidenceCatalog) -> ProviderBatch:
    """A Node batch with each member addressed by its declared test files.

    A pinned Node member id is its one file; a DYNAMIC one (BL-182) is the common
    parent of every file its slot's candidate tagged (or the residual's root), so
    the files the catalog declared for it -- not the id -- are what run and what
    must each report tests. Any other batch is returned unchanged.
    """
    if batch.provider != NODE_TEST_PROVIDER:
        return batch
    return replace(batch, members=tuple(
        MemberRef(ref.family_id, "node_test:" + selector)
        for ref in batch.members
        for selector in catalog.declaration(ref.family_id, "member", ref.member_id).product_selectors))


def build_provider_invocation(
    *,
    plan: EvidencePlan,
    batch: ProviderBatch,
    actual_context: ExecutionContext,
    lane_root: Path,
    canonical_python: Path,
    powershell_path: Path,
    parallel_pytest: bool = False,
    pytest_basetemp: Path | None = None,
    catalog: EvidenceCatalog | None = None,
) -> ProviderInvocation:
    """Build a provider command without accepting caller command text."""
    if type(parallel_pytest) is not bool:
        raise ContractError("parallel_pytest must be a boolean")
    basetemp_policy = (
        (f"--basetemp={pytest_basetemp.resolve()}",)
        if pytest_basetemp is not None else ()
    )
    pytest_policy = basetemp_policy + ("--rootdir", str(lane_root.resolve()), "-q") + (
        pytest_worker_argv(parallel_pytest)
    )
    if catalog is None or catalog.digest != plan.catalog_digest:
        raise ContractError('REPOSITORY_CATALOG_REQUIRED: invocation must use the plan catalog')
    declarations=tuple(catalog.declaration(ref.family_id,'member',ref.member_id) for ref in batch.members)
    worlds={item.world for item in declarations}
    if len(worlds)!=1: raise ContractError('MIXED_REPOSITORY_WORLDS: one batch must name one repository world')
    repository_world=next(iter(worlds))
    if any(not item.product_selectors for item in declarations):
        raise ContractError('SELF_TEST_NOT_PRODUCT_EVIDENCE')
    runtime_identity = None
    if repository_world!=PRODUCT and batch.provider not in _PYTEST_PROVIDERS:
        raise ContractError('UNSUPPORTED_REPOSITORY_PROVIDER: '+batch.provider)
    if batch.provider == NODE_TEST_PROVIDER:
        # The declared files are the members (BL-182): a DYNAMIC member id may name
        # the files' common directory, so only the addressed files are validated.
        selectors = node_selectors(node_addressed_batch(batch, catalog), lane_root)
        runtime_identity = resolve_node_runtime()
        argv = (runtime_identity[0], "--test", "--test-reporter=junit", "--", *selectors)
    elif batch.provider in _PYTEST_PROVIDERS:
        prefix = _PYTEST_MEMBER_PREFIX[batch.provider]
        selectors = tuple(sorted({selector for item in declarations for selector in item.product_selectors}))
        oracle_policy=()
        if repository_world==DEVINFRA:
            tool_root=Path(__file__).resolve().parents[2]
            selectors=tuple(str(tool_root/selector.partition('::')[0])+('::'+selector.partition('::')[2] if '::' in selector else '') for selector in selectors)
            oracle_policy=('--product-root',str(lane_root.resolve()),'--product-python',str(canonical_python.resolve()),
                '--os-product-oracle','--confcutdir',str(tool_root/'tests'),
                '--os-node-root',str(tool_root),'--os-node-world',DEVINFRA)
        elif repository_world!=PRODUCT:
            raise ContractError('UNKNOWN_REPOSITORY_WORLD')
        # BL-147 AP-1b. A world batch runs the interpreter its (already verified)
        # context names; every other batch runs the canonical root interpreter.
        python = (
            split_interpreter_identity(actual_context.interpreter_identity)[0]
            if batch.provider in WORLD_PROVIDERS else canonical_python
        )
        argv = (
            str(python), "-m", "pytest", *trace_plugin_argv(plan, batch),
            *selectors, *oracle_policy, *pytest_policy,
            *(("-m", "not tier_b") if plan.lifecycle is PlanLifecycle.DEVELOPMENT else ()),
        )
    elif batch.provider == FULL_PYTEST_PROVIDER:
        if repository_world != PRODUCT: raise ContractError("Full pytest cannot execute DevInfra-world selectors")
        selectors = tuple(selector for item in declarations for selector in item.product_selectors)
        uncovered = sorted(
            selector for selector in selectors
            if not any(
                _selector_path(selector) == scope
                or _selector_path(selector).startswith(scope + "/")
                for scope in _FULL_PYTEST_SCOPE
            )
        )
        if uncovered:
            raise ContractError(
                f"Full pytest scope does not cover substituted selectors {uncovered}"
            )
        # BL-138 AP-10 WO-B. 6.7 requires an omission to reduce execution, not
        # only the claim, and this is the whole of the reduction. Deselection
        # rather than a narrowed scope: `_FULL_PYTEST_SCOPE` keeps naming what
        # ENTERS, and these name what leaves, so a tree added after the omission
        # was decided still runs. A selector that matches nothing is inert --
        # pytest ignores it silently -- which fails in the safe direction: the
        # evidence runs and is merely unattributed, never the reverse.
        outside = sorted(
            selector for selector in batch.deselected_selectors
            if not any(
                _selector_path(selector) == scope
                or _selector_path(selector).startswith(scope + "/")
                for scope in _FULL_PYTEST_SCOPE
            )
        )
        if outside:
            raise ContractError(
                f"Full pytest scope does not cover deselected selectors {outside}"
            )
        narrowing = tuple(
            argument for selector in batch.deselected_selectors
            for argument in ("--deselect", selector)
        )
        argv = (
            str(canonical_python), "-m", "pytest", *trace_plugin_argv(plan, batch),
            *_FULL_PYTEST_SCOPE, *_full_pytest_deselect_argv(plan.lifecycle),
            # BL-147 AP-1b, PL R2. Not an omission: each declared world root runs
            # in its own world batch of this same plan (`require_world_coverage`).
            *(f"--ignore={root}" for _world, root in sorted(WORLD_ROOTS.items())),
            *(argument for item in catalog.repository_selectors if item.kind=='full_pytest_exclusion'
              for argument in ('--deselect',item.physical)),
            *narrowing, *pytest_policy,
        )
    elif batch.provider == POWERSHELL_SMOKE_PROVIDER:
        if len(batch.members) != 1:
            raise ContractError("PowerShell smoke provider requires exactly one member")
        _selector(batch.members[0].member_id, "powershell")
        if len(declarations[0].product_selectors)!=1: raise ContractError("PowerShell requires one declared physical selector")
        script = declarations[0].product_selectors[0]
        script_path = (lane_root / Path(script)).resolve()
        try:
            script_path.relative_to(lane_root.resolve())
        except ValueError as error:
            raise ContractError("PowerShell smoke selector escapes the lane root") from error
        argv = (
            str(powershell_path), "-NoProfile", "-NonInteractive",
            "-ExecutionPolicy", "Bypass", "-File", str(script_path),
        )
    else:
        raise ContractError(f"unsupported provider {batch.provider!r}")
    return ProviderInvocation.create(
        plan=plan, batch=batch, actual_context=actual_context, argv=tuple(argv),
        runtime_identity=runtime_identity,
    )


def pytest_worker_argv(parallel_pytest: bool) -> tuple[str, ...]:
    """The xdist tokens a pytest-family provider argv carries; the one source."""
    return ("-n", "auto") if parallel_pytest else ()


def invocation_workers(argv: Sequence[str], addopts: str | None = None) -> str:
    """BL-206 AP-A2: the worker policy an invocation really runs with.

    `auto`, a worker count, or `none`, read from what pytest itself reads: the
    `PYTEST_ADDOPTS` the child inherits (`addopts`, None when it inherits none),
    then the argv, the last statement winning. A command that is not
    `python -m pytest` runs no workers. Never derived from
    `ExecutionContext.serialized`, which at T3 means something else (FACT_SHEET
    §5 *Worker policy*).
    """
    argv = tuple(argv)
    if not any(argv[index:index + 2] == ("-m", "pytest") for index in range(len(argv))):
        return "none"
    try:
        tokens = [*shlex.split(addopts or "", posix=True), *argv]
    except ValueError:
        tokens = list(argv)
    workers = "none"
    for index, token in enumerate(tokens):
        following = tokens[index + 1] if index + 1 < len(tokens) else ""
        if token in ("-n", "--numprocesses"):
            workers = following or workers
        elif token.startswith("--numprocesses="):
            workers = token.partition("=")[2]
        elif token.startswith("-n") and len(token) > 2 and not token.startswith("--"):
            workers = token[2:]
        elif token == "-p" and following == "no:xdist" or token == "-pno:xdist":
            return "none"
    return "none" if workers in ("0", "") else workers


def planned_workers(provider: str, *, parallel_pytest: bool) -> str:
    """The policy `build_provider_invocation` gives a provider, before it is built:
    only the pytest family carries worker tokens; nothing is inherited."""
    if provider not in PYTEST_FAMILY_PROVIDERS:
        return "none"
    return invocation_workers(("-m", "pytest", *pytest_worker_argv(parallel_pytest)))


def worker_policy_line(gate: str, batch: ProviderBatch, invocation: ProviderInvocation,
                       *, inherit_addopts: bool) -> str:
    """The gate's worker statement for one batch, from its effective invocation."""
    addopts = os.environ.get("PYTEST_ADDOPTS") if inherit_addopts else None
    source = "provider argv + inherited PYTEST_ADDOPTS" if inherit_addopts else "provider argv"
    return (f"[*] {gate} batch {batch.id} {batch.provider}: "
            f"WORKERS={invocation_workers(invocation.argv, addopts)} (from {source})")


Runner = Callable[[tuple[str, ...], Path], Any]
SourceProbe = Callable[[], str]

# --- development basetemp isolation --------------------------------------
#
# `tools/lane-exec.ps1` is the canonical development execution boundary and it
# OWNS the basetemp: it derives the name from lane + privilege, removes the
# directory before the run, and hands the path over as PYTEST_ADDOPTS. This
# module deliberately does not become a second owner of that policy -- two
# owners of one name is how the lane/privilege separation quietly stops
# holding.
#
# What this module does owe is that the ownership is real on EVERY supported
# path. It was not: `execute_plan_batch` passed no basetemp at all and let the
# child re-read PYTEST_ADDOPTS. Inside the wrapper that works. Outside it the
# run falls back to pytest's shared default root, where `pytest-current` is a
# symlink owned by whichever run wrote it last -- an elevated run leaves a link
# a standard run cannot replace, and teardown then fails with WinError 5 AFTER
# the tests have passed. A green suite reported red, decided by the launcher
# rather than by the code under test.
#
# So the basetemp is now RESOLVED, validated, and restated on the command line
# where it beats any inherited value, and a pytest-family batch that has no
# owned basetemp is REFUSED rather than executed. The wrapper stays the owner;
# this module stops depending on the handover being invisible.
#
# T3 is untouched: `integration.py` always derived its own explicit basetemp
# and never inherited addopts.

_BASETEMP_FLAG = "--basetemp"


def _inherited_basetemp() -> Path | None:
    """The basetemp the canonical wrapper handed over, if it handed one over.

    Parsed with shlex in POSIX mode because that is exactly how pytest reads
    PYTEST_ADDOPTS; reading it any other way could resolve a different
    directory than the child actually uses, which is worse than not reading it.
    """
    raw = os.environ.get("PYTEST_ADDOPTS", "").strip()
    if not raw:
        return None
    try:
        tokens = shlex.split(raw, posix=True)
    except ValueError as error:
        raise ContractError(
            "PYTEST_ADDOPTS is not parseable, so the owned basetemp cannot be "
            "resolved; clear it and re-run through tools/lane-exec.ps1"
        ) from error
    for index, token in enumerate(tokens):
        value = ""
        if token == _BASETEMP_FLAG:
            value = tokens[index + 1] if index + 1 < len(tokens) else ""
        elif token.startswith(_BASETEMP_FLAG + "="):
            value = token.partition("=")[2]
        else:
            continue
        return Path(value) if value else None
    return None


def _validate_isolated_basetemp(basetemp: Path, *, origin: str) -> Path:
    """An owned basetemp is absolute and is not a shared rotation root.

    Per shared root -- the system temp root and the resolved DevInfra temp root
    (`temp_root.resolve_temp_root()`, BL-203), the same directory unless one is
    configured -- two directories are refused and only two: the root itself (or
    one of its parents), and a `<root>/pytest-of-<user>` directory under it.
    Those are the trees pytest rotates -- they carry the numbered `pytest-N`
    runs and the `pytest-current` symlink whose last writer owns it -- and the
    configured root is never a basetemp, because pytest wipes its basetemp.
    Anything BELOW them is private to one run and perfectly safe, which is why
    the check names the roots rather than banning the subtree: a per-test
    `tmp_path / "basetemp"` is legitimate isolation and must keep working.
    """
    resolved = Path(basetemp).expanduser()
    if not resolved.is_absolute():
        raise ContractError(
            f"{origin} basetemp {str(basetemp)!r} is not absolute"
        )
    resolved = Path(os.path.abspath(resolved))
    roots = {Path(os.path.abspath(Path(tempfile.gettempdir()))), resolve_temp_root()}
    for root in sorted(roots):
        if resolved == root or resolved in root.parents:
            raise ContractError(
                f"{origin} basetemp {str(resolved)!r} is the shared temp root itself"
            )
        if resolved.parent == root and resolved.name.startswith("pytest-of-"):
            raise ContractError(
                f"{origin} basetemp {str(resolved)!r} is pytest's shared default root; "
                "that tree owns the rotating pytest-current symlink"
            )
    return resolved


def resolve_provider_basetemp(
    provider: str, explicit: Path | None = None
) -> Path | None:
    """Decide the basetemp for one provider batch, fail-closed.

    Order: an explicit caller basetemp (standalone isolation, and what T3
    uses), otherwise the one the canonical wrapper owns and exported,
    otherwise refusal. Non-pytest providers write no basetemp and need none.
    """
    if provider not in _PYTEST_PROVIDERS and provider != FULL_PYTEST_PROVIDER:
        return None
    if explicit is not None:
        return _validate_isolated_basetemp(explicit, origin="caller-supplied")
    inherited = _inherited_basetemp()
    if inherited is not None:
        return _validate_isolated_basetemp(inherited, origin="wrapper-owned")
    raise ContractError(
        f"provider {provider!r} has no owned basetemp: run through "
        "tools/lane-exec.ps1, which owns the lane- and privilege-separated "
        "basetemp, or pass pytest_basetemp explicitly. Executing without one "
        "would fall back to pytest's shared default root."
    )


# --- BL-147 AP-3: the session state bracket ----------------------------------
#
# "No test session writes outside its basetemp" used to be proved by one test
# that re-ran the whole non-process `os_organism` scope in a child and hashed the
# live state around it -- a replica of the Full-pytest batch, ~280 s, that never
# saw the `process`, elevated or Assessment-world sessions at all. The property
# is about sessions, so it is now observed around the real ones: every batch this
# module executes, whatever its provider, is bracketed by a snapshot of the
# declared state roots, and any difference BLOCKS that batch.
#
# Per batch, never per batch group: each batch is its own process launch with its
# own before/after, so a write is attributed to exactly the batch that made it,
# and batches sharing a basetemp share nothing here -- the basetemp is not a
# declared root. Fail-closed: a snapshot that cannot be taken is itself drift.

#: The declared state roots, part one: every `os_organism/**/data` directory in the
#: lane (discovered, so a database added under a new capability is covered the
#: day it lands), minus dependency environments.
STATE_DATA_DIR_NAME = "data"
_STATE_PRUNE = frozenset({".venv", ".git", "__pycache__", "node_modules"})
#: Part two: the machine-global roots the quality machinery derives from the
#: one DevInfra temp root, `temp_root.resolve_temp_root()` (BL-138 AP-X-3-FIX,
#: F138-06; BL-203). Observed by entry name. The timing store left the temp root
#: for the Product Git common directory (BL-206 AP-A3), which is not observed.
STATE_TEMP_ROOTS: tuple[str, ...] = ("gepetto-node-trace", "gepetto-t3")
_SQLITE_SUFFIX = ".db"
_WAL_SUFFIXES = ("-wal", ".wal")
_SHM_SUFFIXES = ("-shm", ".shm")


def state_data_directories(lane_root: Path) -> tuple[Path, ...]:
    """Every live-state directory under `<lane>/os_organism`, discovered."""
    base = lane_root / "os_organism"
    found: list[Path] = []
    for directory, subdirectories, _files in os.walk(base):
        subdirectories[:] = sorted(d for d in subdirectories if d not in _STATE_PRUNE)
        current = Path(directory)
        if current.name == STATE_DATA_DIR_NAME and current != base:
            found.append(current)
    return tuple(sorted(found))


def logical_db_state(path: Path) -> str:
    """A digest of a database's committed CONTENT, read-only and WAL-inclusive.

    `iterdump()` projects schema and rows, not pages, so a checkpoint -- every
    byte of the file moving and no row changing -- is not drift. An unreadable
    database is reported as such, never skipped.
    """
    uri = f"file:{path.as_posix()}?mode=ro"
    try:
        with closing(sqlite3.connect(uri, uri=True, timeout=5.0)) as conn:
            digest = hashlib.sha256()
            for line in conn.iterdump():
                digest.update(line.encode("utf-8", "surrogatepass"))
                digest.update(b"\n")
            return f"logical:{digest.hexdigest()}"
    except (sqlite3.Error, OSError) as error:
        return f"logical-unreadable:{type(error).__name__}: {error}"


def _sidecar_owner(path: Path, suffixes: tuple[str, ...]) -> Path | None:
    for suffix in suffixes:
        if path.name.endswith(suffix):
            return path.with_name(path.name[: -len(suffix)])
    return None


def state_snapshot(lane_root: Path, directories: tuple[Path, ...] | None = None) -> dict[str, str]:
    """Lane-relative path -> content key, for every file under every data dir.

    `*.db` by logical content; `*-shm` never; `*-wal` only when its database is
    absent (a stray log is nobody's transient file); everything else by bytes.
    """
    out: dict[str, str] = {}
    for directory in state_data_directories(lane_root) if directories is None else directories:
        present = {path for path in directory.rglob("*") if path.is_file()}
        for path in sorted(present):
            relative = path.relative_to(lane_root).as_posix()
            owner = _sidecar_owner(path, _SHM_SUFFIXES)
            if owner is not None and owner in present:
                continue
            owner = _sidecar_owner(path, _WAL_SUFFIXES)
            if owner is not None and owner in present:
                continue
            if path.suffix == _SQLITE_SUFFIX:
                out[relative] = logical_db_state(path)
                continue
            try:
                out[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError as error:
                out[relative] = f"unreadable:{error.errno}"
    return out


#: BL-147 AP-4 WO-4-D (PL R4). A temp root's `lane-*` subtrees belong to their
#: lanes: this lane's is observed by entry, every other lane's is excluded by
#: RULE, never by a list of names. Top-level entries that are not a lane subtree
#: -- legacy residue, anything a test leaks -- stay observed.
LANE_SUBTREE_PREFIX = "lane-"
def state_temp_entries(temp_base: Path, lane: str | None = None) -> frozenset[str]:
    """Every observed entry under the declared temp roots.

    `<root>/<entry>` for each top-level entry that is not a lane subtree, and
    `<root>/<lane>/<entry>` for each entry of THIS lane's subtree. Other lanes'
    subtrees are not observed.
    """
    out: set[str] = set()
    for name in STATE_TEMP_ROOTS:
        directory = temp_base / name
        if not directory.is_dir():
            continue
        for path in directory.iterdir():
            if path.name.startswith(LANE_SUBTREE_PREFIX) and path.is_dir():
                if path.name == lane:
                    out.update(f"{name}/{lane}/{child.name}" for child in path.iterdir())
                continue
            out.add(f"{name}/{path.name}")
    return frozenset(out)


def state_difference(before: Mapping[str, str], after: Mapping[str, str]) -> list[str]:
    created = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    rewritten = sorted(k for k in set(before) & set(after) if before[k] != after[k])
    return (
        [f"created:   {p}" for p in created]
        + [f"removed:   {p}" for p in removed]
        + [f"rewritten: {p}" for p in rewritten]
    )


class StateBracket:
    """Before/after observation of the declared state roots around one batch.

    `own` names the entries this batch's executor itself writes into a temp root
    -- its node trace and the trace's `.progress`/`.collected.*`/`.shard.*`
    companions, all derived from the plan digest and batch id (T3: the bound run
    and batch id), under `own_root` (T3: `gepetto-t3`, BL-206 AP-A3). `own_entries`
    names exact `<root>/<name>` entries besides -- the T3 executor's per-batch
    basetemp under `gepetto-t3`, which is that batch's own sandbox. They are the
    only exclusions, and they are exact: another batch's trace or basetemp is
    somebody else's.
    """

    def __init__(
        self, lane_root: Path, temp_base: Path, own: tuple[str, ...],
        own_entries: tuple[str, ...] = (), lane: str | None = None,
        own_root: str = "gepetto-node-trace",
    ) -> None:
        self._lane_root = lane_root
        self._own_root = own_root
        self._temp_base = temp_base
        self._lane = lane
        self._own = own
        self._own_entries = frozenset(own_entries)
        self._before: tuple[dict[str, str], frozenset[str]] | None = None
        self._failure: str | None = None

    def _take(self) -> tuple[dict[str, str], frozenset[str]]:
        return state_snapshot(self._lane_root), state_temp_entries(self._temp_base, self._lane)

    def _mine(self, entry: str) -> bool:
        if entry in self._own_entries:
            return True
        root, _, name = entry.partition("/")
        if self._lane is not None and name.startswith(self._lane + "/"):
            name = name[len(self._lane) + 1:]
        return root == self._own_root and any(
            name == own or name.startswith(own + ".") for own in self._own
        )

    def open(self) -> None:
        try:
            self._before = self._take()
        except Exception as error:
            self._failure = f"snapshot failed before the batch: {type(error).__name__}: {error}"

    def close(self) -> tuple[str, ...]:
        if self._failure is not None or self._before is None:
            return (f"state bracket: {self._failure or 'never opened'}",)
        try:
            data_after, temp_after = self._take()
        except Exception as error:
            return (f"state bracket: snapshot failed after the batch: {type(error).__name__}: {error}",)
        data_before, temp_before = self._before
        drift = state_difference(data_before, data_after)
        drift += [f"created:   %TEMP%/{e}" for e in sorted(temp_after - temp_before) if not self._mine(e)]
        drift += [f"removed:   %TEMP%/{e}" for e in sorted(temp_before - temp_after) if not self._mine(e)]
        return tuple(drift)


class PhaseClock:
    """Measured phases of one batch invocation (BL-147 AP-5, PL R2/R3).

    Monotonic, relative to the clock's own origin. `receipt_phases` is what the
    receipt carries (integer micro-seconds, because the receipt is canonical
    JSON); `timing_phases` is what the store and the sidecar carry. A phase is
    only ever something that was measured around real work -- nothing here is
    derived or estimated.
    """

    def __init__(self) -> None:
        self.origin = time.monotonic()
        self._items: list[tuple[str, float, float]] = []

    @contextmanager
    def phase(self, name: str, progress: Any = None):
        if progress is not None:
            progress.phase = name
        start = time.monotonic()
        try:
            yield
        finally:
            self._items.append((name, start - self.origin, time.monotonic() - start))

    def add(self, name: str, start: float, seconds: float) -> None:
        """A phase measured elsewhere: `start` is a monotonic instant."""
        self._items.append((name, max(0.0, start - self.origin), max(0.0, seconds)))

    def receipt_phases(self) -> tuple[tuple[str, int, int], ...]:
        return tuple(
            (name, _microseconds(start) or 0, _microseconds(seconds) or 0)
            for name, start, seconds in self._items
        )

    def timing_phases(self) -> tuple[tuple[str, float, float], ...]:
        return tuple(self._items)


@dataclass(frozen=True, slots=True)
class BracketedRun:
    """What one provider launch inside a `StateBracket` produced.

    `detail` is the provider's own output (or the launch error); `reason` is
    set only when the launch itself was refused -- a timeout -- and is what the
    receipt states first (BL-147 AP-5, PL R5).
    """

    outcome: ProviderOutcome
    detail: str
    wall_seconds: float
    state_drift: tuple[str, ...]
    reason: str = ""


def _launch_phases(
    clock: PhaseClock, progress: Any, started: float, started_epoch: float, wall: float,
) -> None:
    """Split the launch into `collect` and `run` where the node trace can say so.

    `collect` ends at the first node report the controller saw (interpreter
    start, plugin load, collection and xdist worker start all precede it); a
    provider without a trace has one `run` phase. Both are measured, the split
    point is the plugin's own wall-clock stamp.
    """
    trace = getattr(progress, "trace", None)
    live = load_live_progress(trace) if trace is not None else None
    first = live.first_report_epoch if live is not None else None
    if first is None:
        clock.add("run", started, wall)
        return
    collect = min(max(0.0, first - started_epoch), wall)
    clock.add("collect", started, collect)
    clock.add("run", started + collect, wall - collect)


def run_bracketed_batch(
    *,
    batch: ProviderBatch,
    lane_root: Path,
    launch: Callable[[], Any],
    progress: Any,
    state_lane_root: Path,
    state_temp_base: Path,
    own: tuple[str, ...],
    own_entries: tuple[str, ...] = (),
    lane: str | None = None,
    phases: PhaseClock | None = None,
    outcome_batch: ProviderBatch | None = None,
    own_root: str = "gepetto-node-trace",
) -> BracketedRun:
    """The one bracketed provider launch both executors share (BL-147 AP-4 R1).

    Snapshot, launch, derive the provider outcome, snapshot again. The drift is
    returned rather than applied because each executor runs its own identity
    probe between the launch and the verdict; `block_on_state_drift` is the
    verdict, applied last, so a drifted batch reads BLOCKED whatever the probe
    said. The wall is measured around the launch and outside the `try`, so a
    batch ending in EXECUTION_ERROR still records what the failure cost.

    BL-147 AP-5: the bracket snapshots and the launch are timed as phases, and
    the caller -- not this function -- owns the live line, because the line
    runs from the first snapshot to the finished receipt.
    """
    clock = phases if phases is not None else PhaseClock()
    with clock.phase("bracket_open", progress):
        bracket = StateBracket(state_lane_root, state_temp_base, own, own_entries, lane, own_root)
        bracket.open()
    outcome = ProviderOutcome.EXECUTION_ERROR
    detail = "provider did not execute"
    reason = ""
    if progress is not None:
        progress.phase = "launch"
    started = time.monotonic()
    started_epoch = time.time()
    try:
        completed = launch()
        returncode = getattr(completed, "returncode", None)
        if getattr(completed, "timed_out", False):
            detail = _result_detail(completed)
            reason = timeout_reason(completed)
        elif batch.provider == NODE_TEST_PROVIDER:
            # The declared files decide the Node verdict (`node_addressed_batch`).
            outcome, summary = node_result(completed, outcome_batch or batch, lane_root)
            # The verdict line first, then the complete JUnit/stdout, so the full
            # output file keeps what the summary was derived from.
            detail = summary + "\n" + _result_detail(completed)
        elif type(returncode) is not int:
            detail = "provider returned a malformed result without an integer return code"
        else:
            outcome = ProviderOutcome.PASS if returncode == 0 else ProviderOutcome.FAIL
            detail = _result_detail(completed)
    except Exception as error:
        detail = f"provider execution error: {type(error).__name__}: {error}"
    wall_seconds = time.monotonic() - started
    _launch_phases(clock, progress, started, started_epoch, wall_seconds)
    with clock.phase("bracket_close", progress):
        drift = bracket.close()
    return BracketedRun(outcome, detail, wall_seconds, drift, reason)


def recheck_world_environment(
    check: Callable[[str], float] | None, outcome: ProviderOutcome, reason: str,
) -> tuple[ProviderOutcome, str]:
    """BL-206 AP-B6: the Verify call after the provider exits. A refusal (either
    code) is EXECUTION_ERROR, so the batch is BLOCKED and has no PASS."""
    if check is None:
        return outcome, reason
    try:
        check("after")
    except ContractError as error:
        return ProviderOutcome.EXECUTION_ERROR, "; ".join(item for item in (reason, str(error)) if item)
    return outcome, reason


def block_on_state_drift(
    outcome: ProviderOutcome, detail: str, state_drift: tuple[str, ...]
) -> tuple[ProviderOutcome, str]:
    """Drift, or a snapshot that could not be taken, BLOCKS the batch."""
    if not state_drift:
        return outcome, detail
    return ProviderOutcome.EXECUTION_ERROR, (
        f"state bracket: {len(state_drift)} entr{'y' if len(state_drift) == 1 else 'ies'} "
        "changed outside the batch basetemp: " + "; ".join(state_drift[:5])
        + ("; ..." if len(state_drift) > 5 else "")
    )


# --- BL-147 AP-5 (PL R5): bounded provider runs -----------------------------
#
# Every provider run, git call and wrapper child has a timeout. The values live
# in ONE table; `tools/lane-exec.ps1` restates the `wrapper:*` rows by hand,
# because it runs before any interpreter is proven. A provider bound is
# max(floor, multiplier x the slowest comparable PASS wall in the store), so a
# batch that got slower is not killed for it, and a batch with no history gets
# the floor. A parent that bounds a batch child (lane-exec, the dev-lanes
# controller) takes ONE `BatchTimeoutDecision` per invocation and hands the
# same decision to the executor, so the two bounds cannot drift apart. Expiry
# kills the WHOLE process tree -- on Windows a Job Object, because
# `subprocess.run(timeout=)` kills only the direct child and then blocks again
# on pipes still held by xdist workers -- keeps the partial output, and ends the
# batch BLOCKED (exit 2) with the reason in the receipt.


@dataclass(frozen=True, slots=True)
class TimeoutRule:
    site: str
    floor_seconds: float
    #: 0 = fixed; otherwise the bound is max(floor, multiplier x history).
    history_multiplier: float
    note: str


TIMEOUT_TABLE: tuple[TimeoutRule, ...] = (
    TimeoutRule("provider:pytest-family", 3600.0, 3.0,
                "pytest, pytest_elevated, dependency worlds"),
    TimeoutRule("provider:full_pytest", 3600.0, 3.0, "Full pytest (T2/T3)"),
    TimeoutRule("provider:node_test", 600.0, 3.0, "node --test"),
    TimeoutRule("provider:powershell_smoke", 600.0, 3.0, "PowerShell smoke member"),
    TimeoutRule("git", 120.0, 0.0, "every git call in execution/integration/worlds"),
    TimeoutRule("world_interpreter", 120.0, 0.0, "world interpreter version probe"),
    TimeoutRule("wrapper:provenance", 300.0, 0.0, "lane-exec provenance child"),
    TimeoutRule("wrapper:shell_probe", 60.0, 0.0, "lane-exec pwsh version probe"),
    TimeoutRule("wrapper:timeout_query", 120.0, 0.0, "a parent asks for the batch timeout decision"),
    TimeoutRule("batch:child_overhead", 900.0, 0.0,
                "whole-child allowance beyond the provider run: interpreter start, "
                "catalog construction (candidate inventory), plan validation, source "
                "probes, state-bracket snapshots, collection, receipt publication"),
    TimeoutRule("wrapper:close", 120.0, 0.0, "lane-exec gate close (store + closure)"),
    TimeoutRule("wrapper:command", 3600.0, 0.0, "lane-exec T0 / NoTest caller command"),
)
_TIMEOUTS: dict[str, TimeoutRule] = {rule.site: rule for rule in TIMEOUT_TABLE}


def timeout_rule(site: str) -> TimeoutRule:
    try:
        return _TIMEOUTS[site]
    except KeyError as error:
        raise ContractError(f"no declared timeout for site {site!r}") from error


def fixed_timeout(site: str) -> float:
    return timeout_rule(site).floor_seconds


def provider_site(provider: str) -> str:
    if provider == FULL_PYTEST_PROVIDER:
        return "provider:full_pytest"
    if provider == NODE_TEST_PROVIDER:
        return "provider:node_test"
    if provider == POWERSHELL_SMOKE_PROVIDER:
        return "provider:powershell_smoke"
    return "provider:pytest-family"


@dataclass(frozen=True, slots=True)
class TimeoutDecision:
    seconds: float
    source: str


def provider_timeout(
    plan: EvidencePlan, batch: ProviderBatch, gate: GateLevel | str, *,
    path: Path | None = None, product_root: Path | None = None,
) -> TimeoutDecision:
    """max(floor, multiplier x slowest comparable PASS wall) for one batch.

    The store is `path`, else the one resolved from `product_root`
    (`gate_timing.store_root`). No location is the floor, said to be blocked
    (BL-206 AP-A3); it never refuses.
    """
    rule = timeout_rule(provider_site(batch.provider))
    if path is None:
        try:
            path = store_path(product_root)
        except StoreLocationUnresolved:
            return TimeoutDecision(
                rule.floor_seconds,
                f"floor {rule.floor_seconds:g} s (store blocked: location unresolved)",
            )
    walls = comparable_walls(
        gate=gate.value if isinstance(gate, GateLevel) else str(gate),
        provider=batch.provider,
        catalog_digest=plan.catalog_digest,
        basis=_batch_basis(plan, batch),
        path=path,
    )
    history = rule.history_multiplier * max(walls) if walls else 0.0
    if history > rule.floor_seconds:
        return TimeoutDecision(
            history, f"history {rule.history_multiplier:g} x {max(walls):.1f} s ({len(walls)} runs)"
        )
    return TimeoutDecision(
        rule.floor_seconds,
        f"floor {rule.floor_seconds:g} s" + ("" if walls else " (no comparable history)"),
    )


TIMEOUT_DECISION_KIND = "batch-timeout-decision/1"
_TIMEOUT_DECISION_FIELDS = (
    "kind", "plan_digest", "batch", "gate", "provider_seconds", "child_seconds", "source",
)
_TIMEOUT_DECISION_SOURCE_MAX = 200


def child_overhead_seconds() -> int:
    return int(timeout_rule("batch:child_overhead").floor_seconds)


@dataclass(frozen=True, slots=True)
class BatchTimeoutDecision:
    """The one timeout decision of one batch invocation (E1).

    The parent bounds the whole executor child by `child_seconds`; the executor
    bounds the provider run by `provider_seconds` from the SAME decision instead
    of re-reading the store, so history recorded between the two reads cannot
    move one bound without the other. `child_seconds - provider_seconds` is the
    declared `batch:child_overhead` allowance. A decision is a bound only: it
    authorizes nothing, and the executor's plan, candidate, export, batch and
    context checks are unchanged.
    """

    plan_digest: str
    batch_id: str
    gate: str
    provider_seconds: int
    child_seconds: int
    source: str

    def to_text(self) -> str:
        return canonical_json({
            "kind": TIMEOUT_DECISION_KIND,
            "plan_digest": self.plan_digest,
            "batch": self.batch_id,
            "gate": self.gate,
            "provider_seconds": self.provider_seconds,
            "child_seconds": self.child_seconds,
            "source": self.source,
        }).decode("ascii")

    @property
    def provider(self) -> TimeoutDecision:
        return TimeoutDecision(
            float(self.provider_seconds), f"{self.source}; decided once for this invocation"
        )


def _decision_gate(gate: GateLevel | str) -> str:
    return gate.value if isinstance(gate, GateLevel) else str(gate)


def decide_batch_timeout(
    plan: EvidencePlan, batch_id: str, gate: GateLevel | str, *, path: Path | None = None,
    product_root: Path | None = None,
) -> BatchTimeoutDecision:
    """Decide the provider and whole-child bound of one batch invocation.

    No comparable history is a valid decision (the floor). A batch the plan does
    not authorize, or a gate the plan was not made for, is refused: there is no
    fallback bound for an invocation that cannot run.
    """
    gate_value = _decision_gate(gate)
    if gate_value != plan.requested_gate.value:
        raise ContractError(
            f"TIMEOUT_DECISION_REFUSED: gate {gate_value} does not match the plan gate "
            f"{plan.requested_gate.value}"
        )
    batch = next((item for item in plan.batches if item.id == batch_id), None)
    if batch is None:
        raise ContractError(f"TIMEOUT_DECISION_REFUSED: batch {batch_id!r} is not in the plan")
    decision = provider_timeout(plan, batch, gate_value, path=path, product_root=product_root)
    provider_seconds = int(-(-decision.seconds // 1))
    return BatchTimeoutDecision(
        plan_digest=plan.plan_digest,
        batch_id=batch.id,
        gate=gate_value,
        provider_seconds=provider_seconds,
        child_seconds=provider_seconds + child_overhead_seconds(),
        source=decision.source[:_TIMEOUT_DECISION_SOURCE_MAX],
    )


def accept_batch_timeout(
    text: str, plan: EvidencePlan, batch: ProviderBatch, gate: GateLevel | str,
) -> TimeoutDecision:
    """The provider bound of a parent's decision, or a refusal before anything runs.

    The decision must name this plan, batch and gate, keep the provider floor of
    the batch's provider, and carry exactly the declared child allowance -- so a
    stale, foreign or hand-made decision cannot lower a bound or desynchronize
    the parent's watchdog from the provider bound it was derived with.
    """
    def refuse(reason: str) -> ContractError:
        return ContractError("TIMEOUT_DECISION_INVALID: " + reason)

    try:
        value = parse_contract_json(text)
    except (ContractError, ValueError) as error:
        raise refuse(f"not a JSON decision ({error})") from error
    if not isinstance(value, Mapping) or set(value) != set(_TIMEOUT_DECISION_FIELDS):
        raise refuse("fields differ from " + ", ".join(_TIMEOUT_DECISION_FIELDS))
    if value["kind"] != TIMEOUT_DECISION_KIND:
        raise refuse(f"kind {value['kind']!r}")
    for key in ("provider_seconds", "child_seconds"):
        if type(value[key]) is not int or value[key] <= 0:
            raise refuse(f"{key} is not a positive integer")
    if (not isinstance(value["source"], str) or not value["source"]
            or len(value["source"]) > _TIMEOUT_DECISION_SOURCE_MAX):
        raise refuse("source is not a bounded non-empty text")
    expected = {
        "plan_digest": plan.plan_digest, "batch": batch.id, "gate": _decision_gate(gate),
    }
    for key, wanted in expected.items():
        if value[key] != wanted:
            raise refuse(f"{key} {value[key]!r} is not this invocation's {wanted!r}")
    floor = timeout_rule(provider_site(batch.provider)).floor_seconds
    if value["provider_seconds"] < floor:
        raise refuse(f"provider_seconds {value['provider_seconds']} is below the floor {floor:g} s")
    if value["child_seconds"] != value["provider_seconds"] + child_overhead_seconds():
        raise refuse(
            f"child_seconds {value['child_seconds']} is not provider_seconds + the declared "
            f"{child_overhead_seconds()} s allowance"
        )
    return BatchTimeoutDecision(
        value["plan_digest"], value["batch"], value["gate"],
        value["provider_seconds"], value["child_seconds"], value["source"],
    ).provider


@dataclass(frozen=True, slots=True)
class ProviderRun:
    """A bounded provider launch. `returncode` is None when it was killed."""

    returncode: int | None
    stdout: str
    stderr: str
    timed_out: bool = False
    timeout_seconds: float | None = None
    timeout_source: str = ""
    killed_by: str = ""


class _ProcessTree:
    """Kill a child AND everything it started.

    Windows: the child is assigned to a fresh Job Object right after it is
    created, so every process it starts afterwards belongs to the job too and
    `TerminateJobObject` takes the whole tree -- including children whose
    parent already exited, which `taskkill /T` cannot find. `taskkill /T /F` is
    the fallback when the job cannot be created; POSIX uses the process group.
    """

    def __init__(self, process: subprocess.Popen[bytes]) -> None:
        self.process = process
        self._job: int | None = None
        if sys.platform == "win32":
            try:
                import ctypes

                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel32.CreateJobObjectW.restype = ctypes.c_void_p
                kernel32.CreateJobObjectW.argtypes = (ctypes.c_void_p, ctypes.c_wchar_p)
                kernel32.AssignProcessToJobObject.argtypes = (ctypes.c_void_p, ctypes.c_void_p)
                kernel32.TerminateJobObject.argtypes = (ctypes.c_void_p, ctypes.c_uint)
                kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
                self._kernel32 = kernel32
                job = kernel32.CreateJobObjectW(None, None)
                if job and kernel32.AssignProcessToJobObject(job, int(process._handle)):
                    self._job = job
                elif job:
                    kernel32.CloseHandle(job)
            except Exception:
                self._job = None

    def kill(self) -> str:
        if self._job is not None and self._kernel32.TerminateJobObject(self._job, 1):
            return "job object"
        if sys.platform == "win32":
            try:
                subprocess.run(
                    ("taskkill", "/T", "/F", "/PID", str(self.process.pid)),
                    capture_output=True, timeout=60, check=False,
                )
                return "taskkill /T /F"
            except (OSError, subprocess.TimeoutExpired):
                pass
        else:
            try:
                os.killpg(self.process.pid, 9)
                return "process group"
            except OSError:
                pass
        self.process.kill()
        return "direct child only"

    def close(self) -> None:
        if self._job is not None:
            self._kernel32.CloseHandle(self._job)
            self._job = None


def run_bounded(
    argv: Sequence[str],
    cwd: Path,
    *,
    env: Mapping[str, str] | None,
    timeout: TimeoutDecision | None,
    encoding: str | None = None,
) -> ProviderRun:
    """Run a provider with its output spooled to FILES, bounded by `timeout`.

    Files, not pipes: a pipe stays open while any grandchild holds it, so a
    leaked process could keep the reader waiting after the provider had long
    exited. The spool lives in a private `mkdtemp` directory at the top of the
    temp root -- no declared state root -- and is removed after reading.
    """
    spool = Path(tempfile.mkdtemp(prefix="os-devinfra-provider-"))
    out_path, err_path = spool / "stdout", spool / "stderr"
    try:
        with open(out_path, "wb") as out, open(err_path, "wb") as err:
            process = subprocess.Popen(
                list(argv), cwd=cwd, env=None if env is None else dict(env),
                stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                start_new_session=sys.platform != "win32",
            )
        tree = _ProcessTree(process)
        timed_out = False
        killed_by = ""
        try:
            returncode: int | None = process.wait(
                timeout=None if timeout is None else timeout.seconds
            )
        except subprocess.TimeoutExpired:
            timed_out = True
            killed_by = tree.kill()
            try:
                process.wait(timeout=60)
            except subprocess.TimeoutExpired:
                pass
            returncode = None
        finally:
            tree.close()
        text = encoding or locale.getpreferredencoding(False)
        return ProviderRun(
            returncode,
            out_path.read_bytes().decode(text, errors="replace"),
            err_path.read_bytes().decode(text, errors="replace"),
            timed_out,
            None if timeout is None else timeout.seconds,
            "" if timeout is None else timeout.source,
            killed_by,
        )
    finally:
        shutil.rmtree(spool, ignore_errors=True)


def timeout_reason(run: Any) -> str:
    seconds = getattr(run, "timeout_seconds", None)
    source = getattr(run, "timeout_source", "")
    killed = getattr(run, "killed_by", "") or "unknown"
    limit = "unknown" if seconds is None else f"{seconds:.0f} s"
    return (
        f"provider timeout after {limit} (limit: {source or 'unstated'}); "
        f"process tree killed ({killed}); partial output kept"
    )


def bounded_git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """A git call bounded by the table's `git` row; expiry is a refusal."""
    limit = fixed_timeout("git")
    try:
        return subprocess.run(
            ("git", "-C", str(root), *args),
            capture_output=True, text=True, check=False, timeout=limit,
        )
    except subprocess.TimeoutExpired as error:
        raise ContractError(f"git {' '.join(args)} timed out after {limit:.0f} s") from error


def _default_runner(argv: tuple[str, ...], cwd: Path) -> ProviderRun:
    """The unbounded form, kept for direct callers; the executors replace it by
    `provider_launch`, which carries the batch's timeout."""
    return run_bounded(argv, cwd, env=provider_environment(cwd, inherit_addopts=True),
                       timeout=None)


def provider_launch(
    invocation: ProviderInvocation,
    batch: ProviderBatch,
    lane_root: Path,
    runner: Runner | None,
    *,
    inherit_addopts: bool,
    timeout: TimeoutDecision,
    canonical_python: Path | None = None,
) -> Callable[[], Any]:
    """The launch both executors hand to `run_bracketed_batch` (PL R6).

    An injected runner is called as it always was. The default is the bounded
    runner with this batch's timeout, in the environment of its provider: the
    Node environment for `node_test`, and the pytest-family environment --
    with or without the wrapper's addopts -- for everything else.
    """
    if runner is not None and runner is not _default_runner:
        return lambda: runner(invocation.argv, lane_root)
    if batch.provider == NODE_TEST_PROVIDER:
        return lambda: run_bounded(
            invocation.argv, lane_root, env=node_environment(), timeout=timeout,
            encoding="utf-8",
        )
    if batch.provider in PYTEST_FAMILY_PROVIDERS:
        if Path(batch.required_context.worktree_identity).resolve() != lane_root.resolve():
            raise ContractError("provider product root differs from required context")
        world = WORLD_PROVIDERS.get(batch.provider, "root")
        canonical = canonical_python
        if canonical is None:
            if world != "root":
                raise ContractError("world provider requires explicit canonical product Python")
            canonical = Path(invocation.argv[0])
        return lambda: run_product_pytest(
            invocation.argv, lane_root, canonical, world,
            inherit_addopts=inherit_addopts, timeout=timeout,
        )
    return lambda: run_bounded(
        invocation.argv, lane_root,
        env=provider_environment(lane_root, inherit_addopts=inherit_addopts) | {"PYTHONDONTWRITEBYTECODE": "1"},
        timeout=timeout,
    )


# --- the short receipt text and the full output file (PL R4) ---------------

#: The short receipt keeps at most this many lines of provider text and this
#: many characters, taken from the END of the output: pytest, node and a
#: traceback all put the verdict-bearing lines last.
DIAGNOSTIC_LINES = 19
DIAGNOSTIC_CHARS = 4000


def _escape_line(line: str) -> str:
    return "| " + ascii(line)[1:-1]


def _bounded_diagnostic(detail: str) -> str:
    """Escape provider-controlled text; bound the first diagnostic, not validators."""
    lines = str(detail).splitlines()
    # Keep machine-derived identity ahead of selected provider text. Pytest's
    # assertion lines and short summary survive even a long progress preamble.
    metadata = [i for i, line in enumerate(lines[:2])
                if "failing_nodes=" in line or line.startswith("provider exit=")]
    useful = [i for i, line in enumerate(lines) if re.match(
        r"^\s*(?:E\s+|>\s+|(?:FAILED|ERROR)\s+\S|"
        r"(?:[\w.]+(?:Error|Exception|Failure)|Exception|SystemExit|KeyboardInterrupt):)", line)]
    sections = [i for i, line in enumerate(lines)
                if re.match(r"^=+.*(?:FAILURES|ERRORS|short test summary).*?=+$", line)]
    start = sections[0] if sections and not useful else 0
    order = list(dict.fromkeys([*metadata, *useful, *range(start, len(lines))]))
    shown = []
    budget = DIAGNOSTIC_CHARS
    for i in order[:DIAGNOSTIC_LINES]:
        line = lines[i]
        escaped = _escape_line(line)
        shown.append(escaped[:budget])
        budget -= len(shown[-1]) + 1
        if budget <= 0:
            break
    shown.append(f"| omitted_lines={max(0, len(lines) - len(shown))}")
    return "\n".join(shown)


def _tail_diagnostic(head: Sequence[str], detail: str) -> str:
    """PL R4: the head facts, then the LAST lines of the provider text.

    `head` is machine-derived (outcome, failing nodes, reason, the full-output
    reference) and is always kept. The provider text is escaped, and the tail
    is taken until DIAGNOSTIC_LINES lines or DIAGNOSTIC_CHARS characters are
    used; `omitted_lines` says how much is only in the full-output file.
    """
    lines = str(detail).splitlines()
    meta: list[str] = []
    while len(meta) < 2 and len(lines) > len(meta) and re.match(
        r"^(?:provider exit=|Node )", lines[len(meta)]
    ):
        meta.append(lines[len(meta)])
    body = lines[len(meta):]
    while body and not body[-1].strip():
        body.pop()
    shown = [_escape_line(line) for line in (*head, *meta)]
    budget = DIAGNOSTIC_CHARS - sum(len(line) + 1 for line in shown)
    tail: list[str] = []
    for line in reversed(body):
        if len(shown) + len(tail) >= DIAGNOSTIC_LINES or budget <= 0:
            break
        escaped = _escape_line(line)[:budget]
        tail.append(escaped)
        budget -= len(escaped) + 1
    shown.extend(reversed(tail))
    shown.append(f"| omitted_lines={len(body) - len(tail)}")
    return "\n".join(shown)


def _result_detail(completed: Any) -> str:
    stdout = str(getattr(completed, "stdout", "") or "")
    stderr = str(getattr(completed, "stderr", "") or "")
    raw = stdout + ("\n" if stdout and stderr else "") + stderr
    code = getattr(completed, "returncode", "unavailable")
    if getattr(completed, "timed_out", False):
        code = "killed"
    return f"provider exit={code}\n" + raw


def _project_result(plan: EvidencePlan, batch: ProviderBatch,
                    outcome: ProviderOutcome, detail: str, *,
                    reason: str = "", output_ref: str = "") -> str:
    suffix = f"; {output_ref}" if output_ref else ""
    if outcome is ProviderOutcome.PASS:
        counts = ""
        if batch.provider in PYTEST_FAMILY_PROVIDERS:
            nodes = load_node_trace(node_trace_path(plan, batch)).nodes
            counts = f"; reported_nodes={len(nodes)}"
        elif batch.provider == NODE_TEST_PROVIDER:
            # node_result supplies a validated aggregate before any diagnostic suffix.
            match = re.search(r"Node tests: PASS=\d+ FAIL=\d+ SKIP=\d+; rc=0", detail)
            counts = f"; {match.group(0)}" if match else ""
        return f"PASS; validated_members={len(batch.members)}{counts}{suffix}"
    failing = []
    if batch.provider in PYTEST_FAMILY_PROVIDERS:
        try:
            failing = sorted(node for node, record in
                             load_node_trace(node_trace_path(plan, batch)).nodes.items()
                             if record.outcome in ("failed", "error"))
        except (ContractError, OSError):
            pass
    names = ", ".join(ascii(node)[:240] for node in failing[:5]) or "unavailable"
    head = [f"{outcome.value}; failing_nodes={names}; omitted_nodes={max(0, len(failing) - 5)}"]
    if reason:
        head.append(f"reason: {reason}")
    if output_ref:
        head.append(output_ref)
    return _tail_diagnostic(head, detail)



# --- gate cost capture (BL-138 AP-6) -------------------------------------
#
# Everything below is DIAGNOSTIC. P8: history is never gate-relevant, so no path
# here may change an outcome, a receipt or an exit code. Two rules enforce that
# by construction:
#
#   * every capture call sits behind `_note_timing_failure`, which prints one
#     line to stderr and returns;
#   * nothing is written to stdout. stdout carries the D8 result block, whose
#     bytes are asserted (`test_lane_exec.py::assert_block_bytes`), and the
#     receipt is a file. Progress and the report go to stderr, which is what
#     makes the byte-identity proof in the tests possible at all.
#
# BL-147 AP-5 carves out exactly one exception, by PL ruling R5: the provider
# TIMEOUT is derived from the same history (`provider_timeout`). The live line,
# the plan value, the store and the closure remain diagnostic.

#: How often the progress thread re-reads the counter the plugin publishes.
#: One second: fast enough that a 445 s batch looks alive, slow enough that the
#: read costs nothing next to the batch it is watching.
_PROGRESS_POLL_SECONDS = 1.0
#: At most one live line per this many seconds.
_PROGRESS_LINE_SECONDS = 5.0


def _note_timing_failure(stream: Any, what: str, error: BaseException) -> None:
    """A capture defect is reported and then dropped, never raised.

    Deliberately broad at every call site: an exception escaping into
    `execute_plan_batch` would turn a green batch into an EXECUTION_ERROR, which
    is precisely measurement deciding a verdict.
    """
    print(f"[!] {what} not recorded: {type(error).__name__}: {error}", file=stream)


def _clock(seconds: float) -> str:
    minutes, rest = divmod(int(max(0.0, seconds)), 60)
    return f"{minutes:02d}:{rest:02d}"


def _plan_text(seconds: float) -> str:
    """BL-147 AP-5a F3: a sub-10 s plan keeps a tenth, never ``plan 0 s``."""
    return f"{seconds:.1f}" if seconds < 10 else f"{seconds:.0f}"


def _short_node(nodeid: str, width: int = 90) -> str:
    node = ascii(nodeid)[1:-1]
    return node if len(node) <= width else "..." + node[-(width - 3):]


class _BatchProgress:
    """The live line (BL-147 AP-5, PL R2).

    ``gate | domain | provider | completed/total | elapsed | phase [| plan N s]``

    `completed` counts call/teardown reports, never setup (plugin progress v2);
    a provider that reports no nodes shows ``-/<members> members``. The phase is
    the executor's own step (``bracket_open``, ``launch``, ``bracket_close``,
    ``probe_after``, ``receipt``) and, inside the launch, what the progress file
    says: ``collect`` before the first node report, ``run`` with the oldest node
    still in flight, ``finishing`` once every collected node completed. The plan
    value appears only when a comparable history row exists; nothing estimates
    a remainder. Newline-rendered, ANSI-free, stderr only; never a verdict.
    """

    def __init__(
        self, trace: Path | None, label: str, members: int, stream: Any, *,
        gate: str = "", domains: Sequence[str] = (), provider: str = "",
        plan_seconds: float | None = None, live: bool | None = None,
    ) -> None:
        self.trace = trace
        self.label = label
        self.members = members
        self.stream = stream
        self.gate = gate
        self.domains = tuple(domains)
        self.provider = provider or label.rpartition(" ")[2]
        self.plan_seconds = plan_seconds
        # A live line for every provider when the caller says so; the legacy
        # construction (trace or nothing) keeps its old silence for non-pytest.
        self.live = (trace is not None) if live is None else live
        self.phase = "start"
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._started = time.monotonic()
        self._printed_at = float("-inf")

    def __enter__(self) -> Self:
        if not self.live:
            return self
        self._started = time.monotonic()
        try:
            print(f"[*] {self.label}  {self.members} members", file=self.stream, flush=True)
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()
        except Exception:
            self._thread = None
        return self

    def _phase_text(self, live: LiveProgress | None) -> str:
        if self.phase != "launch":
            return self.phase
        if self.trace is None:
            return "run"
        # BL-147 AP-5a F1: a node in its first, long setup is in flight before
        # any report exists; it is shown rather than read as collection.
        if live is None or (live.first_report_epoch is None and not live.in_flight):
            return "collect"
        if live.collected and live.completed >= live.collected:
            return "finishing"
        if live.in_flight:
            nodeid, started = live.in_flight[0]
            return (f"run ({live.in_flight_count} in flight; oldest "
                    f"{_short_node(nodeid)} {int(max(0.0, time.time() - started))}s)")
        return "run"

    def line(self) -> str:
        now = time.monotonic()
        live = load_live_progress(self.trace) if self.trace is not None else None
        if self.trace is None:
            count = f"-/{self.members} members"
        elif live is None:
            count = "0/?"
        else:
            count = f"{live.completed}/{live.collected or '?'}"
        fields = [
            self.gate or "-",
            ",".join(self.domains) or "-",
            self.provider,
            count,
            _clock(now - self._started),
            self._phase_text(live),
        ]
        if self.plan_seconds is not None:
            fields.append(f"plan {_plan_text(self.plan_seconds)} s")
        return "[*] " + " | ".join(fields)

    def _draw(self, *, final: bool = False) -> None:
        now = time.monotonic()
        # At most one live line per five seconds, even for a fast report stream.
        # Always flush the final line, including batches shorter than a poll.
        if not final and now - self._printed_at < _PROGRESS_LINE_SECONDS:
            return
        print(self.line(), file=self.stream, flush=True)
        self._printed_at = now

    def _run(self) -> None:
        while not self._stop.wait(_PROGRESS_POLL_SECONDS):
            try:
                self._draw()
            except Exception:
                return  # Observability cannot change a provider result.

    def __exit__(self, *_exc: object) -> None:
        if self._thread is None:
            return
        self._stop.set()
        self._thread.join(timeout=10 * _PROGRESS_POLL_SECONDS)
        try:
            self._draw(final=True)
            if self.trace is None:
                return
            trace = load_node_trace(self.trace)
            # Reuse the final trace's phase-summed, xdist-deduplicated durations.
            # Bound both the number and width of lines; escape control characters.
            slowest = sorted(trace.nodes.items(), key=lambda item: (-item[1].seconds, item[0]))[:3]
            for nodeid, record in slowest:
                node = ascii(nodeid)[1:-1]
                if len(node) > 180:
                    node = "..." + node[-177:]
                print(f"[*] node {record.seconds:.3f}s {node}", file=self.stream, flush=True)
        except Exception:
            pass


def _batch_basis(plan: EvidencePlan, batch: ProviderBatch) -> str:
    """Member set and batch form. Never the batch id -- see gate_timing."""
    full = batch.provider == FULL_PYTEST_PROVIDER
    return basis_fingerprint(
        provider=batch.provider,
        members=[(item.family_id, item.member_id) for item in batch.members],
        scope=_FULL_PYTEST_SCOPE if full else (),
        deselected=sorted(full_pytest_deselected(plan.lifecycle)) if full else (),
    )


def family_domains(catalog: EvidenceCatalog, batch: ProviderBatch) -> dict[str, str]:
    """Family -> evidence domain (`EvidenceCategory`) for one batch's Families."""
    out: dict[str, str] = {}
    for reference in batch.members:
        try:
            out[reference.family_id] = catalog.family(reference.family_id).evidence_category.value
        except (ContractError, AttributeError):
            out[reference.family_id] = "unknown"
    return out


def _collect_batch_timing(
    *,
    plan: EvidencePlan,
    catalog: EvidenceCatalog,
    batch: ProviderBatch,
    actual_context: ExecutionContext,
    invocation: ProviderInvocation,
    receipt: ExecutionReceipt,
    gate: GateLevel | str,
    run_id: str,
    wall_seconds: float,
    domains: Mapping[str, str] | None = None,
    started_utc: str = "",
    batch_started_utc: str = "",
    phases: tuple[tuple[str, float, float], ...] = (),
    diagnostic_stream: Any = None,
) -> BatchTiming:
    """L1 for every provider; L2/L3 folded in for the pytest family.

    Durations come from the v4 trace loader and are NEVER re-derived: xdist
    forwards every worker report to the controller, so the controller's own
    accumulation is a complete echo of every shard, and the loader's merge (max
    across sources, sum across phases) is the only place that is handled
    correctly. AP-5 section 2.3 said "sum" and was wrong by a factor of two.

    BL-147 AP-5: plus the disjoint allocation (PL R1), the Family domains, the
    executor start and the measured phases.
    """
    families: Mapping[str, tuple[float, int]] = {}
    members: Mapping[tuple[str, str], tuple[float, int]] = {}
    allocated: Mapping[str, float] = {}
    node_seconds: float | None = None
    node_count: int | None = None
    workers = 0
    if batch.provider in PYTEST_FAMILY_PROVIDERS:
        try:
            trace = load_node_trace(node_trace_path(plan, batch))
        except ContractError:
            # A batch that failed before pytest wrote a trace, or wrote a
            # malformed one, still has an L1 wall time -- and L1 is the level
            # every provider owes. Losing the fold is not a reason to lose the
            # one number that always exists.
            trace = None
        if trace is not None:
            workers = trace.session.workers
            pairs = [(item.family_id, item.member_id) for item in batch.members]
            durations = {nodeid: record.seconds for nodeid, record in trace.nodes.items()}
            if catalog.digest != plan.catalog_digest:
                raise ContractError("REPOSITORY_CATALOG_REQUIRED: timing must use the plan catalog")
            argv = invocation.argv
            world = (argv[argv.index('--os-node-world') + 1]
                     if '--os-node-world' in argv else PRODUCT)
            selectors = {}
            for reference in set(pairs):
                declaration = catalog.declaration(reference[0], 'member', reference[1])
                if declaration.world != world:
                    raise ContractError('TIMING_REPOSITORY_WORLD_MISMATCH')
                if not declaration.product_selectors:
                    raise ContractError('SELF_TEST_NOT_PRODUCT_EVIDENCE')
                if world == DEVINFRA and '--os-node-root' not in argv:
                    raise ContractError('TIMING_REPOSITORY_ROOT_REQUIRED')
                selectors[reference] = tuple(
                    ('devinfra/' if world == DEVINFRA else '') + selector
                    for selector in declaration.product_selectors
                )
            families, members, node_seconds, node_count = fold_durations(
                pairs, durations, selectors=selectors,
            )
            allocated = allocate_durations(pairs, durations, selectors=selectors)
            unknown_count = len(durations) - node_count
            if unknown_count and diagnostic_stream is not None:
                unknown_seconds = max(0.0, round(sum(durations.values()) - node_seconds, 6))
                print(f"[*] timing UNKNOWN: {unknown_count} nodes, {unknown_seconds:.6f} s",
                      file=diagnostic_stream)
    return BatchTiming(
        run_id=run_id,
        gate=gate.value if isinstance(gate, GateLevel) else str(gate),
        lane_id=actual_context.lane_id,
        privilege=actual_context.privilege.value,
        serialized=actual_context.serialized,
        batch_id=batch.id,
        provider=batch.provider,
        basis=_batch_basis(plan, batch),
        plan_digest=plan.plan_digest,
        catalog_digest=plan.catalog_digest,
        invocation_identity=invocation.identity,
        receipt_digest=receipt.receipt_digest,
        outcome=receipt.provider_result.outcome.value,
        wall_seconds=wall_seconds,
        workers=workers,
        member_count=len(batch.members),
        node_seconds=node_seconds,
        node_count=node_count,
        families=families,
        members=members,
        allocated=allocated,
        domains=dict(domains or {}),
        started_utc=started_utc,
        batch_started_utc=batch_started_utc,
        phases=tuple(phases),
    )


def timing_sidecar_path(output: Path) -> Path:
    """`receipt.json` -> `receipt.timing.json`, beside it.

    The store lives in a temp root that anything may sweep. The sidecar is the
    copy that stays with the evidence it describes, which is the archive
    location AP-1 found missing.
    """
    return output.with_suffix(".timing.json")


def output_text_path(output: Path) -> Path:
    """`receipt.json` -> `receipt.output.txt`, beside it (PL R4)."""
    return output.with_suffix(".output.txt")


def _microseconds(value: float | None) -> int | None:
    """Durations as integer microseconds, because the sidecar is canonical JSON.

    `canonical_json` REFUSES floats (`identity.py:43`) and is right to: a float
    has no byte-stable text form across platforms, and this file sits beside a
    receipt whose whole value is that its bytes are fixed. Microseconds are
    exact at the store's own 6-decimal rounding, so nothing is lost, and every
    field carries `_us` in its name so the unit cannot be misread as seconds.
    """
    return None if value is None else int(round(float(value) * 1_000_000))


def timing_payload(timing: BatchTiming, report: Any, *, plan: float | None = None) -> dict[str, Any]:
    """The sidecar's content: the stored row plus the report computed from it."""
    return {
        "basis": timing.basis,
        "batch_id": timing.batch_id,
        "batch_started_utc": timing.batch_started_utc,
        "catalog_digest": timing.catalog_digest,
        "families": [
            {
                "allocated_us": _microseconds(timing.allocated.get(key)),
                "domain": timing.domains.get(key),
                "family_id": key, "node_count": count, "seconds_us": _microseconds(seconds),
            }
            for key, (seconds, count) in sorted(
                {**{key: (0.0, 0) for key in timing.allocated}, **timing.families}.items()
            )
        ],
        "gate": timing.gate,
        "invocation_identity": timing.invocation_identity,
        "member_count": timing.member_count,
        "members": [
            {
                "family_id": key[0], "member_id": key[1],
                "node_count": count, "seconds_us": _microseconds(seconds),
            }
            for key, (seconds, count) in sorted(timing.members.items())
        ],
        "node_count": timing.node_count,
        "node_seconds_us": _microseconds(timing.node_seconds),
        "outcome": timing.outcome,
        "phases": [
            {"phase": name, "start_us": _microseconds(start), "us": _microseconds(seconds)}
            for name, start, seconds in timing.phases
        ],
        "plan_digest": timing.plan_digest,
        "plan_us": _microseconds(plan),
        "previous_us": _microseconds(report.previous_seconds),
        "provider": timing.provider,
        "receipt_digest": timing.receipt_digest,
        "run_id": timing.run_id,
        "schema": "gepetto-gate-timing-sidecar-v2",
        "serialized": timing.serialized,
        "started_utc": timing.started_utc,
        "status": report.status,
        "trend_us": [_microseconds(item) for item in report.trend],
        "wall_us": _microseconds(timing.wall_seconds),
        # R18: recorded, never judged. No warning line accompanies this number.
        "workers": timing.workers,
    }


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


#: When this interpreter started, as the executor's `started_utc` (PL R1).
PROCESS_STARTED_UTC = _utc_now()


# --- the shared batch helpers (BL-147 AP-5, PL R6) --------------------------
#
# One implementation of each, used by `execute_plan_batch` and by
# `integration.execute_integration_batch`: the bounded launch (`provider_launch`
# above), the receipt assembly with its full-output file and phase stamps, and
# the timing block with allocation and the executor start. The source checks
# stay per executor (PL R6: a finding, not this WO).


def write_full_output(path: Path, text: str, lane_root: Path) -> str:
    """Write the provider's complete output beside the receipt; return the
    reference the short receipt carries (path + sha256 + size)."""
    payload = text.encode("utf-8", errors="replace")
    _write_atomic(path, payload, lane_root)
    return (
        f"full_output={_external_output(path, lane_root)} "
        f"sha256={hashlib.sha256(payload).hexdigest()} bytes={len(payload)}"
    )


def assemble_receipt(
    *,
    plan: EvidencePlan,
    batch: ProviderBatch,
    invocation: ProviderInvocation,
    execution_context: ExecutionContext,
    outcome: ProviderOutcome,
    raw: str,
    reason: str,
    state_drift: tuple[str, ...],
    phases: PhaseClock,
    output: Path | None,
    lane_root: Path,
    progress: Any = None,
    catalog: EvidenceCatalog | None = None,
    source_note: str = "",
) -> ExecutionReceipt:
    """Coverage, full output, short text, attestations, receipt -- one place.

    `source_note` (BL-182 OD5 R7) leads the result detail: a committed range
    names its base and tip in every batch result, inside the receipt's digest.
    """
    with phases.phase("receipt", progress):
        enforce_bound_member_coverage(plan, batch, outcome, catalog=catalog)
        if outcome is ProviderOutcome.PASS:
            require_ownership_census(plan, batch, catalog=catalog, lane_root=lane_root)
        output_ref = ""
        if output is not None:
            output_ref = write_full_output(output_text_path(output), raw, lane_root)
        detail = _project_result(plan, batch, outcome, raw, reason=reason, output_ref=output_ref)
        if invocation.runtime_identity:
            detail = f"Node runtime={invocation.runtime_identity!r}; reporter=junit; {detail}"
        if source_note:
            detail = f"{source_note}; {detail}"
        result = ProviderResult(
            SCHEMA_VERSION, batch.id, batch.provider, invocation.identity, outcome, detail
        )
        attestations = tuple(
            Attestation.create(
                plan_digest=plan.plan_digest,
                catalog_digest=plan.catalog_digest,
                source_identity=plan.source_identity,
                family_id=reference.family_id,
                member_id=reference.member_id,
                batch_id=batch.id,
                provider=batch.provider,
                invocation_identity=invocation.identity,
                execution_context=execution_context,
                outcome=outcome,
            )
            for reference in batch.members
        )
    return ExecutionReceipt.create(
        plan=plan,
        batch=batch,
        invocation=invocation,
        execution_context=execution_context,
        provider_result=result,
        attestations=attestations,
        state_drift=state_drift,
        phases=phases.receipt_phases(),
        product_root=lane_root,
    )


def record_timing(
    *,
    plan: EvidencePlan,
    batch: ProviderBatch,
    catalog: EvidenceCatalog,
    actual_context: ExecutionContext,
    invocation: ProviderInvocation,
    receipt: ExecutionReceipt,
    gate: GateLevel | str,
    run_id: str,
    wall_seconds: float,
    phases: PhaseClock,
    batch_started_utc: str,
    plan_value: float | None,
    stream: Any,
    timing_db: Path | None,
    timing_output: Path | None,
    lane_root: Path,
    started_utc: str = "",
) -> BatchReport | None:
    """The timing block both executors run after the receipt exists. Total.

    Returns the store's report, or None when no observation was captured (the
    defect is printed). The development executor ignores it; T3 names the run
    and batch of a timing that was not stored (BL-206 AP-A3).
    """
    report: BatchReport | None = None
    try:
        observation = _collect_batch_timing(
            plan=plan, catalog=catalog, batch=batch, actual_context=actual_context,
            invocation=invocation, receipt=receipt, gate=gate,
            run_id=run_id or mint_run_id(), wall_seconds=wall_seconds,
            domains=family_domains(catalog, batch),
            started_utc=started_utc or PROCESS_STARTED_UTC,
            batch_started_utc=batch_started_utc,
            phases=phases.timing_phases(),
            diagnostic_stream=stream,
        )
        report = record_batch(observation, path=timing_db, product_root=lane_root)
        print(render(report, label=f"{batch.id} {batch.provider}"), file=stream)
        if timing_output is not None:
            _write_atomic(
                timing_sidecar_path(timing_output),
                canonical_json(timing_payload(observation, report, plan=plan_value)) + b"\n",
                lane_root,
            )
    except Exception as error:
        _note_timing_failure(stream, "gate timing", error)
    return report


@binds_temp_root
def execute_plan_batch(
    *,
    plan: EvidencePlan,
    catalog: EvidenceCatalog,
    invocation_gate: GateLevel | str,
    batch_id: str,
    actual_context: ExecutionContext,
    lane_root: Path,
    canonical_python: Path,
    powershell_path: Path,
    source_probe: SourceProbe,
    runner: Runner = _default_runner,
    pytest_basetemp: Path | None = None,
    timing: bool = True,
    timing_db: Path | None = None,
    timing_output: Path | None = None,
    run_id: str = "",
    timing_stream: Any = None,
    state_lane_root: Path | None = None,
    state_temp_base: Path | None = None,
    receipt_output: Path | None = None,
    provider_timeout_override: TimeoutDecision | None = None,
    started_utc: str = "",
    source_note: str = "",
    world_environment: Callable[[str], float] | None = None,
) -> ExecutionReceipt:
    """Execute one authorized batch and invalidate it on any source mutation.

    ``pytest_basetemp`` establishes isolation standalone. Omitted, the batch
    uses the basetemp the canonical wrapper owns; with neither, a pytest-family
    batch is refused rather than run against the shared default temp root.

    ``timing`` governs the whole BL-138 capture -- progress, store and report.
    It changes no byte of the receipt and nothing on stdout, which the tests
    assert directly; turning it off exists for those tests and for any caller
    that wants the gate and nothing else.

    Every batch runs inside a `StateBracket` over the declared state roots --
    `state_lane_root` (default: `lane_root`) for `os_organism/**/data`,
    `state_temp_base` (default: `temp_root.resolve_temp_root()`) for the temp
    roots; an invalid configured root is refused before anything is written. Any
    drift, or a snapshot that could not be taken, turns the outcome into
    EXECUTION_ERROR and is recorded in `receipt.state_drift`; the CLI reports the
    batch BLOCKED. Not switchable: the bracket has no off position.

    BL-147 AP-5: the provider run is bounded (`provider_timeout`, or the
    override) and a timeout is EXECUTION_ERROR with its reason; the complete
    provider output is written to `receipt_output` (default: `timing_output`)
    as `<receipt>.output.txt`; the measured phases are carried by the receipt.

    `world_environment` (BL-206 AP-B6) is the batch's Verify check
    (`world_environment.world_environment_check`), which the CLI has already run
    once before the batch. Here it runs again after the provider exits, inside
    `probe_after`; a refusal makes the outcome EXECUTION_ERROR with the refusal
    code in the reason, so the batch has no PASS. None runs no check: only a
    direct caller that runs no real provider passes None.
    """
    if executed_tool_identity(lane_root) != (plan.tool_revision, plan.export_content_identity):
        raise ContractError("EXECUTED_EXPORT_MISMATCH: execution is not bound to this plan")
    phases = PhaseClock()
    with phases.phase("validate"):
        validate_development_plan(plan, catalog)
        gate = invocation_gate if isinstance(invocation_gate, GateLevel) else GateLevel.parse(
            invocation_gate, field="invocation gate"
        )
        if gate is not plan.requested_gate:
            raise ContractError("invocation gate does not match EvidencePlan gate")
        batch = next((item for item in plan.batches if item.id == batch_id), None)
        if batch is None:
            raise ContractError(f"batch {batch_id!r} is not authorized by the EvidencePlan")
        if actual_context != batch.required_context:
            raise ContractError("\n".join((
                "actual execution context does not match required batch context",
                *context_field_diff(
                    batch.required_context,
                    actual_context,
                    expected_label="required",
                    actual_label="actual",
                    arguments=DEVELOPMENT_CONTEXT_ARGUMENTS,
                ),
            )))
    with phases.phase("probe_before"):
        before = source_probe()
        validate_digest(before, field="fresh development identity")
        if before != plan.source_identity:
            raise ContractError("EvidencePlan source identity is stale before execution")

    # BL-203: the one temp root of this call, resolved at entry by
    # @binds_temp_root (which refused an invalid one before anything ran) and
    # pinned, so the trace, basetemp, store and refusal below all agree.
    temp_base = resolve_temp_root()
    # Resolved BEFORE the run, not left to the child's environment: the argv
    # this receipt attests must itself carry the isolation it claims.
    basetemp = resolve_provider_basetemp(batch.provider, pytest_basetemp)
    if basetemp is not None:
        # pytest creates the basetemp leaf itself and does NOT create its parent
        # (`_pytest.tmpdir`: `basetemp.mkdir(mode=0o700)`), so a resolved path
        # whose parent does not exist yet fails inside the child, after argv, as
        # an unreadable provider error. `integration.py` has always created it
        # (`integration.py:700`) and this path did not -- the same isolation
        # policy holding on T3 and not on the development gate.
        basetemp.parent.mkdir(parents=True, exist_ok=True)
    invocation = build_provider_invocation(
        plan=plan,
        batch=batch,
        actual_context=actual_context,
        lane_root=lane_root,
        canonical_python=canonical_python,
        powershell_path=powershell_path,
        parallel_pytest=False,
        pytest_basetemp=basetemp,
        catalog=catalog,
    )
    prepare_node_trace(plan, batch)
    walls = comparable_walls(
        gate=gate.value, provider=batch.provider, catalog_digest=plan.catalog_digest,
        basis=_batch_basis(plan, batch), path=timing_db, product_root=lane_root,
    ) if timing else ()
    bound = provider_timeout_override or provider_timeout(
        plan, batch, gate, path=timing_db, product_root=lane_root,
    )
    stream = sys.stderr if timing_stream is None else timing_stream
    if timing:  # the live report; a quiet run writes nothing to stderr
        # BL-206 AP-A2: the wrapper's -n auto arrives through PYTEST_ADDOPTS.
        print(worker_policy_line(gate.value, batch, invocation, inherit_addopts=True), file=stream)
    progress = _BatchProgress(
        node_trace_path(plan, batch) if batch.provider in PYTEST_FAMILY_PROVIDERS else None,
        f"{batch.id} {batch.provider}",
        len(batch.members),
        stream,
        gate=gate.value,
        domains=sorted(set(family_domains(catalog, batch).values())),
        provider=batch.provider,
        plan_seconds=plan_seconds(walls),
        live=timing,
    )
    output = receipt_output or timing_output
    batch_started_utc = _utc_now()
    with progress:
        run = run_bracketed_batch(
            batch=batch,
            lane_root=lane_root,
            launch=provider_launch(
                invocation, batch, lane_root, runner, inherit_addopts=True, timeout=bound, canonical_python=canonical_python,
            ),
            progress=progress,
            state_lane_root=state_lane_root or lane_root,
            state_temp_base=temp_base,
            own=(node_trace_path(plan, batch).name,),
            lane=lane_key(batch.required_context),
            phases=phases,
            outcome_batch=node_addressed_batch(batch, catalog),
        )
        outcome, reason = run.outcome, run.reason
        wall_seconds, state_drift = run.wall_seconds, run.state_drift

        with phases.phase("probe_after", progress):
            probe_error = ""
            try:
                after = source_probe()
                validate_digest(after, field="post-execution development identity")
            except Exception as error:
                after = ""
                probe_error = (
                    f"post-execution source validation error: {type(error).__name__}: {error}"
                )
            if after != plan.source_identity:
                outcome = ProviderOutcome.EXECUTION_ERROR
                reason = "; ".join(item for item in (
                    reason,
                    probe_error or "development identity changed during provider execution",
                ) if item)
            outcome, reason = recheck_world_environment(world_environment, outcome, reason)
        outcome, reason = block_on_state_drift(outcome, reason, state_drift)
        receipt = assemble_receipt(
        catalog=catalog,
            plan=plan, batch=batch, invocation=invocation,
            execution_context=actual_context, outcome=outcome, raw=run.detail,
            reason=reason, state_drift=state_drift, phases=phases,
            output=output, lane_root=lane_root, progress=progress,
            source_note=source_note,
        )

    # AFTER the receipt exists, and outside everything that decides it. The
    # contract says "written per completed batch on the attestation path"; this
    # is that point, and it is also past the post-execution source probe, so
    # nothing written here can be mistaken for a source mutation.
    if timing:
        record_timing(
            plan=plan, batch=batch, catalog=catalog, actual_context=actual_context,
            invocation=invocation, receipt=receipt, gate=gate, run_id=run_id,
            wall_seconds=wall_seconds, phases=phases,
            batch_started_utc=batch_started_utc, plan_value=plan_seconds(walls),
            stream=stream, timing_db=timing_db, timing_output=timing_output,
            lane_root=lane_root, started_utc=started_utc,
        )
    return receipt


def validate_plan_satisfaction(
    *,
    plan: EvidencePlan,
    catalog: EvidenceCatalog,
    receipts: Sequence[ExecutionReceipt],
    fresh_source_identity: str,
) -> tuple[Attestation, ...]:
    """Accept only one fresh PASS attestation for every required member."""
    validate_development_plan(plan, catalog)
    validate_digest(fresh_source_identity, field="fresh development identity")
    if fresh_source_identity != plan.source_identity:
        raise ContractError("attestations are stale for the current development identity")
    expected_batches = {batch.id: batch for batch in plan.batches}
    seen_batches: set[str] = set()
    accepted: dict[tuple[str, str], Attestation] = {}
    for receipt in receipts:
        if not isinstance(receipt, ExecutionReceipt):
            raise ContractError("plan satisfaction requires ExecutionReceipt values")
        if receipt.batch_id in seen_batches:
            raise ContractError(f"duplicate receipt for batch {receipt.batch_id!r}")
        seen_batches.add(receipt.batch_id)
        batch = expected_batches.get(receipt.batch_id)
        if batch is None:
            raise ContractError(f"receipt batch {receipt.batch_id!r} is unauthorized")
        if (
            receipt.tool_revision != plan.tool_revision
            or receipt.export_content_identity != plan.export_content_identity
            or receipt.plan_digest != plan.plan_digest
            or receipt.catalog_digest != catalog.digest
            or receipt.source_identity != plan.source_identity
            or receipt.provider != batch.provider
            or receipt.execution_context != batch.required_context
        ):
            raise ContractError("receipt binding does not match plan, catalog, source, or context")
        if receipt.provider_result.outcome is not ProviderOutcome.PASS:
            raise ContractError(f"batch {batch.id!r} did not PASS")
        expected_members = {(item.family_id, item.member_id) for item in batch.members}
        actual_members = {(item.family_id, item.member_id) for item in receipt.attestations}
        if actual_members != expected_members:
            raise ContractError(f"receipt for batch {batch.id!r} has fabricated or missing members")
        for attestation in receipt.attestations:
            if attestation.outcome is not ProviderOutcome.PASS:
                raise ContractError("only PASS attestations satisfy required evidence")
            accepted[(attestation.family_id, attestation.member_id)] = attestation
    if seen_batches != set(expected_batches):
        raise ContractError(
            f"missing provider batch receipts {sorted(set(expected_batches) - seen_batches)}"
        )
    return tuple(accepted[key] for key in sorted(accepted))


def _strict_json_file(path: Path) -> Mapping[str, Any]:
    try:
        value = parse_contract_json(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ContractError(f"cannot load JSON contract {path}: {error}") from error
    if not isinstance(value, Mapping):
        raise ContractError(f"JSON contract {path} must contain an object")
    return value


def _external_output(path: Path, lane_root: Path) -> Path:
    target = path.resolve()
    try:
        target.relative_to(lane_root.resolve())
    except ValueError:
        pass
    else:
        raise ContractError("attestation output must be outside the source worktree")
    return target


def _write_atomic(path: Path, payload: bytes, lane_root: Path) -> None:
    target = _external_output(path, lane_root)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + f".{os.getpid()}.tmp")
    try:
        temporary.write_bytes(payload)
        os.replace(temporary, target)
    finally:
        if temporary.exists():
            temporary.unlink()


def _publish_receipt(output: Path, receipt: ExecutionReceipt,
                     plan: EvidencePlan, lane_root: Path, *, catalog=None) -> None:
    candidates = ()
    if receipt.provider_result.passed:
        try:
            batch = next(item for item in plan.batches if item.id == receipt.batch_id)
            candidates = trace_retirement_candidates(plan, batch, catalog=catalog)
        except Exception as error:
            print("[WARN] PASS trace retained: " + _bounded_diagnostic(str(error)), file=sys.stderr)
    _write_atomic(output, canonical_json(receipt.to_dict()) + b"\n", lane_root)
    if candidates:
        try:
            retire_node_trace(candidates)
        except Exception as error:
            print("[WARN] PASS trace retained: " + _bounded_diagnostic(str(error)), file=sys.stderr)
    label = "OK" if receipt.provider_result.passed else "FAIL"
    print(f"[{label}] Batch proof: " + receipt.provider_result.detail, file=sys.stderr)


def receipt_blocks(receipt: Any) -> bool:
    """PL R5: EXECUTION_ERROR (timeout, provider error, source change) is BLOCKED."""
    return getattr(receipt.provider_result, "outcome", None) is ProviderOutcome.EXECUTION_ERROR


def _cli(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--gate", required=True, choices=("T1", "T2"))
    parser.add_argument("--batch", required=True)
    parser.add_argument("--lane-root", required=True, type=Path)
    parser.add_argument("--lane", required=True)
    parser.add_argument("--canonical-python", required=True, type=Path)
    parser.add_argument("--powershell", required=True, type=Path)
    parser.add_argument("--privilege", required=True, choices=("standard", "elevated"))
    parser.add_argument("--execution-owner", required=True)
    parser.add_argument("--serialized", required=True, choices=("true", "false"))
    parser.add_argument("--target-identity")
    parser.add_argument("--output", required=True, type=Path)
    # Supplied by the wrapper so both blocks of one composed run carry the same
    # identity; a direct invocation mints its own rather than reporting none.
    parser.add_argument("--run-id")
    # BL-182 OD5 (R4): committed work. Both or neither; the probe before and
    # after the provider then re-checks the range instead of the dirty snapshot.
    parser.add_argument("--committed-base")
    parser.add_argument("--committed-tip")
    # E1: the wrapper's one timeout decision for this invocation. Validated
    # against the plan before anything runs; absent, the executor decides itself
    # (a standalone run has no outer watchdog to stay consistent with).
    parser.add_argument("--timeout-decision")
    try:
        arguments = parser.parse_args(argv)
    except SystemExit as usage_error:
        # argparse refuses before anything runs. That is still a terminal path,
        # and D8 makes no exception for it.
        return emit_result_block(
            _RESULT_BLOCKED, int(usage_error.code or 2), mint_run_id(), ""
        )
    # A supplied identity means a wrapper is composing this run and will speak
    # last; see emit_result_block. Standalone, this module owns the block.
    run_id = arguments.run_id or mint_run_id()
    owned_by_wrapper = bool(arguments.run_id)
    started_utc = _utc_now()
    try:
        # BL-206: first, before the catalog's collection or any provider sees
        # the caller's environment. A refusal here has no receipt.
        admit_gate_environment(f"{arguments.gate} batch")
        committed = (arguments.committed_base, arguments.committed_tip)
        if any(item is not None for item in committed) and not all(committed):
            raise ContractError(
                "COMMITTED_RANGE_ARGUMENTS: --committed-base and --committed-tip go together"
            )
        lane_root = arguments.lane_root.resolve()
        os.environ["OS_DEVINFRA_PRODUCT_ROOT"] = str(lane_root)
        canonical_python = arguments.canonical_python.resolve()
        if canonical_python != Path(sys.executable).resolve():
            raise ContractError("execution module is not running under canonical Python")
        interpreter = f"{canonical_python}|{sys.version_info.major}.{sys.version_info.minor}"
        actual_context = ExecutionContext(
            lane_id=arguments.lane,
            worktree_identity=str(lane_root),
            privilege=PrivilegeLevel.parse(arguments.privilege, field="actual privilege"),
            interpreter_identity=interpreter,
            execution_owner=arguments.execution_owner,
            serialized=arguments.serialized == "true",
            target_identity=arguments.target_identity,
        )
        catalog_context = ExecutionContext(
            lane_id=actual_context.lane_id,
            worktree_identity=actual_context.worktree_identity,
            privilege=PrivilegeLevel.STANDARD,
            interpreter_identity=actual_context.interpreter_identity,
            execution_owner=actual_context.execution_owner,
            serialized=actual_context.serialized,
            target_identity=actual_context.target_identity,
        )
        # BL-182 R1: the catalog is this candidate's, from one inventory collection.
        catalog = candidate_catalog(catalog_context, lane_root, canonical_python)
        plan = EvidencePlan.from_dict(_strict_json_file(arguments.plan))
        decided = None
        if arguments.timeout_decision is not None:
            decided_batch = next((item for item in plan.batches if item.id == arguments.batch), None)
            if decided_batch is None:
                raise ContractError(f"batch {arguments.batch!r} is not authorized by the EvidencePlan")
            decided = accept_batch_timeout(
                arguments.timeout_decision, plan, decided_batch, arguments.gate,
            )
        # BL-182 WO-8-B (PL R3/R5): what the plan states, printed beside the result
        # below. The plan was refused at planning time on a stale or unverifiable
        # map (E1); here the statement is diagnostic, so a failure to compute it is
        # printed, visibly, and never turns a batch result into BLOCKED.
        from .planner import (
            committed_consumer_map,
            committed_range_note,
            plan_notes,
            t3_evidence_notes,
        )
        source_note = ""
        if arguments.committed_base is not None:
            base, tip = arguments.committed_base, arguments.committed_tip
            # Refusals (R5) are refusals here, before any provider runs.
            changeset = collect_committed_changeset(lane_root, catalog.digest, base=base, tip=tip)
            source_note = committed_range_note(changeset)

            def source_probe() -> str:
                return committed_source_identity(lane_root, catalog.digest, base=base, tip=tip)
        else:
            changeset = None

            def source_probe() -> str:
                return collect_development_changeset(lane_root, catalog.digest).development_identity
        try:
            notes = plan_notes(catalog, committed_consumer_map(lane_root),
                               changeset or collect_development_changeset(lane_root, catalog.digest),
                               lane_root)
        except ContractError as error:
            notes = ("PL R3/R5 plan statements unavailable: " + _bounded_diagnostic(str(error)),)
            if source_note:
                notes = (source_note, *notes)
        # BL-206 AP-B2 (AC12): the selected Families' evidence only T3 runs, from
        # the inventory this catalog was built from. The notes are print-only, so
        # no failure of them, of any kind, stops or alters the batch; it becomes
        # one bounded line and the batch proceeds unchanged.
        try:
            notes = (*notes, *t3_evidence_notes(catalog, plan, candidate_inventory(catalog)))
        except Exception as error:  # noqa: BLE001 - a note never decides a batch
            first = (str(error).splitlines() or [""])[0]
            text = " ".join(f"{type(error).__name__}: {first}".split())
            notes = (*notes, "T3-only evidence unavailable: "
                     + "".join(c if c.isprintable() else "?" for c in text)[:300])
        # BL-206 AP-B5 (AC16, B5-05/B5-06): what the plan itself shows about a
        # non-root world's packages; isolated like the T3-only notes.
        from . import planner as _planner
        notes = (*notes, *_planner.world_dependency_notes_isolated(
            lambda: _planner.world_dependency_plan_notes(plan)))
        # BL-206 AP-B6 (F206-15): the candidate's Verify accepts the world
        # environments this batch executes, before anything of the batch starts
        # -- the world interpreter's version probe included. A refusal has no
        # receipt; the provider never started.
        # An unknown batch is refused by `execute_plan_batch` before anything runs.
        planned = next((item for item in plan.batches if item.id == arguments.batch), None)
        world_environment = None if planned is None else world_environment_check(
            planned.provider, lane_root, canonical_python, arguments.powershell.resolve(),
        )
        if world_environment is not None:
            world_environment("before")
        # BL-147 AP-1b. The executor always runs in the root world (checked
        # above); a world batch's provider runs its world's measured interpreter.
        actual_context = world_batch_context(
            plan, arguments.batch, actual_context, canonical_python
        )
        output = _external_output(arguments.output, lane_root)
        receipt = execute_plan_batch(
            plan=plan,
            catalog=catalog,
            invocation_gate=arguments.gate,
            batch_id=arguments.batch,
            actual_context=actual_context,
            lane_root=lane_root,
            canonical_python=canonical_python,
            powershell_path=arguments.powershell.resolve(),
            source_probe=source_probe,
            run_id=run_id,
            timing_output=output,
            started_utc=started_utc,
            source_note=source_note,
            provider_timeout_override=decided,
            world_environment=world_environment,
        )
        _publish_receipt(output, receipt, plan, lane_root, catalog=catalog)
        # BL-182 R3: what this T1/T2 plan's catalog does not require, and why.
        for line in (*catalog_notices(catalog), *notes):
            print("[NOTE] " + line, file=sys.stderr)
        if receipt.state_drift:
            # BL-147 AP-3. The batch wrote live state: a refusal, not a red test,
            # and unlike every other refusal it has a receipt that names why.
            print("[BLOCKED] state bracket drift:", file=sys.stderr)
            for entry in receipt.state_drift[:50]:
                print("  " + _bounded_diagnostic(entry), file=sys.stderr)
            return emit_result_block(
                _RESULT_BLOCKED, 2, run_id, str(output), suppressed=owned_by_wrapper
            )
        if receipt_blocks(receipt):
            # BL-147 AP-5 (PL R5). A provider that could not complete -- killed at
            # its timeout, crashed, or invalidated by a source change -- is a
            # refusal with a receipt naming why, never a red test.
            print("[BLOCKED] provider did not complete; see the receipt", file=sys.stderr)
            return emit_result_block(
                _RESULT_BLOCKED, 2, run_id, str(output), suppressed=owned_by_wrapper
            )
        passed = receipt.provider_result.passed
        return emit_result_block(
            _RESULT_PASS if passed else _RESULT_FAIL,
            0 if passed else 1,
            run_id,
            str(output),
            suppressed=owned_by_wrapper,
        )
    except ContractError as error:
        print("[BLOCKED] " + _bounded_diagnostic("failing_nodes=unavailable; omitted_nodes=0\n" + str(error)), file=sys.stderr)
        # A refusal writes no receipt, so the path is deliberately empty rather
        # than pointing at a file that was never created.
        return emit_result_block(
            _RESULT_BLOCKED, 2, run_id, "", suppressed=owned_by_wrapper
        )
    except Exception as error:
        # Anything that is not a ContractError is a defect in this module, not a
        # verdict about the batch. The traceback is preserved -- swallowing it
        # would leave the operator with a bare exit code and nothing to report.
        print(_bounded_diagnostic(f"{type(error).__name__}: {error}; failing_nodes=unavailable; omitted_nodes=0\n" + traceback.format_exc()), file=sys.stderr)
        return emit_result_block(
            _RESULT_ERROR, EXIT_ERROR, run_id, "", suppressed=owned_by_wrapper
        )




def run_product_pytest(argv, product_root: Path, canonical_python: Path, world: str,
                       *, inherit_addopts: bool, timeout):
    """The real pytest provider boundary, also usable for a plan-free bounded smoke."""
    environment, expected = product_provider_environment(
        product_root, canonical_python, world, inherit_addopts=inherit_addopts,
    )
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    if Path(argv[0]).resolve() != expected.resolve():
        raise ContractError(f"{world} provider interpreter mismatch: {argv[0]} != {expected}")
    if tuple(argv[1:3]) != ("-m", "pytest"):
        raise ContractError("product pytest provider requires explicit -m pytest")
    from .os_node_trace import PLUGIN_MODULE
    plugins = [argv[i + 1] for i, item in enumerate(argv[:-1]) if item == "-p"]
    if PLUGIN_MODULE not in plugins or "no:" + PLUGIN_MODULE in plugins:
        raise ContractError("product provider requires the explicit tool trace plugin")
    tool_root = Path(environment["OS_DEVINFRA_PROVIDER_TOOL_ROOT"])
    probe = (str(expected), "-B", str(tool_root / "os_devinfra/devtools/provenance.py"),
        "--lane-root", str(Path(product_root).resolve()), "--tool-root", str(tool_root),
        "--expected-python", str(expected), "--lock-path", environment["OS_DEVINFRA_PROVIDER_LOCK"],
        "--lock-sha256", environment["OS_DEVINFRA_PROVIDER_LOCK_SHA256"])
    started = time.monotonic()
    probe_bound = TimeoutDecision(min(120.0, timeout.seconds) if timeout else 120.0,
                                  "provider provenance within provider bound")
    measured = run_bounded(probe, Path(product_root).resolve(), env=environment, timeout=probe_bound)
    if measured.returncode != 0:
        raise ContractError("provider provenance preflight failed: " + measured.stdout + measured.stderr)
    remaining = None
    if timeout:
        seconds = timeout.seconds - (time.monotonic() - started)
        if seconds <= 0:
            raise ContractError("provider provenance exhausted provider timeout")
        remaining = TimeoutDecision(seconds, timeout.source)
    return run_bounded(tuple(argv), Path(product_root).resolve(), env=environment, timeout=remaining)


if __name__ == "__main__":
    raise SystemExit(_cli())
