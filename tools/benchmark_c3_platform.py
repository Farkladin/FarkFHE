#!/usr/bin/env python3
"""Sequential measured-profile C3 pilot with physical CKKS schedule validation."""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time
import c2_reference as c2
import c2_domains as domains
from benchmark_matrices import documents
from c2_seed import rescale_greedy
from c3_profile import Profile, factor_costs
import c3_reference as c3

ROOT = Path(__file__).resolve().parents[1]


def fixtures():
    params = {'level_max': 3, 'scale_min': 1, 'scale_max': 3, 'rescale_bits': 1,
              'bootstrap_scale': 1, 'bootstrap_scale_max': 0, 'sink_scale_min': 1, 'sink_scale_max': 1}
    def doc(nodes):
        return {'schema': c2.SCHEMA, 'parameters': params, 'nodes': nodes,
                'bootstrap_targets': [{'level': t, 'cost': 1000} for t in (1, 2, 3)], 'rescale_cost': 1,
                'cost_metadata': {'kind': 'synthetic', 'unit': 'tick', 'description': 'C2 baseline prices only; C3 uses separate physical transition table'}}
    sum_products = doc([{'op': 'source', 'fresh_level': 3, 'fresh_scale': 1} for _ in range(2)] +
                       [{'op': 'mul', 'operands': [i, i], 'bootstrap_eligible': True} for i in range(2)] +
                       [{'op': 'add', 'operands': [2, 3], 'bootstrap_eligible': True}])
    nodes = [{'op': 'source', 'fresh_level': 3, 'fresh_scale': 1}]
    for _ in range(4):
        i = len(nodes)-1
        nodes.append({'op': 'mul', 'operands': [i, i], 'bootstrap_eligible': True})
        nodes.append({'op': 'identity', 'operands': [i+1], 'bootstrap_eligible': True})
    matrix = documents(2, 1)[2][1]
    matrix['parameters'] = params
    matrix['bootstrap_targets'] = [{'level': t, 'cost': 1000} for t in (1, 2, 3)]
    matrix['rescale_cost'] = 1
    return [('sum-products', sum_products), ('square-chain4', doc(nodes)), ('matrix2-depth1', matrix)]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, default=ROOT/'results/c3-platform-2026-11-03/benchmark')
    p.add_argument('--profile', type=Path, default=ROOT/'results/c3-platform-2026-11-03/final-profile/profile.json')
    p.add_argument('--global-seconds', type=float, default=60)
    p.add_argument('--local-seconds', type=float, default=10)
    a = p.parse_args(); a.output = a.output.resolve(); a.output.mkdir(parents=True, exist_ok=True)
    profile = Profile.load(a.profile); engine = c2.Engine(ROOT/'build-release/farkfhe-c2')
    report = {'profile_id': profile.id, 'profile_sha256': profile.sha256, 'rows': [],
              'scope': 'Sequential single-observation synthetic small-DAG pilot; one solver thread; baseline C2 and empirical C3 share management variables; standalone physical executor, not a general HEIR C3 pass.'}
    programs = []
    def save():
        (a.output/'report.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
    for name, document in fixtures():
        print('START', name, flush=True)
        path = a.output/f'{name}.json'; path.write_text(json.dumps(document)+'\n')
        inst = c2.Instance.from_dict(document); index = domains.GraphIndex(inst)
        seed_start = time.perf_counter(); seed = rescale_greedy(inst); checked = engine.evaluate(inst, seed)
        seed_seconds = time.perf_counter()-seed_start
        row = {'name': name, 'nodes': len(inst.nodes), 'instance_sha256': inst.digest(),
               'seed_preparation_seconds': seed_seconds, 'methods': {}}
        schedules = {'seed': seed}
        c2_start = time.perf_counter()
        c2ref = c2.solve(inst, engine, time_limit=a.global_seconds, threads=1, max_scheduler_work=0)
        row['c2_reference'] = c2ref; row['c2_total_seconds'] = time.perf_counter()-c2_start
        if c2ref['schedule'] is not None:
            schedules['c2-global'] = c2ref['schedule']
        print('C2', name, c2ref['status'], c2ref['incumbent_objective'], flush=True)
        c3_start = time.perf_counter(); reference = c3.solve(inst, engine, profile, time_limit=a.global_seconds)
        row['c3_reference'] = reference; row['c3_total_seconds'] = time.perf_counter()-c3_start
        if reference['schedule'] is not None:
            schedules['c3-global'] = reference['schedule']
        print('C3', name, reference['status'], reference['incumbent_objective'], flush=True)
        seedfile = a.output/f'{name}.seed.json'; seedfile.write_text(json.dumps(seed)+'\n')
        for selection in ['candidate', 'window']:
            output = a.output/f'{name}.{selection}.json'
            command = [sys.executable, ROOT/'tools/solve_c3_domains.py', path, '--profile', a.profile,
                       '--engine', engine.path, '--initial-schedule', seedfile, '--selection', selection,
                       '--domain-nodes', '4', '--local-seconds', '2', '--total-seconds', str(a.local_seconds), '--output', output]
            began = time.perf_counter()
            with (a.output/f'{name}.{selection}.log').open('w') as log:
                subprocess.run(list(map(str, command)), stdout=log, stderr=subprocess.STDOUT, check=True, timeout=a.local_seconds+30)
            result = json.loads(output.read_text()); result['measured_process_seconds'] = time.perf_counter()-began
            row['methods'][selection] = result; schedules['c3-'+selection] = result['schedule']
            print(selection, name, result['final_cost_ticks'], result['termination'], flush=True)
        for method, schedule in schedules.items():
            verified = engine.evaluate(inst, schedule)
            costs = factor_costs(profile, inst, schedule, verified, index)
            record_key = method[3:] if method in ('c3-candidate', 'c3-window') else method
            if record_key not in row['methods']:
                row['methods'][record_key] = {}
            row['methods'][record_key].update(predicted_ticks=costs['total_ticks'], native_counts=verified['cost'],
                expected_sink_states=[{'level': verified['node_output'][i][0], 'scale': verified['node_output'][i][1], 'degree': 1} for i in inst.sinks])
            programs.append({'name': name+'.'+method, 'nodes': document['nodes'], 'topo': list(inst.topo),
                             'sinks': list(inst.sinks), 'schedule': schedule})
        report['rows'].append(row); save()
    requests = a.output/'physical-programs.json'; requests.write_text(json.dumps(programs)+'\n')
    binary = ROOT/'third_party/heir/bazel-bin/tests/Examples/farkfhe_profile/profile_/profile'
    expected_binary = profile.document['context']['profiler_binary_sha256']
    if hashlib.sha256(binary.read_bytes()).hexdigest() != expected_binary:
        raise ValueError('physical executor differs from measured profile')
    started = time.perf_counter()
    context = profile.document['context']
    execution_flags = ['--log-n', str(context['logN'])]
    if context.get('rotation_keys_enabled'):
        execution_flags.append('--rotations')
    if context.get('slots_checked') == 1 << context.get('log_slots', -1):
        execution_flags.append('--full-slots')
    if context.get('bootstrap_cost_policy') == 'earth_normalized_full_then_drop_v1':
        execution_flags.append('--canonical-bootstrap')
    with (a.output/'physical.log').open('w') as log:
        subprocess.run([binary, '--execute', requests, '--output', a.output/'physical.json', '--samples', '3', *execution_flags],
                       stdout=log, stderr=subprocess.STDOUT, check=True, timeout=600)
    physical = json.loads((a.output/'physical.json').read_text())
    report['physical_process_seconds'] = time.perf_counter()-started
    report['physical'] = physical
    save()  # Preserve phase timing even if collection/formatting later fails.
    for row in report['rows']:
        for method, value in row['methods'].items():
            physical_name = row['name']+'.'+('c3-'+method if method in ('candidate', 'window') else method)
            measured = next(r for r in physical['rows'] if r['name'] == physical_name)
            if measured['sink_states'] != value['expected_sink_states']:
                raise ValueError('physical CKKS output states differ from C3 schedule')
            value['physical'] = measured
            value['actual_median_ns'] = statistics.median(measured['samples_ns'])
            value['predicted_ns'] = value['predicted_ticks']*profile.tick_ns
            value['prediction_relative_error'] = value['predicted_ns']/value['actual_median_ns']-1
    save(); print('COMPLETED', flush=True)


if __name__ == '__main__':
    main()
