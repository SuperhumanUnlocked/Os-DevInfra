"""Source-only adapter for the reviewed product proof carriers.

No product import, eval or exec. This finite data interpreter does not execute
function/class bodies; only Difference's two reviewed single-return getters are
read as expressions. Flat associations deliberately carry no inferred roles.
"""
from __future__ import annotations

import ast
from collections import Counter
from dataclasses import dataclass, replace
import hashlib
import json
from pathlib import Path
import re

from . import consumer_nodes
from .contracts import MemberRole
from .identity import ContractError
from .member_coverage import selector_matches_nodeid
from .semantic_resolver import (
    BoundDeclarations, CandidateBinding, DeclarationSource, EvidenceAssociation,
    ProofDeclaration, ProofObligation, _check_binding, _check_catalog_binding, read_declarations,
    resolve_semantic_evidence,
)
from .worlds import ROOT_WORLD, WORLD_ROOTS, world_of_selector


PREFIX = 'Gepetto/'
SOURCES = tuple(PREFIX + path for path in (
    'EC/contracts/proof_records.py', 'EC/contracts/transport_register.py',
    'EC/contracts/proof_register_root.py', 'E3/assessment/proof_register.py',
    'Epoptis/dependency_reporting/live_tests/visibility.py',
    'config/env_registry.py', 'EC/ui/tests/test_ui_external_consumer_ledger.py',
))
ROW_KEYS = frozenset({'proof_id', 'property', 'owner', 'world', 'evidence_associations',
                      'proposed_roles', 'status', 'owner_open'})
FIELDS = ('id', 'dimension', 'description', 'status', 'owner', 'test_ref')


def _fail(code, detail=''):
    raise ContractError('PRODUCT_PROOF_' + code + (': ' + detail if detail else ''))


class _Data:
    """Bounded expression evaluator over literals/local data, never Python code."""

    def __init__(self, source: DeclarationSource):
        self.source = source
        try:
            self.tree = ast.parse(source.content.decode('utf-8-sig'))
        except (SyntaxError, UnicodeError) as error:
            _fail('SYNTAX', source.path + ': ' + str(error))
        self.definitions, self.values, self.active = {}, {}, set()
        self.steps = 0
        symbols = []
        for node in self.tree.body:
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                symbols.append(node.name)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                symbols.extend(n.asname or n.name for n in node.names)
        if any(n in ('tuple', 'frozenset', 'range') for n in symbols):
            _fail('SHADOWED_CONSTRUCT', source.path)
        for node in self.tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                if node.value is None:
                    continue
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if len(targets) != 1 or not isinstance(targets[0], ast.Name):
                    _fail('UNSUPPORTED_ASSIGNMENT', source.path)
                name = targets[0].id
                if name in self.definitions or name in symbols or name in ('tuple', 'frozenset', 'range', 'Difference'):
                    _fail('REASSIGNED_DATA', name)
                self.definitions[name] = node.value
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                modules = [n.name for n in node.names] if isinstance(node, ast.Import) else [node.module]
                if any(m not in ('__future__', 'dataclasses', 'typing', 'json', 'enum', 'subprocess', 'pathlib') for m in modules):
                    _fail('UNSUPPORTED_IMPORT', source.path)
            elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                pass
            elif isinstance(node, (ast.FunctionDef, ast.ClassDef)):
                pass  # Declarations only; never imported or executed.
            elif (isinstance(node, ast.If)
                  and ast.dump(node.test) == ast.dump(ast.parse("__name__ == '__main__'", mode='eval').body)
                  and not node.orelse):
                pass  # visibility.main is explicitly not executed.
            else:
                _fail('UNSUPPORTED_STATEMENT', source.path + ':' + str(node.lineno))

    def get(self, name):
        if name in self.values:
            return self.values[name]
        if name not in self.definitions or name in self.active:
            _fail('UNRESOLVED_DATA', name)
        self.active.add(name)
        try:
            value = self.value(self.definitions[name])
            self.values[name] = value
            return value
        finally:
            self.active.remove(name)

    def value(self, node, local=None):
        self.steps += 1
        if self.steps > 50000:
            _fail('DATA_LIMIT', self.source.path)
        local = {} if local is None else local
        if isinstance(node, ast.Constant) and type(node.value) in (str, int, bool, type(None)):
            return node.value
        if isinstance(node, ast.Name):
            return local[node.id] if node.id in local else self.get(node.id)
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            values = []
            for item in node.elts:
                if isinstance(item, ast.Starred):
                    expanded = self.value(item.value, local)
                    if not isinstance(expanded, (tuple, list, range)) or len(expanded) > 1000:
                        _fail('UNSUPPORTED_EXPANSION')
                    values.extend(expanded)
                else:
                    values.append(self.value(item, local))
                if len(values) > 1000:
                    _fail('DATA_LIMIT')
            return tuple(values) if isinstance(node, ast.Tuple) else set(values) if isinstance(node, ast.Set) else values
        if isinstance(node, ast.Dict):
            pairs = [(self.value(k, local), self.value(v, local)) for k, v in zip(node.keys, node.values)]
            if len({k for k, _ in pairs}) != len(pairs):
                _fail('DUPLICATE_KEY', self.source.path)
            return dict(pairs)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left, right = self.value(node.left, local), self.value(node.right, local)
            if type(left) is type(right) and isinstance(left, (str, tuple)):
                return left + right
        elif isinstance(node, ast.JoinedStr):
            values = []
            for part in node.values:
                if isinstance(part, ast.Constant) and isinstance(part.value, str):
                    values.append(part.value)
                elif isinstance(part, ast.FormattedValue) and part.conversion == -1 and part.format_spec is None:
                    value = self.value(part.value, local)
                    if type(value) not in (str, int):
                        _fail('UNSUPPORTED_FORMAT')
                    values.append(str(value))
                else:
                    _fail('UNSUPPORTED_FORMAT')
            return ''.join(values)
        elif isinstance(node, ast.IfExp):
            return self.value(node.body if self.value(node.test, local) else node.orelse, local)
        elif isinstance(node, ast.Compare) and len(node.ops) == len(node.comparators) == 1:
            left, right = self.value(node.left, local), self.value(node.comparators[0], local)
            if isinstance(node.ops[0], ast.In):
                return left in right
            if isinstance(node.ops[0], ast.Eq):
                return left == right
        elif isinstance(node, ast.Subscript):
            container, key = self.value(node.value, local), self.value(node.slice, local)
            if isinstance(container, (dict, tuple, list)):
                return container[key]
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == 'self':
            return local['self'][node.attr]
        elif isinstance(node, (ast.DictComp, ast.GeneratorExp)):
            if len(node.generators) != 1:
                _fail('UNSUPPORTED_COMPREHENSION')
            comp = node.generators[0]
            if comp.is_async or comp.ifs:
                _fail('UNSUPPORTED_COMPREHENSION')
            iterable = self.value(comp.iter, local)
            if not isinstance(iterable, (tuple, list, range)) or len(iterable) > 1000:
                _fail('DATA_LIMIT')
            values = []
            for item in iterable:
                assigned = {}
                def bind(target, value):
                    if isinstance(target, ast.Name) and target.id not in assigned:
                        assigned[target.id] = value
                    elif isinstance(target, (ast.Tuple, ast.List)) and isinstance(value, (tuple, list)) and len(target.elts) == len(value):
                        for child, part in zip(target.elts, value):
                            bind(child, part)
                    else:
                        _fail('UNSUPPORTED_TARGET')
                bind(comp.target, item)
                scope = local | assigned
                values.append((self.value(node.key, scope), self.value(node.value, scope))
                              if isinstance(node, ast.DictComp) else self.value(node.elt, scope))
            if isinstance(node, ast.DictComp):
                if len(dict(values)) != len(values):
                    _fail('DUPLICATE_KEY')
                return dict(values)
            return tuple(values)
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in local:
                _fail('SHADOWED_CONSTRUCT', node.func.id)
            if isinstance(node.func, ast.Name) and node.func.id == 'Difference':
                args = [self.value(a, local) for a in node.args]
                if len(args) > len(FIELDS):
                    _fail('DIFFERENCE_FIELDS')
                row = dict(zip(FIELDS, args))
                for kw in node.keywords:
                    if kw.arg not in FIELDS or kw.arg in row:
                        _fail('DIFFERENCE_FIELDS')
                    row[kw.arg] = self.value(kw.value, local)
                if not set(FIELDS[:4]) <= row.keys():
                    _fail('DIFFERENCE_FIELDS')
                return {'owner': None, 'test_ref': None} | row
            if node.keywords:
                _fail('UNSUPPORTED_CALL')
            args = [self.value(a, local) for a in node.args]
            if isinstance(node.func, ast.Name):
                if node.func.id == 'range' and 1 <= len(args) <= 3 and all(type(v) is int for v in args):
                    result = range(*args)
                    if len(result) <= 1000:
                        return result
                if node.func.id in ('tuple', 'frozenset') and len(args) == 1 and isinstance(args[0], (tuple, list, set)):
                    return tuple(args[0]) if node.func.id == 'tuple' else frozenset(args[0])
            elif isinstance(node.func, ast.Attribute) and node.func.attr == 'join' and len(args) == 1:
                separator = self.value(node.func.value, local)
                if isinstance(separator, str) and isinstance(args[0], tuple) and all(isinstance(v, str) for v in args[0]):
                    return separator.join(args[0])
        _fail('UNSUPPORTED_EXPRESSION', self.source.path + ':' + str(getattr(node, 'lineno', '?')))

    def getter(self, name, row):
        cls = next((n for n in self.tree.body if isinstance(n, ast.ClassDef) and n.name == 'Difference'), None)
        if cls is None:
            _fail('DIFFERENCE_CONTRACT')
        fields = tuple(n.target.id for n in cls.body if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name))
        if fields != FIELDS:
            _fail('DIFFERENCE_CONTRACT')
        method = next((n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == name), None)
        if method is None:
            _fail('DIFFERENCE_CONTRACT', name)
        body = method.body
        if isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
            body = body[1:]
        if (len(body) != 1 or not isinstance(body[0], ast.Return)
                or len(method.decorator_list) != 1
                or not isinstance(method.decorator_list[0], ast.Name)
                or method.decorator_list[0].id != 'property'):
            _fail('DIFFERENCE_CONTRACT', name)
        return self.value(body[0].value, {'self': row})


def _record(row, data, carrier, line, *, raw=None):
    if not isinstance(row, dict) or set(row) - ROW_KEYS:
        _fail('ROW_FIELDS', data.source.path)
    required = {'proof_id', 'property', 'owner', 'world', 'evidence_associations', 'proposed_roles'}
    if not required <= row.keys():
        _fail('ROW_MISSING', repr(row.get('proof_id')))
    if not isinstance(row['proof_id'], str) or '.' not in row['proof_id']:
        _fail('ID_INVALID')
    associations, roles = row['evidence_associations'], row['proposed_roles']
    if (not isinstance(associations, tuple) or not all(isinstance(s, str) and s.startswith('Gepetto/') for s in associations)
            or not isinstance(roles, tuple) or not all(r in ('ORACLE', 'WIRING', 'NON_VACUITY') for r in roles)):
        _fail('ROW_TYPES', repr(row['proof_id']))
    if row.get('status', 'active') != 'policy' and not roles:
        _fail('ROLE_PROPOSAL_MISSING', row['proof_id'])
    return ProofDeclaration(row['proof_id'], row['property'], row['owner'], row['world'],
        (EvidenceAssociation('evidence', associations),), row.get('status', 'active'),
        row.get('owner_open'), tuple(MemberRole[r] for r in roles),
        (('source', data.source.path), ('sha256', hashlib.sha256(data.source.content).hexdigest()),
         ('line', str(line)), ('carrier', carrier),
         ('carrier_record', json.dumps(row if raw is None else raw, sort_keys=True))))


def decode_product_sources(sources: tuple[DeclarationSource, ...]) -> tuple[ProofDeclaration, ...]:
    """Decode all eight logical carriers from supplied bytes, without role binding."""
    if len(sources) != len(SOURCES) or {s.path for s in sources} != set(SOURCES):
        _fail('SOURCES_MISMATCH')
    data = {s.path: _Data(s) for s in sources}
    schema, transport, root, assessment, live, config, ui = (data[p] for p in SOURCES)
    if (schema.get('WORLDS') != ('root', 'assessment')
            or schema.get('ROLES') != ('ORACLE', 'WIRING', 'NON_VACUITY')
            or schema.get('STATUSES') != ('active', 'disputed', 'policy')
            or schema.get('_ROW_KEYS') != ROW_KEYS):
        _fail('DECLARATION_CONTRACT')
    records = []
    def rows_of(module, name):
        rows = module.get(name)
        if not isinstance(rows, tuple) or not rows:
            _fail('CARRIER_EMPTY_OR_INCOMPATIBLE', module.source.path + '/' + name)
        return rows
    rows = rows_of(transport, 'TRANSPORT_DIFFERENCES')
    for row in rows:
        if (row['status'] not in transport.get('STATUSES') or row['dimension'] not in transport.get('DIMENSIONS')
                or not row['test_ref'] or (row['status'] == 'DEBT') != bool(row['owner'])):
            _fail('TRANSPORT_ROW', str(row['id']))
        normalized = dict(proof_id=transport.getter('proof_id', row), property=row['description'],
            owner=schema.get('TRANSPORT_OWNER'), world='root', evidence_associations=(row['test_ref'],),
            proposed_roles=transport.getter('proposed_roles', row))
        records.append(_record(normalized, transport, 'TRANSPORT_DIFFERENCES',
            transport.definitions['TRANSPORT_DIFFERENCES'].lineno, raw=row))
    records.append(_record(transport.get('REGISTER_COMPLETENESS'), transport, 'REGISTER_COMPLETENESS',
                            transport.definitions['REGISTER_COMPLETENESS'].lineno))
    for module, name in ((transport, 'AGREEMENTS'), (root, 'ROOT_PROOFS'),
                         (assessment, 'ASSESSMENT_PROOFS'), (config, 'PROOFS'),
                         (live, 'PROOFS'), (ui, 'PROOFS')):
        for index, row in enumerate(rows_of(module, name)):
            record = _record(row, module, name, module.definitions[name].lineno)
            if module is root and index == 0:
                record = replace(record, provenance=record.provenance + (
                    ('disputed_bindings', json.dumps(root.get('DISPUTED'), sort_keys=True)),))
            records.append(record)
    for row in rows_of(live, 'LIVE_PROPERTIES'):
        normalized = dict(proof_id=row['proof_id'], property=row['property'], owner=row['owner'], world='root',
                          evidence_associations=(row['node'],), proposed_roles=(), status='policy')
        records.append(_record(normalized, live, 'LIVE_PROPERTIES', live.definitions['LIVE_PROPERTIES'].lineno, raw=row))
    if len({r.proof_id for r in records}) != len(records):
        _fail('DUPLICATE_ID')
    for record in records:
        if record.world not in schema.get('WORLDS') or (record.owner is not None and record.owner not in schema.get('KNOWN_OWNERS')):
            _fail('OWNER_WORLD_UNKNOWN', record.proof_id)
    by_id = {r.proof_id: r for r in records}
    for note in root.get('DISPUTED'):
        if (not isinstance(note, dict) or set(note) != {'binding', 'selector', 'proposed', 'proof_id', 'recorded'}
                or type(note['recorded']) is not bool):
            _fail('DISPUTED_BINDING_INVALID')
        if note['recorded']:
            record = by_id.get(note['proof_id'])
            if (record is None or not any(selector_matches_nodeid(s, note['selector'])
                    for s in record.evidence_associations[0].selectors)):
                _fail('DISPUTED_STATUS_INCONSISTENT', str(note['proof_id']))
            by_id[record.proof_id] = replace(record, admission_blockers=record.admission_blockers + (
                'disputed binding ' + str(note['binding']) + ': ' + note['selector'],))
    return tuple(by_id[r.proof_id] for r in records)


@dataclass(frozen=True, slots=True)
class PhysicalNodeFile:
    selector: str
    sha256: str
    validation: str = 'file_and_source_case_token_only'
    testcase_collection: None = None


def _validate_node_file(root: Path, selector: str) -> PhysicalNodeFile:
    """Same static boundary as the product validator, never a Node testcase census."""
    path = (root / selector).resolve()
    if '::' in selector or not selector.endswith('.js') or not path.is_relative_to(root.resolve()) or not path.is_file():
        _fail('NODE_FILE_INVALID', selector)
    raw = path.read_bytes()
    if not re.search(r'\b(?:test|it|describe)\s*\(', raw.decode('utf-8-sig')):
        _fail('NODE_SOURCE_HAS_NO_CASE_TOKEN', selector)
    return PhysicalNodeFile(selector, hashlib.sha256(raw).hexdigest())


@dataclass(frozen=True, slots=True)
class PhysicalResolution:
    proof_id: str
    nodes: tuple[consumer_nodes.ConsumerNode, ...]
    node_files: tuple[PhysicalNodeFile, ...] = ()


@dataclass(frozen=True, slots=True)
class LoadedProductProofs:
    declarations: BoundDeclarations
    physical: tuple[PhysicalResolution, ...]

    def counts(self) -> dict[str, int]:
        return dict(Counter('owner_open' if r.owner is None else r.status for r in self.declarations.records))

    def carrier_counts(self) -> dict[str, int]:
        counts = Counter()
        for record in self.declarations.records:
            origin = dict(record.provenance)
            name = origin['carrier']
            if name in ('TRANSPORT_DIFFERENCES', 'REGISTER_COMPLETENESS'):
                name = 'TRANSPORT_DIFFERENCES+REGISTER_COMPLETENESS'
            counts[origin['source'] + '::' + name] += 1
        return dict(counts)


def load_product_proofs(binding: CandidateBinding, *, catalog) -> LoadedProductProofs:
    """Validate every association, including retained policy/disputed/open rows.

    Collection is not role admission or execution. Open owners remain unresolved.
    """
    try:
        declarations = read_declarations(binding, SOURCES, decode_product_sources)
    except ContractError:
        raise
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError) as error:
        raise ContractError('PRODUCT_PROOF_INVALID_DATA: ' + str(error)) from error
    _check_catalog_binding(binding, catalog)
    known = {b.owner for b in catalog.owner_boundaries} | {f.owner for f in catalog.families}
    worlds = {w.world for w in binding.worlds}
    files = set()
    for record in declarations.records:
        if (record.world not in {ROOT_WORLD, *WORLD_ROOTS} or record.world not in worlds
                or (record.owner is not None and record.owner not in known)):
            _fail('OWNER_WORLD_UNKNOWN', record.proof_id)
        for selector in record.evidence_associations[0].selectors:
            file = selector.partition('::')[0]
            if file.endswith('.js') and '::' in selector:
                _fail('NODE_FILE_INVALID', selector)
            if (world_of_selector(file) or ROOT_WORLD) != record.world:
                _fail('EVIDENCE_WORLD_MISMATCH', record.proof_id + '/' + selector)
            files.add(file)
    # Pre-collection checkpoint: only node-file reads run until collection, which
    # takes this state as its `before` instead of hashing again.
    verified = _check_binding(binding, tuple(files) + SOURCES)
    node_files = {file: _validate_node_file(binding.root, file) for file in files if file.endswith('.js')}
    collected = consumer_nodes.collect_consumers(binding.root, binding.canonical_python,
                                                files - node_files.keys(), verified_source=verified)
    resolved = []
    for record in declarations.records:
        found = {}
        physical_files = []
        for selector in record.evidence_associations[0].selectors:
            if selector in node_files:
                physical_files.append(node_files[selector])
                continue
            matching = [n for n in collected[selector.partition('::')[0]] if selector_matches_nodeid(selector, n.nodeid)]
            if not matching:
                _fail('EVIDENCE_EMPTY', record.proof_id + '/' + selector)
            found.update((n.nodeid, n) for n in matching)
        resolved.append(PhysicalResolution(record.proof_id, tuple(sorted(found.values())), tuple(physical_files)))
    # Collection's end check just matched the bound identity with only in-memory work since.
    _check_binding(binding, SOURCES + tuple(files), source_checked=True)
    return LoadedProductProofs(declarations, tuple(resolved))


def resolve_product_proofs(loaded: LoadedProductProofs, obligations: tuple[ProofObligation, ...], **policy):
    """Admit only explicit policy over an unambiguous whole evidence group.

    Reviewed B-1/B-2 records carry no independent leg mappings. Neither ordering,
    selector spelling nor advisory roles may manufacture that distinction.
    """
    records = {r.proof_id: r for r in loaded.declarations.records}
    for required in obligations:
        record = records.get(required.proof_id)
        if record is None:
            _fail('PROPERTY_MISSING', required.proof_id)
        if record.owner is None:
            _fail('OWNER_OPEN', required.proof_id)
        if record.status != 'active':
            _fail('NOT_ACTIVE', required.proof_id + '/' + record.status)
        if record.admission_blockers:
            _fail('DECLARATION_REVIEW_REQUIRED', required.proof_id + '/' + '; '.join(record.admission_blockers))
        if len(required.legs) != 1 or required.legs[0].key != 'evidence' or required.legs[0].independent_of:
            _fail('INDEPENDENT_LEGS_UNRESOLVED', required.proof_id + ' requires ' +
                  ', '.join(leg.key + '/' + leg.role.value for leg in required.legs) +
                  '; product carries only an unlabelled evidence group')
    return resolve_semantic_evidence(loaded.declarations, obligations, **policy)
