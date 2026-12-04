#!/usr/bin/env python3
"""Structural audit only of shipped Orbit inputs; no ILP or runtime claim."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]


def main():
    folder = ROOT / 'results/asymmetric-2026-10-31/upstream-structure'
    folder.mkdir(parents=True, exist_ok=True)
    rows = []
    for name, slots in [('CompPartSiLU64k', 64), ('ResNetReLU16k', 16), ('SqueezeNetReLU16k', 16)]:
        source = ROOT / f'third_party/orbit/mlirs_input/{name}.mlir'
        profile = json.loads((ROOT / f'third_party/orbit/cost_models/profiled_LATTIGONEW_CPU{slots}k_3_16.json').read_text())
        # The supplied JSON uses polynomialDegree; Params reads poly_deg.
        # Supply both keys explicitly for the source's correct slot capacity.
        profile['poly_deg'] = profile['polynomialDegree']
        profile_path = folder / f'{name}.profile.json'
        profile_path.write_text(json.dumps(profile, indent=2) + '\n')
        report = folder / f'{name}.json'
        command = [str(ROOT / '.venv-baselines/bin/python'), str(ROOT / 'integration/baselines/run_orbit.py'),
            str(source), str(folder / f'{name}.unused.mlir'), str(profile_path), str(report), '--analyze-only']
        started = time.perf_counter()
        row = {'name': name, 'command': command, 'source_sha256': hashlib.sha256(source.read_bytes()).hexdigest(), 'time_limit': 120}
        try:
            with (folder / f'{name}.log').open('w') as log:
                result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=120,
                    env={**os.environ, 'MPLCONFIGDIR': '/tmp/farkfhe-matplotlib'})
            row.update(json.loads(report.read_text()) if result.returncode == 0 else {'status': 'analysis_failed', 'exit_code': result.returncode})
        except subprocess.TimeoutExpired:
            row['status'] = 'analysis_timeout'
        row['analysis_seconds'] = time.perf_counter() - started
        rows.append(row)
        (folder / 'report.json').write_text(json.dumps({'rows': rows, 'scope': 'Structure only on shipped source inputs; no solver or encrypted-runtime execution.'}, indent=2) + '\n')
        print(name, row['status'], row.get('structure'), flush=True)


if __name__ == '__main__':
    main()
