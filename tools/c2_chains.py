"""Static heavy/light forest and chain-count-limited neighborhood expansion.

The forest only defines chains. Every original DAG edge is retained in the
query index and in the conditional ILP, including non-tree reconvergence edges.
"""
from array import array
from bisect import bisect_left,bisect_right
from collections import deque,Counter
from dataclasses import dataclass
import sys
import time


class ChainIndex:
    def __init__(self, instance, *, index):
        started=time.perf_counter();n=len(instance.nodes)
        self.parent=array('q',[-1])*n;self.heavy=array('q',[-1])*n
        self.depth=array('I',[0])*n;self.subtree=array('I',[1])*n
        for v in instance.topo:
            parents=set(instance.nodes[v].operands)
            if parents:
                p=min(parents,key=lambda u:(-self.depth[u],index.rank[u]))
                self.parent[v]=p;self.depth[v]=self.depth[p]+1
        for v in reversed(instance.topo):
            p=self.parent[v]
            if p>=0:
                self.subtree[p]+=self.subtree[v]
                h=self.heavy[p]
                if h<0 or (self.subtree[v],-index.rank[v])>(self.subtree[h],-index.rank[h]):self.heavy[p]=v
        self.chain_id=array('I',[0])*n;self.chain_lengths=array('I')
        for v in instance.topo:
            p=self.parent[v]
            if p>=0 and self.heavy[p]==v:c=self.chain_id[p]
            else:c=len(self.chain_lengths);self.chain_lengths.append(0)
            self.chain_id[v]=c;self.chain_lengths[c]+=1
        # Sorted CSR permits O(log degree + hits) lookup for the few admitted
        # chains, instead of scanning all successors of a large fork per step.
        self.offsets=array('Q',[0]);self.neighbor_nodes=array('I');self.neighbor_chains=array('I')
        for v in range(n):
            neighbors=sorted(index.neighbors[v],key=lambda u:(self.chain_id[u],index.rank[u]))
            self.neighbor_nodes.extend(neighbors)
            self.neighbor_chains.extend(self.chain_id[u] for u in neighbors)
            self.offsets.append(len(self.neighbor_nodes))
        self.build_seconds=time.perf_counter()-started

    def group_range(self, v, chain):
        lo,hi=self.offsets[v],self.offsets[v+1]
        return (bisect_left(self.neighbor_chains,chain,lo,hi),
                bisect_right(self.neighbor_chains,chain,lo,hi))

    def groups(self,v):
        i,end=self.offsets[v],self.offsets[v+1]
        while i<end:
            chain=self.neighbor_chains[i]
            hi=bisect_right(self.neighbor_chains,chain,i,end)
            yield chain,i,hi
            i=hi

    def statistics(self):
        arrays=[self.parent,self.heavy,self.depth,self.subtree,self.chain_id,
                self.chain_lengths,self.offsets,self.neighbor_nodes,self.neighbor_chains]
        return {'nodes':len(self.parent),'chains':len(self.chain_lengths),
            'max_chain_nodes':max(self.chain_lengths,default=0),'build_seconds':self.build_seconds,
            'retained_array_bytes':sum(sys.getsizeof(a) for a in arrays),
            'neighbor_entries':len(self.neighbor_nodes),
            'definition':'HLD of a static primary-parent forest; original DAG cross edges retained'}


@dataclass
class ChainDomain:
    core: list
    chain_ids: list
    fragment_nodes: list
    full_chain_nodes: list
    requested_chains: int
    node_budget: int | None
    depth_span: int

    def record(self):
        return {'requested_chains':self.requested_chains,'actual_chains':len(self.chain_ids),
            'chain_ids':self.chain_ids,'fragment_nodes':self.fragment_nodes,
            'full_chain_nodes':self.full_chain_nodes,'total_node_budget':self.node_budget,
            'per_chain_length_cap':None,'depth_span':self.depth_span}


def select_chain_domain(instance,seed,verified,anchor,k,*,chains,node_budget=32):
    if type(k) is not int or k<1:raise ValueError('chain count must be positive')
    if type(anchor) is not int or not 0<=anchor<len(instance.nodes):raise ValueError('invalid chain anchor')
    if node_budget is not None and (type(node_budget) is not int or node_budget<1):raise ValueError('invalid total node budget')
    if not verified.get('feasible'):raise ValueError('chain selection requires a feasible incumbent')
    first=chains.chain_id[anchor];active=[first];queues={first:deque([anchor])}
    ready=deque([first]);scheduled={first};seen={anchor};core=[]
    def allowed(v):
        return not (v!=anchor and instance.nodes[v].operation=='source'
            and verified['node_output'][v][1]==instance.parameters['scale_min']
            and seed['vertices'][v][1]==0)
    def enqueue(c,v):
        if v in seen or not allowed(v) or node_budget is not None and len(seen)>=node_budget:return False
        seen.add(v);queues[c].append(v)
        if c not in scheduled:ready.append(c);scheduled.add(c)
        return True
    while ready:
        c=ready.popleft();scheduled.remove(c)
        v=queues[c].popleft();core.append(v)
        if node_budget is not None and len(core)==node_budget:break
        if v==anchor or instance.nodes[v].operation!='source':
            # Admit at most K chains, then distribute growth among their
            # frontiers. Do not let one zero-distance heavy chain consume
            # the entire budget before the other admitted chains get a turn.
            if len(active)<k:
                for other,lo,hi in chains.groups(v):
                    if other in queues:continue
                    for j in range(lo,hi):
                        u=chains.neighbor_nodes[j]
                        if not allowed(u):continue
                        if node_budget is not None and len(seen)>=node_budget:break
                        queues[other]=deque();active.append(other);enqueue(other,u);break
                    if len(active)>=k or node_budget is not None and len(seen)>=node_budget:break
            for other in active:
                lo,hi=chains.group_range(v,other)
                for j in range(lo,hi):
                    if node_budget is not None and len(seen)>=node_budget:break
                    enqueue(other,chains.neighbor_nodes[j])
                if node_budget is not None and len(seen)>=node_budget:break
        if queues[c] and c not in scheduled:ready.append(c);scheduled.add(c)
    counts=Counter(chains.chain_id[v] for v in core)
    used=[c for c in active if counts[c]]
    return ChainDomain(sorted(core),used,[counts[c] for c in used],
        [chains.chain_lengths[c] for c in used],k,node_budget,
        max(chains.depth[v] for v in core)-min(chains.depth[v] for v in core)+1)
