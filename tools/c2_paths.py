"""Experimental full-path unions for conditional C2 optimization.

No hop/node length cap is used. Paths share the original DAG; every incoming
use and off-path fixed action is still checked by the ordinary domain solver.
This is structural path selection, without transfer-table compression or probes.
"""
from dataclasses import dataclass


@dataclass
class PathDomain:
    paths: list
    core: list
    fixed_sources: list
    requested_paths: int

    def record(self):
        return {'requested_paths':self.requested_paths,'actual_paths':len(self.paths),
                'paths':self.paths,'path_lengths':[len(path) for path in self.paths],
                'fixed_source_interfaces':self.fixed_sources,'core_nodes':len(self.core),
                'path_length_cap':None}


def select_paths(instance, seed, verified, anchor, k, *, index):
    if type(k) is not int or k<1:raise ValueError('path count must be positive')
    if type(anchor) is not int or not 0<=anchor<len(instance.nodes):raise ValueError('invalid path anchor')
    if not verified.get('feasible'):raise ValueError('path selection requires a feasible incumbent')
    prices=dict(instance.targets)
    costs={}
    def cost(v):
        if v not in costs:
            target,r,_=seed['vertices'][v]
            costs[v]=prices.get(target,0)+instance.rescale_cost*r
        return costs[v]
    def parents(v):return set(instance.nodes[v].operands)
    def prefix(v):
        path=[v]
        while instance.nodes[v].operands:
            v=min(parents(v),key=lambda u:(verified['node_output'][u][0],-cost(u),
                                           -verified['node_output'][u][1],index.rank[u]))
            path.append(v)
        path.reverse()
        return path
    def suffix(v):
        path=[v]
        while index.successors[v]:
            v=min(index.successors[v],key=lambda w:(verified['node_raw'][w][0],-cost(w),
                                                   -len(parents(w)),index.rank[w]))
            path.append(v)
        return path
    paths=[prefix(anchor)+suffix(anchor)[1:]]
    covered=set(zip(paths[0],paths[0][1:]))
    # Add an uncovered edge incident to an existing path, then extend through
    # that edge to actual sources/sinks. A different join input or fork output
    # is a new whole path, not a radius expansion around the anchor.
    while len(paths)<k:
        alternatives=set()
        for u in {v for path in paths for v in path}:
            alternatives.update((u,v) for v in index.successors[u] if (u,v) not in covered)
            alternatives.update((p,u) for p in parents(u) if (p,u) not in covered)
        if not alternatives:break
        u,v=min(alternatives,key=lambda edge:(-cost(edge[0])-cost(edge[1]),
            -len(parents(edge[1])),verified['node_output'][edge[0]][0],
            index.rank[edge[0]],index.rank[edge[1]]))
        path=prefix(u)+suffix(v)
        paths.append(path)
        covered.update(zip(path,path[1:]))
    selected={v for path in paths for v in path}
    # A fresh, ineligible, unmanaged minimum-scale input is a fixed interface.
    # Its outgoing use actions on selected consumers remain free. Other source
    # management, including an existing producer rescale, remains selectable.
    fixed_sources={v for v in selected if instance.nodes[v].operation=='source'
        and not instance.nodes[v].eligible and seed['vertices'][v]==[-1,0,0]
        and verified['node_output'][v][1]==instance.parameters['scale_min']}
    return PathDomain(paths,sorted(selected-fixed_sources),sorted(fixed_sources),k)


def long_diamond(length):
    """Two distant branch resets can be replaced by one shared trunk reset.

    With fixed off-path decisions, either individual full path costs >=2000;
    jointly the paths admit cost1001 (one shared bootstrap and one rescale
    after the join). The intervening identities are real
    operations, not a silently shortened path.
    """
    if type(length) is not int or length<0:raise ValueError('invalid branch length')
    import c2_reference as c2
    nodes=[{'op':'source','fresh_level':2,'fresh_scale':1},
           {'op':'identity','operands':[0],'bootstrap_eligible':True}]
    resets=[]
    for _ in range(2):
        previous=1
        for _ in range(length):
            nodes.append({'op':'identity','operands':[previous]});previous=len(nodes)-1
        nodes.append({'op':'mul','operands':[previous,previous],'bootstrap_eligible':True})
        resets.append(len(nodes)-1)
    nodes.append({'op':'add','operands':resets})
    nodes.append({'op':'identity','operands':[len(nodes)-1]})
    instance=c2.Instance.from_dict({'schema':c2.SCHEMA,
        'parameters':{'level_max':3,'scale_min':1,'scale_max':3,'rescale_bits':1,
            'bootstrap_scale':1,'sink_level_min':2,'sink_scale_min':1,'sink_scale_max':1},
        'nodes':nodes,'bootstrap_targets':[{'level':3,'cost':1000}],'rescale_cost':1,
        'cost_metadata':{'kind':'synthetic','unit':'cost','description':'long reconvergent two-path witness'}})
    seed={'vertices':[[-1,0,0] for _ in nodes],'edges':[[0,0,0] for _ in instance.edges]}
    for v in resets:seed['vertices'][v]=[3,0,0]
    return instance,seed,resets
