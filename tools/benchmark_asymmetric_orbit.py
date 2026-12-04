#!/usr/bin/env python3
"""Bounded original Orbit runs with structural and ideal-arithmetic checks."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--folder', type=Path, default=ROOT / 'results/asymmetric-2026-10-31')
    parser.add_argument('--seconds', type=float, default=180)
    parser.add_argument('--no-compress', action='store_true')
    parser.add_argument('--cases', nargs='+')
    args = parser.parse_args()
    folder = args.folder.resolve()
    tag = 'orbit-nocompress' if args.no_compress else 'orbit'
    rows = []
    for source in json.loads((folder / 'shared/imports.json').read_text())['rows']:
        name = source['name']
        if args.cases and name not in args.cases:
            continue
        report = folder / f'{tag}-{name}.json'
        command = [str(ROOT / '.venv-baselines/bin/python'), str(ROOT / 'integration/baselines/run_orbit.py'),
            str(folder / f'shared/{name}.mlir'), str(folder / f'{tag}-{name}.mlir'),
            str(folder / 'shared/management-profile.json'), str(report),
            '--source-json', str(folder / f'shared/{name}.json')]
        if args.no_compress:
            command.append('--no-compress')
        started = time.perf_counter()
        report.unlink(missing_ok=True)
        log = folder / f'{tag}-{name}.log'
        row = {'name': name, 'command': command, 'process_time_limit': args.seconds}
        try:
            with log.open('w') as stream:
                result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT,
                    timeout=args.seconds, cwd=ROOT / 'third_party/orbit',
                    env={**os.environ, 'MPLCONFIGDIR': '/tmp/farkfhe-matplotlib'})
            row['exit_code'] = result.returncode
            row['status'] = 'completed' if result.returncode == 0 else 'process_failed'
        except subprocess.TimeoutExpired:
            row['status'] = 'process_timeout'
        row['process_seconds'] = time.perf_counter() - started
        if report.exists():
            data = json.loads(report.read_text())
            if row['status'] == 'completed':
                row.update(data)
            else:
                row['structure'] = data.get('structure')
        text = log.read_text()
        if row.get('structure'):
            (folder / f'{tag}-{name}-structure.json').write_text(json.dumps(
                {'status': 'analyzed', 'structure': row['structure']}, indent=2) + '\n')
        if 'Model too large for size-limited license' in text:
            row['failure_kind'] = 'gurobi_license_size_limit'
        row['observed_qbp_nodes'] = [int(s) for s in re.findall(r'Basic, DAG size: (\d+) nodes', text)]
        rows.append(row)
        (folder / f'{tag}-comparison.json').write_text(json.dumps({'rows': rows}, indent=2) + '\n')
        print(name, row['status'], row.get('failure_kind'), row.get('management_cost'),
              row.get('ideal_arithmetic_check'), round(row['process_seconds'], 2), flush=True)


if __name__ == '__main__':
    main()
