#!/usr/bin/env python3
"""Offline induced-path diagnostics; never included in optimizer timings."""
import json
from pathlib import Path
import random
import statistics
import sys
import c2_reference as c2
import c2_domains as d
from c2_chains import ChainIndex,select_chain_domain
from c2_seed import rescale_greedy

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'results/chains-2026-11-01'


def longest_path(instance,index,core):
    values={}
    for v in sorted(core,key=index.rank.__getitem__):
        values[v]=1+max((values.get(p,0) for p in instance.nodes[v].operands),default=0)
    return max(values.values(),default=0)


def dist(values):return {'min':min(values),'mean':statistics.fmean(values),'max':max(values)}


def main():
    sys.path.insert(0,str(ROOT/'tests'))
    from test_c2_chains import comb
    engine=c2.Engine(ROOT/'build-release/farkfhe-c2');report={'controlled':[],'large':[],'workloads':[]}
    instance,seed,checked=comb(256);index=d.GraphIndex(instance);chains=ChainIndex(instance,index=index)
    for k in [0,1,2,4]:
        core=(d.select_domain(instance,seed,checked,128,32,index=index) if k==0 else
              select_chain_domain(instance,seed,checked,128,k,chains=chains,node_budget=32).core)
        report['controlled'].append({'method':'bfs32' if k==0 else f'chain{k}','core_nodes':len(core),
            'depth_span':max(chains.depth[v] for v in core)-min(chains.depth[v] for v in core)+1,
            'longest_induced_path_nodes':longest_path(instance,index,core),
            'actual_chains':len({chains.chain_id[v] for v in core})})
    for name in ['braided588','braided5882']:
        instance=c2.Instance.from_dict(json.loads((ROOT/'results/orbit-domain-2026-11-01/scale/shared'/f'{name}.c2.json').read_text()))
        seed=rescale_greedy(instance);checked=engine.evaluate(instance,seed);index=d.GraphIndex(instance);chains=ChainIndex(instance,index=index)
        anchors=random.Random(20261101).sample(list(range(1,len(instance.nodes))),200)
        for k in [0,1,2,4]:
            cores=[d.select_domain(instance,seed,checked,v,32,index=index) if k==0 else
                select_chain_domain(instance,seed,checked,v,k,chains=chains,node_budget=32).core for v in anchors]
            report['large'].append({'name':name,'method':'bfs32' if k==0 else f'chain{k}',
                'core_nodes':dist([len(c) for c in cores]),
                'longest_induced_path_nodes':dist([longest_path(instance,index,c) for c in cores]),
                'note':'Offline structural diagnostic on the same 200 anchors; no optimizer timing claims.'})
    for name in ['closed8','braided8']:
        instance=c2.Instance.from_dict(json.loads((ROOT/'results/asymmetric-2026-10-31/shared'/f'{name}.c2.json').read_text()))
        index=d.GraphIndex(instance)
        for k in [0,1,2,4]:
            method='bfs32' if k==0 else f'chain{k}'
            detail=json.loads((BASE/f'{name}.{method}.json').read_text())
            report['workloads'].append({'name':name,'method':method,
                'longest_induced_path_nodes':dist([longest_path(instance,index,c['domain']) for c in detail['calls']])})
    (BASE/'shape-diagnostics.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
