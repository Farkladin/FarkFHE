#!/usr/bin/env python3
"""Sequential, whole-process-deadline comparison of Orbit+HiGHS and domain ILP.

Prepared graph import is outside both budgets; each optimizer's own parsing,
initialization, preprocessing and search are inside. Verification/export is a
separate timed phase. Process cleanup has a stated grace allowance.
"""
import argparse
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'integration/baselines'))
import c2_reference as c2
import c2_domains as domains
from c2_to_earth import emit_plan


def replay_progress(path, instance, engine):
    events = []
    if not path.exists():
        return None
    for line in path.read_text().splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            break  # An interrupted final write is not a committed step.
    if not events or events[0].get('event') != 'initial':
        return None
    header = events[0]
    if header['instance_sha256'] != instance.digest() or header['engine_sha256'] != engine.sha256:
        raise ValueError('progress replay provenance mismatch')
    schedule = json.loads(Path(header['seedfile']).read_text())
    calls = []
    for event in events[1:]:
        if event.get('event') != 'local_call':
            continue
        if event['step'] != len(calls) + 1:
            raise ValueError('non-contiguous progress steps')
        for key, changes in [('vertices', event.get('vertex_changes', [])), ('edges', event.get('edge_changes', []))]:
            for index, previous, replacement in changes:
                if schedule[key][index] != previous:
                    raise ValueError('progress replay action mismatch')
                schedule[key][index] = replacement
        calls.append(event)
    checked = engine.evaluate(instance, schedule)
    expected = calls[-1]['after'] if calls else header['cost']['total_cost']
    if not checked['feasible'] or checked['cost']['total_cost'] != expected:
        raise ValueError('recovered incumbent failed independent validation')
    result = {'calls': calls, 'schedule': schedule, 'final': {'feasible': True, 'cost': checked['cost']},
        'seed_seconds': header['seed_seconds'], 'initialization_seconds': header['initialization_seconds'],
        'termination': 'process_timeout', 'status': 'recovered_valid_incumbent', 'sweeps': [],
        'wall_seconds': calls[-1].get('elapsed_seconds', 0) if calls else 0}
    started=[e['step'] for e in events if e.get('event')=='local_started']
    result['local_time_is_lower_bound']=True
    result['inflight_local_call']=bool(started and started[-1]>len(calls))
    result['statistics'] = domains.search_statistics(result)
    return result


def clear_orbit_outputs(report, earth):
    for path in (report, earth, report.with_suffix('.solves.json')):
        path.unlink(missing_ok=True)


def timed_process(command, logpath, timeout):
    started = time.monotonic()
    with logpath.open('w') as log:
        process = subprocess.Popen(list(map(str,command)), stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
            env={**os.environ, 'MPLCONFIGDIR': '/tmp/farkfhe-matplotlib', 'PYTHONUNBUFFERED': '1'})
        status = 'completed'
        kill_at=started+timeout
        while True:
            pid,raw_status,usage=os.wait4(process.pid,os.WNOHANG)
            if pid:
                code=os.waitstatus_to_exitcode(raw_status)
                process.returncode=code
                break
            if time.monotonic()>=kill_at:
                if status!='process_timeout':
                    status='process_timeout';os.killpg(process.pid,signal.SIGTERM);kill_at=time.monotonic()+5
                else:
                    os.killpg(process.pid,signal.SIGKILL);kill_at=time.monotonic()+5
            time.sleep(0.05)
    rss=int(usage.ru_maxrss)*(1 if sys.platform=='darwin' else 1024)
    return {'process_status': status if status != 'completed' or code == 0 else 'process_failed',
        'exit_code': code, 'process_seconds': time.monotonic() - started,
        'max_rss_bytes':rss,'rss_measurement':'os.wait4 rusage; maximum resident set, not simultaneous process-tree sum',
        'user_cpu_seconds':usage.ru_utime,'system_cpu_seconds':usage.ru_stime}


def verify_earth(path, document_path, profile, output):
    command = [ROOT / '.venv-baselines/bin/python', ROOT / 'integration/baselines/evaluate_earth.py',
        path, profile, output, '--source-json', document_path]
    result = subprocess.run(list(map(str, command)), capture_output=True, text=True, timeout=300,
        env={**os.environ, 'MPLCONFIGDIR': '/tmp/farkfhe-matplotlib'})
    if result.returncode:
        raise ValueError(result.stderr)
    answer = json.loads(output.read_text())
    if answer['ideal_arithmetic_check']['status'] != 'passed':
        raise ValueError('ideal arithmetic mismatch')
    return answer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shared', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--cases', nargs='+', required=True)
    parser.add_argument('--seconds', type=float, default=180)
    parser.add_argument('--grace-seconds', type=float, default=30)
    parser.add_argument('--methods', nargs='+', choices=['orbit', 'domain12', 'domain32'], default=['orbit', 'domain12'])
    parser.add_argument('--seed-policy', choices=['chain', 'rescale-greedy'], default='chain')
    args = parser.parse_args()
    args.shared = args.shared.resolve(); args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=True)
    engine = c2.Engine(ROOT / 'build-release/farkfhe-c2')
    rows = []
    for name in args.cases:
        document_path = args.shared / f'{name}.json'
        document = json.loads(document_path.read_text())
        instance_path = args.shared / f'{name}.c2.json'
        instance = c2.Instance.from_dict(json.loads(instance_path.read_text()))
        for method in args.methods:
            tag = f'{name}.{method}'
            report = args.output / f'{tag}.json'
            earth = args.output / f'{tag}.mlir'
            deadline = time.monotonic() + args.seconds
            common = ['--deadline', str(deadline)]
            if method == 'orbit':
                clear_orbit_outputs(report, earth)
                command = [ROOT / '.venv-baselines/bin/python', ROOT / 'integration/baselines/run_orbit.py',
                    args.shared / f'{name}.mlir', earth, args.shared / 'management-profile.json', report,
                    '--solver', 'highs', '--threads', '1', '--ilp-seconds', str(min(60, args.seconds)), *common]
            else:
                for path in (report, args.output/f'{tag}.seed.json', args.output/f'{tag}.progress.jsonl'):
                    path.unlink(missing_ok=True)
                command = [sys.executable, ROOT / 'tools/solve_c2_domains.py', instance_path,
                    '--engine', engine.path, '--seed-policy', args.seed_policy, '--threads', '1',
                    '--selection', 'hybrid' if method == 'domain12' else 'candidate',
                    '--domain-nodes', '12' if method == 'domain12' else '32',
                    '--local-seconds', '1' if method == 'domain12' else '3',
                    '--total-seconds', str(args.seconds), '--passes', '1000', '--compact-report',
                    '--save-initial-schedule', args.output / f'{tag}.seed.json',
                    '--progress', args.output / f'{tag}.progress.jsonl', '--output', report, *common]
            row = {'name': name, 'method': method, 'nodes': len(instance.nodes), 'use_edges': len(instance.edges),
                'instance_sha256': instance.digest(), 'engine_sha256': engine.sha256,
                'optimization_budget': args.seconds, 'cleanup_grace': args.grace_seconds,
                'seed_policy': args.seed_policy if method != 'orbit' else None,
                'command': list(map(str, command))}
            print('START', name, method, 'budget', args.seconds, flush=True)
            row.update(timed_process(command, args.output / f'{tag}.log', args.seconds + args.grace_seconds))
            answer = json.loads(report.read_text()) if report.exists() else None
            verify_started = time.monotonic()
            try:
                if method != 'orbit':
                    if answer is None:
                        answer = replay_progress(args.output / f'{tag}.progress.jsonl', instance, engine)
                    if answer is None:
                        raise ValueError('no validated initial schedule or recoverable incumbent')
                    checked = engine.evaluate(instance, answer['schedule'])
                    if not checked['feasible']:
                        raise ValueError('domain result failed native evaluation')
                    emitted, preparation = emit_plan(document, answer['schedule'], checked)
                    earth.write_text(emitted)
                    validated = verify_earth(earth, document_path, args.shared / 'management-profile.json', args.output / f'{tag}.validated.json')
                    if validated['management_cost'] != checked['cost']['total_cost'] + preparation:
                        raise ValueError('common cost mismatch')
                    row.update(common_cost=validated['management_cost'], counts=validated['counts'],
                        c2_objective=checked['cost']['total_cost'], statistics=answer['statistics'],
                        local_seconds=answer['wall_seconds'], seed_seconds=answer['seed_seconds'],
                        initialization_seconds=answer['initialization_seconds'], status=answer['status'])
                    row['local_time_is_lower_bound']=answer.get('local_time_is_lower_bound',False)
                    row['inflight_local_call']=answer.get('inflight_local_call',False)
                else:
                    if answer is None or answer.get('status') != 'completed' or not earth.exists():
                        raise ValueError('Orbit has no emitted whole-DAG assignment within the budget')
                    validated = verify_earth(earth, document_path, args.shared / 'management-profile.json', args.output / f'{tag}.validated.json')
                    normalized = answer['sink_scale40_normalization']
                    if not normalized['feasible']:
                        raise ValueError('Orbit output cannot meet the common sink scale without repair')
                    counts = dict(validated['counts'])
                    counts['rescale_single'] = counts.get('rescale_single', 0) + normalized['additional_rescales']
                    row.update(common_cost=normalized['normalized_management_cost'], counts=counts,
                        structure=answer['structure'], solver_records=answer['solver_records'],
                        optimizer_seconds=answer['optimizer_seconds'], status='validated')
                row['ideal_arithmetic_check'] = validated['ideal_arithmetic_check']
                row['verification_seconds'] = time.monotonic() - verify_started
                row['verified_total_seconds'] = row['process_seconds'] + row['verification_seconds']
            except (ValueError, subprocess.TimeoutExpired) as error:
                row.update(status='no_verified_result', diagnostic=str(error), verification_seconds=time.monotonic()-verify_started)
                if method == 'orbit':
                    checkpoint = report.with_suffix('.solves.json')
                    if checkpoint.exists():row['solver_records'] = json.loads(checkpoint.read_text())['solver_records']
                    if answer:row['structure'] = answer.get('structure')
            rows.append(row)
            (args.output / 'report.json').write_text(json.dumps({'rows': rows,
                'scope': 'Sequential runs, shared whole-process optimization deadlines; export/independent verification timed separately. Formulations differ; shared native state checker and common price.'}, indent=2)+'\n')
            print('DONE', name, method, row['status'], row.get('common_cost'), round(row['process_seconds'],2), flush=True)


if __name__ == '__main__':
    main()
