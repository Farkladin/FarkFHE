#!/usr/bin/env python3
"""Bounded upstream Orbit runs on the exact shared Earth input files."""
import json
from pathlib import Path
import re
import subprocess
import time
import os
import argparse

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / 'results/baselines-2026-10-31'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--no-compress', action='store_true')
    parser.add_argument('--cases', nargs='+', default=['conv1d', 'conv2d', 'sigmoid', 'relu', 'mnist', 'batchnorm'])
    args = parser.parse_args()
    tag = 'orbit-nocompress' if args.no_compress else 'orbit'
    rows = []
    for name in args.cases:
        report = FOLDER / f'{tag}-{name}.json'
        command = [str(ROOT / '.venv-baselines/bin/python'), str(ROOT / 'integration/baselines/run_orbit.py'),
                   str(FOLDER / f'shared/{name}.mlir'), str(FOLDER / f'{tag}-{name}.mlir'),
                   str(FOLDER / 'shared/management-profile.json'), str(report)]
        if args.no_compress:
            command.append('--no-compress')
        started = time.perf_counter()
        row = {'name': name, 'command': command, 'process_time_limit': 180}
        log = FOLDER / f'{tag}-{name}.log'
        try:
            with log.open('w') as output:
                result = subprocess.run(command, cwd=ROOT / 'third_party/orbit',
                    env={**os.environ, 'MPLCONFIGDIR': '/tmp/farkfhe-matplotlib'},
                    stdout=output, stderr=subprocess.STDOUT, timeout=180)
            row.update(json.loads(report.read_text()) if result.returncode == 0 else
                       {'status': 'process_failed', 'exit_code': result.returncode})
        except subprocess.TimeoutExpired:
            row['status'] = 'process_timeout'
        row['process_seconds'] = time.perf_counter() - started
        contents = log.read_text()
        if 'upstream_timestamps' not in row:
            row['upstream_timestamps'] = {key: float(value) for key, value in re.findall(r"'([^']+)': ([0-9.]+) sec", contents)}
        rows.append(row)
        (FOLDER / f'{tag}-comparison.json').write_text(json.dumps({'rows': rows}, indent=2) + '\n')
        print(name, row['status'], row.get('management_cost'), round(row['process_seconds'], 3), flush=True)


if __name__ == '__main__':
    main()
