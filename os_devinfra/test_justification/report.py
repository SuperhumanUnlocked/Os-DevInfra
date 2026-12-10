"""Observation-only JSON/Markdown reporter; run with Python -B -m this module."""
from __future__ import annotations

import argparse
import ast
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time

from . import baseline, eligibility, history, lines, observe, suspicion

SCHEMA = 'devinfra-test-justification-v1'
ROOT = Path(__file__).resolve().parents[2]
LINE_KEYS = ('total', 'code', 'comment_only', 'docstring_only', 'blank',
             'inline_comment', 'ast_docstring_lines')
ADAPTED_FROM = {
    'component': 'BL-163 Epoptis Test Justification Reporter',
    'revision': 'cb2ab0c8c5bc69b7f18c73b1781b914d0626a583',
    'lines.py': '0f58024026de8abf3b6fe9e1f7016254ba1b475ad437c57569ae192b85431273',
    'suspicion.py': 'aed0e0e8ddbcb4472763b01e7ebea82158654395bb1502c14ce7274dc403bd97',
}


def fact(tag, value, unknown=None, **extra):
    if value is None and not unknown:
        raise ValueError('UNKNOWN requires a reason')
    return dict(provenance=tag, value=value, **({'unknown': unknown} if value is None else {}), **extra)


def total(facts):
    known = sum(f['value'] for f in facts if f['value'] is not None)
    unknown = sum(f['value'] is None for f in facts)
    return fact('DERIVED', None if unknown else known,
                'one or more inputs UNKNOWN' if unknown else None,
                known_subtotal=known, unknown_inputs=unknown)


def reporter_identity():
    return {p.name: observe.digest(p.read_bytes()) for p in sorted(Path(__file__).parent.glob('*.py'))}


def build(source: observe.Snapshot, collection: dict) -> dict:
    rows, scans = [], {}
    tests = {p for p in source.tracked if observe.category(p) == 'SELF_TEST'}
    implementation = {p for p in source.tracked if p.endswith('.py')
                      and observe.category(p) in ('ENGINE', 'OTHER_CODE')}
    nodes = collection['nodes']
    cases = Counter(n.partition('::')[0] for n in nodes or ())
    for path in source.tracked:
        category = observe.category(path)
        raw = source.content.get(path)
        reason = source.unavailable.get(path)
        measured, problem = lines.metrics(raw, path) if raw is not None else (None, reason)
        is_test = category == 'SELF_TEST'
        scan = None
        physical_functions = None
        if is_test:
            if not path.endswith('.py'):
                scan = suspicion.ModuleScan(unknown='AST test heuristics support Python only')
            elif raw is None:
                scan = suspicion.ModuleScan(unknown=reason)
            else:
                try:
                    physical_functions = sum(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                        and n.name.startswith('test') for n in ast.walk(ast.parse(raw.decode('utf-8-sig'))))
                    scan = suspicion.scan(path, raw, implementation, tests)
                except (SyntaxError, UnicodeError, RecursionError, ValueError) as error:
                    scan = suspicion.ModuleScan(unknown='AST scan unavailable: '+type(error).__name__)
            scans[path] = scan
        metrics = {k: fact('OBSERVED', measured.get(k) if measured else None,
                          problem or 'metric unavailable') for k in LINE_KEYS}
        row = dict(path=path, classification=fact('DERIVED', category, rule='path-taxonomy-v1'),
            sha256=fact('OBSERVED', observe.digest(raw) if raw is not None else None, reason),
            lines=metrics,
            epoptis_compatibility_lines=fact('OBSERVED', measured.get('epoptis_compatibility') if measured else None,
                problem or 'compatibility count applies only to parseable Python'),
            physical_test_functions=fact('DERIVED', physical_functions,
                scan.unknown if scan is not None else 'outside Python source-test module universe'),
            analyzed_test_functions=fact('DERIVED', len(scan.functions) if scan is not None and not scan.unknown else None,
                scan.unknown if scan is not None else 'outside Python source-test module universe'),
            collected_cases=fact('OBSERVED', cases.get(path, 0) if nodes is not None and is_test and path.endswith('.py') else None,
                collection['unknown'] or 'outside tracked Python collection scope'),
            timing_seconds=fact('OBSERVED', None, 'execution archive integration deferred; no test execution measured'),
            disposition=fact('DISPOSITION', None, 'reserved for human review; suspicions authorize no removal'))
        rows.append(row)
    cross = suspicion.cross_module(scans)
    for row in rows:
        scan = scans.get(row['path'])
        row['suspicions'] = fact('DERIVED', None if scan is None or scan.unknown else {
            'never_fail': [dict(function=f.name, line=f.line, reasons=f.never_fail)
                           for f in scan.functions if f.never_fail],
            'duplicates': cross.duplicates.get(row['path'], []),
            'example_series': cross.series.get(row['path'], []),
        }, scan.unknown if scan is not None else 'outside Python source-test module universe')

    def summary(group):
        selected = [r for r in group if r['classification']['value'] == 'SELF_TEST']
        return dict(files=fact('OBSERVED', len(group)),
            lines={k: total([r['lines'][k] for r in group]) for k in LINE_KEYS},
            physical_test_functions=total([r['physical_test_functions'] for r in selected]),
            collected_cases=(total([r['collected_cases'] for r in selected]) if nodes is not None
                             else fact('OBSERVED', None, collection['unknown'])),
            suspicious_modules=total([fact('DERIVED', int(any(r['suspicions']['value'].values()))
                if r['suspicions']['value'] is not None else None,
                r['suspicions'].get('unknown')) for r in selected]),
            timing_seconds=fact('OBSERVED', None, 'execution timing not observed'))
    return dict(rows=rows, system=summary([r for r in rows if r['classification']['value'] != 'EXCLUDED']),
        python=summary([r for r in rows if r['path'].endswith('.py') and r['classification']['value'] != 'EXCLUDED']),
        categories={c: summary([r for r in rows if r['classification']['value'] == c])
                    for c in sorted({r['classification']['value'] for r in rows})})


def generate(root: Path, *, collect=False, python: Path | None = None, collect_timeout=90.0,
             ap2_census: Path | None = None, current_eligibility=False) -> dict:
    start = time.perf_counter()
    reporter_before = reporter_identity()
    source = observe.snapshot(root)
    interpreter = python or source.root/('.venv/Scripts/python.exe' if os.name == 'nt' else '.venv/bin/python')
    collection = (observe.collect(source, interpreter, collect_timeout) if collect else
        dict(nodes=None, argv=None, exit_code=None, seconds=None, interpreter=str(interpreter),
             unknown='collection not requested'))
    body = build(source, collection)
    after = observe.snapshot(source.root)
    if source.state != after.state or reporter_before != reporter_identity():
        raise observe.ObservationError('source/reporter identity changed during observation; no output authorized')
    state = source.state
    result = dict(schema=SCHEMA, generated_at=datetime.now(timezone.utc).isoformat(timespec='seconds'),
        observation_only=True, execution_authority='none',
        provenance=dict(OBSERVED='read source bytes or actual collection', DERIVED='static computation, not a verdict',
                        DECLARED='external baseline/reference', DISPOSITION='human-only decision'),
        source=dict(root=str(source.root), head=state['head'], branch=state['branch'],
                    fingerprint=state['fingerprint'], index_sha256=state['index_sha256'],
                    dirty_entries=len(state['porcelain'].splitlines()), worktree_unchanged=True,
                    tracked_files=len(source.tracked), untracked_excluded_from_inventory=state['untracked']),
        reporter=dict(files=reporter_before, adapted_from=ADAPTED_FROM,
                      interpreter=sys.executable, python_version=sys.version),
        inputs=dict(collection=collection, timing=fact('OBSERVED', None, 'history/archive ingestion deferred')),
        baseline=dict(frozen=fact('DECLARED', dict(eligible_self_test_loc=20165, nodes=2282),
                                 source='BL-176 AP-2 frozen whole-portfolio baseline'),
                      comparable=fact('DERIVED', None, 'eligibility/universe/counting-rule reconciliation required; no savings inferred')),
        classification=dict(rule='path-taxonomy-v1',
            meaning='source taxonomy only; not gate evidence audience, Family ownership or test necessity',
            local_helpers='module-local fixture/helper code remains in its source-test file; separate harness files counted separately',
            exclusions=sorted(observe.EXCLUDED_PARTS),
            excluded_files=sorted(observe.EXCLUDED_FILES),
            functions='all AST definitions named test* in Python source-test modules, including nested definitions; not parametrized cases',
            suspicion_scope='proven direct module/class function scan; analyzed_test_functions records its narrower coverage',
            lines='total=code+comment_only+docstring_only+blank for parseable Python; inline comments and AST docstring spans overlap',
            compatibility='Epoptis lexical code/comment/blank rule retained separately; standalone strings may differ from AST docstrings'),
        run=dict(duration_seconds=round(time.perf_counter()-start, 6)), **body)
    result['eligibility'] = (eligibility.resolve(source, collection, eligibility.load(source, collection))
        if current_eligibility and collection['nodes'] is not None else
        dict(unknown=(collection['unknown'] if current_eligibility else 'current catalog eligibility not requested')))
    result['historical'] = dict(ap2=(baseline.reconcile(source.root, ap2_census, result) if ap2_census else
        dict(unknown='AP-2 census not supplied; frozen denominator is DECLARED, not an observed snapshot')))
    if result['eligibility'].get('status') == 'verified' and ap2_census:
        result['baseline']['comparable'] = fact('DERIVED', True,
            quantities=['eligible_code','eligible_nodes'],
            meaning='AP-2 eligibility quantities reconciled; ownership expansion is not savings; runtime remains UNKNOWN')
    if source.state != observe.snapshot(source.root).state or reporter_before != reporter_identity():
        raise observe.ObservationError('source/reporter changed during reconciliation')
    return result


def display(item):
    return str(item['value']) if item['value'] is not None else 'UNKNOWN'


def render_markdown(report):
    def cell(value):
        return str(value).replace('|', '\\|').replace('\n', ' ')
    text = ['# DevInfra Test Justification — observations', '',
        f"Source: `{report['source']['head']}`; fingerprint `{report['source']['fingerprint']}`.",
        f"Generated UTC: {report['generated_at']}. Source unchanged: {report['source']['worktree_unchanged']}.",
        'Tracked files only. Untracked additions are listed in JSON, not silently counted.',
        'Suspicions are static pointers, never verdicts or permission to remove tests.',
        'Frozen BL-176 baseline: 20,165 eligible SELF-TEST LOC / 2,282 nodes. Eligibility comparison requires current catalog binding; no savings inferred.', '',
        '## Summary', '',
        '| Scope | Files | Test functions | Collected cases | Code | Comments | Docstrings | Blank |',
        '|---|---:|---:|---:|---:|---:|---:|---:|']
    groups = {'Repository (non-excluded)': report['system'], 'Python (non-excluded)': report['python'], **report['categories']}
    for name, group in groups.items():
        values = [name, display(group['files']), display(group['physical_test_functions']), display(group['collected_cases'])]
        values += [display(group['lines'][k]) for k in ('code','comment_only','docstring_only','blank')]
        text.append('| '+' | '.join(map(cell, values))+' |')
    text += ['', 'Inline-comment and AST-docstring-span counts are supplementary and not additive.',
        'For UNKNOWN totals JSON retains explicit known subtotals and unknown-input counts.', '', '## Modules / source files', '',
        '| Path | Class | Functions | Cases | Code | Comment | Doc | Blank | Suspicions (never-fail / duplicate / series) |',
        '|---|---|---:|---:|---:|---:|---:|---:|---|']
    for row in report['rows']:
        findings = row['suspicions']['value']
        brief = (' / '.join(str(len(findings[k])) for k in ('never_fail','duplicates','example_series'))
                 if findings is not None else 'UNKNOWN / not scanned')
        values = [row['path'],row['classification']['value'],display(row['physical_test_functions']),display(row['collected_cases'])]
        values += [display(row['lines'][k]) for k in ('code','comment_only','docstring_only','blank')]
        text.append('| '+' | '.join(map(cell, [*values, brief]))+' |')
    text += ['', '## Suspicion pointers', '']
    for row in report['rows']:
        findings = row['suspicions']['value']
        if findings and any(findings.values()):
            text.append('- `'+cell(row['path'])+'`: '+cell(json.dumps(findings, ensure_ascii=False)))
    unknowns = Counter()
    def walk(value):
        if isinstance(value, dict):
            if value.get('value', 1) is None:
                unknowns[value['unknown']] += 1
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)
    walk(report)
    text += ['', '## Historical comparison — diagnostic only', '']
    current = report.get('eligibility', {})
    if current.get('status') == 'verified':
        counts = current['totals']
        text += [f"Current catalog: `{current['catalog_digest']}`.",
                 f"Eligible code: {counts['eligible_code']}; eligible nodes: {counts['eligible_nodes']}; protected nodes: {counts['protected_nodes']}.",
                 f"Protected function code: {counts['protected_function_code']}; reserved shared code: {counts['reserved_shared_code']}.",
                 f"Unowned but unprotected cases included by AP-2 rule: {len(current['unowned_unprotected_nodes'])}."]
    else:
        text.append('Current eligibility: UNKNOWN — '+cell(current.get('unknown','not supplied')))
    historical = report.get('historical', {})
    ap2 = historical.get('ap2', {'unknown': 'baseline reconciliation not requested'})
    text.append('AP-2: '+cell(ap2.get('unknown', ap2.get('provenance'))))
    if 'comparisons' in ap2:
        text += [f"Frozen source: `{ap2['source']}`; counting rule: `{ap2['rule']}`.",
                 'Current eligibility uses verified current declarations when supplied; historical selectors never authorize current ownership.']
    archive = historical.get('archive', {'unknown': 'no persisted observation yet'})
    previous = archive.get('previous_distinct', archive)
    if 'snapshot' in archive:
        text.append('Immutable snapshot: `'+cell(archive['snapshot'])+'`. Repeated identity: '+str(archive['repeated_identity'])+'.')
    if 'unknown' in previous:
        text.append('Previous distinct source: UNKNOWN — '+cell(previous['unknown']))
    for label, comparisons in [('AP-2', ap2.get('comparisons', {})), ('Previous distinct', previous.get('metrics', {}))]:
        if not comparisons:
            continue
        text += ['', '| Comparison | Metric | Before | After | Absolute | Percent | Limitation |',
                 '|---|---|---:|---:|---:|---:|---|']
        for key, item in comparisons.items():
            values = [label, key]+[item[k] if item[k] is not None else 'UNKNOWN' for k in ('before','after','absolute','percent')]
            text.append('| '+' | '.join(map(cell, values+[item.get('unknown', item.get('percent_unknown','source-volume observation; not savings'))]))+' |')
    text += ['', '## UNKNOWN / limitations', '']
    text += [f'- {cell(reason)} ({count} facts).' for reason,count in sorted(unknowns.items())]
    return '\n'.join(text)+'\n'


def check_output(root: Path, output: Path):
    target = output.resolve()
    if target.is_relative_to(root.resolve()):
        raise observe.ObservationError('output must be outside observed repository')
    for parent in (target, *target.parents):
        if any((parent/p).exists() for p in ('.git', 'release.json', '.gepetto-export.json')):
            raise observe.ObservationError('output must not lie in a repository, release or export')


def write_atomic(path: Path, content: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=path.name+'.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as stream:
            stream.write(content)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo-root', type=Path, default=ROOT)
    parser.add_argument('--reports-dir', type=Path)
    parser.add_argument('--collect', action='store_true', help='opt in to pytest collection; never execute test bodies')
    parser.add_argument('--python', type=Path, help='collection interpreter, default repository .venv')
    parser.add_argument('--collect-timeout', type=float, default=90)
    parser.add_argument('--ap2-census', type=Path, help='read-only AP-2 census to replay against pinned Git objects')
    parser.add_argument('--current-eligibility', action='store_true', help='read the observed DevInfra catalog; requires complete collection in this interpreter')
    parser.add_argument('--print-md', action='store_true')
    args = parser.parse_args(argv)
    output = args.reports_dir or Path(tempfile.gettempdir())/'devinfra-test-justification'/hashlib.sha256(str(args.repo_root.resolve()).encode()).hexdigest()[:12]
    try:
        check_output(args.repo_root, output)
        report = generate(args.repo_root, collect=args.collect, python=args.python,
                          collect_timeout=args.collect_timeout, ap2_census=args.ap2_census,
                          current_eligibility=args.current_eligibility)
        report['historical']['archive'] = history.record(output, report)
        markdown = render_markdown(report)
        write_atomic(output/'latest.json', json.dumps(report, indent=2, ensure_ascii=False)+'\n')
        write_atomic(output/'latest.md', markdown)
    except (observe.ObservationError, OSError, UnicodeError) as error:
        print('OBSERVATION_REFUSED: '+str(error), file=sys.stderr)
        return 2
    if args.print_md:
        print(markdown)
    print(str(output/'latest.json'))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
