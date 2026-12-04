#!/usr/bin/env python3
"""Matched controlled DAGs for heterogeneous-lag nonlinear recurrences.

closed: each round consumes only the preceding round's output.
braided: lanes consume outputs at lags 1, 2, 4, 8, crossing round boundaries.
Both have exactly the same operations, lane depths and rotation offsets.
These are synthetic numerical kernels, not imported application benchmarks.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'integration/baselines'))
from heir_to_earth import earth, c2_instance
from import_heir_workloads import graph_statistics


def recurrence(rounds, braided):
    if rounds < 1:
        raise ValueError('positive round count required')
    nodes = [{'op': 'input', 'operands': []}]
    history = [0]
    def emit(op, operands, **kwargs):
        nodes.append({'op': op, 'operands': operands, **kwargs})
        return len(nodes) - 1
    for step in range(1, rounds + 1):
        terms = []
        for depth, lag, offset in zip((1, 2, 3, 4), (1, 2, 4, 8), (1, 3, 5, 7)):
            source = history[max(0, step - (lag if braided else 1))]
            value = emit('rotate', [source], offset=offset)
            for _ in range(depth):
                value = emit('mul', [value, value])
            terms.append(value)
        left = emit('add', terms[:2])
        right = emit('add', terms[2:])
        history.append(emit('add', [left, right]))
    kind = 'braided' if braided else 'closed'
    return {'schema': 'farkfhe.external-input.v1', 'function': f'{kind}{rounds}',
            'nodes': nodes, 'outputs': [history[-1]],
            'kind': 'synthetic_controlled_nonlinear_recurrence',
            'description': 'sum of four rotated predecessor powers 2,4,8,16; closed lags all 1, braided lags 1,2,4,8.',
            'configuration': {'rounds': rounds, 'depths': [1, 2, 3, 4],
                'lags': [1, 2, 4, 8] if braided else [1, 1, 1, 1], 'rotations': [1, 3, 5, 7]}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'results/asymmetric-2026-10-31')
    parser.add_argument('--rounds', nargs='+', type=int, default=[3, 8, 24])
    args = parser.parse_args()
    shared = args.output / 'shared'
    shared.mkdir(parents=True, exist_ok=True)
    rows = []
    for rounds in args.rounds:
        for braided in (False, True):
            doc = recurrence(rounds, braided)
            name = doc['function']
            canonical = json.dumps(doc, sort_keys=True, separators=(',', ':'))
            doc['source_sha256'] = hashlib.sha256(canonical.encode()).hexdigest()
            instance = c2_instance(doc)
            for suffix, text in [('json', json.dumps(doc, indent=2) + '\n'),
                                 ('mlir', earth(doc)), ('c2.json', json.dumps(instance, indent=2) + '\n')]:
                (shared / f'{name}.{suffix}').write_text(text)
            row = {'name': name, 'status': 'imported', 'kind': doc['kind'],
                'configuration': doc['configuration'], 'source_sha256': doc['source_sha256'], 'import_seconds': 0,
                'graph': graph_statistics([{**n, 'origin_op': 'synthetic_recurrence'} for n in instance['nodes']])}
            rows.append(row)
            print(name, row['graph']['nodes'], row['graph']['use_edges'], row['graph']['topological_live_frontier_peak'])
    (shared / 'imports.json').write_text(json.dumps({'rows': rows, 'scope': 'Matched synthetic controlled kernels; no imported application or CKKS precision claim.'}, indent=2) + '\n')
    profile = ROOT / 'results/baselines-2026-10-31/shared/management-profile.json'
    (shared / 'management-profile.json').write_bytes(profile.read_bytes())


if __name__ == '__main__':
    main()
