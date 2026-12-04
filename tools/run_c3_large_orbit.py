#!/usr/bin/env python3
"""Original Orbit outer algorithm with HiGHS, followed by common empirical scoring."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time
from compare_orbit_domain import clear_orbit_outputs, timed_process
from c3_profile import Profile
from c3_external_score import score_plan

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT/'results/c3-large-2026-11-03'


def main():
    global BASE
    p = argparse.ArgumentParser(); p.add_argument('--wait', action='store_true')
    p.add_argument('--budget', type=int, default=60)
    p.add_argument('--cases', nargs='+')
    p.add_argument('--tag', default='')
    p.add_argument('--base', type=Path, default=BASE)
    p.add_argument('--profile', type=Path)
    p.add_argument('--guard-desquash', action='store_true')
    a = p.parse_args()
    BASE = a.base.resolve()
    if a.wait:
        until = time.monotonic()+5400
        while not (BASE/'locals-final.json').exists():
            if time.monotonic()>until:
                raise RuntimeError('local campaign incomplete')
            time.sleep(2)
    out = BASE/('external'+('-'+a.tag if a.tag else '')); out.mkdir(exist_ok=True)
    profile = Profile.load(a.profile or BASE/'profile-n15-v2/profile.json'); rows = []
    for case in json.loads((BASE/'shared/manifest.json').read_text())['rows']:
        name = case['name']; output = out/f'{name}.orbit.json'; earth = out/f'{name}.orbit.mlir'
        if a.cases and name not in a.cases:
            continue
        checkpoint = output.with_suffix('.solves.json')
        clear_orbit_outputs(output, earth)
        validated = out/f'{name}.orbit.validated.json'
        validated.unlink(missing_ok=True)
        command = [ROOT/'.venv-baselines/bin/python', ROOT/'integration/baselines/run_orbit.py',
                   BASE/'shared'/f'{name}.mlir', earth, BASE/'shared/planner-profile.json', output,
                   '--solver', 'highs', '--threads', '1', '--ilp-seconds', str(a.budget), '--deadline', str(time.monotonic()+a.budget)]
        if a.guard_desquash:
            command.append('--guard-desquash')
        print('START', name, 'Orbit', flush=True)
        row = {'case': name, 'method': 'Orbit-HiGHS', 'budget_seconds': a.budget, 'command': list(map(str, command))}
        row.update(timed_process(command, out/f'{name}.orbit.log', a.budget+30))
        try:
            answer = json.loads(output.read_text()) if output.exists() else {}
            row.update(structure=answer.get('structure'), emission=answer.get('emission'),
                       optimizer_seconds=answer.get('optimizer_seconds'), solver_records=answer.get('solver_records', []),
                       native_projected_cost=answer.get('estimated_total_cost'), diagnostic=answer.get('diagnostic'))
            if not row['solver_records'] and checkpoint.exists():
                row['solver_records'] = json.loads(checkpoint.read_text()).get('solver_records', [])
            if answer.get('status') == 'completed' and answer.get('plan'):
                started = time.perf_counter()
                scored = score_plan(profile, answer['plan'], answer['output_ids'])
                if earth.exists():
                    subprocess.run([ROOT/'.venv-baselines/bin/python', ROOT/'tools/evaluate_c3_earth.py',
                                    earth, '--planner-profile', BASE/'shared/planner-profile.json',
                                    '--profile', a.profile or BASE/'profile-n15-v2/profile.json',
                                    '--output', validated], check=True, capture_output=True, text=True, timeout=300)
                    emitted = json.loads(validated.read_text())
                    if emitted['total_ticks'] != scored['total_ticks']:
                        raise ValueError('emitted Earth cost differs from decoded Orbit plan')
                row.update(scored)
                row['common_c3_ticks'] = row.pop('total_ticks')
                row.update(status='validated_plan' if earth.exists() else 'validated_in_memory_only',
                           foreign_state_check=True, verification_seconds=time.perf_counter()-started)
            else:
                row['status'] = 'no_whole_plan'
        except Exception as error:
            row.update(status='no_common_cost', common_cost_diagnostic=str(error))
        rows.append(row); (out/'orbit-report.json').write_text(json.dumps({'rows': rows}, indent=2)+'\n')
        print('DONE', name, row['status'], row.get('common_c3_ticks'), flush=True)
    (BASE/('orbit-completed'+('-'+a.tag if a.tag else '')+'.json')).write_text(json.dumps({'completed': True})+'\n')


if __name__ == '__main__':
    main()
