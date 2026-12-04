#!/usr/bin/env python3
"""Static mapping/range queries, conditional ILP safety and random termination."""
import argparse
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import c2_reference as c2
import c2_domains as d
from c2_paths import long_diamond
from c2_regions import Rectangle,RegionMap,RectangleSampler


class RegionTests(unittest.TestCase):
    def test_fork_join_mapping_and_both_horizontal_axes(self):
        instance,_,resets=long_diamond(16);index=d.GraphIndex(instance)
        for axis in ['node','mul']:
            mapping=RegionMap(instance,index=index,axis=axis)
            self.assertEqual(mapping.lanes,2)
            self.assertNotEqual(mapping.y[resets[0]],mapping.y[resets[1]])
            self.assertEqual(mapping.x[resets[0]],mapping.x[resets[1]])
            for v in instance.topo:
                parents=instance.nodes[v].operands
                step=int(axis=='node' or instance.nodes[v].operation in ('mul','mul_plain'))
                self.assertEqual(mapping.x[v],max((mapping.x[p] for p in parents),default=-step)+step if parents else 0)
            self.assertEqual(mapping.x[resets[0]],18 if axis=='node' else 1)

    def test_rectangle_query_matches_brute_force_and_never_truncates(self):
        instance,_,_=long_diamond(33);index=d.GraphIndex(instance);rng=random.Random(123)
        for axis in ['node','mul']:
            mapping=RegionMap(instance,index=index,axis=axis,cache_size=2)
            for _ in range(200):
                x0,x1=sorted([rng.randrange(-3,mapping.x_max+4) for _ in range(2)])
                y0,y1=sorted([rng.randrange(-2,mapping.lanes+2) for _ in range(2)])
                rectangle=Rectangle(x0,x1,y0,y1)
                expected=tuple(v for v in range(len(instance.nodes))
                    if x0<=mapping.x[v]<=x1 and y0<=mapping.y[v]<=y1)
                result=mapping.query(rectangle,max_nodes=8)
                self.assertEqual(result.selected_nodes,len(expected))
                self.assertEqual(result.core,expected if len(expected)<=8 else ())
                self.assertEqual(result.status,'core_limit' if len(expected)>8 else 'selected' if expected else 'empty')
                self.assertIs(mapping.query(rectangle,max_nodes=8),result)
                self.assertLessEqual(len(mapping.cache),2)

    def test_sparse_storage_not_grid_area_and_repeated_operand_not_fork(self):
        instance,_,_=long_diamond(0);doc=instance.as_dict();n=256
        nodes=[{'op':'source','fresh_level':3,'fresh_scale':1}]
        nodes.extend({'op':'identity','operands':[0]} for _ in range(n))
        previous=1
        for _ in range(n):nodes.append({'op':'identity','operands':[previous]});previous=len(nodes)-1
        for leaf in range(2,n+1):nodes.append({'op':'add','operands':[previous,leaf]});previous=len(nodes)-1
        doc['nodes']=nodes;instance=c2.Instance.from_dict(doc)
        mapping=RegionMap(instance,index=d.GraphIndex(instance))
        payload=sum(a.itemsize*len(a) for a in [mapping.x,mapping.y,*mapping.lane_nodes,*mapping.lane_x])
        self.assertEqual(payload,24*len(instance.nodes))
        self.assertGreater(mapping.lanes*mapping.x_max,100*len(instance.nodes))
        self.assertLess(mapping.statistics()['coordinate_and_range_index_bytes'],mapping.lanes*mapping.x_max)
        doc['nodes']=[{'op':'source','fresh_level':3,'fresh_scale':1},
                      {'op':'mul','operands':[0,0]}]
        square=c2.Instance.from_dict(doc)
        self.assertEqual(RegionMap(square,index=d.GraphIndex(square)).lanes,1)

    def test_sampling_and_queries_need_no_graph_search_after_mapping(self):
        instance,_,_=long_diamond(8);index=d.GraphIndex(instance)
        mapping=RegionMap(instance,index=index);digest=mapping.coordinate_sha256
        class Forbidden:
            def __getitem__(self,_):raise AssertionError('graph traversed during rectangle selection')
        index.successors=index.incoming=index.neighbors=index.rank=Forbidden()
        with patch.object(d,'select_domain',side_effect=AssertionError('BFS used for rectangle')):
            for mode in ['iid','walk']:
                a=RectangleSampler(mapping,seed=99,mode=mode,widths=[4,8],heights=[1,2])
                b=RectangleSampler(mapping,seed=99,mode=mode,widths=[4,8],heights=[1,2])
                for _ in range(30):
                    sample=a.next();self.assertEqual(sample,b.next())
                    rectangle,record=sample;cx,cy=record['center']
                    self.assertTrue(rectangle.x0<=cx<=rectangle.x1 and rectangle.y0<=cy<=rectangle.y1)
                    mapping.query(rectangle,max_nodes=128)
        self.assertEqual(mapping.coordinate_sha256,digest)

    def test_rectangle_local_matches_full_conditional_model(self):
        instance,seed,_=long_diamond(8);initial=self.engine.evaluate(instance,seed)
        with d.DomainSession(instance,self.engine,seed,initial) as session:
            mapping=RegionMap(instance,index=session.index)
            for rectangle in [Rectangle(8,11,0,1),Rectangle(1,15,0,1)]:
                region=mapping.query(rectangle,max_nodes=128)
                model=c2.build_model(instance);d.fix_actions(model,instance,session.schedule,set(region.core))
                exact=c2.solve(instance,self.engine,model=model,time_limit=10,threads=1,max_scheduler_work=0)
                self.assertTrue(exact['certified_optimal'])
                result=session.solve(region.core,time_limit=10,max_halo=512,threads=1)
                self.assertEqual(result['cost'],exact['incumbent_objective'])
                session.audit()
            self.assertEqual(session.checked['cost']['total_cost'],1001)

    def test_cli_proposal_limit_is_not_convergence_and_domain_cap_not_used(self):
        instance,seed,_=long_diamond(0)
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);source=folder/'input.json';seedfile=folder/'seed.json'
            output=folder/'result.json';mapping=folder/'map.json'
            source.write_text(json.dumps(instance.as_dict()));seedfile.write_text(json.dumps(seed))
            command=[sys.executable,str(ROOT/'tools/solve_c2_domains.py'),str(source),'--engine',self.engine.path,
                '--initial-schedule',str(seedfile),'--selection','region','--domain-nodes','1',
                '--region-widths','100','--region-heights','100','--region-proposals','25',
                '--region-random-seed','5','--threads','1','--save-region-map',str(mapping),'--output',str(output)]
            result=subprocess.run(command,capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stderr)
            report=json.loads(output.read_text());coords=json.loads(mapping.read_text())
            self.assertEqual(report['final']['cost']['total_cost'],1001)
            self.assertEqual(report['termination'],'proposal_limit')
            self.assertIsNone(report['statistics']['confirmed_no_improvement_step'])
            self.assertFalse(report['statistics']['certified_selected_neighborhood_exhaustion'])
            self.assertEqual(report['region_counts']['proposed'],25)
            self.assertEqual(report['region_counts']['local_calls'],len(report['calls']))
            self.assertEqual(report['region_map']['coordinate_sha256'],coords['coordinate_sha256'])
            counts=report['region_counts']
            self.assertEqual(counts['proposed'],sum(counts[k] for k in ['empty','core_limit','duplicate','local_calls','budget_skip']))
            for call in report['calls']:
                x0,x1,y0,y1=call['region_domain']['rectangle']
                expected=[v for v in range(len(instance.nodes)) if x0<=coords['x'][v]<=x1 and y0<=coords['y'][v]<=y1]
                self.assertEqual(call['domain'],expected)
                self.assertGreater(len(call['domain']),1)

    def test_empty_mapping_and_invalid_arguments(self):
        instance,_,_=long_diamond(0);doc=instance.as_dict();doc['nodes']=[]
        empty=c2.Instance.from_dict(doc);mapping=RegionMap(empty,index=d.GraphIndex(empty))
        self.assertEqual(mapping.query(Rectangle(0,1,0,1)).status,'empty')
        with self.assertRaises(ValueError):RectangleSampler(mapping).next()
        for args in [(1,0,0,1),(0,1,2,1),(0.0,1,0,1)]:
            with self.assertRaises(ValueError):Rectangle(*args)
        with self.assertRaises(ValueError):RectangleSampler(mapping,widths=[0])
        with self.assertRaises(ValueError):RegionMap(empty,index=d.GraphIndex(empty),axis='bad')


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--engine',type=Path,required=True)
    args,rest=p.parse_known_args();RegionTests.engine=c2.Engine(args.engine)
    unittest.main(argv=[sys.argv[0],*rest])
