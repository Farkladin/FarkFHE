"""Paired CLI runs on existing seeds. Run from any directory with the Orbit environment."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time

import scipy

ROOT = Path(__file__).resolve().parents[1]
SMALL = Path('results/all-methods-2026-11-02/shared')
C3 = Path('results/c3-recalibrated-comparison-2026-11-03')
PROFILE = Path('results/c3-recalibrated-2026-11-03/profile.json')
ENGINE = Path('build-release/farkfhe-c2')


def cases():
    for name in ('matrix2', 'closed8', 'braided8', 'mnist'):
        yield name, 'c2', SMALL/f'{name}.c2.json', SMALL/f'{name}.seed.json', [
            '--selection', 'region', '--region-random-seed', '42', '--region-widths', '8', '16', '32',
            '--region-heights', '1', '2', '4', '--region-proposals', '24']
    yield 'matrix2-full-region', 'c2', SMALL/'matrix2.c2.json', SMALL/'matrix2.seed.json', [
        '--selection', 'region', '--region-random-seed', '42', '--region-widths', '4096',
        '--region-heights', '4096', '--region-proposals', '1']
    name = 'matrix2-depth1'
    small = C3/'small-dag-validation'
    yield name, 'c3', small/f'{name}.json', small/f'{name}.seed.json', [
        '--selection', 'region', '--random-seed', '42', '--region-proposals', '24', '--profile', str(PROFILE)]
    name = 'ResNetReLU16k'
    shared = C3/'shared'
    yield name, 'c3', shared/f'{name}.c2.json', shared/f'{name}.seed.json', [
        '--selection', 'candidate', '--domain-nodes', '12', '--profile', str(PROFILE),
        '--operations', str(shared/f'{name}.operations.json')]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repeats', type=int, default=4)
    parser.add_argument('--with-precompression', action='store_true',
                        help='Compare plain ILP, per-domain Orbit and one whole-graph Orbit compression.')
    parser.add_argument('--generate-seed', action='store_true',
                        help='Run the rescale-greedy initializer on the search graph instead of loading a schedule.')
    parser.add_argument('--cases', nargs='+', choices=[case[0] for case in cases()])
    parser.add_argument('--matrix-budgets', type=float, nargs='+',
                        help='Compare returned cost at these local time limits on the full matrix2 region.')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error('repeats must be positive')
    if args.matrix_budgets and not all(math.isfinite(v) and v > 0 for v in args.matrix_budgets):
        parser.error('matrix time limits must be finite and positive')
    if args.generate_seed and args.matrix_budgets:
        parser.error('matrix budget diagnostics use the saved schedule')
    experiment = {'python': sys.version.split()[0], 'scipy': scipy.__version__, 'platform': platform.platform(),
                  'engine_sha256': hashlib.sha256((ROOT/ENGINE).read_bytes()).hexdigest(), 'runs': []}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)/'run.json'
        jobs = [(case, 10 if case[0] == 'matrix2-full-region' else 2) for case in cases()]
        if args.matrix_budgets:
            matrix = next(case for case, _ in jobs if case[0] == 'matrix2-full-region')
            jobs = [(matrix, budget) for budget in args.matrix_budgets]
        if args.cases:
            jobs = [(case, limit) for case, limit in jobs if case[0] in args.cases]
        for (name, model, instance, seed, selection), local_budget in jobs:
            for rep in range(args.repeats):
                methods = ['ilp', 'orbit', 'orbit-pre'] if args.with_precompression else ['ilp', 'orbit']
                pivot = rep % len(methods)
                for solver in methods[pivot:] + methods[:pivot]:
                    seed_flags = ['--initial-schedule', str(seed)]
                    if args.generate_seed:
                        seed_flags = ['--seed-policy', 'rescale-greedy'] if model == 'c2' else []
                    flags = [f'tools/solve_{model}_domains.py', str(instance), *seed_flags,
                             '--engine', str(ENGINE), '--threads', '1', '--solver', solver, '--local-seconds', str(local_budget),
                             '--total-seconds', '8' if name == 'ResNetReLU16k' else '60', *selection]
                    start = time.monotonic()
                    deadline = ['--deadline', str(start + 8)] if name == 'ResNetReLU16k' else []
                    seed_out = Path(tmp)/'initial.json'
                    save_seed = ['--save-initial-schedule', str(seed_out)] if args.generate_seed and model == 'c2' else []
                    subprocess.run([sys.executable, *flags, *deadline, *save_seed, '--output', str(out)], check=True,
                                   cwd=ROOT, stdout=subprocess.DEVNULL)
                    wall = time.monotonic() - start
                    data = json.loads(out.read_text())
                    if not data['final']['feasible'] or data['execution']['final_full_audits'] != 1:
                        raise RuntimeError('missing final audit')
                    pre = data.get('precompression', {})
                    if solver == 'orbit-pre' and (pre['passes'] != 1 or not pre['original_audited']
                            or len(data['schedule']['vertices']) != pre['original_nodes']
                            or len(data['schedule']['edges']) != pre['original_edges']):
                        raise RuntimeError('missing audited original schedule')
                    calls = [{'domain': step['domain'], 'before': step['before'], 'after': step['after'],
                              'seconds': step['seconds'], 'solver_seconds': step['timing']['solver_seconds'],
                              'status': step['solver']['status'], 'orbit': step['solver'].get('orbit'),
                              'variables': step['solver'].get('model_variables')} for step in data['calls']]
                    cost = (data['final']['cost']['total_cost'] if model == 'c2' else data['final_cost_ticks'])
                    if args.generate_seed and model == 'c3':
                        seed_hash = data['initial_schedule_sha256']
                    elif args.generate_seed:
                        encoded = json.dumps(json.loads(seed_out.read_text()), sort_keys=True, separators=(',', ':'))
                        seed_hash = hashlib.sha256(encoded.encode()).hexdigest()
                    else:
                        seed_hash = hashlib.sha256((ROOT/seed).read_bytes()).hexdigest()
                    run = dict(case=name, model=model, solver=solver, repeat=rep + 1, args=flags,
                               local_budget=local_budget, instance_sha256=data['instance_sha256'], seed_sha256=seed_hash,
                               process_start_budget=8 if deadline else None, initial=data['initial']['cost']['total_cost'] if model == 'c2' else data['initial_cost_ticks'],
                               final=cost, local_seconds=data['wall_seconds'], process_seconds=wall,
                               termination=data['termination'], final_audits=1, steps=calls)
                    if pre:
                        run['precompression'] = {k: v for k, v in pre.items() if not k.startswith('original_to_')}
                    experiment['runs'].append(run)
                    args.output.write_text(json.dumps(experiment, separators=(',', ':'), allow_nan=False)+'\n')
                    print(name, solver, rep + 1, len(calls), cost, round(wall, 3), flush=True)


if __name__ == '__main__':
    main()
