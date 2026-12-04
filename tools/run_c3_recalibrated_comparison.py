#!/usr/bin/env python3
"""Use only accepted new calibration; give every original planner 600 seconds."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
from c3_profile import Profile

ROOT = Path(__file__).resolve().parents[1]
CALIBRATION = ROOT/'results/c3-recalibrated-2026-11-03'
BASE = ROOT/'results/c3-recalibrated-comparison-2026-11-03'
ORIGINAL = ROOT/'results/c3-large-2026-11-03/shared'


def read(path):
    return json.loads(path.read_text())


def run(command, log):
    print('START', ' '.join(map(str, command)), flush=True)
    with log.open('w') as output:
        result = subprocess.run(list(map(str, command)), stdout=output, stderr=subprocess.STDOUT)
    if result.returncode:
        raise RuntimeError('command failed; see '+str(log))
    print('DONE', log.name, flush=True)


def main():
    until = time.monotonic()+10800
    while not (CALIBRATION/'ready.json').exists():
        if (CALIBRATION/'quality.json').exists() and read(CALIBRATION/'quality.json')['status'] != 'passed':
            raise RuntimeError('new matrix failed acceptance; comparisons not started')
        if time.monotonic() > until:
            raise RuntimeError('new calibration did not become ready')
        time.sleep(2)
    assert read(CALIBRATION/'quality.json')['status'] == 'passed'
    BASE.mkdir(exist_ok=True); shared = BASE/'shared'; shared.mkdir(exist_ok=True)
    for source in ORIGINAL.iterdir():
        if source.name == 'planner-profile.json' or not source.is_file():
            continue
        target = shared/source.name
        if target.exists() and target.read_bytes() != source.read_bytes():
            raise RuntimeError('shared input changed: '+str(target))
        if not target.exists():
            shutil.copyfile(source, target)
    profile = CALIBRATION/'profile.json'
    run([sys.executable, ROOT/'tools/prepare_c3_baseline_profile.py', '--profile', profile,
         '--output', shared/'planner-profile.json'], BASE/'prepare-profile.log')
    tests = [
        ['ctest', '--test-dir', ROOT/'build-release', '--output-on-failure'],
        [ROOT/'.venv-baselines/bin/python', '-m', 'pytest', '-q', ROOT/'tests/test_orbit_highs.py',
         ROOT/'tests/test_external_bridge.py', ROOT/'tests/test_comparison_harness.py', ROOT/'tests/test_c3_recalibration.py']]
    for i, command in enumerate(tests):
        run(command, BASE/f'tests-{i+1}.log')
    validation_path = BASE/'small-dag-validation/report.json'
    validation = read(validation_path) if validation_path.exists() else {}
    profile_hash = Profile.load(profile).sha256
    if validation.get('profile_sha256') != profile_hash or 'physical' not in validation:
        run([sys.executable, ROOT/'tools/benchmark_c3_platform.py', '--profile', profile,
             '--output', BASE/'small-dag-validation', '--global-seconds', '60', '--local-seconds', '10'],
            BASE/'small-dag-validation.log')
    validation = read(validation_path)
    if validation['profile_sha256'] != profile_hash:
        raise RuntimeError('small-DAG measurements used a different C3 profile')
    observed = [m for r in validation['rows'] for m in r['methods'].values() if 'prediction_relative_error' in m]
    if len(observed) != 15 or max(abs(m['prediction_relative_error']) for m in observed) > .10:
        raise RuntimeError('whole small-DAG validation failed; comparisons not started')
    (BASE/'matrix-acceptance.json').write_text(json.dumps({'status': 'passed', 'physical_schedules': len(observed),
        'max_prediction_relative_error': max(abs(m['prediction_relative_error']) for m in observed),
        'scope': 'primitive calibration, independent BS macros, and15 full-slot small DAG schedules; not whole-network accuracy'}, indent=2)+'\n')
    report = BASE/'external-report.json'
    external = read(report)['rows'] if report.exists() else []
    complete = {(r['case'], r['method']) for r in external}
    cases = read(shared/'manifest.json')['rows']
    for case in cases:
        name = case['name']
        run([sys.executable, ROOT/'tools/compare_c3_large.py', '--base', BASE, '--profile', profile,
             '--resume', '--cases', name, '--methods', 'c2-bfs32-60', 'c3-hybrid32-60', 'c3-bfs12-60'], BASE/f'{name}.ours.log')
        for method, script, filename in [('Orbit-HiGHS', 'run_c3_large_orbit.py', 'orbit-report.json'),
                                         ('dacapo', 'run_c3_large_dacapo.py', 'dacapo-report.json')]:
            if (name, method) in complete:
                continue
            tag = '600-'+name
            command = [sys.executable, ROOT/'tools'/script, '--base', BASE, '--profile', profile,
                       '--budget', '600', '--cases', name, '--tag', tag]
            command += ['--guard-desquash'] if method == 'Orbit-HiGHS' else ['--dacapo-only']
            run(command, BASE/f'{name}.{method}.log')
            value = read(BASE/('external-'+tag)/filename)
            external.extend(value['rows'])
            report.write_text(json.dumps({'rows': external, 'contract': '600-second complete-program optimization budgets; one solver/VM CPU; all plans rescored with accepted new matrix'}, indent=2)+'\n')
    (BASE/'completed.json').write_text(json.dumps({'completed': True, 'profile': str(profile),
        'local_runs': 12, 'baseline_runs': 8, 'baseline_budget_seconds': 600})+'\n')
    print('RECALIBRATED COMPARISON COMPLETE', flush=True)


if __name__ == '__main__':
    main()
