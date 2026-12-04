"""Static DAG coordinates and sparse rectangle neighborhoods.

Mapping is independent of the incumbent. Core selection never expands a BFS;
the conditional solver still constructs its necessary fixed-action halo.
"""
from array import array
from bisect import bisect_left, bisect_right
from collections import OrderedDict
from dataclasses import dataclass
import hashlib
import heapq
import random
import sys
import time


@dataclass(frozen=True)
class Rectangle:
    x0: int
    x1: int
    y0: int
    y1: int

    def __post_init__(self):
        if any(type(v) is not int for v in (self.x0,self.x1,self.y0,self.y1)) or self.x0>self.x1 or self.y0>self.y1:
            raise ValueError('invalid closed rectangle')

    def record(self):return [self.x0,self.x1,self.y0,self.y1]


@dataclass(frozen=True)
class Region:
    rectangle: Rectangle
    core: tuple
    selected_nodes: int
    status: str


class RegionMap:
    """One topological mapping plus O(V) lane-sorted sparse range index.

    X is longest node/multiply depth. Y uses live-value lanes: continue in a
    last-used parent's lane, give a fork's additional live branch another lane,
    and release dead lanes at joins. No physical dense grid is allocated.
    """
    def __init__(self, instance, *, index, axis='node', cache_size=64):
        if axis not in ('node','mul'):raise ValueError('unknown coordinate axis')
        if type(cache_size) is not int or cache_size<0:raise ValueError('invalid rectangle cache size')
        started=time.perf_counter()
        self.axis=axis;self.cache_size=cache_size;self.cache=OrderedDict()
        self.cache_hits=self.cache_misses=0
        self.x=array('q',[0])*len(instance.nodes)
        self.y=array('I',[0])*len(instance.nodes)
        remaining=[len(users) for users in index.successors]
        free=[];lanes=0
        for v in instance.topo:
            parents=set(instance.nodes[v].operands)
            step=int(axis=='node' or instance.nodes[v].operation in ('mul','mul_plain'))
            self.x[v]=(max(self.x[p] for p in parents)+step) if parents else 0
            reusable=[p for p in parents if remaining[p]==1]
            if reusable:
                parent=min(reusable,key=lambda p:(-self.x[p],index.rank[p]))
                lane=self.y[parent]
            elif free:lane=heapq.heappop(free)
            else:lane=lanes;lanes+=1
            self.y[v]=lane
            for p in parents:
                remaining[p]-=1
                if remaining[p]==0 and self.y[p]!=lane:heapq.heappush(free,self.y[p])
            if not remaining[v]:heapq.heappush(free,lane)
        self.lane_nodes=[array('I') for _ in range(lanes)]
        for v in instance.topo:self.lane_nodes[self.y[v]].append(v)
        self.lane_x=[]
        for lane,nodes in enumerate(self.lane_nodes):
            nodes=array('I',sorted(nodes,key=lambda v:(self.x[v],index.rank[v])))
            self.lane_nodes[lane]=nodes
            self.lane_x.append(array('q',(self.x[v] for v in nodes)))
        self.x_max=max(self.x,default=0);self.lanes=lanes
        self.coordinate_sha256=hashlib.sha256(axis.encode()+self.x.tobytes()+self.y.tobytes()).hexdigest()
        self.build_seconds=time.perf_counter()-started

    def query(self, rectangle, *, max_nodes=None):
        if max_nodes is not None and (type(max_nodes) is not int or max_nodes<1):
            raise ValueError('rectangle node budget must be positive')
        key=(rectangle,max_nodes)
        if key in self.cache:
            self.cache_hits+=1;self.cache.move_to_end(key);return self.cache[key]
        self.cache_misses+=1
        ranges=[];count=0
        for lane in range(max(0,rectangle.y0),min(self.lanes-1,rectangle.y1)+1):
            xs=self.lane_x[lane]
            lo=bisect_left(xs,rectangle.x0);hi=bisect_right(xs,rectangle.x1)
            ranges.append((lane,lo,hi));count+=hi-lo
        if max_nodes is not None and count>max_nodes:
            result=Region(rectangle,(),count,'core_limit')
        else:
            core=tuple(sorted(v for lane,lo,hi in ranges for v in self.lane_nodes[lane][lo:hi]))
            result=Region(rectangle,core,count,'selected' if count else 'empty')
        if self.cache_size:
            self.cache[key]=result
            if len(self.cache)>self.cache_size:self.cache.popitem(last=False)
        return result

    def statistics(self):
        arrays=[self.x,self.y,*self.lane_nodes,*self.lane_x]
        # Retained map/index only. Shared graph index, native state and caches
        # are separate; do not present this as total optimizer RSS.
        retained=sum(sys.getsizeof(a) for a in arrays)+sys.getsizeof(self.lane_nodes)+sys.getsizeof(self.lane_x)
        return {'axis':self.axis,'nodes':len(self.x),'x_max':self.x_max,'lanes':self.lanes,
            'build_seconds':self.build_seconds,'coordinate_sha256':self.coordinate_sha256,
            'coordinate_and_range_index_bytes':retained,'cache_capacity':self.cache_size,
            'cached_rectangles':len(self.cache),'cache_hits':self.cache_hits,'cache_misses':self.cache_misses}

    def record(self):
        return {'schema':'farkfhe.c2.region-map.v1',**self.statistics(),
                'x':list(self.x),'y':list(self.y)}


class RectangleSampler:
    """Uniform-node restarts or a random walk over static coordinate space."""
    def __init__(self, mapping, *, widths=(16,), heights=(2,), seed=0, mode='iid', restart=0.2):
        if mode not in ('iid','walk') or not 0<=restart<=1:raise ValueError('invalid rectangle sampler')
        if not widths or not heights or any(type(v) is not int or v<1 for v in (*widths,*heights)):
            raise ValueError('rectangle dimensions must be positive')
        self.mapping=mapping;self.widths=tuple(widths);self.heights=tuple(heights)
        self.rng=random.Random(seed);self.mode=mode;self.restart=restart
        self.center=None;self.proposals=0;self.restarts=0

    def next(self):
        if not self.mapping.x:raise ValueError('cannot sample an empty graph')
        width=self.rng.choice(self.widths);height=self.rng.choice(self.heights)
        restarted=self.center is None or self.mode=='iid' or self.rng.random()<self.restart
        if restarted:
            v=self.rng.randrange(len(self.mapping.x))
            cx,cy=self.mapping.x[v],self.mapping.y[v];self.restarts+=1
        else:
            cx,cy=self.center
            dx=max(1,width//2);dy=max(1,height//2)
            cx=max(0,min(self.mapping.x_max,cx+self.rng.randint(-dx,dx)))
            cy=max(0,min(self.mapping.lanes-1,cy+self.rng.randint(-dy,dy)))
        self.center=(cx,cy);self.proposals+=1
        x0=cx-width//2;y0=cy-height//2
        rectangle=Rectangle(x0,x0+width-1,y0,y0+height-1)
        return rectangle,{'proposal':self.proposals,'center':[cx,cy],
                          'width':width,'height':height,'restarted':restarted,'sampling':self.mode}
