#!/usr/bin/env python3
"""C2 candidate domains + conditional optimal/improving local replacement."""
import argparse
import copy
from contextlib import ExitStack
from itertools import zip_longest
import json
import math
from pathlib import Path
import time

import c2_reference as c2
import c2_domains as local


def main():
    entered=time.monotonic()
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('instance',type=Path);p.add_argument('--engine',type=Path,required=True)
    p.add_argument('--solver',choices=['ilp','native','orbit','orbit-pre'],default='ilp')
    p.add_argument('--selection',choices=['candidate','window','hybrid','kpath','region','chain'],default='candidate')
    p.add_argument('--paths',type=int,default=2,help='Experimental full-path union count; no path length cap.')
    p.add_argument('--chain-count',type=int,default=2,help='Maximum simultaneously admitted heavy/light chains.')
    p.add_argument('--chain-whole',action='store_true',help='Expand admitted chains without the shared domain-nodes budget; halo resource limits still apply.')
    p.add_argument('--initial-schedule',type=Path)
    p.add_argument('--seed-evaluations',type=int,default=1000)
    p.add_argument('--domain-nodes',type=int,default=12);p.add_argument('--max-halo',type=int,default=512)
    p.add_argument('--window-nodes',type=int);p.add_argument('--window-stride',type=int)
    p.add_argument('--max-work',type=int,default=100000);p.add_argument('--local-seconds',type=float,default=3)
    p.add_argument('--total-seconds',type=float,default=30);p.add_argument('--passes',type=int,default=2)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--seed-policy',choices=['chain','rescale-greedy'],default='chain')
    p.add_argument('--threads',type=int)
    p.add_argument('--deadline',type=float,help='Absolute monotonic optimization deadline shared with the parent runner.')
    p.add_argument('--progress',type=Path)
    p.add_argument('--save-initial-schedule',type=Path)
    p.add_argument('--compact-report',action='store_true')
    p.add_argument('--execution',choices=['resident','stateless'],default='resident',
                   help='Resident delta execution is the ILP default; stateless is the reference path.')
    p.add_argument('--max-local-calls',type=int,help='Optional completed-call budget for reproducible diagnostics.')
    p.add_argument('--audit-every',type=int,default=0,help='Optional full audit every N committed changes; final audit is mandatory.')
    p.add_argument('--region-axis',choices=['node','mul'],default='node')
    p.add_argument('--region-widths',type=int,nargs='+',default=[16])
    p.add_argument('--region-heights',type=int,nargs='+',default=[2])
    p.add_argument('--region-max-nodes',type=int,default=128,help='Reject an oversized whole rectangle; never truncate its membership.')
    p.add_argument('--region-proposals',type=int,default=1000,help='Total random rectangle attempts, including skipped/empty regions.')
    p.add_argument('--region-sampling',choices=['iid','walk'],default='iid')
    p.add_argument('--region-random-seed',type=int,default=0)
    p.add_argument('--region-restart',type=float,default=0.2)
    p.add_argument('--save-region-map',type=Path)
    args=p.parse_args()
    args.window_nodes=args.window_nodes if args.window_nodes is not None else args.domain_nodes
    args.window_stride=args.window_stride if args.window_stride is not None else max(1,args.window_nodes//2)
    uses_node_budget=not (args.selection=='region' or args.selection=='chain' and args.chain_whole)
    if min(args.domain_nodes,args.max_halo,args.max_work,args.passes)<1 or uses_node_budget and args.max_halo<args.domain_nodes or args.seed_evaluations<0 or not all(math.isfinite(v) and v>0 for v in (args.local_seconds,args.total_seconds)):p.error('invalid domain limits')
    if uses_node_budget and not 1<=args.window_stride<=args.window_nodes<=args.max_halo:p.error('require 1 <= window stride <= window nodes <= max halo')
    if args.threads is not None and args.threads<1:p.error('threads must be positive')
    if args.deadline is not None and not math.isfinite(args.deadline):p.error('deadline must be finite')
    if args.audit_every<0 or args.max_local_calls is not None and args.max_local_calls<0:p.error('invalid audit/call budget')
    if args.paths<1:p.error('paths must be positive')
    if args.chain_count<1:p.error('chain count must be positive')
    if min(*args.region_widths,*args.region_heights,args.region_max_nodes,args.region_proposals)<1 or not math.isfinite(args.region_restart) or not 0<=args.region_restart<=1:p.error('invalid rectangle limits')
    session_type = local.DomainSession
    if args.solver in ('orbit', 'orbit-pre'):
        if args.execution != 'resident':
            p.error('the Orbit local solver requires resident execution')
        if args.solver == 'orbit-pre':
            from orbit_precompress import make_session
            session_type = make_session
        else:
            from orbit_domains import OrbitC2Session
            session_type = OrbitC2Session
    instance=c2.Instance.from_dict(json.loads(args.instance.read_text()));engine=c2.Engine(args.engine)
    compression = None
    seed_graph = instance
    if args.solver == 'orbit-pre' and not args.initial_schedule:
        from functools import partial
        from orbit_precompress import WholeGraph
        compression = WholeGraph(instance, None, None)
        seed_graph = compression.graph
        session_type = partial(session_type, compression=compression)
    seed_started=time.perf_counter()
    if args.initial_schedule:
        seed=json.loads(args.initial_schedule.read_text());seed=seed.get('schedule',seed)
    elif args.seed_policy=='rescale-greedy':
        from c2_seed import rescale_greedy
        seed=rescale_greedy(seed_graph)
    else:
        baseline=engine.run(seed_graph,'optimize','chain',args.seed_evaluations,8,100000)
        if not baseline['feasible']:p.error('no feasible seed; supply --initial-schedule')
        seed=baseline['schedule']
    if compression is not None:
        seed = compression.initialize_seed(seed)
    checked=engine.evaluate(instance,seed)
    if not checked['feasible']:p.error('invalid seed')
    seed_seconds=time.perf_counter()-seed_started
    if args.save_initial_schedule:
        args.save_initial_schedule.parent.mkdir(parents=True,exist_ok=True)
        args.save_initial_schedule.write_text(json.dumps(seed)+'\n')
    original_digest=instance.digest()
    initial=checked
    with ExitStack() as lifetime:
        session=(lifetime.enter_context(session_type(instance,engine,seed,checked))
                 if args.solver in ('ilp','orbit','orbit-pre') and args.execution=='resident' else None)
        if session:instance=session.instance
        index=session.index if session else local.GraphIndex(instance)
        if session:seed=session.schedule;checked=session.checked
        chain_index=None
        if args.selection=='chain':
            from c2_chains import ChainIndex
            chain_index=ChainIndex(instance,index=index)
        mapping=sampler=None
        if args.selection=='region':
            from c2_regions import RegionMap,RectangleSampler
            mapping=RegionMap(instance,index=index,axis=args.region_axis)
            sampler=RectangleSampler(mapping,widths=args.region_widths,heights=args.region_heights,
                seed=args.region_random_seed,mode=args.region_sampling,restart=args.region_restart)
            if args.save_region_map:
                args.save_region_map.parent.mkdir(parents=True,exist_ok=True)
                args.save_region_map.write_text(json.dumps(mapping.record())+'\n')
        report={'schema':'farkfhe.c2.domain-search.v1','instance_sha256':original_digest,'engine_sha256':engine.sha256,
                'solver':args.solver,'configuration':{k:str(v) if isinstance(v,Path) else v for k,v in vars(args).items()},
                'initial':initial,'calls':[],'accepted':0,'seed_seconds':seed_seconds,
                'initialization_seconds':time.monotonic()-entered}
        if args.solver == 'orbit-pre':
            report['precompression'] = session.compression.report
        if mapping:
            report['region_proposals']=[]
            report['region_counts']={key:0 for key in ['proposed','empty','core_limit','duplicate','local_calls','budget_skip']}
            report['region_selection_seconds']=0.0
        start=time.perf_counter();limited=False;termination='pass_limit';sweeps=[]
        incoming=index.incoming
        prices=dict(instance.targets)
        args.output.parent.mkdir(parents=True,exist_ok=True)
        progress=None
        if args.progress:
            args.progress.parent.mkdir(parents=True,exist_ok=True)
            progress=args.progress.open('w')
            progress.write(json.dumps({'event':'initial','instance_sha256':original_digest,
                'engine_sha256':engine.sha256,'cost':checked['cost'],'seed_seconds':seed_seconds,
                **({'precompression':report['precompression']} if args.solver=='orbit-pre' else {}),
                'initialization_seconds':report['initialization_seconds'],
                'seedfile':str(args.save_initial_schedule) if args.save_initial_schedule else None})+'\n');progress.flush()
        for epoch in range(1 if mapping is not None else args.passes):
            previous=report['accepted'];tried=set();first_step=len(report['calls'])+1
            # A new epoch refreshes anchors after accepted changes. No permanent
            # dont-look bit hides domains whose surrounding state has changed.
            if mapping is not None:
                requests=(('region',i) for i in range(args.region_proposals if instance.nodes else 0))
            else:
                anchors=[i for i in instance.topo if seed['vertices'][i][0]>=0 or seed['vertices'][i][1] or any(seed['edges'][e][0] for e in incoming[i])]
                anchors.sort(key=lambda i:-(prices.get(seed['vertices'][i][0],0)+instance.rescale_cost*seed['vertices'][i][1]))
                candidates=[(args.selection if args.selection in ('kpath','chain') else 'candidate',anchor) for anchor in anchors]
                windows=[('window',domain) for domain in local.window_domains(instance,args.window_nodes,args.window_stride)] if args.selection in ('window','hybrid') else []
                if args.selection=='window':requests=windows
                elif args.selection=='hybrid':requests=[r for pair in zip_longest(candidates,windows) for r in pair if r is not None]
                else:requests=candidates
            for selection,request in requests:
                if args.max_local_calls is not None and len(report['calls'])>=args.max_local_calls:
                    limited=True;termination='call_limit';break
                remaining=args.total_seconds-(time.perf_counter()-start)
                if args.deadline is not None:remaining=min(remaining,args.deadline-time.monotonic())
                if remaining<=0:limited=True;break
                anchor=request if selection in ('candidate','kpath','chain') else None
                selection_started=time.perf_counter()
                path_domain=region_record=chain_domain=None
                if selection=='kpath':
                    from c2_paths import select_paths
                    path_domain=select_paths(instance,seed,checked,anchor,args.paths,index=index)
                    domain=path_domain.core
                elif selection=='chain':
                    from c2_chains import select_chain_domain
                    chain_domain=select_chain_domain(instance,seed,checked,anchor,args.chain_count,
                        chains=chain_index,node_budget=None if args.chain_whole else args.domain_nodes)
                    domain=chain_domain.core
                elif selection=='region':
                    rectangle,sample=sampler.next()
                    region=mapping.query(rectangle,max_nodes=args.region_max_nodes)
                    region_record={**sample,'rectangle':rectangle.record(),'selected_nodes':region.selected_nodes,
                                   'status':region.status,'solution_revision':report['accepted']}
                    region_record['selection_seconds']=time.perf_counter()-selection_started
                    report['region_selection_seconds']+=region_record['selection_seconds']
                    report['region_proposals'].append(region_record);report['region_counts']['proposed']+=1
                    if region.status!='selected':
                        report['region_counts'][region.status]+=1
                        continue
                    domain=region.core
                else:domain=local.select_domain(instance,seed,checked,anchor,args.domain_nodes,index=index) if selection=='candidate' else request
                selection_seconds=time.perf_counter()-selection_started
                key=tuple(domain)
                if key in tried:
                    if region_record:
                        region_record['status']='duplicate';report['region_counts']['duplicate']+=1
                    continue
                tried.add(key);before=checked['cost']['total_cost'];began=time.perf_counter()
                old=copy.deepcopy(seed) if session is None else None
                remaining=min(remaining,args.total_seconds-(time.perf_counter()-start))
                if args.deadline is not None:remaining=min(remaining,args.deadline-time.monotonic())
                if remaining<=0:
                    if region_record:
                        region_record['status']='budget_skip';report['region_counts']['budget_skip']+=1
                    limited=True;break
                if region_record:
                    region_record['status']='solved';region_record['local_step']=len(report['calls'])+1
                    report['region_counts']['local_calls']+=1
                if progress:
                    progress.write(json.dumps({'event':'local_started','step':len(report['calls'])+1,
                        'core_nodes':len(domain),'elapsed_seconds':time.perf_counter()-start})+'\n');progress.flush()
                if args.solver in ('ilp','orbit','orbit-pre'):
                    solved=(session.solve(domain,time_limit=min(args.local_seconds,remaining),max_halo=args.max_halo,threads=args.threads)
                        if session else local.solve_local(instance,engine,seed,domain,time_limit=min(args.local_seconds,remaining),max_halo=args.max_halo,threads=args.threads))
                    candidate=solved['schedule'];value=solved['cost'];optimal=solved['certified_optimal'];metadata={k:solved.get(k) for k in ['status','best_bound','core_nodes','reduced_nodes','halo_nodes','fixed_halo_nodes','proxy_nodes','use_edges','free_use_edges','model_variables','model_constraints']}
                else:
                    solved=local.solve_native(instance,engine,seed,domain,max_work=args.max_work,max_halo=args.max_halo)
                    candidate=solved['schedule'];value=solved['cost']['total_cost'];optimal=solved['domain']['completed'];metadata={'status':solved['status'],**solved['domain']}
                    reduced=local.reduce_domain(instance,seed,checked,domain,args.max_halo)
                    if reduced is not None:metadata.update(local.reduction_metrics(reduced))
                    else:metadata['core_nodes']=len(domain)
                if args.solver == 'orbit' and 'orbit' in solved:
                    metadata['orbit'] = solved['orbit']
                if 'quotient_certified_optimal' in solved:
                    metadata['quotient_certified_optimal'] = solved['quotient_certified_optimal']
                accepted=value<before
                entry={'step':len(report['calls'])+1,'selection':selection,'epoch':epoch,'anchor':anchor,'domain':domain,'before':before,'after':value,'accepted':accepted,
                       'certified_local_optimum':optimal,'seconds':time.perf_counter()-began,'solver':metadata}
                if path_domain:entry['path_domain']=path_domain.record()
                if chain_domain:entry['chain_domain']=chain_domain.record()
                if region_record:entry['region_domain']=region_record
                if session:
                    entry['timing']=solved['timing']
                    entry['timing']['selection_seconds']=selection_seconds
                    entry['evaluated_nodes']=solved.get('evaluated_nodes',0)
                    entry['evaluated_use_edges']=solved.get('evaluated_use_edges',0)
                    if accepted:
                        entry['vertex_changes']=solved['vertex_changes'];entry['edge_changes']=solved['edge_changes']
                        seed=session.schedule;checked=session.checked;report['accepted']+=1
                        if args.audit_every and report['accepted']%args.audit_every==0:session.audit()
                elif accepted:
                    validated=engine.evaluate(instance,candidate)
                    if not validated['feasible'] or validated['cost']['total_cost']!=value:raise RuntimeError('invalid local candidate')
                    core=set(domain)
                    if any(candidate['vertices'][i]!=old['vertices'][i] for i in range(len(instance.nodes)) if i not in core):raise RuntimeError('outside vertex changed')
                    if any(candidate['edges'][e]!=old['edges'][e] for e,(_,consumer,_) in enumerate(instance.edges) if consumer not in core):raise RuntimeError('outside use action changed')
                    entry['vertex_changes']=[[i,a,candidate['vertices'][i]] for i,a in enumerate(old['vertices']) if a!=candidate['vertices'][i]]
                    entry['edge_changes']=[[i,a,candidate['edges'][i]] for i,a in enumerate(old['edges']) if a!=candidate['edges'][i]]
                    seed=candidate;checked=validated;report['accepted']+=1
                report['calls'].append(entry)
                if region_record and accepted:tried.clear()
                entry['elapsed_seconds']=time.perf_counter()-start
                if progress:
                    progress.write(json.dumps({'event':'local_call',**entry})+'\n');progress.flush()
                if accepted:print(epoch,anchor,before,'->',value,'optimal',optimal,flush=True)
            sweeps.append({'epoch':epoch,'first_step':first_step,'local_calls':len(report['calls'])-first_step+1,
                           'accepted_improvements':report['accepted']-previous,'completed':not limited})
            if limited:
                if termination!='call_limit':termination='time_limit'
                break
            if mapping is not None:termination='proposal_limit';break
            if report['accepted']==previous:termination='no_improvement_sweep';break
        loop_seconds=time.perf_counter()-start
        audit_started=time.perf_counter()
        if session:checked=session.audit()
        if args.solver == 'orbit-pre':
            seed, checked = session.compression.restore(session, checked)
        report['final_audit_seconds']=time.perf_counter()-audit_started
        report['execution']=session.execution_statistics() if session else {'mode':'stateless'}
        if chain_index is not None:report['chain_map']=chain_index.statistics()
        if mapping is not None:
            report['region_map']=mapping.statistics()
            report['region_counts']['restarts']=sampler.restarts
        report.update(final=checked,schedule=seed,wall_seconds=loop_seconds,status=termination if limited or mapping is not None else 'sweep_finished',
                      termination=termination,sweeps=sweeps,
                      certification='Local optimum applies only to each declared conditional domain; a finite sweep is not global optimality.')
        report['statistics']=local.search_statistics(report)
        if progress:
            progress.write(json.dumps({'event':'finished','termination':termination,'cost':checked['cost'],
                'wall_seconds':report['wall_seconds']})+'\n');progress.close()
        if args.compact_report:
            for key in ['initial','final']:
                report[key]={k:v for k,v in report[key].items() if k in ['schema','status','feasible','cost','violations']}
        args.output.write_text(json.dumps(report,indent=None if args.compact_report else 2,allow_nan=False)+'\n')
        print('DONE',report['initial']['cost']['total_cost'],'->',checked['cost']['total_cost'],report['wall_seconds'],report['status'],flush=True)

if __name__=='__main__':main()
