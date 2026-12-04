#!/usr/bin/env python3
"""Independent fixed-price local search with two explicit seed price policies.

The auxiliary prices affect initialization only. Bootstrap targets are raised
to the actual catalog maximum and outgoing drops compensate exactly, preserving
all downstream edge states. Every seed and result is checked in the real model.
"""
import json
from pathlib import Path
import subprocess
import sys
import time
import argparse

import c2_reference as c2
import c2_domains as domains
from benchmark_workloads import native

ROOT = Path(__file__).resolve().parents[1]


def raise_targets(instance, schedule):
    lifted = {'vertices': [list(a) for a in schedule['vertices']],
              'edges': [list(a) for a in schedule['edges']]}
    target = max(level for level, _ in instance.targets)
    drops = [0] * len(lifted['vertices'])
    for i, action in enumerate(lifted['vertices']):
        if action[0] < 0:
            continue
        old = action[0]
        if old > target:
            raise ValueError('auxiliary target exceeds actual catalog maximum')
        action[0] = target
        drops[i] = target - old
    for edge, (producer, _, _) in enumerate(instance.edges):
        lifted['edges'][edge][1] += drops[producer]
    return lifted


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--folder', type=Path, default=ROOT / 'results/baselines-2026-10-31')
    parser.add_argument('--fresh-seeds', action='store_true')
    parser.add_argument('--total-seconds', type=float, default=30)
    parser.add_argument('--cases', nargs='+')
    args = parser.parse_args()
    folder = args.folder.resolve()
    output = folder / 'portfolio'
    output.mkdir(exist_ok=True)
    engine = c2.Engine(ROOT / 'build-release/farkfhe-c2')
    baseline = json.loads((folder / ('shared/imports.json' if args.fresh_seeds else 'farkfhe/report.json')).read_text())
    rows = []
    for row in baseline['rows']:
        name = row['name']
        if args.cases and name not in args.cases:
            continue
        path = folder / f'shared/{name}.c2.json'
        doc = json.loads(path.read_text())
        instance = c2.Instance.from_dict(doc)
        if args.fresh_seeds:
            base_seed = native(engine, instance, ['optimize', 'chain', 1000, 8, 5000000])
            row = {**row, 'seed': base_seed, 'seed_seconds': base_seed['wall_seconds']}
        auxiliary = {**doc, 'bootstrap_targets': [{'level': 1, 'cost': 1000}, {'level': 2, 'cost': 1200}, {'level': 3, 'cost': 1500}]}
        aux_instance = c2.Instance.from_dict(auxiliary)
        started = time.perf_counter()
        aux = native(engine, aux_instance, ['optimize', 'chain', 1000, 8, 5000000])
        lifted = raise_targets(instance, aux['schedule'])
        checked = engine.evaluate(instance, lifted)
        if not checked['feasible']:
            raise ValueError('target-normalized auxiliary seed failed native evaluation')
        aux_seconds = time.perf_counter() - started
        seed = min([row['seed'], {**checked, 'schedule': lifted}], key=lambda r: r['cost']['total_cost'])
        seedfile = output / f'{name}.seed.json'
        seedfile.write_text(json.dumps(seed['schedule'], indent=2) + '\n')
        result = {'name': name, 'seed_cost': seed['cost']['total_cost'],
                  'instance_sha256': instance.digest(), 'engine_sha256': engine.sha256,
                  'seed_seconds': row['seed_seconds'] + aux_seconds,
                  'seeds': {'base_cost': row['seed']['cost']['total_cost'],
                            'auxiliary_repriced_cost': checked['cost']['total_cost'],
                            'base_seconds': row['seed_seconds'], 'auxiliary_seconds': aux_seconds},
                  'auxiliary_prices': auxiliary['bootstrap_targets'], 'heuristics': {}}
        rows.append(result)
        print(name, 'seed', result['seed_cost'], flush=True)
        for mode in ['candidate', 'window', 'hybrid']:
            report = output / f'{name}.{mode}.json'
            command = [sys.executable, str(ROOT / 'tools/solve_c2_domains.py'), str(path),
                '--engine', engine.path, '--initial-schedule', str(seedfile), '--selection', mode,
                '--local-seconds', '1', '--total-seconds', str(args.total_seconds), '--passes', '10', '--output', str(report)]
            with (output / f'{name}.{mode}.log').open('w') as log:
                subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=90, check=True)
            local = json.loads(report.read_text())
            validation = engine.evaluate(instance, local['schedule'])
            if not validation['feasible'] or validation['cost'] != local['final']['cost']:
                raise ValueError('portfolio local validation failed')
            result['heuristics'][mode] = {'cost': validation['cost'], 'wall_seconds': local['wall_seconds'],
                'statistics': domains.search_statistics(local), 'report': str(report), 'command': command}
            print(name, mode, validation['cost']['total_cost'], local['wall_seconds'], flush=True)
            (output / 'report.json').write_text(json.dumps({'rows': rows, 'scope': 'New independent local run from two price-policy seeds. Actual fixed-price objective always used for selection and local ILP.'}, indent=2) + '\n')


if __name__ == '__main__':
    main()
