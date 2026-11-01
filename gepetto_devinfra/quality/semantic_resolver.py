"""Shadow-only semantic resolution; no catalog registration or execution authority.

An adapter decodes candidate-bound bytes, not a second persistent register format.
Required legs/roles belong to DevInfra. Association keys identify those legs;
product role/tier hints can contradict, but never override, that policy.
Collection establishes identity/markers and disjointness, not assertion semantics.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path, PurePosixPath
import re

from . import consumer_nodes
from .contracts import (
    DESELECTABLE_MARKERS, TRIGGER_DEPENDENT_MARKERS, EvidenceMember, GateLevel, MemberDerivation,
    MemberRole, member_is_bound,
)
from .identity import ContractError
from .member_coverage import selector_matches_nodeid
from .worlds import (
    ROOT_WORLD, WORLD_MEMBER_PREFIXES, WORLD_PROVIDERS, WORLD_ROOTS,
    resolve_product_world, world_of_selector,
)


def _refuse(code: str, detail: str = '') -> None:
    raise ContractError('SEMANTIC_' + code + (': ' + detail if detail else ''))


def _text(value: str) -> bool:
    return isinstance(value, str) and bool(value.strip()) and value == value.strip()


def _key(value: str) -> bool:
    return _text(value) and re.fullmatch(r'[A-Za-z][A-Za-z0-9_.:-]*', value) is not None


def _source_path(value: str) -> bool:
    return (_text(value) and '\\' not in value and ':' not in value
            and not PurePosixPath(value).is_absolute()
            and all(part not in ('', '.', '..') for part in value.split('/')))


@dataclass(frozen=True, slots=True)
class EvidenceAssociation:
    key: str
    selectors: tuple[str, ...]
    proposed_role: MemberRole | None = None
    proposed_tier_b: bool | None = None

    def __post_init__(self):
        if (not _key(self.key) or not isinstance(self.selectors, tuple)
                or not self.selectors or not all(isinstance(s, str) for s in self.selectors)
                or len(set(self.selectors)) != len(self.selectors)):
            _refuse('ASSOCIATION_INVALID')
        for selector in self.selectors:
            if not isinstance(selector, str):
                _refuse('SELECTOR_INVALID')
            path, _, tail = selector.partition('::')
            if (not _source_path(path) or not path.endswith(('.py', '.js'))
                    or any(char in path for char in '*?[')
                    or ('::' in selector and not tail)):
                _refuse('SELECTOR_INVALID', selector)
        if self.proposed_role is not None and not isinstance(self.proposed_role, MemberRole):
            _refuse('ROLE_INVALID')
        if self.proposed_tier_b is not None and type(self.proposed_tier_b) is not bool:
            _refuse('TIER_INVALID')


@dataclass(frozen=True, slots=True)
class ProofDeclaration:
    proof_id: str
    property: str
    owner: str | None
    world: str
    evidence_associations: tuple[EvidenceAssociation, ...]
    status: str = 'active'
    owner_open: str | None = None
    proposed_roles: tuple[MemberRole, ...] = ()
    provenance: tuple[tuple[str, str], ...] = ()
    admission_blockers: tuple[str, ...] = ()

    def __post_init__(self):
        if not _key(self.proof_id) or not all(_text(v) for v in (self.property, self.world)):
            _refuse('DECLARATION_INVALID')
        if self.owner is None:
            if not _text(self.owner_open):
                _refuse('OWNER_OPEN_REASON_REQUIRED')
        elif not _text(self.owner) or self.owner_open is not None:
            _refuse('OWNER_INVALID')
        if self.status not in ('active', 'disputed', 'policy'):
            _refuse('STATUS_INVALID')
        if not isinstance(self.admission_blockers, tuple) or not all(_text(v) for v in self.admission_blockers):
            _refuse('ADMISSION_BLOCKERS_INVALID')
        if (not isinstance(self.proposed_roles, tuple)
                or not all(isinstance(r, MemberRole) for r in self.proposed_roles)
                or len(set(self.proposed_roles)) != len(self.proposed_roles)):
            _refuse('ROLE_INVALID')
        if (not isinstance(self.provenance, tuple)
                or not all(isinstance(p, tuple) and len(p) == 2
                           and all(isinstance(v, str) for v in p) for p in self.provenance)):
            _refuse('PROVENANCE_INVALID')
        if (not isinstance(self.evidence_associations, tuple) or not self.evidence_associations
                or not all(isinstance(a, EvidenceAssociation) for a in self.evidence_associations)):
            _refuse('ASSOCIATIONS_EMPTY', self.proof_id)
        keys = [a.key for a in self.evidence_associations]
        if len(set(keys)) != len(keys):
            _refuse('ASSOCIATION_DUPLICATE', self.proof_id)


@dataclass(frozen=True, slots=True)
class RequiredLeg:
    key: str
    role: MemberRole
    evidence_owner: str | None = None
    independent_of: tuple[str, ...] = ()

    def __post_init__(self):
        if (not _key(self.key) or not isinstance(self.role, MemberRole) or self.role not in
                (MemberRole.ORACLE, MemberRole.WIRING, MemberRole.NON_VACUITY)):
            _refuse('REQUIREMENT_INVALID')
        if self.evidence_owner is not None and not _text(self.evidence_owner):
            _refuse('OWNER_INVALID')
        if (not isinstance(self.independent_of, tuple)
                or not all(_key(k) for k in self.independent_of)
                or len(set(self.independent_of)) != len(self.independent_of)):
            _refuse('INDEPENDENCE_INVALID')


@dataclass(frozen=True, slots=True)
class ProofObligation:
    proof_id: str
    property: str
    owner: str
    world: str
    legs: tuple[RequiredLeg, ...]
    gates: tuple[GateLevel, ...] = tuple(GateLevel)

    def __post_init__(self):
        if not _key(self.proof_id) or not all(_text(v) for v in (self.property, self.owner, self.world)):
            _refuse('OBLIGATION_INVALID')
        if (not isinstance(self.legs, tuple) or not self.legs
                or not all(isinstance(leg, RequiredLeg) for leg in self.legs)):
            _refuse('REQUIREMENTS_EMPTY')
        keys = [leg.key for leg in self.legs]
        if len(set(keys)) != len(keys):
            _refuse('REQUIREMENT_DUPLICATE')
        if (not isinstance(self.gates, tuple) or not self.gates
                or not all(isinstance(g, GateLevel) for g in self.gates)
                or len(set(self.gates)) != len(self.gates)):
            _refuse('GATES_INVALID')
        if any(k not in keys or k == leg.key for leg in self.legs for k in leg.independent_of):
            _refuse('INDEPENDENCE_INVALID')


@dataclass(frozen=True, slots=True)
class WorldIdentity:
    world: str
    interpreter: Path
    fingerprint: str


@dataclass(frozen=True, slots=True)
class CandidateBinding:
    root: Path
    canonical_python: Path
    source_identity: str
    environment_identity: str
    worlds: tuple[WorldIdentity, ...]


def _environment_identity(root: Path) -> str:
    return hashlib.sha256(json.dumps(consumer_nodes._environment(root), sort_keys=True).encode()).hexdigest()


def capture_candidate(product_root: Path, canonical_python: Path, *, worlds: tuple[str, ...]) -> CandidateBinding:
    """Capture the source and canonical worlds before reading declaration bytes."""
    root, python = Path(product_root).resolve(), Path(canonical_python).resolve()
    if not isinstance(worlds, tuple) or not worlds or len(set(worlds)) != len(worlds):
        _refuse('WORLDS_INVALID')
    source = consumer_nodes.source_identity(root)
    identities = []
    for world in sorted(worlds):
        binding = resolve_product_world(root, python, world)
        identities.append(WorldIdentity(world, binding.interpreter.resolve(), consumer_nodes._world_identity(binding)))
    result = CandidateBinding(root, python, source, _environment_identity(root), tuple(identities))
    _check_binding(result)
    return result


def _check_binding(binding: CandidateBinding, files: tuple[str, ...] = (), *,
                   source_checked: bool = False) -> tuple[str, frozenset[str]] | None:
    if not isinstance(binding, CandidateBinding):
        _refuse('BINDING_REQUIRED')
    state = None
    if not source_checked:
        state = consumer_nodes._source_state(binding.root, files)
        if state[0] != binding.source_identity:
            _refuse('SOURCE_CHANGED')
    if _environment_identity(binding.root) != binding.environment_identity:
        _refuse('ENVIRONMENT_CHANGED')
    for expected in binding.worlds:
        actual = resolve_product_world(binding.root, binding.canonical_python, expected.world)
        if (actual.interpreter.resolve() != expected.interpreter
                or consumer_nodes._world_identity(actual) != expected.fingerprint):
            _refuse('WORLD_CHANGED', expected.world)
    return state


def _check_catalog_binding(binding: CandidateBinding, catalog) -> None:
    for world in binding.worlds:
        provider = next((p for p, w in WORLD_PROVIDERS.items() if w == world.world), 'pytest')
        context = catalog.provider_context(provider)
        python, _, version = context.interpreter_identity.partition('|')
        cfg = (world.interpreter.parents[1] / 'pyvenv.cfg').read_text(encoding='utf-8')
        versions = re.findall(r'(?m)^version(?:_info)?\s*=\s*(\d+\.\d+)\b', cfg)
        if (Path(context.worktree_identity).resolve() != binding.root
                or Path(python).resolve() != world.interpreter
                or version not in versions):
            _refuse('CATALOG_WORLD_MISMATCH', world.world)


@dataclass(frozen=True, slots=True)
class DeclarationSource:
    path: str
    content: bytes


@dataclass(frozen=True, slots=True)
class BoundDeclarations:
    binding: CandidateBinding
    records: tuple[ProofDeclaration, ...]
    source_digests: tuple[tuple[str, str], ...]


def read_declarations(
    binding: CandidateBinding, source_files: tuple[str, ...],
    adapter: Callable[[tuple[DeclarationSource, ...]], Iterable[ProofDeclaration]],
) -> BoundDeclarations:
    """Normalize bound source bytes; adapter owns decoding, not role authority.

    No product register syntax is imposed. The adapter must decode only
    these bytes, without importing product runtime or consulting another source.
    """
    if (not isinstance(source_files, tuple) or not source_files
            or len(set(source_files)) != len(source_files)
            or not all(_source_path(s) for s in source_files)):
        _refuse('DECLARATION_SOURCES_INVALID')
    _check_binding(binding, source_files)
    sources = tuple(DeclarationSource(s, (binding.root / s).read_bytes()) for s in sorted(source_files))
    try:
        records = tuple(adapter(sources))
    except ContractError:
        raise
    except (ValueError, TypeError, KeyError) as error:
        raise ContractError('SEMANTIC_ADAPTER_INVALID: ' + str(error)) from error
    if not records or not all(isinstance(r, ProofDeclaration) for r in records):
        _refuse('DECLARATIONS_INVALID')
    ids = [r.proof_id for r in records]
    properties = [(r.owner, r.world, r.property) for r in records]
    if len(set(ids)) != len(ids):
        _refuse('DUPLICATE_ID')
    if len(set(properties)) != len(properties):
        _refuse('DUPLICATE_PROPERTY')
    _check_binding(binding, source_files)
    digests = tuple((s.path, hashlib.sha256(s.content).hexdigest()) for s in sources)
    return BoundDeclarations(binding, records, digests)


@dataclass(frozen=True, slots=True)
class ResolvedNode:
    nodeid: str
    world: str
    markers: frozenset[str]
    member: EvidenceMember
    eligible: bool
    deferred_by: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ResolvedLeg:
    key: str
    role: MemberRole
    nodes: tuple[ResolvedNode, ...]


@dataclass(frozen=True, slots=True)
class ResolvedProof:
    proof_id: str
    legs: tuple[ResolvedLeg, ...]


@dataclass(frozen=True, slots=True)
class ShadowResolution:
    binding: CandidateBinding
    gate: GateLevel
    proofs: tuple[ResolvedProof, ...]

    def to_dict(self) -> dict:
        return {
            'diagnostic_only': True, 'execution_authority': 'none',
            'source_identity': self.binding.source_identity, 'gate': self.gate.value,
            'proofs': [{'proof_id': proof.proof_id, 'legs': [
                {'key': leg.key, 'role': leg.role.value, 'nodes': [
                    {'nodeid': node.nodeid, 'world': node.world, 'markers': sorted(node.markers),
                     'member': node.member.to_dict(), 'eligible': node.eligible,
                     'deferred_by': list(node.deferred_by)} for node in leg.nodes]}
                for leg in proof.legs]} for proof in self.proofs],
        }


def resolve_semantic_evidence(
    declarations: BoundDeclarations, obligations: tuple[ProofObligation, ...], *,
    catalog, gate: GateLevel, triggered_proofs: frozenset[str] = frozenset(),
) -> ShadowResolution:
    """Resolve mandatory DevInfra legs against actual source/world-bound nodes.

    Every association must resolve, including gate-deferred evidence. ORACLE and
    NON_VACUITY sets are disjoint; other independence is explicit trusted policy.
    Per-node members preserve actual mixed A/B and trigger-dependent markers.
    """
    if not isinstance(declarations, BoundDeclarations) or not isinstance(gate, GateLevel):
        _refuse('INPUT_INVALID')
    if (not isinstance(obligations, tuple) or not obligations
            or not all(isinstance(o, ProofObligation) for o in obligations)
            or len({o.proof_id for o in obligations}) != len(obligations)):
        _refuse('OBLIGATIONS_INVALID')
    if not isinstance(triggered_proofs, frozenset) or not triggered_proofs <= {o.proof_id for o in obligations}:
        _refuse('TRIGGERS_INVALID')
    binding = declarations.binding
    sources = tuple(s for s, _ in declarations.source_digests)
    # Pre-collection checkpoint: only product reads and in-memory checks run until
    # collection, which takes this state as its `before` instead of hashing again.
    verified = _check_binding(binding, sources)
    if any(hashlib.sha256((binding.root / s).read_bytes()).hexdigest() != digest
           for s, digest in declarations.source_digests):
        _refuse('DECLARATION_SOURCE_CHANGED')
    known_owners = {b.owner for b in catalog.owner_boundaries} | {f.owner for f in catalog.families}
    known_worlds = {ROOT_WORLD, *WORLD_ROOTS}
    captured_worlds = {w.world for w in binding.worlds}
    _check_catalog_binding(binding, catalog)
    records = {r.proof_id: r for r in declarations.records}
    if len(records) != len(declarations.records):
        _refuse('DUPLICATE_ID')
    # Validate unused declarations too; unknown metadata is not a fallback.
    for record in declarations.records:
        if ((record.owner is not None and record.owner not in known_owners)
                or record.world not in known_worlds):
            _refuse('OWNER_WORLD_UNKNOWN', record.proof_id)
    pending = []
    files = set()
    for obligation in obligations:
        record = records.get(obligation.proof_id)
        if record is None:
            _refuse('PROPERTY_MISSING', obligation.proof_id)
        if record.owner is None:
            _refuse('OWNER_OPEN', obligation.proof_id)
        if record.status != 'active':
            _refuse('NOT_ACTIVE', obligation.proof_id + '/' + record.status)
        if record.admission_blockers:
            _refuse('DECLARATION_REVIEW_REQUIRED', obligation.proof_id + '/' + '; '.join(record.admission_blockers))
        if (record.property, record.owner, record.world) != (obligation.property, obligation.owner, obligation.world):
            _refuse('PROPERTY_OWNER_WORLD_MISMATCH', obligation.proof_id)
        if record.world not in captured_worlds:
            _refuse('WORLD_NOT_BOUND', record.world)
        associations = {a.key: a for a in record.evidence_associations}
        if set(associations) != {leg.key for leg in obligation.legs}:
            _refuse('REQUIRED_LEGS_MISMATCH', obligation.proof_id)
        for leg in obligation.legs:
            association = associations[leg.key]
            if association.proposed_role is not None and association.proposed_role is not leg.role:
                _refuse('ROLE_MISMATCH', obligation.proof_id + '/' + leg.key)
            owner = leg.evidence_owner or obligation.owner
            if owner not in known_owners:
                _refuse('OWNER_UNKNOWN', owner)
            for selector in association.selectors:
                file = selector.partition('::')[0]
                if not file.endswith('.py'):
                    _refuse('PROVIDER_RESOLUTION_UNMEASURED', selector)
                if (world_of_selector(file) or ROOT_WORLD) != record.world:
                    _refuse('EVIDENCE_WORLD_MISMATCH', selector)
                if catalog.owner_for_path(file) != owner:
                    _refuse('EVIDENCE_OWNER_MISMATCH', selector)
                files.add(file)
            pending.append((obligation, leg, association))
    collected = consumer_nodes.collect_consumers(binding.root, binding.canonical_python, files,
                                                 verified_source=verified)
    resolved = {}
    for obligation, leg, association in pending:
        found = {}
        for selector in association.selectors:
            matching = [n for n in collected[selector.partition('::')[0]]
                        if selector_matches_nodeid(selector, n.nodeid)]
            if not matching:
                _refuse('EVIDENCE_EMPTY', selector)
            found.update((n.nodeid, n) for n in matching)
        if association.proposed_tier_b is not None and any(
                ('tier_b' in n.markers) != association.proposed_tier_b for n in found.values()):
            _refuse('TIER_CONTRADICTS_COLLECTION', association.key)
        world = obligation.world
        provider = next((p for p, w in WORLD_PROVIDERS.items() if w == world), 'pytest')
        prefix = WORLD_MEMBER_PREFIXES.get(provider, 'pytest')
        nodes = []
        for node in sorted(found.values()):
            member = EvidenceMember(prefix + ':' + node.nodeid, provider, leg.role,
                                    MemberDerivation.INDEPENDENT, True,
                                    tuple(sorted(node.markers & set(DESELECTABLE_MARKERS))))
            omissions = []
            if gate not in obligation.gates:
                omissions.append('obligation_gate')
            if not member_is_bound(member, family_triggered=obligation.proof_id in triggered_proofs, gate=gate):
                if 'tier_b' in node.markers and gate is not GateLevel.T3:
                    omissions.append('tier_b')
                if obligation.proof_id not in triggered_proofs:
                    omissions.extend(sorted(node.markers & set(TRIGGER_DEPENDENT_MARKERS)))
            nodes.append(ResolvedNode(node.nodeid, world, node.markers, member, not omissions, tuple(omissions)))
        resolved[obligation.proof_id, leg.key] = ResolvedLeg(leg.key, leg.role, tuple(nodes))
    for obligation in obligations:
        for leg in obligation.legs:
            peers = set(leg.independent_of)
            if leg.role is MemberRole.NON_VACUITY:
                peers.update(other.key for other in obligation.legs if other.role is MemberRole.ORACLE)
            current = {n.nodeid for n in resolved[obligation.proof_id, leg.key].nodes}
            for peer in peers:
                if current & {n.nodeid for n in resolved[obligation.proof_id, peer].nodes}:
                    _refuse('INDEPENDENCE_VIOLATION', obligation.proof_id + '/' + leg.key + '/' + peer)
    # Collection's own end check just matched the bound identity (its `before`) with
    # only in-memory work since; equal identities also mean equal file coverage.
    _check_binding(binding, tuple(files) + sources, source_checked=True)
    return ShadowResolution(binding, gate, tuple(
        ResolvedProof(o.proof_id, tuple(resolved[o.proof_id, leg.key] for leg in o.legs))
        for o in obligations))
