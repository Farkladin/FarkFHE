#!/usr/bin/env python3
"""Compare C2 search on real imported programs with explicit budgets/metrics."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import time

import c2_reference as c2
import c2_domains as local

ROOT=Path(__file__).resolve().parents[1]


def native(engine,instance,arguments,*,seed=None,timeout=60):
    started=time.perf_counter()
    result=subprocess.run([engine.path,*map(str,arguments)],
        input=instance.transport()+(c2.schedule_transport(instance,seed) if seed else ''),
        capture_output=True,text=True,timeout=timeout)
    if result.returncode:raise RuntimeError(result.stderr)
    answer=json.loads(result.stdout);answer['wall_seconds']=time.perf_counter()-started
    if answer['feasible']:
        checked=engine.evaluate(instance,answer['schedule'])
        if not checked['feasible'] or checked['cost']!=answer['cost']:raise RuntimeError('invalid native workload schedule')
    return answer


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--imports',type=Path,default=ROOT/'results/nonmatrix-2026-10-31/imports.json')
    p.add_argument('--output',type=Path,default=ROOT/'results/nonmatrix-2026-10-31/benchmark')
    p.add_argument('--engine',type=Path,default=ROOT/'build-release/farkfhe-c2')
    p.add_argument('--cases',nargs='+');p.add_argument('--global-seconds',type=float,default=180)
    p.add_argument('--global-max-nodes',type=int,default=200)
    p.add_argument('--local-seconds',type=float,default=1);p.add_argument('--total-local-seconds',type=float,default=10)
    p.add_argument('--passes',type=int,default=2);p.add_argument('--seed-evaluations',type=int,default=1000)
    p.add_argument('--reference-only',action='store_true',help='Update only selected full ILPs in an existing report; retain search run provenance.')
    args=p.parse_args();args.output.mkdir(parents=True,exist_ok=True);engine=c2.Engine(args.engine)
    report={'schema':'farkfhe.nonmatrix-benchmark.v1','configuration':{k:str(v) if isinstance(v,Path) else v for k,v in vars(args).items()},
            'engine_sha256':engine.sha256,'rows':[],'scope':'Packed source DAG management-cost experiment, synthetic costs and declared scale contract. Not encrypted execution latency/accuracy.'}
    imported=json.loads(args.imports.read_text())['rows']
    def save():
        (args.output/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    if args.reference_only:
        report=json.loads((args.output/'report.json').read_text())
        if report['engine_sha256']!=engine.sha256:raise ValueError('reference update requires the same recorded engine binary')
        for row in report['rows']:
            if args.cases and row['name'] not in args.cases:continue
            instance=c2.Instance.from_dict(json.loads((args.imports.parent/f'{row["name"]}.c2.json').read_text()))
            if instance.digest()!=row['instance_sha256']:raise ValueError('reference update instance hash mismatch')
            if len(instance.nodes)>args.global_max_nodes:continue
            print(row['name'],'full ILP started',args.global_seconds,flush=True)
            row['reference']=c2.solve(instance,engine,time_limit=args.global_seconds,max_scheduler_work=5000000)
            row['reference_update']={'time_limit':args.global_seconds,'max_nodes':args.global_max_nodes,'engine_sha256':engine.sha256}
            save();print(row['name'],'reference',row['reference']['status'],row['reference']['incumbent_objective'],row['reference']['best_bound'],flush=True)
        return
    for source in imported:
        name=source['name']
        if args.cases and name not in args.cases:continue
        if source['status']!='imported':continue
        path=args.imports.parent/f'{name}.c2.json';instance=c2.Instance.from_dict(json.loads(path.read_text()))
        row={'name':name,'graph':source['graph'],'instance_sha256':instance.digest(),'source_sha256':source['source_sha256'],
             'model_metadata':instance.metadata,'heuristics':{},'import_seconds':source['import_seconds']}
        report['rows'].append(row);start=time.perf_counter()
        try:
            seed=native(engine,instance,['optimize','chain',args.seed_evaluations,8,5000000])
            row['seed_method']='chain'
        except subprocess.TimeoutExpired:
            seed=native(engine,instance,['optimize','greedy',0,0,5000000]);row['seed_method']='greedy_after_chain_timeout'
        row['seed_seconds']=time.perf_counter()-start;row['seed']=seed;save()
        if not seed['feasible']:
            row['status']='seed_not_found';save();continue
        seedfile=args.output/f'{name}.seed.json';seedfile.write_text(json.dumps(seed['schedule'])+'\n')
        print(name,'seed',seed['cost']['total_cost'],round(row['seed_seconds'],2),flush=True)
        try:
            row['heuristics']['native_domain']=native(engine,instance,['optimize','domain',args.seed_evaluations,8,5000000,12,100000,512,'seed'],seed=seed['schedule'])
        except subprocess.TimeoutExpired:row['heuristics']['native_domain']={'status':'process_timeout','feasible':False}
        save()
        for selection in ['candidate','window','hybrid']:
            output=args.output/f'{name}.{selection}.json'
            arguments=[sys.executable,str(ROOT/'tools/solve_c2_domains.py'),str(path),'--engine',engine.path,
                '--initial-schedule',str(seedfile),'--selection',selection,'--local-seconds',str(args.local_seconds),
                '--total-seconds',str(args.total_local_seconds),'--passes',str(args.passes),'--output',str(output)]
            with (args.output/f'{name}.{selection}.log').open('w') as log:
                subprocess.run(arguments,stdout=log,stderr=subprocess.STDOUT,check=True,
                               timeout=args.total_local_seconds+60)
            result=json.loads(output.read_text());checked=engine.evaluate(instance,result['schedule'])
            if not checked['feasible'] or checked['cost']!=result['final']['cost']:raise RuntimeError('invalid local workload schedule')
            row['heuristics'][selection]={'cost':checked['cost'],'wall_seconds':result['wall_seconds'],
                                         'statistics':local.search_statistics(result),'report':str(output)}
            print(name,selection,checked['cost']['total_cost'],round(result['wall_seconds'],2),len(result['calls']),result['termination'],flush=True);save()
        if len(instance.nodes)<=args.global_max_nodes:
            row['reference']=c2.solve(instance,engine,time_limit=args.global_seconds,max_scheduler_work=5000000)
        else:
            row['reference']={'status':'not_run_size_policy','certified_optimal':False,
                              'best_bound':0,'incumbent_objective':None,
                              'reason':f'Configured full-model limit is {args.global_max_nodes} nodes; no timeout or infeasibility claim.'}
        row['status']='completed';save()
        print(name,'reference',row['reference']['status'],row['reference']['incumbent_objective'],row['reference']['best_bound'],flush=True)


if __name__=='__main__':main()
