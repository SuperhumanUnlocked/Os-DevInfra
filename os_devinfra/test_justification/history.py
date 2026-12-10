"""Content-checked immutable diagnostics; source changes are not savings verdicts."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re

from . import observe


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')


def identity(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def change(before, after, compatible=True, reason=None):
    """Zero is real data; missing/incompatible measurements never become zero."""
    result = dict(before=before, after=after, absolute=None, percent=None)
    if not compatible or before is None or after is None:
        result['unknown'] = reason or 'measurement missing or incompatible'
    else:
        result['absolute'] = after-before
        if before:
            result['percent'] = round(100*(after-before)/before, 6)
        else:
            result['percent_unknown'] = 'zero denominator'
    return result


def observation(report):
    """Definitions include executable methodology, not only a human rule label."""
    if (report['schema'] != 'devinfra-test-justification-v1' or report['observation_only'] is not True
            or report['execution_authority'] != 'none' or report['source']['worktree_unchanged'] is not True
            or not re.fullmatch('[0-9a-f]{40}', report['source']['head'])
            or not all(re.fullmatch('[0-9a-f]{64}', report['source'][k]) for k in ('fingerprint', 'index_sha256'))):
        raise observe.ObservationError('not a source-identified diagnostic observation')
    source = {k: report['source'][k] for k in ('root', 'head', 'fingerprint', 'index_sha256')}
    definitions = dict(classification=report['classification'], reporter=report['reporter']['files'],
        interpreter=report['reporter']['interpreter'], python_version=report['reporter']['python_version'],
        collection_world={k: report['inputs']['collection'].get(k)
                          for k in ('interpreter', 'interpreter_version')})
    ap2 = report.get('historical', {}).get('ap2', {})
    definitions['baseline_binding'] = {k:ap2.get(k) for k in ('source', 'census', 'rule', 'source_bytes_fingerprint')}
    eligibility = report.get('eligibility', {})
    definitions['eligibility_binding'] = {k:eligibility.get(k) for k in ('rule', 'catalog_digest', 'engine_files', 'interpreter_sha256')}
    metrics = {}
    for name, group in {'repository': report['system'], **report['categories']}.items():
        metrics[name+'.files'] = group['files']['value']
        metrics[name+'.code'] = group['lines']['code']['value']
        metrics[name+'.functions'] = group['physical_test_functions']['value']
        metrics[name+'.cases'] = group['collected_cases']['value']
    for key in ('eligible_code', 'eligible_nodes', 'protected_function_code', 'reserved_shared_code', 'protected_nodes'):
        metrics['eligibility.'+key] = eligibility.get('totals', {}).get(key)
    return dict(source=source, definitions=definitions, metrics=metrics,
                provenance=dict(source='OBSERVED', metrics='OBSERVED/DERIVED', authority='none'),
                report=report)


def compare(previous, current):
    same = previous['source'] == current['source']
    compatible = previous['definitions'] == current['definitions']
    return dict(previous_source=previous['source'], current_source=current['source'],
        identical_source=same, compatible_methodology=compatible,
        interpretation='observations only; relocation/reclassification/exclusion is not savings',
        metrics={key: change(previous['metrics'].get(key), current['metrics'].get(key), compatible,
                            'reporter definitions or executable methodology differ')
                 for key in sorted(previous['metrics'].keys() | current['metrics'].keys())})


def consistent(payload):
    """Older immutable snapshots may lack newly introduced optional metrics."""
    computed = observation(payload['report'])
    return (payload['source'] == computed['source'] and payload['provenance'] == computed['provenance']
        and {'classification','reporter','interpreter','python_version','collection_world','baseline_binding'} <= payload['definitions'].keys()
        and all(computed['definitions'].get(k) == v for k,v in payload['definitions'].items())
        and all(k in computed['metrics'] and computed['metrics'][k] == v for k,v in payload['metrics'].items()))


def record(directory: Path, report: dict):
    """First observation per source/method/collection identity is retained, never replaced.

    Latest outputs can be regenerated; snapshots are create-only and hash-checked.
    A repeated source is never selected as its own previous distinct source.
    """
    current = observation(report)
    key = identity(dict(source=current['source'], definitions=current['definitions'],
                        collection=report['inputs']['collection']['nodes'] is not None))
    archive = directory/'snapshots'
    if archive.is_symlink() or not archive.resolve().is_relative_to(directory.resolve()):
        raise observe.ObservationError('snapshot directory escapes diagnostic output')
    archive.mkdir(parents=True, exist_ok=True)
    stored = []
    for path in sorted(archive.glob('*.json')):
        if path.is_symlink():
            raise observe.ObservationError('snapshot symlink refused')
        try:
            item = json.loads(path.read_text(encoding='utf-8'))
            payload = item['observation']
            expected = identity(dict(source=payload['source'], definitions=payload['definitions'],
                collection=payload['report']['inputs']['collection']['nodes'] is not None))
            if (item['schema'] != 'devinfra-diagnostic-snapshot-v1' or path.stem != expected
                    or identity(payload) != item['sha256'] or item['key'] != expected
                    or not consistent(payload)
                    or datetime.fromisoformat(item['created_at']).tzinfo is None):
                raise ValueError('identity/content mismatch')
            stored.append(item)
        except (ValueError, KeyError, TypeError, observe.ObservationError) as error:
            raise observe.ObservationError('invalid immutable snapshot: '+path.name) from error
    previous = [s for s in stored if s['observation']['source']['root'] == current['source']['root']
                and s['observation']['source'] != current['source']]
    previous.sort(key=lambda s: (s['created_at'], s['key']))
    existing = next((s for s in stored if s['key'] == key), None)
    if existing and (existing['observation']['metrics'] != current['metrics']
            or existing['observation']['report']['inputs']['collection']['nodes'] != report['inputs']['collection']['nodes']):
        raise observe.ObservationError('same source/method produced contradictory metrics')
    if not existing:
        item = dict(schema='devinfra-diagnostic-snapshot-v1', key=key,
                    created_at=datetime.now(timezone.utc).isoformat(),
                    sha256=identity(current), observation=current)
        # Exclusive creation needs no hard-link privilege. An interrupted write
        # is detected/refused by the content check, never treated as a baseline.
        with (archive/(key+'.json')).open('xb') as stream:
            stream.write(canonical(item)+b'\n')
            stream.flush()
            os.fsync(stream.fileno())
    return dict(snapshot=str(archive/(key+'.json')), repeated_identity=existing is not None,
        previous_distinct=(compare(previous[-1]['observation'], current) if previous else
                           dict(unknown='no previous distinct source observation')))
