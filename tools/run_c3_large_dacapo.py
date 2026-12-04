#!/usr/bin/env python3
"""Bounded offline original artifact planners, run after all native timing phases."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT/'results/c3-large-2026-11-03'
IMAGE = 'sha256:0b5852611640e81e0509e5decb2b12114a17b4923e6a6bf2dcedd19b918643ec'


def main():
    global BASE
    p = argparse.ArgumentParser(); p.add_argument('--wait', action='store_true')
    p.add_argument('--budget', type=int, default=60)
    p.add_argument('--cases', nargs='+')
    p.add_argument('--tag', default='')
    p.add_argument('--dacapo-only', action='store_true')
    p.add_argument('--base', type=Path, default=BASE)
    p.add_argument('--profile', type=Path)
    a = p.parse_args()
    BASE = a.base.resolve()
    if a.wait:
        until = time.monotonic()+7200
        while not (BASE/'orbit-completed.json').exists():
            if time.monotonic()>until:
                raise RuntimeError('Orbit phase incomplete')
            time.sleep(2)
    out = BASE/('external'+('-'+a.tag if a.tag else '')); out.mkdir(exist_ok=True)
    cases = json.loads((BASE/'shared/manifest.json').read_text())['rows']
    cases = [c for c in cases if not a.cases or c['name'] in a.cases]
    methods = ['dacapo'] if a.dacapo_only else ['dacapo', 'eva-fixed', 'elasm-fixed']
    for case in cases:
        for method in methods:
            for suffix in ('exit', 'mlir', 'log', 'validated.json'):
                (out/f"{case['name']}.{method}.{suffix}").unlink(missing_ok=True)
    names = ' '.join(c['name'] for c in cases)
    script = '''#!/bin/bash
set -u
for name in CASE_NAMES; do
 for method in METHOD_NAMES; do
  input="/inputs/$name.mlir"
  budget=DACAPO_BUDGET
  if [ "$method" = dacapo ]; then
   pipeline='builtin.module(func.func(remove-bootstrap,bypass-detection{waterline=45 threshold=0.5},candidate-selection{waterline=45 output_val=10},dacapo-planner{waterline=45 output_val=10},bootstrapping-placement,proactive-rescaling{waterline=45 output_val=10},early-modswitch),canonicalize,cse)'
  elif [ "$method" = eva-fixed ]; then
   input="/inputs/$name.fixed-bootstrap.mlir"
   budget=20
   pipeline='builtin.module(func.func(waterline-rescaling{waterline=45 output_val=10},early-modswitch),canonicalize,cse)'
  else
   input="/inputs/$name.fixed-bootstrap.mlir"
   budget=20
   pipeline='builtin.module(func.func(elasm-explorer{waterline=45 output_val=10 parallel=1 num_iter=32 beta=70 gamma=50},schedule-scale-management,snr-rescaling{waterline=45 output_val=10},upscale-bubbling,early-modswitch),canonicalize,cse)'
  fi
  TIMEFORMAT='FARKFHE_PROCESS_SECONDS %R'
  { time timeout "$budget" /opt/dacapo-build/bin/hecate-opt "$input" --ckks-config=/inputs/planner-profile.json "--pass-pipeline=$pipeline" --mlir-print-op-generic --mlir-timing -o "/out/$name.$method.mlir"; } >"/out/$name.$method.log" 2>&1
  code=$?
  echo "$code" >"/out/$name.$method.exit"
  echo "$name $method exit=$code"
 done
done
'''.replace('CASE_NAMES', names).replace('METHOD_NAMES', ' '.join(methods)).replace('DACAPO_BUDGET', str(a.budget))
    path = out/'run-reported-planners.sh'; path.write_text(script)
    command = ['docker', 'run', '--rm', '--pull', 'never', '--network', 'none', '--cpus', '1', '--memory', '8g',
               '--read-only', '--tmpfs', '/tmp:rw,size=256m',
               '--mount', f'type=bind,src={BASE}/shared,dst=/inputs,readonly',
               '--mount', f'type=bind,src={out},dst=/out', '--entrypoint', '/bin/bash', IMAGE, '/out/run-reported-planners.sh']
    start = time.perf_counter()
    with (out/'docker-process.log').open('w') as log:
        process = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT,
                                 timeout=300+len(cases)*(a.budget+(0 if a.dacapo_only else 40)))
    rows = []
    for case in cases:
        name = case['name']
        for method in methods:
            row = {'case': name, 'method': method, 'budget_seconds': a.budget if method == 'dacapo' else 20,
                   'scope': 'Original DaCapo planner' if method == 'dacapo' else 'Artifact scale-management pass with common rescale-greedy bootstrap positions fixed; not an automatic bootstrap baseline',
                   'timing_scope': 'Compiler process inside one-CPU offline Docker VM; container startup excluded'}
            exitfile = out/f'{name}.{method}.exit'
            if not exitfile.exists():
                row.update(status='container_failed', docker_exit_code=process.returncode); rows.append(row); continue
            row['exit_code'] = int(exitfile.read_text())
            log = (out/f'{name}.{method}.log').read_text()
            measured = re.findall(r'FARKFHE_PROCESS_SECONDS ([\d.]+)', log)
            row['process_seconds'] = float(measured[-1]) if measured else None
            if row['exit_code'] == 0:
                checked = out/f'{name}.{method}.validated.json'; verify_start = time.perf_counter()
                command = [ROOT/'.venv-baselines/bin/python', ROOT/'tools/evaluate_c3_earth.py', out/f'{name}.{method}.mlir',
                           '--planner-profile', BASE/'shared/planner-profile.json', '--profile', a.profile or BASE/'profile-n15-v2/profile.json', '--output', checked]
                r = subprocess.run(list(map(str, command)), capture_output=True, text=True, timeout=300,
                                   env={**os.environ, 'MPLCONFIGDIR': '/tmp/farkfhe-matplotlib'})
                row['verification_seconds'] = time.perf_counter()-verify_start
                if r.returncode == 0:
                    value = json.loads(checked.read_text()); row.update(value)
                    row.update(status='validated_plan', common_c3_ticks=row.pop('total_ticks'))
                else:
                    row.update(status='no_verified_plan', diagnostic=r.stderr[-2000:])
            else:
                row['status'] = 'time_limit_no_plan' if row['exit_code'] == 124 else 'compiler_failed'
            rows.append(row)
            (out/'dacapo-report.json').write_text(json.dumps({'rows': rows}, indent=2)+'\n')
            print(name, method, row['status'], row.get('common_c3_ticks'), flush=True)
    (out/'dacapo-report.json').write_text(json.dumps({'rows': rows, 'docker_phase_seconds': time.perf_counter()-start,
                                                     'immutable_image': IMAGE}, indent=2)+'\n')
    (BASE/('reported-methods-completed'+('-'+a.tag if a.tag else '')+'.json')).write_text(json.dumps({'completed': True})+'\n')


if __name__ == '__main__':
    main()
