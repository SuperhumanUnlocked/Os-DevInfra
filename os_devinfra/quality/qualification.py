"""Read-only selection reports; never gate plans, receipts or execution authority.

The planner and integration policy calculate the same private selection for both
callers. Only the productive entrypoints create an identity-bound EvidencePlan.
Default product inputs use the normal freshness-checked consumer-map reader.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from pathlib import Path

from .contracts import (
    ChangeSet, GateLevel, PlanLifecycle, PlanReason, ProviderBatch,
)
from .identity import ContractError, digest_payload, validate_digest


@dataclass(frozen=True, slots=True)
class _Selection:
    requested_gate: GateLevel
    lifecycle: PlanLifecycle
    source_identity: str
    catalog_digest: str
    family_ids: tuple[str, ...]
    triggered_family_ids: tuple[str, ...]
    reasons: tuple[PlanReason, ...]
    batches: tuple[ProviderBatch, ...]
    secondary_reasons: tuple[PlanReason, ...] = ()
    lock_deltas: tuple[str, ...] = ()

    def _arguments(self) -> dict:
        return {field.name: getattr(self, field.name) for field in fields(self)}


@dataclass(frozen=True, slots=True)
class QualificationResult:
    """Diagnostic selection only. No schema version, plan digest or tool binding."""

    selection: _Selection
    engine_source_fingerprint: str
    #: BL-182 WO-8-B (PL R3/R5): what the selection states without changing it.
    notes: tuple[str, ...] = ()

    def __post_init__(self):
        if type(self.selection) is not _Selection:
            raise ContractError("qualification requires an internal selection")
        validate_digest(self.engine_source_fingerprint, field="qualification source fingerprint")

    def to_dict(self) -> dict:
        selection = self.selection
        return {
            "qualification_only": True,
            "execution_authority": "none",
            "engine_source_fingerprint": self.engine_source_fingerprint,
            "selection": {
                "gate": selection.requested_gate.value,
                "lifecycle": selection.lifecycle.value,
                "input_identity": selection.source_identity,
                "catalog_digest": selection.catalog_digest,
                "families": list(selection.family_ids),
                "triggered_families": list(selection.triggered_family_ids),
                "reasons": [item.to_dict() for item in selection.reasons],
                "batches": [item.to_dict() for item in selection.batches],
                "secondary_reasons": [item.to_dict() for item in selection.secondary_reasons],
                "lock_deltas": list(selection.lock_deltas),
            },
            "notes": list(self.notes),
        }


def source_fingerprint() -> str:
    """Content identity of the inspected engine, distinct from export identity."""
    from .identity import digest_content
    quality = Path(__file__).resolve().parent
    files = (*sorted(quality.glob("*.py")), quality.parent / "revisions.py")
    return digest_payload("qualification-source-content", {
        str(path.relative_to(quality.parent)): digest_content(path.read_bytes())
        for path in files
    })


def _inputs(product_root, consumers):
    from .planner import ConsumerMap, committed_consumer_map
    if consumers is None:
        if product_root is None:
            raise ContractError("QUALIFICATION_PRODUCT_DATA_REQUIRED: explicit product root or consumer map")
        consumers = committed_consumer_map(Path(product_root))
    if not isinstance(consumers, ConsumerMap) or not consumers.available:
        raise ContractError("QUALIFICATION_PRODUCT_DATA_REQUIRED: verified consumer map unavailable")
    return consumers


def _result(selection: _Selection, before: str, notes: tuple[str, ...] = ()) -> QualificationResult:
    if source_fingerprint() != before:
        raise ContractError("QUALIFICATION_SOURCE_CHANGED: engine changed during selection")
    return QualificationResult(selection, before, notes)


def qualify_development(changeset: ChangeSet, catalog, *, product_root=None,
                        consumers=None, lock_deltas=None, consumer_delta=None) -> QualificationResult:
    """Inspect T1/T2 selection without creating a gate plan or claiming a PASS."""
    from .planner import (
        _select_architecture,
        lifecycle_binding_gate,
        plan_notes,
        world_confinement,
        world_dependency_notes_isolated,
        world_dependency_plan_notes,
    )
    from .worlds import WORLD_ROOTS
    before = source_fingerprint()
    consumers = _inputs(product_root, consumers)
    selection = _select_architecture(
        changeset, catalog, product_root=product_root,
        consumers=consumers, lock_deltas=lock_deltas,
        consumer_delta=consumer_delta,
    )
    # BL-206 AP-B5 (AC16): read from the selection; the clauses come from the
    # same inputs it was selected from, never recomputed from disk (B5-05).
    world_notes = world_dependency_notes_isolated(lambda: world_dependency_plan_notes(selection, {
        world: world_confinement(catalog, consumers, changeset, lock_deltas, world,
                                 gate=lifecycle_binding_gate(selection.lifecycle))
        for world in WORLD_ROOTS
    }))
    return _result(selection, before,
                   (*plan_notes(catalog, consumers, changeset, product_root), *world_notes))


def qualify_integration(changeset: ChangeSet, catalog, candidate_fingerprint: str, *,
                        policy=None, product_root=None, consumers=None,
                        lock_deltas=None) -> QualificationResult:
    """Inspect the actual T3 policy rewrite without acquiring a run or binding evidence."""
    from .integration import IntegrationPolicy, _select_integration
    before = source_fingerprint()
    selection = _select_integration(
        changeset, catalog, candidate_fingerprint,
        policy=IntegrationPolicy.OFF if policy is None else policy,
        product_root=product_root, consumers=_inputs(product_root, consumers),
        lock_deltas=lock_deltas,
    )
    return _result(selection, before)
