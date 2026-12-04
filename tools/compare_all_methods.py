#!/usr/bin/env python3
"""Fresh same-seed/time C2 suite; historical C0/C1/external results stay separate."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import c2_reference as c2
from c2_seed import rescale_greedy
from benchmark_matrices import documents
from compare_orbit_domain import timed_process,replay_progress
from c2_to_earth import emit_plan

ROOT=Path(__file__).resolve().parents[1]
DEFAULT=ROOT/'results/all-methods-2026-11-02'


def methods():
    rows=[('bfs12',['--selection','candidate','--domain-nodes','12']),
          ('bfs32',['--selection','candidate','--domain-nodes','32']),
          ('window32',['--selection','window','--domain-nodes','32']),
          ('hybrid32',['--selection','hybrid','--domain-nodes','32'])]
    rows += [(f'kpath{k}',['--selection','kpath','--paths',str(k),'--domain-nodes','32']) for k in [1,2,4]]
    rows += [(f'hld{k}',['--selection','chain','--chain-count',str(k),'--domain-nodes','32']) for k in [1,2,4]]
    rows += [('hld-whole2',['--selection','chain','--chain-count','2','--chain-whole','--domain-nodes','32'])]
    rows += [(f'region-{axis}-{sampling}',['--selection','region','--region-axis',axis,
        '--region-sampling',sampling,'--region-widths','8','16','32','--region-heights','1','2','4',
        '--region-random-seed','20261102','--region-proposals','100000','--region-max-nodes','128'])
        for axis in ['node','mul'] for sampling in ['iid','walk']]
    result=[{'name':n,'kind':'local','solver':'ilp','arguments':a} for n,a in rows]
    result += [{'name':'native-micro12','kind':'local','solver':'native',
                'arguments':['--selection','candidate','--domain-nodes','12','--max-work','100000']}]
    result += [{'name':f'legacy-{mode}','kind':'legacy','mode':mode,'fresh':False} for mode in ['rescale','joint','chain']]
    result += [{'name':'native-greedy-seed','kind':'legacy','mode':'greedy','fresh':True}]
    return result


def prepare(folder,engine):
    folder.mkdir(parents=True,exist_ok=True);cases=[]
    specs=[('matrix2',None),('closed8',ROOT/'results/asymmetric-2026-10-31/shared'),
           ('braided8',ROOT/'results/asymmetric-2026-10-31/shared'),
           ('mnist',ROOT/'results/baselines-2026-10-31/shared'),
           ('braided5882',ROOT/'results/orbit-domain-2026-11-01/scale/shared')]
    for name,source in specs:
        if source:
            doc=json.loads((source/f'{name}.c2.json').read_text())
            for suffix in ['json','mlir']:
                shutil.copyfile(source/f'{name}.{suffix}',folder/f'{name}.{suffix}')
            shutil.copyfile(source/'management-profile.json',folder/f'{name}.profile.json')
        else:
            doc=documents(2,5)[2][1]
            doc['bootstrap_targets']=[{'level':3,'cost':1000}];doc['rescale_cost']=1
            doc['cost_metadata']={'kind':'synthetic','unit':'tick','description':'Unified fixed-price matrix control: bootstrap1000, rescale1.'}
        instance=c2.Instance.from_dict(doc);path=folder/f'{name}.c2.json';path.write_text(json.dumps(doc)+'\n')
        start=time.perf_counter();seed=rescale_greedy(instance);checked=engine.evaluate(instance,seed)
        elapsed=time.perf_counter()-start
        if not checked['feasible']:raise ValueError('invalid shared seed')
        seedfile=folder/f'{name}.seed.json';seedfile.write_text(json.dumps(seed)+'\n')
        row={'name':name,'nodes':len(instance.nodes),'use_edges':len(instance.edges),
             'instance_sha256':instance.digest(),'instance':str(path),'seed':str(seedfile),
             'initial_cost':checked['cost']['total_cost'],'common_seed_preparation_seconds':elapsed,
             'source_kind':'imported HEIR ML' if name=='mnist' else 'synthetic',
             'external_graph_available':source is not None}
        if source:
            graph=json.loads((folder/f'{name}.json').read_text())
            row['external_graph_sha256']=hashlib.sha256((folder/f'{name}.json').read_bytes()).hexdigest()
            row['profile_sha256']=hashlib.sha256((folder/f'{name}.profile.json').read_bytes()).hexdigest()
            row['ideal_arithmetic_supported']=all(n['op']!='constant' or 'literal'in n for n in graph['nodes'])
        else:row['ideal_arithmetic_supported']=False
        cases.append(row)
    (folder/'manifest.json').write_text(json.dumps({'cases':cases},indent=2)+'\n')
    return cases


def verify(case,schedule,engine,folder,tag):
    start=time.perf_counter();instance=c2.Instance.from_dict(json.loads(Path(case['instance']).read_text()))
    checked=engine.evaluate(instance,schedule)
    if not checked['feasible']:raise ValueError('returned plan is infeasible')
    result={'c2_cost':checked['cost']['total_cost'],'counts':checked['cost'],'native_full_check':True}
    if case['external_graph_available']:
        graphpath=folder.parent/'shared'/f"{case['name']}.json"
        graph=json.loads(graphpath.read_text());emitted,prep=emit_plan(graph,schedule,checked)
        earth=folder/f'{tag}.mlir';earth.write_text(emitted);output=folder/f'{tag}.validated.json'
        command=[ROOT/'.venv-baselines/bin/python',ROOT/'integration/baselines/evaluate_earth.py',earth,
                 folder.parent/'shared'/f"{case['name']}.profile.json",output]
        if case['ideal_arithmetic_supported']:command+=['--source-json',graphpath]
        run=subprocess.run(list(map(str,command)),capture_output=True,text=True,timeout=300,
            env={**os.environ,'MPLCONFIGDIR':'/tmp/farkfhe-matplotlib'})
        if run.returncode:raise ValueError(run.stderr[-2000:])
        foreign=json.loads(output.read_text())
        if foreign['management_cost']!=result['c2_cost']+prep:raise ValueError('common-cost mismatch')
        if case['ideal_arithmetic_supported'] and foreign['ideal_arithmetic_check']['status']!='passed':raise ValueError('arithmetic mismatch')
        result.update(common_cost=foreign['management_cost'],foreign_state_check=True,
            ideal_arithmetic_check=foreign.get('ideal_arithmetic_check',{'status':'not_checked','reason':'opaque public constants'}))
    result['verification_seconds']=time.perf_counter()-start
    return result


def cached_references(cases):
    rows=[]
    for relative in ['results/asymmetric-2026-10-31/farkfhe/report.json',
                     'results/baselines-2026-10-31/farkfhe/report.json']:
        for old in json.loads((ROOT/relative).read_text())['rows']:
            for case in cases:
                if old['instance_sha256']==case['instance_sha256'] and 'reference'in old:
                    rows.append({'name':case['name'],'source':relative,'reused':True,
                        'instance_sha256':case['instance_sha256'],'reference':old['reference']})
    return rows


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,default=DEFAULT);p.add_argument('--seconds',type=float,default=10)
    p.add_argument('--cases',nargs='+');p.add_argument('--methods',nargs='+')
    p.add_argument('--resume',action='store_true');p.add_argument('--skip-global',action='store_true')
    args=p.parse_args();args.output=args.output.resolve();shared=args.output/'shared';runs=args.output/'runs'
    runs.mkdir(parents=True,exist_ok=True);engine=c2.Engine(ROOT/'build-release/farkfhe-c2')
    cases=(json.loads((shared/'manifest.json').read_text())['cases'] if args.resume and (shared/'manifest.json').exists()
           else prepare(shared,engine))
    catalogue=methods();known={m['name'] for m in catalogue}
    if args.methods and set(args.methods)-known:p.error('unknown method')
    reportpath=args.output/'report.json'
    report=json.loads(reportpath.read_text()) if args.resume and reportpath.exists() else {
        'cases':cases,'methods':catalogue,'rows':[],'references':cached_references(cases),
        'contract':'Same fixed input/seed, whole-process local budget; common seed preparation timed separately. One thread. Verification outside optimizer budget.'}
    cachepath=args.output/'verification-cache.json'
    verification_cache=json.loads(cachepath.read_text()) if cachepath.exists() else {}
    def save():reportpath.write_text(json.dumps(report,indent=2)+'\n')
    done={(r['case'],r['method']) for r in report['rows']}
    for case in cases:
        if args.cases and case['name'] not in args.cases:continue
        instance=c2.Instance.from_dict(json.loads(Path(case['instance']).read_text()))
        for method in catalogue:
            name=method['name']
            if args.methods and name not in args.methods or (case['name'],name) in done:continue
            tag=f"{case['name']}.{name}";output=runs/f'{tag}.json';progress=runs/f'{tag}.progress.jsonl'
            # Safe resume: never reuse partial outputs of an unrecorded run.
            for old in [output,progress]:
                if old.exists():old.unlink()
            if method['kind']=='local':
                command=[sys.executable,ROOT/'tools/solve_c2_domains.py',case['instance'],'--engine',engine.path,
                    '--initial-schedule',case['seed'],'--execution','resident','--solver',method['solver'],
                    '--threads','1','--passes','100000','--max-halo','512','--local-seconds','3',
                    '--total-seconds',str(args.seconds),'--deadline',str(time.monotonic()+args.seconds),
                    '--compact-report','--save-initial-schedule',case['seed'],'--progress',progress,
                    '--output',output,*method['arguments']]
                timeout=args.seconds+30
            else:
                command=[sys.executable,ROOT/'tools/run_c2_legacy_compare.py',case['instance'],
                    '--engine',engine.path,'--seed',case['seed'],'--mode',method['mode'],'--output',output]
                if method['fresh']:command.append('--fresh')
                timeout=args.seconds
            print('START',tag,flush=True)
            row={'case':case['name'],'method':name,'kind':method['kind'],'budget_seconds':args.seconds,
                'nodes':case['nodes'],'instance_sha256':case['instance_sha256'],'initial_cost':case['initial_cost'],
                'command':list(map(str,command))}
            row.update(timed_process(command,runs/f'{tag}.log',timeout))
            answer=None
            try:
                if output.exists():
                    try:answer=json.loads(output.read_text())
                    except json.JSONDecodeError:pass
                recovered=False
                if method['kind']=='local' and answer is None:
                    answer=replay_progress(progress,instance,engine);recovered=answer is not None
                if answer is None:raise ValueError('no final report or recoverable validated incumbent')
                if 'schedule' not in answer:
                    row['optimizer_returned']=answer.get('optimizer_returned',False)
                    row['termination']=answer.get('status')
                    raise ValueError(f"legacy optimizer returned no schedule ({answer.get('status')}); initial checkpoint is not an optimizer result")
                fingerprint_start=time.perf_counter()
                schedule_hash=hashlib.sha256(json.dumps(answer['schedule'],sort_keys=True,separators=(',',':')).encode()).hexdigest()
                cache_key=':'.join([case['instance_sha256'],engine.sha256,
                    case.get('external_graph_sha256','native-only'),case.get('profile_sha256',''),schedule_hash])
                row['schedule_sha256']=schedule_hash
                if cache_key in verification_cache:
                    cached=verification_cache[cache_key]
                    row.update({k:v for k,v in cached['validation'].items() if k!='verification_seconds'})
                    row.update(verification_seconds=time.perf_counter()-fingerprint_start,
                        verification_mode='reused_identical_schedule',verification_source=cached['tag'])
                else:
                    validation=verify(case,answer['schedule'],engine,runs,tag)
                    validation['verification_seconds']=time.perf_counter()-fingerprint_start
                    row.update(validation,verification_mode='fresh_native_and_foreign')
                    verification_cache[cache_key]={'tag':tag,'validation':validation}
                    cachepath.write_text(json.dumps(verification_cache,indent=2)+'\n')
                row['status']='recovered_valid_incumbent' if recovered else 'validated'
                if method['kind']=='local':
                    row.update(statistics=answer['statistics'],local_seconds=answer['wall_seconds'],
                        seed_seconds=answer['seed_seconds'],initialization_seconds=answer['initialization_seconds'],
                        final_audit_seconds=answer.get('final_audit_seconds'),termination=answer['termination'],
                        local_time_is_lower_bound=answer.get('local_time_is_lower_bound',False),
                        inflight_local_call=answer.get('inflight_local_call',False))
                    row['ilp_solve_seconds']=sum(c.get('timing',{}).get('solver_seconds',0) for c in answer['calls']) if method['solver']=='ilp' else None
                    row['actual_ilp_calls']=sum(c['solver'].get('model_variables') is not None for c in answer['calls']) if method['solver']=='ilp' else 0
                    row['halo_limited_calls']=sum(c['solver']['status']=='halo_limit' for c in answer['calls'])
                    for key in ['execution','region_map','region_counts','region_selection_seconds','chain_map']:
                        if key in answer:row[key]=answer[key]
                else:
                    result=answer['result'];row.update(optimizer_returned=True,
                        optimizer_seconds=answer['optimizer_seconds'],initialization_seconds=answer['initialization_seconds'],
                        termination=answer['status'],evaluations=result.get('evaluations'),
                        accepted_moves=result.get('accepted_moves'),accepted_chains=result.get('accepted_chains'))
                if not method.get('fresh') and row['c2_cost']>case['initial_cost']:raise ValueError('same-seed method worsened incumbent')
            except Exception as error:
                row.update(status='no_verified_optimizer_result',diagnostic=str(error),fallback_seed_cost=case['initial_cost'])
            report['rows'].append(row);save()
            print('DONE',tag,row['status'],row.get('c2_cost'),round(row['process_seconds'],2),flush=True)
    if not args.skip_global:
        existing={r['name'] for r in report['references']}
        for case in cases:
            if case['name'] in existing or args.cases and case['name'] not in args.cases:continue
            if case['nodes']>2000:
                report['references'].append({'name':case['name'],'status':'not_run_size_policy','max_nodes':2000});save();continue
            output=args.output/f"global-{case['name']}.json"
            command=[sys.executable,ROOT/'tools/run_c2_global_compare.py',case['instance'],'--engine',engine.path,'--seconds','180','--output',output]
            print('GLOBAL',case['name'],flush=True)
            measured=timed_process(command,args.output/f"global-{case['name']}.log",240)
            row={'name':case['name'],'reused':False,**measured}
            if output.exists():row.update(json.loads(output.read_text()))
            else:row['status']='no_reference_result'
            report['references'].append(row);save()
    files=['tools/compare_all_methods.py','tools/run_c2_legacy_compare.py','tools/run_c2_global_compare.py',
        'tools/solve_c2_domains.py','tools/c0_reference.py','tools/c1_reference.py','tools/c2_reference.py',
        'tools/c2_domains.py','tools/c2_paths.py','tools/c2_regions.py','tools/c2_chains.py','build-release/farkfhe-c2']
    (args.output/'provenance.json').write_text(json.dumps({'python':sys.version,'solver_threads':1,
        'file_sha256':{f:hashlib.sha256((ROOT/f).read_bytes()).hexdigest() for f in files},
        'measurement':'Sequential one-observation runs. Same shared seed, its one-time construction timed separately. All startup/preprocessing/seed loading/native validation inside each local process budget. Final audits/reporting use cleanup grace.'},indent=2)+'\n')
    print('COMPLETED',flush=True)


if __name__=='__main__':main()
