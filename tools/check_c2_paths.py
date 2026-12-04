#!/usr/bin/env python3
"""Bounded experiment of full-path unions, with no path-length truncation."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

import c2_reference as c2
import c2_domains as d
from c2_paths import long_diamond,select_paths
from c2_seed import rescale_greedy
from compare_orbit_domain import timed_process,verify_earth
from c2_to_earth import emit_plan

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ROOT/'results/kpath-check-2026-11-01')
    parser.add_argument('--seconds',type=float,default=20)
    args=parser.parse_args();args.output=args.output.resolve();args.output.mkdir(parents=True,exist_ok=True)
    engine=c2.Engine(ROOT/'build-release/farkfhe-c2')
    report={'witness':[],'workloads':[],'large_structure':[]}
    def save():
        (args.output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    for length in [0,16,64,256,1024]:
        instance,seed,resets=long_diamond(length);checked=engine.evaluate(instance,seed)
        source=args.output/f'diamond{length}.json';source.write_text(json.dumps(instance.as_dict())+'\n')
        (args.output/f'diamond{length}.seed.json').write_text(json.dumps(seed)+'\n')
        reference=c2.solve(instance,engine,time_limit=10,threads=1,max_scheduler_work=0)
        ref={key:reference[key] for key in ['status','certified_optimal','incumbent_objective','best_bound','runtime_seconds']}
        for mode in ['bfs32','path1','path2']:
            started=time.perf_counter()
            with d.DomainSession(instance,engine,seed,checked) as session:
                initialization=time.perf_counter()-started;path=None
                selection_start=time.perf_counter()
                if mode=='bfs32':core=d.select_domain(instance,seed,checked,resets[0],32,index=session.index)
                else:path=select_paths(instance,seed,checked,resets[0],int(mode[-1]),index=session.index);core=path.core
                selection_seconds=time.perf_counter()-selection_start
                local_start=time.perf_counter();answer=session.solve(core,time_limit=10,max_halo=10000,threads=1)
                local_seconds=time.perf_counter()-local_start
                audit_start=time.perf_counter();full=session.audit();audit_seconds=time.perf_counter()-audit_start
                row={'branch_length':length,'nodes':len(instance.nodes),'method':mode,
                    'instance_sha256':instance.digest(),'initial_cost':checked['cost']['total_cost'],
                    'final_cost':answer['cost'],'conditional_optimal':answer['certified_optimal'],
                    'status':answer['status'],'local_calls':1,'accepted_improvements':int(answer['accepted']),
                    'last_improvement_step':1 if answer['accepted'] else None,
                    'initialization_seconds':initialization,'selection_seconds':selection_seconds,
                    'local_seconds':local_seconds,'audit_seconds':audit_seconds,'timing':answer['timing'],
                    'sizes':{key:answer.get(key) for key in ['core_nodes','reduced_nodes','fixed_halo_nodes','proxy_nodes','use_edges','model_variables','model_constraints']},
                    'paths':path.record() if path else None,'reference':ref,'final_feasible':full['feasible']}
                report['witness'].append(row);save()
                assert row['conditional_optimal'],row
                assert row['final_cost']==(1001 if mode=='path2' or length==0 and mode=='bfs32' else 2000),row
                print('WITNESS',length,mode,answer['cost'],round(local_seconds,3),flush=True)
    shared=ROOT/'results/asymmetric-2026-10-31/shared'
    references=json.loads((ROOT/'results/asymmetric-2026-10-31/farkfhe/report.json').read_text())['rows']
    for name in ['closed8','braided8']:
        instance_path=shared/f'{name}.c2.json';instance=c2.Instance.from_dict(json.loads(instance_path.read_text()))
        document_path=shared/f'{name}.json';document=json.loads(document_path.read_text())
        old=next(r for r in references if r['name']==name)
        assert instance.digest()==old['instance_sha256']
        for mode in ['bfs32','path1','path2','path4']:
            tag=f'{name}.{mode}';output=args.output/f'{tag}.json'
            command=[sys.executable,ROOT/'tools/solve_c2_domains.py',instance_path,
                '--engine',engine.path,'--seed-policy','rescale-greedy','--execution','resident',
                '--selection','candidate' if mode=='bfs32' else 'kpath',
                '--paths','2' if mode=='bfs32' else mode[-1],'--domain-nodes','32',
                '--max-halo','4096','--threads','1','--passes','1000','--local-seconds','3',
                '--total-seconds',str(args.seconds),'--deadline',str(time.monotonic()+args.seconds),
                '--compact-report','--output',output]
            print('START',tag,flush=True)
            measured=timed_process(command,args.output/f'{tag}.log',args.seconds+30)
            if measured['exit_code']!=0:raise RuntimeError(f'{tag} failed: {measured}')
            detail=json.loads(output.read_text());checked=engine.evaluate(instance,detail['schedule'])
            assert checked['feasible'] and checked['cost']['total_cost']==detail['final']['cost']['total_cost']
            verify_start=time.perf_counter()
            emitted,preparation=emit_plan(document,detail['schedule'],checked)
            earth=args.output/f'{tag}.mlir';earth.write_text(emitted)
            foreign=verify_earth(earth,document_path,shared/'management-profile.json',args.output/f'{tag}.validated.json')
            assert foreign['management_cost']==checked['cost']['total_cost']+preparation
            row={'name':name,'method':mode,'nodes':len(instance.nodes),'instance_sha256':instance.digest(),
                'command':list(map(str,command)),**measured,'budget_seconds':args.seconds,
                'initial_cost':detail['initial']['cost']['total_cost'],'final_cost':checked['cost']['total_cost'],
                'common_cost':foreign['management_cost'],'reference':old['reference'],
                'initialization_seconds':detail['initialization_seconds'],'seed_seconds':detail['seed_seconds'],
                'local_seconds':detail['wall_seconds'],'audit_seconds':detail['final_audit_seconds'],
                'verification_seconds':time.perf_counter()-verify_start,'statistics':detail['statistics'],
                'ideal_arithmetic_check':foreign['ideal_arithmetic_check'],
                'halo_limited_calls':sum(c['solver']['status']=='halo_limit' for c in detail['calls'])}
            report['workloads'].append(row);save()
            print('DONE',tag,row['final_cost'],row['statistics']['local_calls'],round(row['local_seconds'],2),flush=True)
    large=ROOT/'results/orbit-domain-2026-11-01/scale/shared'
    for name in ['braided588','braided5882']:
        instance=c2.Instance.from_dict(json.loads((large/f'{name}.c2.json').read_text()))
        seed=rescale_greedy(instance);checked=engine.evaluate(instance,seed);index=d.GraphIndex(instance)
        anchor=next(v for v in instance.topo if seed['vertices'][v][0]>=0)
        for k in [1,2,4]:
            start=time.perf_counter();paths=select_paths(instance,seed,checked,anchor,k,index=index)
            selection_seconds=time.perf_counter()-start
            reduced=d.reduce_domain(instance,seed,checked,paths.core,4096,index=index,_resident=True)
            report['large_structure'].append({'name':name,'nodes':len(instance.nodes),'requested_paths':k,
                'actual_paths':len(paths.paths),'path_lengths':[len(p) for p in paths.paths],
                'core_nodes':len(paths.core),'selection_seconds':selection_seconds,
                'resource_halo_limit':4096,'reduction_status':'fits' if reduced else 'halo_limit',
                'reduced_nodes':len(reduced.instance.nodes) if reduced else None,
                'ilp_called':False,'phase':'structural audit only; no cost result'})
            save()
    files=['tools/c2_paths.py','tools/solve_c2_domains.py','tools/c2_domains.py','tools/c2_reference.py',
           'tools/check_c2_paths.py','build-release/farkfhe-c2']
    (args.output/'provenance.json').write_text(json.dumps({'python':sys.version,'solver_threads':1,
        'file_sha256':{f:hashlib.sha256((ROOT/f).read_bytes()).hexdigest() for f in files},
        'notes':['Experimental deterministic structural path unions; default BFS behavior unchanged.',
            'No path length cap. Resource cap refuses whole neighborhoods without shortening paths.',
            'No chain transfer tables, deletion probes, adaptive-k scheduling or learned selector implemented.',
            'Single sequential observations; medium pilots are time-bounded, large inputs only structurally audited.']},indent=2)+'\n')
    print('COMPLETED',flush=True)


if __name__=='__main__':main()
