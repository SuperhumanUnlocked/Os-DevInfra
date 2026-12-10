"""Replay declared AP-2 ownership against immutable bytes, without loading a catalog."""
from __future__ import annotations

import ast
from collections import Counter
import hashlib
import io
import json
from pathlib import Path
import re
import tarfile
import tokenize

from . import history, lines, observe

AP2 = '4940b937b52a5c0ab03bb6353df9668024317429'
RULE = 'ap2-token-rows-minus-whole-ast-docstring-rows-v1'


def matches(selector, node):
    return node == selector or any(node.startswith(selector+s) for s in ('::', '/', '['))


def measure(raw, path):
    """Exact historical rule, intentionally separate from reporter line partition."""
    text = raw.decode('utf-8-sig')
    tree = ast.parse(text)
    docs, code = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if (node.body and isinstance(node.body[0], ast.Expr)
                    and isinstance(node.body[0].value, ast.Constant)
                    and isinstance(node.body[0].value.value, str)):
                first = node.body[0]
                docs.update(range(first.lineno, first.end_lineno+1))
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        if token.type not in {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE,
                tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER, tokenize.ENCODING}:
            code.update(set(range(token.start[0], token.end[0]+1))-docs)
    functions = {}
    def visit(body, prefix=''):
        for node in body:
            if isinstance(node, ast.ClassDef):
                visit(node.body, prefix+node.name+'::')
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith('test_'):
                start = min([node.lineno]+[d.lineno for d in node.decorator_list])
                functions[path+'::'+prefix+node.name] = len(code & set(range(start, node.end_lineno+1)))
    visit(tree.body)
    return dict(code=len(code), functions=functions)


def kind(path):
    # The frozen AP-2 revision predates the BL-205 rename: its quality package is
    # `gepetto_devinfra/quality/`, the current one `os_devinfra/quality/`.
    if path.startswith(('os_devinfra/quality/', 'gepetto_devinfra/quality/')):
        return 'quality-implementation'
    if path.startswith('tests/'):
        return 'test-module' if Path(path).name.startswith('test_') else 'harness'
    return 'other-implementation'


def replay(census, content):
    """Validate every recorded byte/count and protected ownership before admitting totals.

    Collection and ownership remain DECLARED historical evidence: no historical
    process is rerun, and the census is not current catalog authority.
    """
    files = census['files']
    if len({f['path'] for f in files}) != len(files) or {f['path'] for f in files} != set(content):
        raise observe.ObservationError('baseline file inventory is incomplete or duplicated')
    nodes = census['nodes']
    names = [n['node'] for n in nodes]
    if len(set(names)) != len(names) or census['collection']['returncode'] != 0:
        raise observe.ObservationError('baseline collection is duplicate or unsuccessful')
    declarations = [d for d in census['declarations'] if d['world'] == 'devinfra']
    protected = {}
    for node in nodes:
        owners = sorted({d['family_id'] for d in declarations
            if any(matches(s, node['node']) for s in d['product_selectors'])})
        if owners != sorted(node['product_owners']) or node['eligible'] != (not owners):
            raise observe.ObservationError('baseline protected eligibility contradiction')
        if owners:
            protected.setdefault(node['node'].split('::')[0], set()).add(node['node'].split('[', 1)[0])
    sums = Counter()
    measurements = {}
    for file in files:
        path = file['path']; raw = content[path]
        blob = hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()
        if observe.digest(raw) != file['sha256'] or blob != file['blob'] or kind(path) != file['kind']:
            raise observe.ObservationError('baseline source/hash/class mismatch: '+path)
        measured = measure(raw, path)
        if measured['code'] != file['code_lines']:
            raise observe.ObservationError('baseline code accounting mismatch: '+path)
        measurements[path] = measured
        if file['kind'] == 'harness':
            sums['harness_code'] += measured['code']
        elif file['kind'] == 'test-module':
            keys = protected.get(path, set())
            ns = [n for n in nodes if n['node'].split('::')[0] == path]
            # Pytest also collects imported classes. Their cases are recorded
            # historical collection, not extra physical definitions in this file.
            measured['nonlocal_collected_nodes'] = [n['node'] for n in ns
                if n['node'].split('[', 1)[0] not in measured['functions']]
            if not keys <= measured['functions'].keys():
                raise observe.ObservationError('protected evidence missing from baseline source')
            eligible = (sum(v for k,v in measured['functions'].items() if k not in keys)
                        if keys else measured['code'])
            if (eligible != file['eligible_code_lines'] or len(ns) != file['nodes']
                    or sum(n['eligible'] for n in ns) != file['eligible_nodes']):
                raise observe.ObservationError('baseline eligible count mismatch: '+path)
            sums['test_code'] += measured['code']
            sums['eligible_code'] += eligible
            sums['functions'] += len(measured['functions'])
            sums['protected_function_code'] += sum(measured['functions'][k] for k in keys)
            sums['reserved_shared_code'] += measured['code']-eligible-sum(measured['functions'][k] for k in keys)
        else:
            sums['quality_implementation_code'] += measured['code']
    if any(n['node'].split('::')[0] not in measurements for n in nodes):
        raise observe.ObservationError('baseline node outside source inventory')
    sums.update(nodes=len(nodes), eligible_nodes=sum(n['eligible'] for n in nodes),
                protected_nodes=sum(bool(n['product_owners']) for n in nodes))
    return dict(sums), measurements


def reconcile(root, census_path, report):
    raw = census_path.read_bytes()
    try:
        census = json.loads(raw)
        revision = census['base']
        if revision != AP2 or not re.fullmatch('[0-9a-f]{40}', revision):
            raise observe.ObservationError('not the frozen AP-2 source identity')
        if observe.git(root, 'rev-parse', revision+'^{commit}').decode().strip() != revision:
            raise observe.ObservationError('baseline is not the exact committed revision')
        archive = observe.git(root, 'archive', '--format=tar', revision, '--', 'tests', 'gepetto_devinfra/quality')
        content = {}
        with tarfile.open(fileobj=io.BytesIO(archive)) as stream:
            for member in stream:
                if member.name.endswith('.py'):
                    if not member.isfile():
                        raise observe.ObservationError('nonregular historical source')
                    content[member.name] = stream.extractfile(member).read()
        old, old_measured = replay(census, content)
        expected = dict(eligible_code=20165, eligible_nodes=2282, nodes=2391,
                        protected_nodes=109, test_code=23338, harness_code=2033)
        if any(old[k] != v for k,v in expected.items()):
            raise observe.ObservationError('frozen AP-2 totals contradict replay')
        current, details, current_test_code = Counter(), [], {}
        unavailable, unknown_files = set(), []
        for row in report['rows']:
            path = row['path']
            if not path.endswith('.py'):
                continue
            k = kind(path)
            try:
                if row['sha256']['value'] is None:
                    raise ValueError('observed source unavailable; do not follow links or missing files')
                current_raw = (root/path).read_bytes()
                if observe.digest(current_raw) != row['sha256']['value']:
                    raise observe.ObservationError('current source changed during reconciliation: '+path)
                value = measure(current_raw, path)
            except (OSError, SyntaxError, UnicodeError, ValueError, tokenize.TokenError) as error:
                if isinstance(error, OSError) and row['sha256']['value'] is not None:
                    raise observe.ObservationError('current source became unreadable: '+path) from error
                field = {'test-module':'test_code', 'harness':'harness_code',
                         'quality-implementation':'quality_implementation_code'}.get(k, 'other_implementation_code')
                unavailable.add(field)
                if k == 'test-module':
                    unavailable.add('functions')
                unknown_files.append(dict(path=path, unknown=type(error).__name__))
                continue
            if k == 'test-module':
                current['test_code'] += value['code']
                current['functions'] += len(value['functions'])
                current_test_code[path] = value['code']
            elif k == 'harness':
                current['harness_code'] += value['code']
            elif k == 'quality-implementation':
                current['quality_implementation_code'] += value['code']
            else:
                current['other_implementation_code'] += value['code']
            reporter_code = row['lines']['code']['value']
            if reporter_code != value['code']:
                details.append(dict(path=path, ap2_rule=value['code'], reporter_rule=reporter_code))
        collection = report['inputs']['collection']
        for field in unavailable:
            current[field] = None
        current['nodes'] = len(collection['nodes']) if collection['nodes'] is not None else None
        eligibility = report.get('eligibility', {})
        eligible = dict(eligible_code=None, eligible_nodes=None, protected_nodes=None)
        if eligibility.get('status') == 'verified':
            measured_totals = eligibility['totals']
            if (measured_totals['test_code'] != current['test_code'] or measured_totals['nodes'] != current['nodes']
                    or eligibility['rule'] != RULE
                    or eligibility['source_fingerprint'] != report['source']['fingerprint']):
                raise observe.ObservationError('ownership and AP-2 measurement universes contradict')
            eligible = {k:measured_totals[k] for k in eligible}
        # Reconcile file additions/deletions separately; they are not renamed-test savings.
        now_paths = {r['path'] for r in report['rows'] if kind(r['path']) == 'test-module' and r['path'].endswith('.py')}
        old_paths = {f['path'] for f in census['files'] if f['kind'] == 'test-module'}
        old_test_code = {p: old_measured[p]['code'] for p in old_paths}
        unknown = 'current protected/shared evidence ownership not supplied; historical selectors cannot authorize current eligibility'
        if census_path.read_bytes() != raw:
            raise observe.ObservationError('historical census changed during replay')
        return dict(source=revision, provenance='DECLARED census; Git bytes and arithmetic independently replayed',
            census=dict(path=str(census_path.resolve()), sha256=observe.digest(raw)), rule=RULE,
            source_bytes_fingerprint=history.identity({p:observe.digest(v) for p,v in content.items()}),
            original_reporter_fingerprint=dict(value=None, unknown='AP-2 predates this reporter; original snapshot unavailable'),
            frozen=old, current=dict(current, **eligible),
            comparisons={**{k: history.change(old[k], current.get(k)) for k in
                            ('test_code', 'harness_code', 'functions', 'nodes', 'quality_implementation_code')},
                         'eligible_code': history.change(old['eligible_code'], eligible['eligible_code'], reason=unknown),
                         'eligible_nodes': history.change(old['eligible_nodes'], eligible['eligible_nodes'], reason=unknown)},
            accounting=dict(protected_function_code=old['protected_function_code'],
                reserved_shared_code=old['reserved_shared_code'],
                historical_nonlocal_collected_nodes=[n for m in old_measured.values()
                    for n in m.get('nonlocal_collected_nodes', [])],
                source_volume_bridge=dict(
                    retained_file_delta=(sum(current_test_code[p]-old_test_code[p] for p in now_paths & old_paths)
                                         if not unavailable else None),
                    added_file_code=(sum(current_test_code[p] for p in now_paths-old_paths) if not unavailable else None),
                    removed_file_code=-sum(old_test_code[p] for p in old_paths-now_paths)),
                unknown_current_files=unknown_files,
                historical_reporter_rule_test_code=sum(lines.metrics(content[p],p)[0]['code'] for p in old_paths),
                rule_differences=details, added_test_files=sorted(now_paths-old_paths),
                removed_test_files=sorted(old_paths-now_paths)),
            eligibility_bridge=(dict(source_code_delta=current['test_code']-old['test_code'],
                historical_protected_shared_released=old['protected_function_code']+old['reserved_shared_code'],
                current_protected_shared_reserved=-(measured_totals['protected_function_code']+measured_totals['reserved_shared_code']),
                source_node_delta=current['nodes']-old['nodes'],
                historical_protected_nodes_released=old['protected_nodes'],
                current_protected_nodes_reserved=-measured_totals['protected_nodes'])
                if eligibility.get('status') == 'verified' else dict(unknown=unknown)),
            limitations=([unknown] if eligible['eligible_code'] is None else [])+['node counts/ownership are recorded historical evidence, not a new historical collection',
                'all-test and harness deltas describe source volume only; additions, transfers, renames and exclusions are not savings',
                'current physical functions replay AP-2 direct class/module test_ traversal; reporter test* AST count may differ',
                'whole-portfolio runtime UNKNOWN; no archive ingestion'])
    except (KeyError, TypeError, ValueError, SyntaxError, UnicodeError, tokenize.TokenError) as error:
        raise observe.ObservationError('invalid AP-2 census/replay: '+str(error)) from error
