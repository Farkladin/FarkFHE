#!/usr/bin/env python3
"""Check the final calibrated experiment against saved schedules and native state."""
import hashlib
import json
from pathlib import Path
import time
import c2_reference as c2
import c2_domains as domains
from c3_profile import Profile, factor_costs

ROOT = Path(__file__).resolve().parents[1]
CAL = ROOT/'results/c3-recalibrated-2026-11-03'
BASE = ROOT/'results/c3-recalibrated-comparison-2026-11-03'


def read(path):
    return json.loads(path.read_text())


def digest(schedule):
    return hashlib.sha256(json.dumps(schedule, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def main():
    started = time.perf_counter()
    assert read(BASE/'completed.json')['completed']
    assert read(CAL/'quality.json')['status'] == 'passed'
    assert read(BASE/'matrix-acceptance.json')['status'] == 'passed'
    p = Profile.load(CAL/'profile.json'); engine = c2.Engine(ROOT/'build-release/farkfhe-c2')
    rows = read(BASE/'ours-report.json')['rows']; assert len(rows) == 16
    instances = {}; indices = {}; operations = {}
    for c in read(BASE/'shared/manifest.json')['rows']:
        name = c['name']; instances[name] = c2.Instance.from_dict(read(BASE/'shared'/f'{name}.c2.json'))
        indices[name] = domains.GraphIndex(instances[name]); operations[name] = read(BASE/'shared'/f'{name}.operations.json')
    attempts = accepted = 0
    for row in rows:
        name, method = row['case'], row['method']; assert row['status'] == 'validated'
        seed = read(BASE/'shared'/f'{name}.seed.json')
        if method == 'seed':
            schedule = seed
        else:
            answer = read(BASE/'ours'/f'{name}.{method}.json'); schedule = answer['schedule']
            assert answer['engine_sha256'] == engine.sha256
            changes = [c for c in answer['calls'] if c['accepted']]
            assert all(c['after'] < c['before'] for c in changes)
            assert len(changes) == row['statistics']['accepted_improvements']
            assert len(answer['calls']) == row['statistics']['local_calls']
            attempts += len(answer['calls']); accepted += len(changes)
            if method.startswith('c3'):
                assert answer['initial_schedule_sha256'] == digest(seed)
                assert answer['profile_sha256'] == p.sha256
                assert answer['final_cost_ticks'] <= answer['initial_cost_ticks']
            else:
                assert digest(read(BASE/'ours'/f'{name}.{method}.initial.json')) == digest(seed)
        assert digest(schedule) == row['schedule_sha256']
        checked = engine.evaluate(instances[name], schedule); assert checked['feasible']
        cost = factor_costs(p, instances[name], schedule, checked, indices[name], operations[name])['total_ticks']
        foreign = read(BASE/'ours'/f'{name}.{method}.validated.json')
        assert cost == row['objective_ticks'] == row['common_c3_ticks'] == foreign['total_ticks']
        assert foreign['foreign_state_check'] and foreign['profile_sha256'] == p.sha256
        assert row['objective_matches_emitted_cost']
    external = read(BASE/'external-report.json')['rows']; assert len(external) == 8
    for row in external:
        assert row['budget_seconds'] >= 600
        if row['status'].startswith('validated'):
            assert row['common_c3_ticks'] >= 0 and row['profile_sha256'] == p.sha256
        else:
            assert row.get('common_c3_ticks') is None
    result = {'status': 'passed', 'local_whole_plans': len(rows), 'external_runs': len(external),
              'local_attempts': attempts, 'accepted_improvements': accepted,
              'objective_emitter_integer_cost_match': '16/16', 'baseline_budget_seconds': 600,
              'profile_sha256': p.sha256, 'global_optimality_gap': None,
              'audit_seconds': time.perf_counter()-started}
    (BASE/'evidence-audit.json').write_text(json.dumps(result, indent=2)+'\n'); print(json.dumps(result))


if __name__ == '__main__':
    main()
