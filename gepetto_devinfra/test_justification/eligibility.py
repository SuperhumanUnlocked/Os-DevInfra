"""Read-only catalog adapter and exact AP-2 eligibility, never gate admission."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys

from . import baseline, observe

_LOADED_ENGINE = {}

@dataclass(frozen=True)
class Binding:
    catalog: object
    head: str
    fingerprint: str
    interpreter: str
    python_version: str
    interpreter_sha256: str
    engine_files: dict[str, str]


def load(source, collection):
    """Load only this observation's DevInfra implementation; no product access.

    The context describes the diagnostic process. No EvidencePlan is created.
    The catalog is `catalog.policy_catalog` (BL-182): a DYNAMIC cohort's members
    are each Product candidate's tagged tests, which this reporter never reads, so
    its DYNAMIC cohorts come from the export's policy alone (one canonical carrier
    per slot) and are reported at policy level -- slots and Families -- never as
    candidate-resolved members.
    """
    if Path(__file__).resolve().parents[2] != source.root:
        raise observe.ObservationError('eligibility requires the reporter from the observed repository')
    for name, module in tuple(sys.modules.items()):
        if name == 'gepetto_devinfra.quality' or name.startswith('gepetto_devinfra.quality.'):
            if name not in _LOADED_ENGINE:
                raise observe.ObservationError('preloaded catalog implementation is not source-attested; use a fresh reporter process')
            path = Path(module.__file__).resolve()
            if observe.digest(path.read_bytes()) != _LOADED_ENGINE[name]:
                raise observe.ObservationError('stale loaded catalog implementation: '+name)
    if Path(collection['interpreter']).resolve() != Path(sys.executable).resolve():
        raise observe.ObservationError('catalog and collection interpreter worlds differ')
    from gepetto_devinfra.quality.catalog import policy_catalog
    from gepetto_devinfra.quality.contracts import ExecutionContext, PrivilegeLevel

    try:
        catalog = policy_catalog(ExecutionContext('9', str(source.root),
            PrivilegeLevel.STANDARD, sys.executable, 'EX2', True))
    except ValueError as error:
        raise observe.ObservationError('catalog construction refused: '+str(error)) from error
    files = {}
    for name, module in tuple(sys.modules.items()):
        if name != 'gepetto_devinfra' and not name.startswith('gepetto_devinfra.'):
            continue
        path = getattr(module, '__file__', None)
        if path is None:
            raise observe.ObservationError('unbound DevInfra namespace: '+name)
        physical = Path(path).resolve()
        if not physical.is_relative_to(source.root):
            raise observe.ObservationError('foreign catalog implementation: '+name)
        relative = physical.relative_to(source.root).as_posix()
        # New reporter modules are fingerprinted too; catalog code must be tracked.
        raw = source.content.get(relative)
        if raw is None or (not name.startswith('gepetto_devinfra.test_justification')
                           and relative not in source.tracked) or physical.read_bytes() != raw:
            raise observe.ObservationError('missing/stale catalog implementation: '+name)
        files[relative] = observe.digest(raw)
        if name == 'gepetto_devinfra.quality' or name.startswith('gepetto_devinfra.quality.'):
            _LOADED_ENGINE[name] = files[relative]
    return Binding(catalog, source.state['head'], source.state['fingerprint'],
                   str(Path(sys.executable).resolve()), sys.version,
                   observe.digest(Path(sys.executable).read_bytes()), files)


def _dynamic_cohorts(catalog):
    """Each DYNAMIC cohort at policy level: its slots and Families, no members.

    Its members are a Product candidate's tagged tests; the reporter observes no
    Product, so it states the export-owned policy the catalog records (the cohort
    record's slots, the owner's Families) and nothing resolved from a candidate.
    """
    return [dict(cohort=record.cohort, mode=record.mode, owner=record.owner,
                 families=sorted({f.id for f in catalog.families if f.owner == record.owner}
                                 | {record.residual_family}),
                 slots=list(record.slots),
                 members='candidate-resolved; not observed by this reporter')
            for record in getattr(catalog, 'cohorts', ())]


def resolve(source, collection, binding):
    """Family overlap is fan-out; each physical collected node is counted once.

    An unowned node is not an absent catalog: AP-2 includes unprotected unowned
    cases. Report that absence explicitly, never invent a Family for it.
    """
    from gepetto_devinfra.quality.member_coverage import member_selector, selector_matches_nodeid
    from gepetto_devinfra.quality.repository_policy import SELF_TEST_FAMILY_IDS, maintained_declarations, validate_declarations

    nodes = collection.get('nodes')
    if nodes is None:
        return dict(unknown=collection.get('unknown') or 'actual collection missing')
    if not collection.get('complete') or not binding.engine_files:
        raise observe.ObservationError('missing complete collection/catalog source evidence')
    expected = (source.state['head'], source.state['fingerprint'])
    if ((binding.head, binding.fingerprint) != expected
            or (collection.get('source_head'), collection.get('source_fingerprint')) != expected):
        raise observe.ObservationError('stale or foreign ownership/collection source')
    if (str(Path(collection['interpreter']).resolve()) != binding.interpreter
            or collection.get('interpreter_version') != binding.python_version
            or collection.get('interpreter_sha256') != binding.interpreter_sha256
            or observe.digest(Path(binding.interpreter).read_bytes()) != binding.interpreter_sha256):
        raise observe.ObservationError('ownership and collection interpreter worlds differ')
    for path, digest in binding.engine_files.items():
        if source.content.get(path) is None or observe.digest((source.root/path).read_bytes()) != digest:
            raise observe.ObservationError('catalog source binding changed: '+path)
    catalog = binding.catalog
    try:
        validate_declarations(catalog.families, catalog.repository_selectors)
        # DYNAMIC cohort members are projected as resolved from the candidate.
        owners = {record.owner for record in getattr(catalog, 'cohorts', ())}
        families = {family.id: family for family in catalog.families}
        resolved = {(d.family_id, d.logical): d for d in catalog.repository_selectors
                    if owners and d.kind == 'member' and getattr(families[d.family_id], 'owner', None) in owners}
        if maintained_declarations(catalog.families, resolved) != catalog.repository_selectors:
            raise observe.ObservationError('contradictory maintained ownership declaration')
    except ValueError as error:
        raise observe.ObservationError('invalid catalog ownership: '+str(error)) from error
    if len(set(nodes)) != len(nodes):
        raise observe.ObservationError('duplicate collected node')
    test_files = {p for p in source.tracked if baseline.kind(p) == 'test-module' and p.endswith('.py')}
    if test_files != {p for p in source.tracked if observe.category(p) == 'SELF_TEST' and p.endswith('.py')}:
        raise observe.ObservationError('AP-2 and collection source universes differ')
    if any(n.partition('::')[0] not in test_files or '::' not in n for n in nodes):
        raise observe.ObservationError('foreign collected node in ownership input')
    declarations = [d for d in catalog.repository_selectors if d.kind == 'member' and d.world == 'devinfra']
    ownership = {n:dict(node=n, self_owners=set(), product_owners=set()) for n in nodes}
    resolutions = []
    for declaration in declarations:
        try:
            member_selector(declaration.logical)
        except ValueError as error:
            raise observe.ObservationError('unsupported DevInfra member: '+declaration.logical) from error
        matched = [n for n in nodes if selector_matches_nodeid(declaration.physical, n)]
        if not matched:
            raise observe.ObservationError('unresolved current catalog member: '+declaration.logical)
        protected = [n for n in matched if any(selector_matches_nodeid(s,n) for s in declaration.product_selectors)]
        if any(not any(selector_matches_nodeid(s,n) for n in matched) for s in declaration.product_selectors):
            raise observe.ObservationError('empty current product projection: '+declaration.logical)
        for n in matched:
            if n in protected:
                ownership[n]['product_owners'].add(declaration.family_id)
            if declaration.family_id in SELF_TEST_FAMILY_IDS:
                ownership[n]['self_owners'].add(declaration.family_id)
        resolutions.append(dict(declaration=declaration.to_dict(), nodes=len(matched), protected_nodes=len(protected)))
    rows = [dict(node=n, self_owners=sorted(v['self_owners']), product_owners=sorted(v['product_owners']),
                 eligible=not v['product_owners']) for n,v in sorted(ownership.items())]
    files, totals = [], dict(test_code=0, eligible_code=0, protected_function_code=0,
                            reserved_shared_code=0, functions=0, nodes=len(nodes),
                            eligible_nodes=sum(n['eligible'] for n in rows),
                            protected_nodes=sum(not n['eligible'] for n in rows))
    for path in sorted(test_files):
        raw = source.content.get(path)
        if raw is None:
            raise observe.ObservationError('missing test source for eligibility: '+path)
        try:
            measured = baseline.measure(raw, path)
        except (ValueError, SyntaxError, UnicodeError) as error:
            raise observe.ObservationError('unmeasurable eligibility source: '+path) from error
        local_nodes = [n for n in rows if n['node'].partition('::')[0] == path]
        if not local_nodes:
            raise observe.ObservationError('test module has empty collection: '+path)
        protected_keys = {n['node'].split('[',1)[0] for n in local_nodes if not n['eligible']}
        # AP-2 cannot assign a protected imported body's LOC to this module.
        # Refuse an ambiguous physical leg rather than making up a source alias.
        if not protected_keys <= measured['functions'].keys():
            raise observe.ObservationError('protected imported/unknown function needs physical provenance: '+path)
        eligible = (sum(v for k,v in measured['functions'].items() if k not in protected_keys)
                    if protected_keys else measured['code'])
        protected_code = sum(measured['functions'][k] for k in protected_keys)
        shared = measured['code']-eligible-protected_code
        if shared < 0:
            raise observe.ObservationError('overlapping function LOC accounting: '+path)
        result = dict(path=path, test_code=measured['code'], eligible_code=eligible,
                      protected_function_code=protected_code, reserved_shared_code=shared,
                      functions=len(measured['functions']))
        files.append(result)
        for key in result.keys()-{'path'}:
            totals[key] += result[key]
    return dict(status='verified', authority='diagnostic only', rule=baseline.RULE,
        source_head=binding.head, source_fingerprint=binding.fingerprint,
        interpreter=binding.interpreter, python_version=binding.python_version,
        interpreter_sha256=binding.interpreter_sha256,
        catalog_digest=catalog.digest, engine_files=binding.engine_files,
        declarations=resolutions, nodes=rows, files=files, totals=totals,
        unowned_unprotected_nodes=[n['node'] for n in rows if not n['self_owners'] and not n['product_owners']],
        dynamic_cohorts=_dynamic_cohorts(catalog),
        interpretation='AP-2 counts unprotected unowned cases; Family overlap is deduplicated; no gate attestation')
