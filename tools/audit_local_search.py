#!/usr/bin/env python3
"""Audit candidate neighborhoods against a conditional exact full-model oracle.

This is a diagnostic, not a replacement domain selector or reduced local ILP.
Outside management decisions are fixed; induced states remain globally coupled.
"""
import argparse
import copy
import json
import math
from collections import deque
from pathlib import Path
import time

import c0_reference as c0
import c1_reference as c1
import c2_reference as c2

ROOT=Path(__file__).resolve().parents[1]


def neighborhood(nodes, anchor, limit):
    pred=[x.get('operands',x.get('predecessors',[])) for x in nodes]
    succ=[[] for _ in nodes]
    for i,parents in enumerate(pred):
        for p in parents:succ[p].append(i)
    # Fresh inputs are interfaces. Expanding through a shared fresh B entry
    # would collect unrelated matrix columns rather than the candidate's cone.
    seen={anchor};queue=deque([anchor]);selected=[]
    while queue and len(selected)<limit:
        i=queue.popleft();selected.append(i)
        for j in sorted(set(pred[i]+succ[i])):
            if j in seen or not pred[j]:continue
            seen.add(j);queue.append(j)
    return sorted(selected)


def restrict(module,instance,incumbent,domain):
    count=len(instance.nodes) if module is c0 else len(instance.base.nodes) if module is c1 else len(instance.nodes)
    if any(type(i) is not int or not 0<=i<count for i in domain):raise ValueError('invalid domain node')
    model=module.build_model(instance);domain=set(domain)
    def fix(col,value):
        if not model.lower[col]<=value<=model.upper[col]:raise ValueError('invalid incumbent action')
        model.lower[col]=model.upper[col]=value
    if module is c2:
        for i,action in enumerate(incumbent['schedule']['vertices']):
            if i in domain:continue
            target,r,up=action;b,rc,uc=model.vertex_actions[i]
            fix(b,int(target>=0));fix(rc,r);fix(uc,up)
            for col,level in model.target_choices[i].items():fix(col,int(target==level))
        for e,(producer,consumer,_) in enumerate(instance.edges):
            if producer in domain or consumer in domain:continue
            for col,value in zip(model.edge_actions[e],incumbent['schedule']['edges'][e]):fix(col,value)
    elif module is c1:
        for i,target in enumerate(incumbent['target_levels']):
            if i in domain:continue
            fix(model.bootstraps[i],int(target>=0))
            for col,level in model.target_choices[i].items():fix(col,int(target==level))
    else:
        for i,bit in enumerate(incumbent['bootstraps']):
            if i not in domain:fix(model.bootstraps[i],int(bit))
    return model


def cost(module,result):
    return result['cost']['total_cost'] if module is c2 else result['bootstrap_cost'] if module is c1 else result['bootstrap_count']


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--model',choices=['c0','c1','c2'],default='c2')
    p.add_argument('--matrix',type=int,default=3)
    p.add_argument('--domain-size',type=int,default=12)
    p.add_argument('--anchors',type=int,default=3)
    p.add_argument('--time-limit',type=float,default=10)
    p.add_argument('--apply-improvements',action='store_true',help='Commit strictly improving validated local solutions and continue.')
    p.add_argument('--passes',type=int,default=1)
    p.add_argument('--total-time-limit',type=float,default=30)
    p.add_argument('--output',type=Path,default=ROOT/'results/local-search-audit-2026-10-30/domains.json')
    args=p.parse_args();module={'c0':c0,'c1':c1,'c2':c2}[args.model]
    if args.domain_size<1 or args.anchors<0 or args.passes<1 or not all(math.isfinite(t) and t>0 for t in (args.time_limit,args.total_time_limit)):
        p.error('positive domain/pass/time limits required; anchors=0 selects all active sites')
    original=json.loads((ROOT/'results/completion-2026-10-30/matrices/report.json').read_text())
    row=next(x for x in original['rows'] if x['model']==args.model and x['workload']==f'matmul-{args.matrix}x{args.matrix}-depth5')
    doc=json.loads((ROOT/f'results/completion-2026-10-30/matrices/{row["workload"]}-{args.model}.json').read_text())
    instance=module.Instance.from_dict(doc);engine=module.Engine(ROOT/f'build-release/farkfhe-{args.model}');inc=copy.deepcopy(row['chain']['result'])
    def active_sites(result):
        placements=([x[0] for x in result['schedule']['vertices']] if module is c2 else result['target_levels'] if module is c1 else result['bootstraps'])
        return [i for i,x in enumerate(placements) if (x if module is c0 else x>=0)]
    def validate(result):
        field='schedule' if module is c2 else 'target_levels' if module is c1 else 'bootstraps'
        checked=engine.evaluate(instance,result[field])
        if not checked['feasible'] or cost(module,checked)!=cost(module,result):raise RuntimeError('invalid incumbent')
        return checked
    validate(inc)
    report={'schema':'farkfhe.local-search-audit.v1','model':args.model,'instance_sha256':instance.digest(),
            'engine_sha256':engine.sha256,'incumbent_cost':cost(module,inc),'incumbent_status':inc['status'],
            'restriction':'Outside management actions fixed, induced states globally free; incident use-edge actions free for C2.',
            'candidate_policy':'Small connected candidate neighborhood, never expand through fresh sources. Diagnostic policy only.',
            'apply_improvements':args.apply_improvements,'accepted':0,'domains':[]}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    def solve_anchor(anchor,pass_index,remaining):
        domain=neighborhood(doc['nodes'],anchor,args.domain_size)
        start=time.perf_counter();model=restrict(module,instance,inc,domain)
        reference=module.solve(instance,engine,model=model,time_limit=min(args.time_limit,remaining))
        objective=reference['incumbent_objective']
        if reference['status']=='infeasible':raise RuntimeError('restricted domain must contain incumbent')
        before=cost(module,inc)
        if reference['best_bound'] is not None and reference['best_bound']>before+c0.VALIDATION_TOLERANCE:
            raise RuntimeError('restricted bound exceeds known feasible incumbent')
        if reference['certified_optimal'] and objective>before:raise RuntimeError('local optimum excludes incumbent')
        checked=reference['validation']
        if checked:
            # An incorrect restriction could silently make the oracle global.
            if module is c2:
                for i,action in enumerate(checked['schedule']['vertices']):
                    if i not in domain:assert action==inc['schedule']['vertices'][i]
                for e,(a,b,_) in enumerate(instance.edges):
                    if a not in domain and b not in domain:assert checked['schedule']['edges'][e]==inc['schedule']['edges'][e]
            else:
                field='target_levels' if module is c1 else 'bootstraps'
                for i,value in enumerate(checked[field]):
                    if i not in domain:assert value==inc[field][i]
        accepted=bool(args.apply_improvements and checked and objective<before)
        if accepted:validate(checked)
        entry={'anchor':anchor,'pass':pass_index,'nodes':domain,'reference':reference,'elapsed_seconds':time.perf_counter()-start,
               'before_cost':before,'accepted':accepted,'improvement':before-objective if objective is not None else None}
        report['domains'].append(entry);args.output.write_text(json.dumps(report,indent=2)+'\n')
        print(args.model,args.matrix,'anchor',anchor,'domain',len(domain),reference['status'],before,'->',objective,'accepted',accepted,flush=True)
        return checked if accepted else None
    started=time.perf_counter();stopped=False
    for pass_index in range(args.passes):
        accepted_before=report['accepted']
        active=active_sites(inc)
        for anchor in (active[:args.anchors] if args.anchors else active):
            remaining=args.total_time_limit-(time.perf_counter()-started)
            if remaining<=0:stopped=True;break
            if anchor not in active_sites(inc):continue
            candidate=solve_anchor(anchor,pass_index,remaining)
            if candidate is not None:inc=candidate;report['accepted']+=1
        if stopped or report['accepted']==accepted_before:break
    report.update(final_cost=cost(module,inc),final=validate(inc),wall_seconds=time.perf_counter()-started,
                  status='time_limit' if stopped else 'sweep_finished',
                  certification='Optimal status certifies only the reported restricted domain. A finite sweep is not a global or complete k-opt optimality certificate.')
    args.output.write_text(json.dumps(report,indent=2)+'\n')

if __name__=='__main__':main()
