#!/usr/bin/env python3
"""Audit saved experimental evidence; never manufacture plans from checkpoints."""
import hashlib
import json
from pathlib import Path
import time
import c2_reference as c2
from c3_profile import Profile, management

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT/'results/c3-large-2026-11-03'


def read(p):
    return json.loads(p.read_text())


def schedule_hash(schedule):
    return hashlib.sha256(json.dumps(schedule, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def main():
    started = time.perf_counter()
    own = read(BASE/'ours-report.json'); p = read(BASE/'profile-n15-v2/profile.json')
    assert len(p['cells']) == 294 and all(c['status'] == 'measured' for c in p['cells'])
    # Profile.sha256 hashes canonical JSON, rather than the pretty-printed file bytes.
    profile_sha = hashlib.sha256(json.dumps(p, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()
    assert profile_sha == own['profile_sha256']
    engine_sha = hashlib.sha256((ROOT/'build-release/farkfhe-c2').read_bytes()).hexdigest()
    profile = Profile(p)
    engine = c2.Engine(ROOT/'build-release/farkfhe-c2')
    instances = {c['name']: c2.Instance.from_dict(read(BASE/'shared'/f"{c['name']}.c2.json")) for c in own['cases']}
    assert len(own['rows']) == 44
    common_regressions = []; local_calls = 0; accepted = 0
    for r in own['rows']:
        assert r['status'] == 'validated' and r['foreign_state_check'] and r['common_measured_coverage']
        name, method = r['case'], r['method']
        foreign = read(BASE/'ours'/f'{name}.{method}.validated.json')
        assert foreign['total_ticks'] == r['common_c3_ticks']
        assert foreign['profile_sha256'] == profile_sha
        seed = read(BASE/'shared'/f'{name}.seed.json')
        schedule = seed if method == 'seed' else read(BASE/'ours'/f'{name}.{method}.json')['schedule']
        checked = engine.evaluate(instances[name], schedule)
        assert checked['feasible']
        # Independent reconciliation: only bootstrap canonicalization may change
        # the measured cost when emitting the same arithmetic/use schedule.
        delta = 0
        for i, action in enumerate(schedule['vertices']):
            if action[0] < 0:
                continue
            raw = checked['node_raw'][i]; level, scale = raw
            direct, _ = management(profile, raw, action, vertex=True)
            prep, normalized = management(profile, raw, (scale-1, level-scale, 0), vertex=False)
            assert normalized == (1, 1, 1)
            canonical = prep+profile.lookup('bootstrap', [(1, 1, 1)], (3, 1, 1))
            if action[0] < 3:
                canonical += profile.lookup('modswitch', [(3, 1, 1)], (action[0], 1, 1))
            delta += canonical-direct
        assert r['c3_direct_ticks']+delta == r['common_c3_ticks'], (name, method, delta)
        if method == 'seed':
            assert schedule_hash(seed) == r['schedule_sha256']
            continue
        answer = read(BASE/'ours'/f'{name}.{method}.json')
        assert schedule_hash(answer['schedule']) == r['schedule_sha256']
        assert answer['engine_sha256'] == engine_sha
        assert answer['instance_sha256'] == r['instance_sha256']
        if method.startswith('c3'):
            assert answer['initial_schedule_sha256'] == schedule_hash(seed)
            assert answer['profile_sha256'] == profile_sha
            assert answer['final_cost_ticks'] == r['c3_direct_ticks']
        else:
            initial = read(BASE/'ours'/f'{name}.{method}.initial.json')
            assert schedule_hash(initial) == schedule_hash(seed)
        improvements = [c for c in answer['calls'] if c.get('accepted')]
        assert all(c['after'] < c['before'] for c in improvements)
        assert len(improvements) == r['statistics']['accepted_improvements']
        assert len(answer['calls']) == r['statistics']['local_calls']
        assert abs(sum(c['timing']['solver_seconds'] for c in answer['calls'])-r['ilp_solve_seconds']) < 1e-9
        assert r['termination'] == 'time_limit'
        assert not r['statistics']['certified_selected_neighborhood_exhaustion']
        seedrow = next(x for x in own['rows'] if x['case'] == name and x['method'] == 'seed')
        if r['common_c3_ticks'] > seedrow['common_c3_ticks']:
            common_regressions.append({'case': name, 'method': method, 'ticks_increase': r['common_c3_ticks']-seedrow['common_c3_ticks']})
        local_calls += len(answer['calls']); accepted += len(improvements)
    for c in own['cases']:
        source = ROOT/'third_party/orbit/mlirs_input'/f"{c['name']}.mlir"
        if source.exists():
            assert hashlib.sha256(source.read_bytes()).hexdigest() == c['source_sha256']
    foreign_count = 0
    for folder in ['external', 'external-180']:
        for filename in ['orbit-report.json', 'dacapo-report.json']:
            path = BASE/folder/filename
            if not path.exists():
                continue
            for r in read(path)['rows']:
                if r['status'].startswith('validated'):
                    assert r.get('common_c3_ticks') is not None
                    foreign_count += 1
                else:
                    assert r.get('common_c3_ticks') is None
    output = {'status': 'passed', 'saved_whole_local_plans': 44, 'validated_external_plans': foreign_count,
              'native_to_emitted_cost_reconciliations': 44,
              'local_calls': local_calls, 'accepted_improvements': accepted,
              'unresolved_common_cost_regressions': common_regressions,
              'global_optimality_certified': False, 'full_encrypted_network_execution': False,
              'audit_seconds': time.perf_counter()-started}
    (BASE/'evidence-audit.json').write_text(json.dumps(output, indent=2)+'\n')
    print(json.dumps(output, indent=2))


if __name__ == '__main__':
    main()
