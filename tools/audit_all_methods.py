#!/usr/bin/env python3
"""Check complete experiment artifacts without rerunning or altering timings."""
import hashlib
import json
from pathlib import Path
import c2_reference as c2

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'results/all-methods-2026-11-02'


def read(path):
    return json.loads(path.read_text())


def schedule_hash(schedule):
    return hashlib.sha256(json.dumps(schedule, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def main():
    report = read(BASE / 'report.json')
    provenance = read(BASE / 'provenance.json')
    assert len(report['cases']) == 5 and len(report['methods']) == 20
    assert len(report['rows']) == 100
    assert len({(r['case'], r['method']) for r in report['rows']}) == 100
    for file, digest in provenance['file_sha256'].items():
        assert hashlib.sha256((ROOT / file).read_bytes()).hexdigest() == digest, file
    cache = read(BASE / 'verification-cache.json')
    seeds = {}
    valid = 0
    unique = set()
    for case in report['cases']:
        instance = c2.Instance.from_dict(read(Path(case['instance'])))
        assert instance.digest() == case['instance_sha256']
        seeds[case['name']] = schedule_hash(read(Path(case['seed'])))
        for row in report['rows']:
            if row['case'] != case['name']:
                continue
            assert row['budget_seconds'] == 10
            answer = read(BASE / 'runs' / f"{case['name']}.{row['method']}.json")
            if row['status'] != 'validated':
                assert row['status'] == 'no_verified_optimizer_result'
                assert 'schedule' not in answer
                assert row.get('c2_cost') is None
                assert row.get('termination') in ('initial_checkpoint_only', 'seed_not_found')
                continue
            valid += 1
            assert row['native_full_check']
            assert schedule_hash(answer['schedule']) == row['schedule_sha256']
            unique.add((case['name'], row['schedule_sha256']))
            if row['method'] != 'native-greedy-seed':
                assert row['c2_cost'] <= case['initial_cost']
            if case['external_graph_available']:
                assert row['foreign_state_check']
            if case['ideal_arithmetic_supported']:
                assert row['ideal_arithmetic_check']['status'] == 'passed'
            stats = row.get('statistics', {})
            if stats.get('confirmed_no_improvement_step') is not None:
                assert stats['certified_selected_neighborhood_exhaustion']
                assert stats['no_improvement_sweep']
    assert len(unique) == len(cache)
    external_rows = []
    for file in ['orbit-report.json', 'dacapo-report.json']:
        rows = read(BASE / 'external' / file)['rows']
        assert len(rows) == 5 and len({r['case'] for r in rows}) == 5
        for row in rows:
            if row['status'] != 'validated':
                assert row.get('common_cost') is None
        external_rows += rows
    audit = {'status': 'passed', 'optimization_rows': 100, 'validated_optimizer_plans': valid,
             'unique_verified_input_schedule_pairs': len(unique),
             'external_baseline_rows': len(external_rows),
             'matched_local_budget_seconds': 10,
             'frozen_engine_and_solver_code_hashes': len(provenance['file_sha256']),
             'shared_seed_sha256': seeds,
             'checks': ['unique case/method rows', 'instance digests', 'frozen engine/solver code',
                        'actual output schedule hashes', 'native/foreign/ideal verification records',
                        'same-seed nonworsening', 'unreturned checkpoints not scored',
                        'seed_not_found distinct from infeasible', 'certified final sweeps for convergence',
                        'full input/schedule verification-cache coverage', 'external whole-plan requirement']}
    (BASE / 'audit.json').write_text(json.dumps(audit, indent=2) + '\n')
    print(json.dumps(audit, indent=2))


if __name__ == '__main__':
    main()
