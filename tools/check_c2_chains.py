#!/usr/bin/env python3
"""Audit static HLD metadata and compare same-node-budget chain neighborhoods."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import statistics
import sys
import time

import c2_reference as c2
import c2_domains as d
from c2_chains import ChainIndex,select_chain_domain
from c2_seed import rescale_greedy
from compare_orbit_domain import timed_process,verify_earth
from c2_to_earth import emit_plan

ROOT=Path(__file__).resolve().parents[1]
def dist(values):return {'min':min(values),'mean':statistics.fmean(values),'max':max(values)} if values else None


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--seconds',type=float,default=10)
    p.add_argument('--output',type=Path,default=ROOT/'results/chains-2026-11-01')
    args=p.parse_args();args.output=args.output.resolve();args.output.mkdir(parents=True,exist_ok=True)
    engine=c2.Engine(ROOT/'build-release/farkfhe-c2');report={'large_selection':[],'workloads':[]}
    def save():(args.output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    large=ROOT/'results/orbit-domain-2026-11-01/scale/shared'
    for name in ['braided588','braided5882']:
        instance=c2.Instance.from_dict(json.loads((large/f'{name}.c2.json').read_text()))
        seed=rescale_greedy(instance);checked=engine.evaluate(instance,seed);index=d.GraphIndex(instance)
        chains=ChainIndex(instance,index=index)
        anchors=random.Random(20261101).sample(list(range(1,len(instance.nodes))),200)
        for k in [0,1,2,4]:
            sizes=[];spans=[];counts=[];start=time.perf_counter()
            for anchor in anchors:
                core=(d.select_domain(instance,seed,checked,anchor,32,index=index) if k==0 else
                    select_chain_domain(instance,seed,checked,anchor,k,chains=chains,node_budget=32).core)
                sizes.append(len(core));spans.append(max(chains.depth[v] for v in core)-min(chains.depth[v] for v in core)+1)
                counts.append(len({chains.chain_id[v] for v in core}))
            elapsed=time.perf_counter()-start
            report['large_selection'].append({'name':name,'nodes':len(instance.nodes),
                'method':'bfs32' if k==0 else f'chain{k}','chain_index':chains.statistics(),
                'selection_count':len(anchors),'selection_seconds':elapsed,
                'mean_selection_us':elapsed*1e6/len(anchors),'core_nodes':dist(sizes),
                'depth_span':dist(spans),'actual_chains':dist(counts),'ilp_called':False})
            save()
    shared=ROOT/'results/asymmetric-2026-10-31/shared'
    for name in ['closed8','braided8']:
        path=shared/f'{name}.c2.json';instance=c2.Instance.from_dict(json.loads(path.read_text()))
        index=d.GraphIndex(instance);chains=ChainIndex(instance,index=index)
        document_path=shared/f'{name}.json';document=json.loads(document_path.read_text())
        for k in [0,1,2,4]:
            mode='bfs32' if k==0 else f'chain{k}';tag=f'{name}.{mode}';output=args.output/f'{tag}.json'
            command=[sys.executable,ROOT/'tools/solve_c2_domains.py',path,'--engine',engine.path,
                '--seed-policy','rescale-greedy','--selection','candidate' if k==0 else 'chain',
                '--chain-count',str(max(1,k)),'--domain-nodes','32','--max-halo','512',
                '--threads','1','--passes','1000','--local-seconds','3',
                '--total-seconds',str(args.seconds),'--deadline',str(time.monotonic()+args.seconds),
                '--compact-report','--output',output]
            print('START',tag,flush=True)
            measured=timed_process(command,args.output/f'{tag}.log',args.seconds+30)
            if measured['exit_code']!=0:raise RuntimeError(f'{tag}: {measured}')
            detail=json.loads(output.read_text());verify_start=time.perf_counter()
            checked=engine.evaluate(instance,detail['schedule']);assert checked['feasible']
            emitted,preparation=emit_plan(document,detail['schedule'],checked)
            earth=args.output/f'{tag}.mlir';earth.write_text(emitted)
            foreign=verify_earth(earth,document_path,shared/'management-profile.json',args.output/f'{tag}.validated.json')
            assert foreign['management_cost']==checked['cost']['total_cost']+preparation
            scopes=[c['domain'] for c in detail['calls']]
            row={'name':name,'method':mode,'instance_sha256':instance.digest(),'nodes':len(instance.nodes),
                'command':list(map(str,command)),**measured,'budget_seconds':args.seconds,
                'initial_cost':detail['initial']['cost']['total_cost'],'final_cost':checked['cost']['total_cost'],
                'common_cost':foreign['management_cost'],'statistics':detail['statistics'],
                'initialization_seconds':detail['initialization_seconds'],'seed_seconds':detail['seed_seconds'],
                'local_seconds':detail['wall_seconds'],'audit_seconds':detail['final_audit_seconds'],
                'verification_seconds':time.perf_counter()-verify_start,
                'depth_span':dist([max(chains.depth[v] for v in core)-min(chains.depth[v] for v in core)+1 for core in scopes]),
                'actual_chains':dist([len({chains.chain_id[v] for v in core}) for core in scopes]),
                'ideal_arithmetic_check':foreign['ideal_arithmetic_check']}
            report['workloads'].append(row);save()
            print('DONE',tag,row['final_cost'],row['statistics']['local_calls'],flush=True)
    files=['tools/c2_chains.py','tools/solve_c2_domains.py','tools/c2_domains.py','tools/c2_reference.py',
           'tools/check_c2_chains.py','build-release/farkfhe-c2']
    (args.output/'provenance.json').write_text(json.dumps({'python':sys.version,'solver_threads':1,
        'file_sha256':{f:hashlib.sha256((ROOT/f).read_bytes()).hexdigest() for f in files},
        'notes':['HLD applies only to a static primary-parent forest. No original DAG edge is deleted.',
            'Chain count caps width; domain-nodes is a separate shared total-node budget.',
            'Whole-chain mode is separately tested and has no per-chain hop cap.',
            'Single sequential observations; large inputs only audited for selection, not optimized here.']},indent=2)+'\n')
    print('COMPLETED',flush=True)


if __name__=='__main__':main()
