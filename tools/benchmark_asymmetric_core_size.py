#!/usr/bin/env python3
"""Explicit larger-core ablation, with its own budgets and identical chain seed."""
import json
from pathlib import Path
import subprocess
import sys

import c2_reference as c2
import c2_domains as local
from benchmark_workloads import native

ROOT = Path(__file__).resolve().parents[1]


def main():
    folder = ROOT / 'results/asymmetric-2026-10-31'
    output = folder / 'core32'
    output.mkdir(exist_ok=True)
    engine = c2.Engine(ROOT / 'build-release/farkfhe-c2')
    rows = []
    for name in ['closed8', 'braided8', 'closed24', 'braided24']:
        path = folder / f'shared/{name}.c2.json'
        instance = c2.Instance.from_dict(json.loads(path.read_text()))
        seed = native(engine, instance, ['optimize', 'chain', 1000, 8, 5000000])
        seedfile = output / f'{name}.seed.json'
        seedfile.write_text(json.dumps(seed['schedule'], indent=2) + '\n')
        report = output / f'{name}.candidate.json'
        command = [sys.executable, str(ROOT / 'tools/solve_c2_domains.py'), str(path),
            '--engine', engine.path, '--initial-schedule', str(seedfile), '--selection', 'candidate',
            '--domain-nodes', '32', '--local-seconds', '3', '--total-seconds', '30',
            '--passes', '10', '--output', str(report)]
        with (output / f'{name}.log').open('w') as log:
            subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=100, check=True)
        answer = json.loads(report.read_text())
        checked = engine.evaluate(instance, answer['schedule'])
        if not checked['feasible'] or checked['cost'] != answer['final']['cost']:
            raise ValueError('larger-core result failed validation')
        row = {'name': name, 'seed_cost': seed['cost']['total_cost'], 'seed_seconds': seed['wall_seconds'],
            'instance_sha256': instance.digest(), 'engine_sha256': engine.sha256,
            'seedfile': str(seedfile), 'command': command, 'report': str(report),
            'cost': checked['cost'], 'wall_seconds': answer['wall_seconds'],
            'statistics': local.search_statistics(answer),
            'budgets': {'core_nodes': 32, 'local_seconds': 3, 'total_seconds': 30, 'passes': 10}}
        rows.append(row)
        (output / 'report.json').write_text(json.dumps({'rows': rows, 'scope': 'Larger-core ablation, different work budget; not an equal-time comparison.'}, indent=2) + '\n')
        print(name, seed['cost']['total_cost'], '->', checked['cost']['total_cost'], answer['wall_seconds'], row['statistics']['local_calls'], flush=True)


if __name__ == '__main__':
    main()
