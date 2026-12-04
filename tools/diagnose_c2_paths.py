#!/usr/bin/env python3
"""Diagnose the finished path pilot, without changing its measured results."""
import hashlib
import json
from pathlib import Path
import sys
import time
import c2_reference as c2
import c2_domains as d
from c2_paths import select_paths
from c2_seed import rescale_greedy

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'results/kpath-check-2026-11-01'


def main():
    report=json.loads((BASE/'report.json').read_text())
    engine=c2.Engine(ROOT/'build-release/farkfhe-c2')
    answer={'bfs_probes':[],'unbounded_halo_audits':[],
        'pilot_report_sha256':hashlib.sha256((BASE/'report.json').read_bytes()).hexdigest()}
    instance=c2.Instance.from_dict(json.loads((ROOT/'results/asymmetric-2026-10-31/shared/braided8.c2.json').read_text()))
    for method in ['path1','path2','path4']:
        original=json.loads((BASE/f'braided8.{method}.json').read_text())
        seed=original['schedule'];checked=engine.evaluate(instance,seed)
        start=time.perf_counter();trials=[]
        with d.DomainSession(instance,engine,seed,checked) as session:
            prices=dict(instance.targets)
            anchors=[v for v in instance.topo if seed['vertices'][v][0]>=0 or seed['vertices'][v][1]
                     or any(seed['edges'][e][0] for e in session.index.incoming[v])]
            anchors.sort(key=lambda v:-(prices.get(seed['vertices'][v][0],0)+instance.rescale_cost*seed['vertices'][v][1]))
            for anchor in anchors:
                remaining=10-(time.perf_counter()-start)
                if remaining<=0:break
                core=d.select_domain(instance,session.schedule,session.checked,anchor,32,index=session.index)
                result=session.solve(core,time_limit=min(3,remaining),max_halo=4096,threads=1)
                trials.append({'anchor':anchor,'core':core,'after':result['cost'],
                    'optimal':result['certified_optimal'],'accepted':result['accepted']})
                if result['accepted']:break
            full=session.audit()
        answer['bfs_probes'].append({'initial_method':method,'before':checked['cost']['total_cost'],
            'after':full['cost']['total_cost'],'local_calls':len(trials),'seconds':time.perf_counter()-start,
            'calls':trials,'note':'First improving BFS32 move only, diagnostic budget 10s, not a predeclared portfolio benchmark.'})
    shared=ROOT/'results/orbit-domain-2026-11-01/scale/shared'
    for name in ['braided588','braided5882']:
        instance=c2.Instance.from_dict(json.loads((shared/f'{name}.c2.json').read_text()))
        seed=rescale_greedy(instance);checked=engine.evaluate(instance,seed);index=d.GraphIndex(instance)
        anchor=next(v for v in instance.topo if seed['vertices'][v][0]>=0)
        for k in [1,2,4]:
            paths=select_paths(instance,seed,checked,anchor,k,index=index)
            start=time.perf_counter()
            reduced=d.reduce_domain(instance,seed,checked,paths.core,len(instance.nodes),index=index,_resident=True)
            assert reduced is not None
            answer['unbounded_halo_audits'].append({'name':name,'requested_paths':k,
                'core_nodes':len(paths.core),'halo_nodes':len(reduced.halo),'proxy_nodes':len(reduced.proxies),
                'reduced_nodes':len(reduced.instance.nodes),'reduction_seconds':time.perf_counter()-start,
                'ilp_called':False,'note':'Structural extraction only; no MILP model construction or solve.'})
    (BASE/'diagnostics.json').write_text(json.dumps(answer,indent=2)+'\n')
    print(json.dumps(answer,indent=2))


if __name__=='__main__':main()
