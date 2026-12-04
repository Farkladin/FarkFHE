#!/usr/bin/env python3
"""Parse native DaCapo exit/timing records and check every emitted Earth plan."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--prefix', default='dacapo')
    parser.add_argument('--folder', type=Path, default=ROOT / 'results/baselines-2026-10-31')
    parser.add_argument('--check-arithmetic', action='store_true')
    parser.add_argument('--profile', default='management-profile.json')
    parser.add_argument('--cases', nargs='+', default=['conv1d', 'conv2d', 'sigmoid', 'relu', 'mnist', 'batchnorm'])
    args = parser.parse_args()
    folder = args.folder.resolve()
    rows = []
    for name in args.cases:
        tag = f'{args.prefix}-{name}'
        log = (folder / f'{tag}.log').read_text()
        code = int((folder / f'{tag}.exit').read_text())
        seconds = float(re.search(r'FARKFHE_PROCESS_SECONDS ([0-9.]+)', log)[1])
        row = {'name': name, 'exit_code': code, 'process_seconds': seconds,
               'status': 'upstream_crash' if code in (134, 139) else 'process_failed'}
        if code == 0:
            output = folder / f'{tag}.json'
            command = [str(ROOT / '.venv-baselines/bin/python'), str(ROOT / 'integration/baselines/evaluate_earth.py'),
                       str(folder / f'{tag}.mlir'), str(folder / 'shared' / args.profile), str(output)]
            if args.check_arithmetic:
                command += ['--source-json', str(folder / f'shared/{name}.json')]
            result = subprocess.run(command, capture_output=True, text=True, timeout=60,
                env={**os.environ, 'MPLCONFIGDIR': '/tmp/farkfhe-matplotlib'})
            row['validation_command'] = command
            if result.returncode:
                row.update(status='state_validation_failed', diagnostic=result.stderr)
            else:
                row.update(json.loads(output.read_text()))
        rows.append(row)
        print(name, row['status'], row.get('management_cost'))
    (folder / f'{args.prefix}-comparison.json').write_text(json.dumps({'rows': rows}, indent=2) + '\n')


if __name__ == '__main__':
    main()
