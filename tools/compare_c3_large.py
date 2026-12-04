#!/usr/bin/env python3
"""Sequential large-network C2/C3 runs; all results checked and emitted independently."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import c2_reference as c2
import c2_domains as domains
from c2_seed import rescale_greedy
from c3_profile import Profile, factor_costs
from compare_orbit_domain import timed_process

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'integration/baselines'))
from c2_to_earth import emit_plan
BASE = ROOT/'results/c3-large-2026-11-03'


def schedule_hash(schedule):
    return hashlib.sha256(json.dumps(schedule, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def methods():
    return [('c2-bfs32-20', 'c2', 'candidate', 20, []),
            ('c3-bfs32-20', 'c3', 'candidate', 20, []),
            ('c3-window32-20', 'c3', 'window', 20, []),
            ('c3-hybrid32-20', 'c3', 'hybrid', 20, []),
            ('c3-hld2-20', 'c3', 'chain', 20, ['--chain-count', '2']),
            ('c3-region-20', 'c3', 'region', 20, []),
            ('c3-hybrid32-60', 'c3', 'hybrid', 60, []),
            ('c2-bfs32-60', 'c2', 'candidate', 60, []),
            ('c3-bfs12-20', 'c3', 'candidate', 20, ['--domain-nodes', '12']),
            ('c3-window12-20', 'c3', 'window', 20, ['--domain-nodes', '12']),
            ('c3-bfs12-60', 'c3', 'candidate', 60, ['--domain-nodes', '12'])]


def verify(name, document, instance, schedule, engine, profile, operations, out, profile_path=None):
    start = time.perf_counter(); checked = engine.evaluate(instance, schedule)
    costs = factor_costs(profile, instance, schedule, checked, domains.GraphIndex(instance), operations)
    text, preparation = emit_plan(document, schedule, checked, scale_bits=45)
    earth = out/f'{name}.mlir'; earth.write_text(text)
    validated = out/f'{name}.validated.json'
    command = [ROOT/'.venv-baselines/bin/python', ROOT/'tools/evaluate_c3_earth.py', earth,
               '--planner-profile', BASE/'shared/planner-profile.json', '--profile', profile_path or BASE/'profile-n15-v2/profile.json', '--output', validated]
    r = subprocess.run(list(map(str, command)), capture_output=True, text=True, timeout=300,
                       env={**os.environ, 'MPLCONFIGDIR': '/tmp/farkfhe-matplotlib'})
    if r.returncode:
        raise RuntimeError(r.stderr[-2000:])
    foreign = json.loads(validated.read_text())
    if profile.document['context'].get('bootstrap_cost_policy') == 'earth_normalized_full_then_drop_v1':
        if costs['total_ticks'] != foreign['total_ticks']:
            raise RuntimeError('calibrated objective and emitted primitive cost differ')
    return {'c3_direct_ticks': costs['total_ticks'], 'common_c3_ticks': foreign['total_ticks'],
            'objective_ticks': costs['total_ticks'], 'objective_matches_emitted_cost': costs['total_ticks'] == foreign['total_ticks'],
            'bootstrap_cost_policy': profile.document['context'].get('bootstrap_cost_policy', 'legacy_direct'),
            'predicted_common_seconds': foreign['predicted_seconds'], 'native_counts': checked['cost'],
            'foreign_state_check': True, 'common_measured_coverage': True,
            'bootstrap_preparation_rescales': preparation, 'verification_seconds': time.perf_counter()-start,
            'schedule_sha256': schedule_hash(schedule), 'emitted_ir': str(earth)}


def fixed_bootstrap_document(document, seed):
    nodes = []; mapping = {}; current = 0
    for i, n in enumerate(document['nodes']):
        nodes.append({**n, 'operands': [mapping[p] for p in n['operands']]})
        mapping[i] = len(nodes)-1
        if n['op'] != 'constant':
            if seed['vertices'][current][0] >= 0:
                nodes.append({'op': 'bootstrap', 'operands': [mapping[i]], 'target': 3})
                mapping[i] = len(nodes)-1
            current += 1
    return {**document, 'function': document['function']+'_fixed_bootstrap', 'nodes': nodes,
            'outputs': [mapping[i] for i in document['outputs']]}


def main():
    global BASE
    p = argparse.ArgumentParser(description=__doc__); p.add_argument('--resume', action='store_true')
    p.add_argument('--cases', nargs='+')
    p.add_argument('--base', type=Path, default=BASE)
    p.add_argument('--profile', type=Path)
    p.add_argument('--methods', nargs='+')
    a = p.parse_args(); BASE = a.base.resolve()
    profile_path = a.profile or BASE/'profile-n15-v2/profile.json'
    out = BASE/'ours'; out.mkdir(exist_ok=True)
    engine = c2.Engine(ROOT/'build-release/farkfhe-c2')
    profile = Profile.load(profile_path)
    catalogue = methods()
    if a.methods:
        if set(a.methods)-{m[0] for m in catalogue}:
            p.error('unknown method name')
        catalogue = [m for m in catalogue if m[0] in a.methods]
    manifest = json.loads((BASE/'shared/manifest.json').read_text())['rows']
    result_file = BASE/'ours-report.json'
    report = json.loads(result_file.read_text()) if a.resume and result_file.exists() else {
        'rows': [], 'cases': manifest, 'methods': catalogue, 'profile_sha256': profile.sha256,
        'contract': 'Single-observation sequential runs. Process-start optimization deadline includes parsing, seed and graph initialization. Cleanup grace30s; native/IR checks outside budget and timed separately. Original physical packing16k, new level3/45-bit contract, not paper16-level replication.'}
    if report['profile_sha256'] != profile.sha256:
        raise ValueError('cannot resume with a different C3 profile')
    report['methods'] = catalogue
    def save(): result_file.write_text(json.dumps(report, indent=2)+'\n')
    done = {(r['case'], r['method']) for r in report['rows']}
    for case in manifest:
        name = case['name']
        if a.cases and name not in a.cases:
            continue
        path = BASE/'shared'/f'{name}.c2.json'
        instance = c2.Instance.from_dict(json.loads(path.read_text()))
        document = json.loads((BASE/'shared'/f'{name}.json').read_text())
        operations_path = BASE/'shared'/f'{name}.operations.json'
        operations = json.loads(operations_path.read_text())
        seed_start = time.perf_counter(); seed = rescale_greedy(instance)
        seed_checked = engine.evaluate(instance, seed); seed_seconds = time.perf_counter()-seed_start
        if (name, 'seed') not in done:
            print('START', name, 'seed', flush=True)
            seedfile = BASE/'shared'/f'{name}.seed.json'; seedfile.write_text(json.dumps(seed)+'\n')
            row = {'case': name, 'method': 'seed', 'seed_seconds': seed_seconds, 'nodes': len(instance.nodes), 'status': 'validated'}
            row.update(verify(name+'.seed', document, instance, seed, engine, profile, operations, out, profile_path))
            from heir_to_earth import earth
            (BASE/'shared'/f'{name}.fixed-bootstrap.mlir').write_text(earth(fixed_bootstrap_document(document, seed)))
            report['rows'].append(row); save()
            print('DONE', name, 'seed', row['common_c3_ticks'], flush=True)
        for method, model, selection, budget, extra in catalogue:
            if (name, method) in done:
                continue
            tag = name+'.'+method; output = out/f'{tag}.json'
            output.unlink(missing_ok=True)
            command = [sys.executable, ROOT/f'tools/solve_{model}_domains.py', path, '--engine', engine.path,
                       '--selection', selection, '--domain-nodes', '32', '--max-halo', '512', '--local-seconds', '2',
                       '--total-seconds', str(budget), '--deadline', str(time.monotonic()+budget),
                       '--passes', '100000', '--threads', '1', '--output', output, *extra]
            saved_initial = out/f'{tag}.initial.json'
            if model == 'c3':
                command += ['--profile', profile_path, '--operations', operations_path]
            else:
                command += ['--seed-policy', 'rescale-greedy', '--save-initial-schedule', saved_initial, '--compact-report']
            print('START', tag, flush=True)
            row = {'case': name, 'method': method, 'budget_seconds': budget, 'nodes': len(instance.nodes),
                   'instance_sha256': instance.digest(), 'command': list(map(str, command))}
            row.update(timed_process(command, out/f'{tag}.log', budget+30))
            try:
                answer = json.loads(output.read_text())
                actual_initial = answer.get('initial_schedule_sha256') if model == 'c3' else schedule_hash(json.loads(saved_initial.read_text()))
                if actual_initial != schedule_hash(seed):
                    raise ValueError('initializer differs across methods')
                row.update(verify(tag, document, instance, answer['schedule'], engine, profile, operations, out, profile_path))
                row.update(status='validated', statistics=answer['statistics'], local_seconds=answer['wall_seconds'],
                           initialization_seconds=answer['initialization_seconds'], final_audit_seconds=answer.get('final_audit_seconds'),
                           seed_seconds=answer['seed_seconds'], termination=answer['termination'],
                           ilp_solve_seconds=sum(c['timing']['solver_seconds'] for c in answer['calls']))
            except Exception as error:
                row.update(status='no_verified_plan', diagnostic=str(error))
            report['rows'].append(row); save()
            print('DONE', tag, row['status'], row.get('common_c3_ticks'), round(row['process_seconds'], 2), flush=True)
    (BASE/'ours-completed.json').write_text(json.dumps({'rows': len(report['rows']), 'profile_sha256': profile.sha256})+'\n')
    print('OURS COMPLETED', flush=True)


if __name__ == '__main__':
    main()
