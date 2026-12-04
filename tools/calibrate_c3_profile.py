#!/usr/bin/env python3
"""Repeat physical calibration, then independently check emitted BS macros."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import sys
from c3_profile import Profile, bootstrap_components, compile_raw, key, management, state

ROOT = Path(__file__).resolve().parents[1]


def read(p):
    return json.loads(p.read_text())


def write(p, value):
    p.write_text(json.dumps(value, indent=2, allow_nan=False)+'\n')


def quantile(values, q):
    values = sorted(values); pos = (len(values)-1)*q
    lo = int(pos); hi = min(lo+1, len(values)-1)
    if lo == hi:
        return values[lo]
    return values[lo]*(hi-pos)+values[hi]*(pos-lo)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--rounds', type=int, default=3)
    parser.add_argument('--hardware', default='Apple M3 Pro')
    args = parser.parse_args(); base = args.output.resolve(); base.mkdir(parents=True, exist_ok=True)
    if args.rounds < 3:
        parser.error('at least three independent calibration rounds are required')
    if any(base.glob('round-*')) or (base/'profile.json').exists():
        raise ValueError('fresh calibration output directory required')
    common = [sys.executable, ROOT/'tools/run_c3_profile.py', '--hardware', args.hardware,
              '--log-n', '15', '--rotations', '--canonical-bootstrap', '--full-slots']
    rounds = []
    for i in range(args.rounds):
        directory = base/f'round-{i+1}'
        print('START calibration round', i+1, flush=True)
        subprocess.run(list(map(str, [*common, '--output', directory, '--samples', '31',
                                     '--bootstrap-samples', '15', '--warmup', '3',
                                     '--measurement-seed', str(20261103+i)])), check=True)
        rounds.append(read(directory/'profile.raw.json'))
        print('DONE calibration round', i+1, flush=True)
    raw = copy.deepcopy(rounds[0]); grouped = {}
    context = {k: v for k, v in raw['context'].items() if k != 'setup_seconds'}
    for index, document in enumerate(rounds):
        assert {k: v for k, v in document['context'].items() if k != 'setup_seconds'} == context
        assert document['policy']['status'] == 'complete'
        keys = set()
        for cell in document['cells']:
            if cell['status'] != 'measured':
                raise RuntimeError('calibration contains unsupported/failed physical cell: '+str(cell))
            k = key(cell['operation'], cell['inputs'], cell['output']); keys.add(k)
            grouped.setdefault(k, []).append(cell)
        if index:
            assert keys == set(grouped), 'rounds must cover identical physical cells'
    raw['cells'] = []; uncertainty = []
    for k, group in grouped.items():
        assert len(group) == args.rounds
        cell = copy.deepcopy(group[0]); samples = [x for g in group for x in g['samples_ns']]
        cell['samples_ns'] = samples
        cell['max_abs_error'] = max(g['max_abs_error'] for g in group)
        cell['max_scale_bin_error_bits'] = max(g['max_scale_bin_error_bits'] for g in group)
        raw['cells'].append(cell)
        median = statistics.median(samples); medians = [statistics.median(g['samples_ns']) for g in group]
        uncertainty.append({'operation': cell['operation'], 'inputs': cell['inputs'], 'output': cell['output'],
                            'sample_count': len(samples), 'median_ns': median,
                            'p05_ns': quantile(samples, .05), 'p95_ns': quantile(samples, .95),
                            'mad_ns': statistics.median(abs(x-median) for x in samples),
                            'round_median_ns': medians,
                            'max_relative_round_median_deviation': max(abs(x-median)/median for x in medians)})
    raw['context']['setup_seconds'] = sum(r['context']['setup_seconds'] for r in rounds)
    raw['policy'] = {'status': 'complete', 'rounds': args.rounds, 'ordinary_samples_per_round': 31,
                     'bootstrap_samples_per_round': 15, 'warmups_per_round': 3,
                     'order': 'independent deterministic shuffled order per round',
                     'pooling': 'pooled sample median; round medians and distribution retained',
                     'bootstrap_semantics': 'primitive canonical full BS measured; executable BS costs compose explicit preparation/full/drop primitives'}
    write(base/'profile.raw.json', raw)
    provenance = read(base/'round-1/run-provenance.json')
    provenance['source_scope'] = 'Canonical emitted bootstrap semantics; all16384 slots checked; independent repeated physical calibration; no independent relinearization placement'
    profile = compile_raw(raw, provenance)
    write(base/'profile.json', profile); p = Profile(profile)
    write(base/'uncertainty.json', uncertainty)
    matrix = []
    for src in p.states:
        for level in (1, 2, 3):
            dst = (level, 1, 1)
            if src[1] > src[0]:
                matrix.append({'input': src, 'output': dst, 'status': 'unsupported',
                               'diagnostic': 'cannot normalize to L1/S1 before bootstrap'})
                continue
            parts = bootstrap_components(src, dst)
            cost, _ = management(p, src, (level, 0, 0), vertex=True)
            matrix.append({'input': src, 'output': dst, 'status': 'composed_from_measured_primitives',
                           'cost_ticks': cost, 'components': [dict(operation=op, inputs=[s], output=t,
                                                                 cost_ticks=p.lookup(op, [s], t)) for op, s, t in parts]})
    write(base/'bootstrap-matrix.json', {'profile_sha256': p.sha256, 'tick_ns': p.tick_ns, 'rows': matrix})
    print('START held-out emitted bootstrap macro validation', flush=True)
    held = base/'held-out-bootstrap'
    subprocess.run(list(map(str, [*common, '--output', held, '--validate-bootstrap', '--samples', '3',
                                 '--bootstrap-samples', '3', '--warmup', '1', '--measurement-seed', '991103'])), check=True)
    validation = []
    for cell in read(held/'profile.raw.json')['cells']:
        if cell['status'] != 'measured':
            raise RuntimeError('held-out macro correctness failed: '+str(cell))
        src, dst = state(cell['inputs'][0]), state(cell['output'])
        predicted, _ = management(p, src, (dst[0], 0, 0), vertex=True)
        observed = statistics.median(cell['samples_ns'])
        validation.append({'input': src, 'output': dst, 'predicted_ns': predicted*p.tick_ns,
                           'observed_median_ns': observed,
                           'relative_error': abs(predicted*p.tick_ns-observed)/observed,
                           'max_abs_error': cell['max_abs_error']})
    bootstrap_spread = next(x for x in uncertainty if x['operation'] == 'bootstrap')['max_relative_round_median_deviation']
    accepted = max(x['relative_error'] for x in validation) <= .10 and bootstrap_spread <= .10
    quality = {'status': 'passed' if accepted else 'requires_remeasurement',
               'profile_sha256': p.sha256, 'physical_measured_cells': len(p.document['cells']),
               'slots_checked': p.document['context']['slots_checked'], 'rounds': args.rounds,
               'bootstrap_round_median_max_relative_deviation': bootstrap_spread,
               'held_out_macro_max_relative_error': max(x['relative_error'] for x in validation),
               'held_out_macro_mean_relative_error': statistics.mean(x['relative_error'] for x in validation),
               'acceptance': 'all primitive/macro correctness checks; BS round medians within10%; held-out macro prediction errors each<=10%',
               'limits': 'kernel-sum latency model, not a claim of exact wall time or full-network numerical correctness',
               'validation_rows': validation}
    write(base/'quality.json', quality)
    if not accepted:
        raise RuntimeError('calibration quality gate failed; preserve observations and remeasure before comparisons')
    write(base/'ready.json', {'profile_sha256': p.sha256, 'quality': 'passed'})
    print('CALIBRATION READY', p.sha256, flush=True)


if __name__ == '__main__':
    main()
