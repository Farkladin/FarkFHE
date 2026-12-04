#!/usr/bin/env python3
"""Empirical-platform C3 local ILP, using the resident C2 legality engine."""
import argparse
import itertools
import hashlib
import json
import math
from pathlib import Path
import time
import c2_reference as c2
import c2_domains as domains
from c2_seed import rescale_greedy
from c3_profile import Profile
from c3_domains import Session


def main():
    entered = time.monotonic()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('instance', type=Path); p.add_argument('--profile', type=Path, required=True)
    p.add_argument('--engine', type=Path, required=True); p.add_argument('--output', type=Path, required=True)
    p.add_argument('--solver', choices=['ilp', 'orbit', 'orbit-pre'], default='ilp')
    p.add_argument('--initial-schedule', type=Path)
    p.add_argument('--operations', type=Path, help='Optional per-node unary kernel cost specification')
    p.add_argument('--deadline', type=float, help='Parent process-start monotonic deadline')
    p.add_argument('--selection', choices=['candidate', 'window', 'hybrid', 'region', 'chain', 'kpath'], default='candidate')
    p.add_argument('--domain-nodes', type=int, default=12); p.add_argument('--max-halo', type=int, default=512)
    p.add_argument('--local-seconds', type=float, default=3); p.add_argument('--total-seconds', type=float, default=30)
    p.add_argument('--passes', type=int, default=1000); p.add_argument('--threads', type=int, default=1)
    p.add_argument('--chain-count', type=int, default=2); p.add_argument('--paths', type=int, default=2)
    p.add_argument('--random-seed', type=int, default=20261103); p.add_argument('--region-proposals', type=int, default=10000)
    a = p.parse_args()
    if min(a.domain_nodes, a.max_halo, a.local_seconds, a.total_seconds, a.passes, a.threads, a.chain_count, a.paths, a.region_proposals) <= 0:
        p.error('limits must be positive')
    if not all(math.isfinite(v) for v in (a.local_seconds, a.total_seconds)):
        p.error('time limits must be finite')
    deadline = entered+a.total_seconds
    if a.deadline is not None:
        if not math.isfinite(a.deadline):
            p.error('deadline must be finite')
        deadline = min(deadline, a.deadline)
    instance = c2.Instance.from_dict(json.loads(a.instance.read_text()))
    profile = Profile.load(a.profile); profile.validate_instance(instance)
    engine = c2.Engine(a.engine)
    operations = json.loads(a.operations.read_text()) if a.operations else None
    compression = None
    if a.solver == 'orbit-pre' and not a.initial_schedule:
        from orbit_precompress import WholeGraph
        compression = WholeGraph(instance, None, operations)
    seed_start = time.perf_counter()
    seed = json.loads(a.initial_schedule.read_text()) if a.initial_schedule else rescale_greedy(compression.graph if compression else instance)
    seed = seed.get('schedule', seed)
    if compression is not None:
        seed = compression.initialize_seed(seed)
    checked = engine.evaluate(instance, seed)
    seed_seconds = time.perf_counter()-seed_start
    report = {'schema': 'farkfhe.c3.local-search.v1', 'profile_id': profile.id, 'profile_sha256': profile.sha256,
              'initial_schedule_sha256': hashlib.sha256(json.dumps(seed, sort_keys=True, separators=(',', ':')).encode()).hexdigest(),
              'instance_sha256': instance.digest(), 'engine_sha256': engine.sha256,
              'tick_ns': profile.tick_ns, 'calls': [], 'sweeps': [], 'seed_seconds': seed_seconds,
              'configuration': {k: str(v) if isinstance(v, Path) else v for k, v in vars(a).items()}}
    session_type = Session
    if a.solver == 'orbit':
        from orbit_domains import OrbitC3Session
        session_type = OrbitC3Session
    elif a.solver == 'orbit-pre':
        from orbit_precompress import make_session
        from functools import partial
        session_type = partial(make_session, compression=compression)
    with session_type(instance, engine, seed, checked, profile, operations) as session:
        instance = session.instance
        if a.solver == 'orbit-pre':
            report['precompression'] = session.compression.report
        initial = session.costs['total_ticks']
        chains = mapping = sampler = None
        if a.selection == 'chain':
            from c2_chains import ChainIndex
            chains = ChainIndex(instance, index=session.index)
        if a.selection == 'region':
            from c2_regions import RegionMap, RectangleSampler
            mapping = RegionMap(instance, index=session.index, axis='node')
            sampler = RectangleSampler(mapping, widths=[8, 16, 32], heights=[1, 2, 4], seed=a.random_seed, mode='iid', restart=.2)
        report['initialization_seconds'] = time.monotonic()-entered
        loop_start = time.perf_counter(); termination = 'pass_limit'; accepted_count = 0
        for epoch in range(a.passes):
            previous = accepted_count; first = len(report['calls'])+1; tried = set(); completed = True
            anchors = sorted((i for i, action in enumerate(session.schedule['vertices']) if action[0] >= 0), key=session.index.rank.__getitem__)
            if not anchors:
                anchors = list(instance.topo)
            windows = domains.window_domains(instance, a.domain_nodes, max(1, a.domain_nodes//2))
            candidates = ((a.selection, v) for v in anchors)
            if a.selection == 'window':
                candidates = (('window', d) for d in windows)
            elif a.selection == 'hybrid':
                candidates = (x for pair in itertools.zip_longest((('candidate', v) for v in anchors), (('window', d) for d in windows)) for x in pair if x is not None)
            elif a.selection == 'region':
                candidates = (('region', i) for i in range(a.region_proposals))
            for selection, request in candidates:
                if time.monotonic() >= deadline:
                    termination = 'time_limit'; completed = False; break
                select_start = time.perf_counter()
                if selection == 'window':
                    domain = request
                elif selection == 'chain':
                    from c2_chains import select_chain_domain
                    domain = select_chain_domain(instance, session.schedule, session.checked, request, a.chain_count, chains=chains, node_budget=a.domain_nodes).core
                elif selection == 'kpath':
                    from c2_paths import select_paths
                    domain = select_paths(instance, session.schedule, session.checked, request, a.paths, index=session.index).core
                elif selection == 'region':
                    rectangle, _ = sampler.next(); region = mapping.query(rectangle, max_nodes=128)
                    if region.status != 'selected':
                        continue
                    domain = region.core
                else:
                    domain = domains.select_domain(instance, session.schedule, session.checked, request, a.domain_nodes, index=session.index)
                if tuple(domain) in tried:
                    continue
                tried.add(tuple(domain))
                selection_seconds = time.perf_counter()-select_start
                remaining = deadline-time.monotonic()
                if remaining <= 0:
                    termination = 'time_limit'; completed = False; break
                before = session.costs['total_ticks']; started = time.perf_counter()
                result = session.solve(domain, time_limit=min(a.local_seconds, remaining), max_halo=a.max_halo, threads=a.threads)
                accepted_count += int(result['accepted'])
                result['timing']['selection_seconds'] = selection_seconds
                entry = {'step': len(report['calls'])+1, 'epoch': epoch, 'selection': selection, 'domain': list(domain),
                         'before': before, 'after': result['cost'], 'accepted': result['accepted'],
                         'certified_local_optimum': result['certified_optimal'], 'seconds': time.perf_counter()-started,
                         'solver': {k: v for k, v in result.items() if k not in ('vertex_changes', 'edge_changes', 'timing')},
                         'timing': result['timing'], 'vertex_changes': result.get('vertex_changes', []), 'edge_changes': result.get('edge_changes', [])}
                report['calls'].append(entry)
                if result['accepted']:
                    print('step', entry['step'], before, '->', result['cost'], flush=True)
                    if sampler:
                        tried.clear()
            report['sweeps'].append({'epoch': epoch, 'first_step': first, 'completed': completed})
            if not completed:
                break
            if sampler:
                termination = 'proposal_limit'; break
            if previous == accepted_count:
                termination = 'no_improvement_sweep'; break
        loop_seconds = time.perf_counter()-loop_start
        audit_start = time.perf_counter(); final = session.audit()
        schedule = session.schedule
        if a.solver == 'orbit-pre':
            schedule, final = session.compression.restore(session, final)
        audit_seconds = time.perf_counter()-audit_start
        report.update(initial_cost_ticks=initial, final_cost_ticks=session.costs['total_ticks'],
                      schedule=schedule, wall_seconds=loop_seconds, final_audit_seconds=audit_seconds,
                      termination=termination, status=termination, execution=session.execution_statistics(),
                      final={'feasible': final['feasible'], 'c3_cost_ticks': session.costs['total_ticks']})
        report['statistics'] = domains.search_statistics(report)
    report['end_to_end_seconds'] = time.monotonic()-entered
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
    print('DONE', initial, '->', report['final_cost_ticks'], termination, flush=True)


if __name__ == '__main__':
    main()
