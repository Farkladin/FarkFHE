"""Conditional C2 domain optimization: reduced ILP and native exact search.

Core vertices and incoming use actions are free; outside actions are fixed.
An affected fixed-action halo carries boundary constraints to fixed reset cuts.
No DP assumptions and no hard incumbent output-state constraints are imposed.
"""
from dataclasses import dataclass
import copy
import math
import statistics
import time
from collections import Counter

import c0_reference as common
import c2_reference as c2


@dataclass
class Reduction:
    instance: c2.Instance
    seed: dict
    original_nodes: list
    original_edges: list
    core: list
    proxies: set
    sinks: set
    halo: set


class GraphIndex:
    """Immutable indices shared by every neighborhood of one instance."""
    def __init__(self, instance):
        self.successors, self.incoming = adjacency(instance)
        self.rank = {v: i for i, v in enumerate(instance.topo)}
        self.sinks = set(instance.sinks)
        self.neighbors = [tuple(sorted(set(node.operands)|set(self.successors[i]),
                                       key=self.rank.__getitem__))
                          for i,node in enumerate(instance.nodes)]


def adjacency(instance):
    successors=[[] for _ in instance.nodes]
    incoming=[[] for _ in instance.nodes]
    seen=set()
    for e,(a,b,_) in enumerate(instance.edges):
        if (a,b) not in seen:successors[a].append(b);seen.add((a,b))
        incoming[b].append(e)
    return successors,incoming


def select_domain(instance,seed,verified,anchor,size=12,*,index=None):
    if type(size) is not int or size<1:raise ValueError('domain size must be positive')
    index = index or GraphIndex(instance)
    pending=[anchor];seen={anchor};domain=[]
    for i in pending:
        domain.append(i)
        if len(domain)==size:break
        if i!=anchor and instance.nodes[i].operation=='source':continue
        if len(pending)>=size:continue
        for j in index.neighbors[i]:
            if instance.nodes[j].operation=='source' and verified['node_output'][j][1]==instance.parameters['scale_min'] and seed['vertices'][j][1]==0:continue
            if j not in seen:
                seen.add(j);pending.append(j)
                if len(pending)>=size:break
    return sorted(domain)


def window_domains(instance,size,stride):
    """Overlapping topological windows; no state merging or DP recurrence."""
    if type(size) is not int or type(stride) is not int or not 1<=stride<=size:
        raise ValueError('window requires 1 <= stride <= size')
    for begin in range(0,len(instance.topo),stride):
        yield sorted(instance.topo[begin:begin+size])
        if begin+size>=len(instance.topo):break


def reduction_metrics(reduced,model=None):
    return {'core_nodes':sum(reduced.core),'reduced_nodes':len(reduced.instance.nodes),
            'halo_nodes':len(reduced.halo),'fixed_halo_nodes':len(reduced.halo)-sum(reduced.core),
            'proxy_nodes':len(reduced.proxies),'use_edges':len(reduced.original_edges),
            'free_use_edges':sum(reduced.core[b] for _,b,_ in reduced.instance.edges),
            'model_variables':len(model.names) if model is not None else None,
            'model_constraints':len(model.rows) if model is not None else None}


def search_statistics(report):
    """One step is one local solver call; a pass limit is not convergence."""
    calls=report['calls'];accepted=[i for i,c in enumerate(calls,1) if c['accepted']]
    sizes={}
    for key in ('core_nodes','free_use_edges','reduced_nodes','fixed_halo_nodes',
                'proxy_nodes','use_edges','model_variables','model_constraints'):
        values=[c['solver'][key] for c in calls if c['solver'].get(key) is not None
                and c['solver']['status']!='halo_limit']
        sizes[key]={'count':len(values),'min':min(values),'mean':statistics.fmean(values),'max':max(values)} if values else None
    termination=report.get('termination')
    if termination is None:
        final_epoch=max((c['epoch'] for c in calls),default=0)
        termination='time_limit' if report['status']=='time_limit' else (
            'pass_limit' if any(c['accepted'] for c in calls if c['epoch']==final_epoch) else 'no_improvement_sweep')
    final_epoch=report['sweeps'][-1]['epoch'] if report.get('sweeps') else max((c['epoch'] for c in calls),default=0)
    final_calls=[c for c in calls if c['epoch']==final_epoch]
    certified_exhaustion=termination=='no_improvement_sweep' and bool(final_calls) and all(c['certified_local_optimum'] for c in final_calls)
    result={'local_calls':len(calls),'accepted_improvements':len(accepted),
            'last_improvement_step':accepted[-1] if accepted else None,
            'calls_after_last_improvement':len(calls)-(accepted[-1] if accepted else 0),
            'certified_local_calls':sum(c['certified_local_optimum'] for c in calls),
            'calls_by_selection':dict(Counter(c.get('selection','candidate') for c in calls)),
            'termination':termination,'no_improvement_sweep':termination=='no_improvement_sweep',
            'final_sweep_calls':len(final_calls),'certified_selected_neighborhood_exhaustion':certified_exhaustion,
            'confirmed_no_improvement_step':len(calls) if certified_exhaustion else None,
            'sizes':sizes,
            'size_units':'Operation nodes, consumer-owned use edges, ILP variables and constraint rows are separate counts; reduced_nodes includes input proxies.'}
    if any('timing' in c for c in calls):
        keys=sorted({key for c in calls for key in c.get('timing',{})})
        result['timing_totals_seconds']={key:sum(c.get('timing',{}).get(key,0) for c in calls) for key in keys}
        result['incremental_work']={}
        for key in ('evaluated_nodes','evaluated_use_edges'):
            values=[c[key] for c in calls if key in c]
            result['incremental_work'][key]=({'min':min(values),'mean':statistics.fmean(values),'max':max(values)} if values else None)
    path_calls=[c['path_domain'] for c in calls if 'path_domain' in c]
    if path_calls:
        result['path_sizes']={}
        for key,values in [('actual_paths',[c['actual_paths'] for c in path_calls]),
                           ('path_nodes',[n for c in path_calls for n in c['path_lengths']])]:
            result['path_sizes'][key]={'min':min(values),'mean':statistics.fmean(values),'max':max(values)}
        result['path_sizes']['path_length_cap']=None
    chain_calls=[c['chain_domain'] for c in calls if 'chain_domain' in c]
    if chain_calls:
        result['chain_sizes']={}
        for key,values in [('actual_chains',[c['actual_chains'] for c in chain_calls]),
                           ('depth_span',[c['depth_span'] for c in chain_calls]),
                           ('fragment_nodes',[n for c in chain_calls for n in c['fragment_nodes']])]:
            result['chain_sizes'][key]={'min':min(values),'mean':statistics.fmean(values),'max':max(values)}
        result['chain_sizes']['per_chain_length_cap']=None
    return result


def reduce_domain(instance,seed,verified,domain,max_halo=512,*,index=None,_resident=False):
    if type(max_halo) is not int or max_halo<0:raise ValueError('invalid halo limit')
    if not _resident:c2.schedule_transport(instance,seed)
    if not verified.get('feasible'):raise ValueError('C2 local solve requires a feasible incumbent')
    if any(type(i) is not int or not 0<=i<len(instance.nodes) for i in domain) or len(set(domain))!=len(domain):
        raise ValueError('invalid or duplicate domain node')
    core=set(domain);halo=set(core);pending=list(domain)
    index = index or GraphIndex(instance)
    successors,incoming=index.successors,index.incoming
    for i in pending:
        if len(halo)>max_halo:return None
        if i not in core and seed['vertices'][i][0]>=0:continue
        for j in successors[i]:
            if j not in halo:
                halo.add(j);pending.append(j)
                if len(halo)>max_halo:return None
    if len(halo)>max_halo:return None
    proxies={p for i in halo for p in instance.nodes[i].operands if p not in halo}
    originals=sorted(proxies)+sorted(halo,key=index.rank.__getitem__)
    mapping={old:i for i,old in enumerate(originals)};nodes=[];vertices=[]
    core_mask=[];sinks=set();global_sinks=index.sinks
    for i,old in enumerate(originals):
        if old in proxies:
            level,scale=verified['node_output'][old]
            nodes.append({'op':'source','fresh_level':level,'fresh_scale':scale})
            vertices.append([-1,0,0])
        else:
            node=instance.nodes[old]
            record={'op':node.operation,'operands':[mapping[p] for p in node.operands],'bootstrap_eligible':node.eligible}
            if node.operation=='mul_plain':record['plain_scale']=node.plain_scale
            if node.fresh:record.update(fresh_level=node.fresh[0],fresh_scale=node.fresh[1])
            nodes.append(record);vertices.append(seed['vertices'][old].copy())
            if old in global_sinks:sinks.add(i)
        core_mask.append(old in core)
    document={'schema':c2.SCHEMA,'parameters':instance.parameters,'nodes':nodes,
              'bootstrap_targets':[{'level':level,'cost':cost} for level,cost in instance.targets],
              'rescale_cost':instance.rescale_cost,'cost_metadata':instance.metadata}
    local=c2.Instance.from_dict(document)
    edge_ids=[incoming[originals[b]][pos] for _,b,pos in local.edges]
    return Reduction(local,{'vertices':vertices,'edges':[seed['edges'][e].copy() for e in edge_ids]},
                     originals,edge_ids,core_mask,proxies,sinks,halo)


def _fix(model,column,value):
    if not model.lower[column]<=value<=model.upper[column]:raise ValueError('incumbent action outside local model bounds')
    model.lower[column]=model.upper[column]=value


def fix_actions(model,instance,seed,core):
    for i,(target,r,up) in enumerate(seed['vertices']):
        if i in core:continue
        b,rc,uc=model.vertex_actions[i]
        _fix(model,b,int(target>=0));_fix(model,rc,r);_fix(model,uc,up)
        for col,level in model.target_choices[i].items():_fix(model,col,int(level==target))
    for e,(_,consumer,_) in enumerate(instance.edges):
        if consumer not in core:
            for col,value in zip(model.edge_actions[e],seed['edges'][e]):_fix(model,col,value)


def action_cost(instance,schedule):
    prices=dict(instance.targets)
    return sum((prices[t] if t>=0 else 0)+instance.rescale_cost*r for t,r,_ in schedule['vertices'])+sum(instance.rescale_cost*a[0] for a in schedule['edges'])


def solve_restricted_full(instance,engine,seed,domain,*,time_limit=10):
    checked=engine.evaluate(instance,seed)
    if not checked['feasible']:raise ValueError('infeasible domain incumbent')
    model=c2.build_model(instance);fix_actions(model,instance,seed,set(domain))
    return c2.solve(instance,engine,model=model,time_limit=time_limit)


def solve_local(instance,engine,seed,domain,*,time_limit=3,max_halo=512,threads=None):
    verified=engine.evaluate(instance,seed)
    if not verified['feasible']:raise ValueError('infeasible domain incumbent')
    reduced=reduce_domain(instance,seed,verified,domain,max_halo)
    if reduced is None:
        return {'schema':'farkfhe.c2.domain.v1','status':'halo_limit','certified_optimal':False,
                'schedule':copy.deepcopy(seed),'cost':verified['cost']['total_cost'],'best_bound':None,
                'validation':verified,'core_nodes':len(domain),'reduced_nodes':0,'halo_nodes':0}
    local=reduced.instance;model=c2.build_model(local,sinks=reduced.sinks)
    free={i for i,flag in enumerate(reduced.core) if flag}
    fix_actions(model,local,reduced.seed,free)
    outside=verified['cost']['total_cost']-action_cost(local,reduced.seed)

    def validate(_instance,_model,result,_engine,tolerance):
        primal=common.validate_integer_primal(model,result,tolerance)
        schedule=copy.deepcopy(seed)
        for i,(_,rc,uc) in enumerate(model.vertex_actions):
            selected=[level for col,level in model.target_choices[i].items() if primal[col]]
            if len(selected)>1:raise RuntimeError('multiple local bootstrap targets')
            action=[selected[0] if selected else -1,primal[rc],primal[uc]]
            if reduced.core[i]:schedule['vertices'][reduced.original_nodes[i]]=action
            elif action!=reduced.seed['vertices'][i]:raise RuntimeError('outside vertex action changed')
        for e,(_,consumer,_) in enumerate(local.edges):
            action=[primal[c] for c in model.edge_actions[e]]
            if reduced.core[consumer]:schedule['edges'][reduced.original_edges[e]]=action
            elif action!=reduced.seed['edges'][e]:raise RuntimeError('outside edge action changed')
        checked=engine.evaluate(instance,schedule)
        objective=common.validate_primal_objective(model,result,primal,tolerance)
        if not checked['feasible'] or checked['cost']['total_cost']!=objective+outside:
            raise RuntimeError('local ILP disagrees with native full feasibility/cost')
        for i,old in enumerate(reduced.original_nodes):
            raw=[primal[c] for c in model.raw_states[i]];out=[primal[c] for c in model.output_states[i]]
            if old in reduced.proxies:
                if raw!=verified['node_output'][old] or out!=checked['node_output'][old]:raise RuntimeError('proxy state changed')
            elif raw!=checked['node_raw'][old] or out!=checked['node_output'][old]:raise RuntimeError('halo state mismatch')
        for e,old in enumerate(reduced.original_edges):
            if [primal[c] for c in model.edge_states[e]]!=checked['edge_output'][old]:raise RuntimeError('local use-state mismatch')
        for i in range(len(instance.nodes)):
            if i not in reduced.halo and checked['node_output'][i]!=verified['node_output'][i]:raise RuntimeError('unmodeled affected node')
        return objective,schedule,checked

    class KnownIncumbent:
        def run(self,*_args,**_kwargs):return {'feasible':True}
    reference=common.solve(instance,KnownIncumbent(),model=model,validator=validate,
        placement_field='schedule',feasibility_oracle=False,time_limit=time_limit,threads=threads)
    bound=reference['best_bound']+outside if reference['best_bound'] is not None else None
    if bound is not None and bound>verified['cost']['total_cost']+common.VALIDATION_TOLERANCE:
        raise RuntimeError('local bound excludes known incumbent')
    candidate=reference['validation']
    if candidate is None or candidate['cost']['total_cost']>verified['cost']['total_cost']:candidate=verified
    return {'schema':'farkfhe.c2.domain.v1','status':reference['status'],
            'certified_optimal':reference['certified_optimal'],'schedule':candidate['schedule'],
            'cost':candidate['cost']['total_cost'],'best_bound':bound,'validation':candidate,
            **reduction_metrics(reduced,model),
            'local_objective':reference['incumbent_objective'],'outside_cost':outside,'reference':reference}


def solve_native(instance,engine,seed,domain,*,max_work=100000,max_halo=512):
    return engine.run(instance,'domain-solve',','.join(map(str,domain)) or '-',max_work,max_halo,
                      input_suffix=c2.schedule_transport(instance,seed))


class DomainSession:
    """Conditional local ILPs backed by one resident, transactional evaluator.

    The public stateless solve_local remains the independent reference path.
    This path never transports/copies a whole schedule inside a local call.
    """
    def __init__(self, instance, engine, seed, verified):
        if not verified.get('feasible'):raise ValueError('infeasible resident seed')
        self.instance, self.engine = instance, engine
        self.schedule = copy.deepcopy(seed)
        self.checked = {'feasible': True, 'cost': verified['cost'].copy(),
            **{key:copy.deepcopy(verified[key]) for key in ('node_raw','node_output','edge_output')}}
        self.index = GraphIndex(instance)
        self.native = c2.ResidentEngine(engine, instance, self.schedule)
        if self.native.ready['cost'] != self.checked['cost']:
            self.native.close()
            raise RuntimeError('resident seed disagrees with independent validation')
        self.upload_characters = self.native.sent_characters
        self.trials = self.evaluated_nodes = self.evaluated_edges = self.full_audits = 0

    def __enter__(self):return self
    def __exit__(self, *_):self.native.close()

    def execution_statistics(self):
        return {'mode':'persistent_native_delta','local_trials':self.trials,
            'evaluated_nodes':self.evaluated_nodes,'evaluated_use_edges':self.evaluated_edges,
            'initial_upload_characters':self.upload_characters,
            'delta_protocol_sent_characters':self.native.sent_characters-self.upload_characters,
            'protocol_received_characters':self.native.received_characters,
            'full_graph_evaluations_inside_local_calls':0,'final_full_audits':self.full_audits}

    def audit_cost(self, native_cost):
        return native_cost

    def local_seed_cost(self, reduced):
        return action_cost(reduced.instance, reduced.seed)

    def trial_cost(self, native_cost, changes):
        return native_cost

    def audit(self):
        self.native.verify()
        full = self.engine.evaluate(self.instance, self.schedule)
        full['cost'] = self.audit_cost(full['cost'])
        self.full_audits += 1
        if not full['feasible'] or any(full[key] != self.checked[key]
                for key in ('cost','node_raw','node_output','edge_output')):
            raise RuntimeError('resident cache differs from independent full C2 evaluation')
        return full

    def build_local_model(self, reduced):
        return c2.build_model(reduced.instance, sinks=reduced.sinks)

    def solve_model(self, *args, **kwargs):
        return common.solve(*args, **kwargs)

    def solve(self, domain, *, time_limit=3, max_halo=512, threads=None):
        started = time.perf_counter()
        instance, seed, verified = self.instance, self.schedule, self.checked
        before = verified['cost']['total_cost']
        reduced = reduce_domain(instance,seed,verified,domain,max_halo,index=self.index,_resident=True)
        timing = {'reduction_seconds':time.perf_counter()-started,
                  'model_seconds':0.0,'solver_seconds':0.0,'validation_seconds':0.0,'commit_seconds':0.0}
        if reduced is None:
            return {'status':'halo_limit','certified_optimal':False,'schedule':seed,'cost':before,
                'best_bound':None,'core_nodes':len(domain),'reduced_nodes':0,'halo_nodes':0,
                'vertex_changes':[],'edge_changes':[],'accepted':False,'timing':timing}
        model_start = time.perf_counter()
        local = reduced.instance
        model = self.build_local_model(reduced)
        free = {i for i, flag in enumerate(reduced.core) if flag}
        fix_actions(model,local,reduced.seed,free)
        outside = before-self.local_seed_cost(reduced)
        timing['model_seconds'] = time.perf_counter()-model_start
        trial = None
        changes = {'vertices':[],'edges':[]}

        def validate(_instance,_model,result,_engine,tolerance):
            nonlocal trial, changes
            validation_start = time.perf_counter()
            try:
                primal = common.validate_integer_primal(model,result,tolerance)
                for i, (_,rc,uc) in enumerate(model.vertex_actions):
                    selected = [level for col,level in model.target_choices[i].items() if primal[col]]
                    if len(selected)>1:raise RuntimeError('multiple local bootstrap targets')
                    action = [selected[0] if selected else -1,primal[rc],primal[uc]]
                    if reduced.core[i]:
                        old = reduced.original_nodes[i]
                        if action != seed['vertices'][old]:changes['vertices'].append([old,seed['vertices'][old],action])
                    elif action != reduced.seed['vertices'][i]:raise RuntimeError('outside vertex action changed')
                for e, (_,consumer,_) in enumerate(local.edges):
                    action = [primal[col] for col in model.edge_actions[e]]
                    if reduced.core[consumer]:
                        old = reduced.original_edges[e]
                        if action != seed['edges'][old]:changes['edges'].append([old,seed['edges'][old],action])
                    elif action != reduced.seed['edges'][e]:raise RuntimeError('outside use action changed')
                trial = self.native.apply([(i,new) for i,_,new in changes['vertices']],
                                          [(i,new) for i,_,new in changes['edges']])
                self.trials += 1
                self.evaluated_nodes += len(trial['nodes']); self.evaluated_edges += len(trial['edges'])
                trial['cost'] = self.trial_cost(trial['cost'], changes)
                objective = common.validate_primal_objective(model,result,primal,tolerance)
                if not trial['feasible'] or trial['cost']['total_cost'] != objective+outside:
                    raise RuntimeError('local ILP disagrees with incremental native feasibility/cost')
                node_states = {i:(raw,out) for i,raw,out in trial['nodes']}
                edge_states = dict(trial['edges'])
                if any(i not in reduced.halo for i in node_states):
                    raise RuntimeError('native update escaped the modeled fixed-action halo')
                for i,old in enumerate(reduced.original_nodes):
                    raw,out = node_states.get(old,(verified['node_raw'][old],verified['node_output'][old]))
                    expected_raw = verified['node_output'][old] if old in reduced.proxies else raw
                    if ([primal[c] for c in model.raw_states[i]] != expected_raw or
                        [primal[c] for c in model.output_states[i]] != out):
                        raise RuntimeError('local/native boundary or state mismatch')
                for e,old in enumerate(reduced.original_edges):
                    if [primal[c] for c in model.edge_states[e]] != edge_states.get(old,verified['edge_output'][old]):
                        raise RuntimeError('local/native per-use state mismatch')
                return objective,changes,trial
            finally:timing['validation_seconds'] += time.perf_counter()-validation_start

        class KnownIncumbent:
            def run(self,*_args,**_kwargs):return {'feasible':True}
        try:
            reference = self.solve_model(instance,KnownIncumbent(),model=model,validator=validate,
                placement_field='action_changes',feasibility_oracle=False,
                time_limit=max(0,time_limit-(time.perf_counter()-started)),threads=threads)
            timing['solver_seconds'] = reference['runtime_seconds']
            bound = reference['best_bound']+outside if reference['best_bound'] is not None else None
            if bound is not None and bound>before+common.VALIDATION_TOLERANCE:
                raise RuntimeError('local bound excludes the resident incumbent')
            accepted = trial is not None and trial['cost']['total_cost']<before
            commit_start = time.perf_counter()
            if accepted:
                self.native.commit()
                for i,_,new in changes['vertices']:seed['vertices'][i] = new
                for i,_,new in changes['edges']:seed['edges'][i] = new
                for i,raw,out in trial['nodes']:
                    verified['node_raw'][i] = raw; verified['node_output'][i] = out
                for e,state in trial['edges']:verified['edge_output'][e] = state
                verified['cost'] = trial['cost']
            elif self.native.pending:self.native.rollback()
            timing['commit_seconds'] = time.perf_counter()-commit_start
            return {'schema':'farkfhe.c2.domain.v1','status':reference['status'],
                'certified_optimal':reference['certified_optimal'],'schedule':seed,
                'cost':verified['cost']['total_cost'],'best_bound':bound,'accepted':accepted,
                'vertex_changes':changes['vertices'] if accepted else [],
                'edge_changes':changes['edges'] if accepted else [],
                'evaluated_nodes':len(trial['nodes']) if trial is not None else 0,
                'evaluated_use_edges':len(trial['edges']) if trial is not None else 0,
                'timing':timing,'reference':reference,**reduction_metrics(reduced,model)}
        finally:
            if self.native.pending:self.native.rollback()
