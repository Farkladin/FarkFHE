#!/usr/bin/env python3
"""Static coordinate footprint/query audit and matched rectangle-search pilots."""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import sys
import time

import c2_reference as c2
import c2_domains as d
from c2_regions import RegionMap,RectangleSampler
from compare_orbit_domain import timed_process,verify_earth
from c2_to_earth import emit_plan

ROOT=Path(__file__).resolve().parents[1]


def distribution(values):
    return {'min':min(values),'mean':statistics.fmean(values),'max':max(values)} if values else None


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ROOT/'results/regions-2026-11-01')
    parser.add_argument('--seconds',type=float,default=15)
    args=parser.parse_args();args.output=args.output.resolve();args.output.mkdir(parents=True,exist_ok=True)
    engine=c2.Engine(ROOT/'build-release/farkfhe-c2')
    report={'mapping':[],'workloads':[]}
    def save():(args.output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    large=ROOT/'results/orbit-domain-2026-11-01/scale/shared'
    for name in ['braided588','braided5882']:
        instance=c2.Instance.from_dict(json.loads((large/f'{name}.c2.json').read_text()))
        index=d.GraphIndex(instance)
        for axis in ['node','mul']:
            mapping=RegionMap(instance,index=index,axis=axis)
            (args.output/f'{name}.{axis}.map.json').write_text(json.dumps(mapping.record())+'\n')
            for mode in ['iid','walk']:
                sampler=RectangleSampler(mapping,widths=[8,16,32],heights=[1,2,4],seed=20261101,mode=mode)
                statuses={};sizes=[];start=time.perf_counter()
                for _ in range(1000):
                    rectangle,_=sampler.next();region=mapping.query(rectangle,max_nodes=128)
                    statuses[region.status]=statuses.get(region.status,0)+1;sizes.append(region.selected_nodes)
                elapsed=time.perf_counter()-start
                report['mapping'].append({'name':name,'axis':axis,'sampling':mode,**mapping.statistics(),
                    'query_count':1000,'sampling_and_query_seconds':elapsed,
                    'mean_sampling_and_query_us':elapsed*1e6/1000,
                    'selected_node_counts':distribution(sizes),'proposal_statuses':statuses,
                    'note':'Coordinate/index memory only, excludes shared graph/native state and bounded cache. No ILP calls.'})
                save()
    small=ROOT/'results/asymmetric-2026-10-31/shared'
    for name,shared in [('braided8',small),('braided5882',large)]:
        instance_path=shared/f'{name}.c2.json';instance=c2.Instance.from_dict(json.loads(instance_path.read_text()))
        document_path=shared/f'{name}.json';document=json.loads(document_path.read_text())
        for mode in ['bfs32','region-iid','region-walk']:
            tag=f'{name}.{mode}';output=args.output/f'{tag}.json'
            command=[sys.executable,ROOT/'tools/solve_c2_domains.py',instance_path,'--engine',engine.path,
                '--seed-policy','rescale-greedy','--execution','resident','--threads','1',
                '--selection','candidate' if mode=='bfs32' else 'region','--domain-nodes','32',
                '--region-axis','node','--region-widths','8','16','32','--region-heights','1','2','4',
                '--region-random-seed','20261101','--region-sampling','iid' if mode=='bfs32' else mode.split('-')[1],
                '--region-proposals','10000','--region-max-nodes','128','--max-halo','512',
                '--passes','1000','--local-seconds','3','--total-seconds',str(args.seconds),
                '--deadline',str(time.monotonic()+args.seconds),'--compact-report','--output',output]
            print('START',tag,flush=True)
            measured=timed_process(command,args.output/f'{tag}.log',args.seconds+30)
            if measured['exit_code']!=0:raise RuntimeError(f'{tag} failed: {measured}')
            detail=json.loads(output.read_text());verify_start=time.perf_counter()
            checked=engine.evaluate(instance,detail['schedule']);assert checked['feasible']
            assert checked['cost']['total_cost']==detail['final']['cost']['total_cost']
            emitted,preparation=emit_plan(document,detail['schedule'],checked)
            earth=args.output/f'{tag}.mlir';earth.write_text(emitted)
            foreign=verify_earth(earth,document_path,shared/'management-profile.json',args.output/f'{tag}.validated.json')
            assert foreign['management_cost']==checked['cost']['total_cost']+preparation
            row={'name':name,'method':mode,'nodes':len(instance.nodes),'instance_sha256':instance.digest(),
                'command':list(map(str,command)),**measured,'budget_seconds':args.seconds,
                'initial_cost':detail['initial']['cost']['total_cost'],'final_cost':checked['cost']['total_cost'],
                'common_cost':foreign['management_cost'],'seed_seconds':detail['seed_seconds'],
                'initialization_seconds':detail['initialization_seconds'],'local_seconds':detail['wall_seconds'],
                'audit_seconds':detail['final_audit_seconds'],'verification_seconds':time.perf_counter()-verify_start,
                'statistics':detail['statistics'],'region_map':detail.get('region_map'),
                'region_counts':detail.get('region_counts'),'region_selection_seconds':detail.get('region_selection_seconds'),
                'halo_limited_calls':sum(c['solver']['status']=='halo_limit' for c in detail['calls']),
                'ideal_arithmetic_check':foreign['ideal_arithmetic_check']}
            report['workloads'].append(row);save()
            print('DONE',tag,row['final_cost'],row['statistics']['local_calls'],row['statistics']['termination'],flush=True)
    files=['tools/c2_regions.py','tools/solve_c2_domains.py','tools/c2_domains.py','tools/c2_reference.py',
           'tools/check_c2_regions.py','build-release/farkfhe-c2']
    (args.output/'provenance.json').write_text(json.dumps({'python':sys.version,'solver_threads':1,
        'file_sha256':{f:hashlib.sha256((ROOT/f).read_bytes()).hexdigest() for f in files},
        'notes':['Static node-depth/lane mapping independent of the incumbent.',
            'Region core selection uses a sparse coordinate query, not BFS. Halo extraction still uses DAG dependencies.',
            'Random samples/finite proposal budgets are not convergence certificates.',
            'Single-seed sequential observations, not repeated statistical or broad workload evaluation.']},indent=2)+'\n')
    print('COMPLETED',flush=True)


if __name__=='__main__':main()
