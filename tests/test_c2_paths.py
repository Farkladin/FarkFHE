#!/usr/bin/env python3
"""Whole-path neighborhoods: exact conditional models and long-range witness."""
import argparse
import copy
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import c2_reference as c2
import c2_domains as d
from c2_paths import long_diamond,select_paths


class PathTests(unittest.TestCase):
    def selection(self,instance,seed,checked,anchor,k):
        return select_paths(instance,seed,checked,anchor,k,index=d.GraphIndex(instance))

    def assert_paths(self,instance,selected):
        edges={(u,v) for u,v,_ in instance.edges};successors=d.GraphIndex(instance).successors
        for path in selected.paths:
            self.assertFalse(instance.nodes[path[0]].operands)
            self.assertFalse(successors[path[-1]])
            self.assertEqual(len(path),len(set(path)))
            self.assertTrue(all((u,v) in edges for u,v in zip(path,path[1:])))

    def test_full_paths_and_no_duplicate_path_for_repeated_operand(self):
        for length in [0,33,256]:
            instance,seed,resets=long_diamond(length);checked=self.engine.evaluate(instance,seed)
            selected=self.selection(instance,seed,checked,resets[0],4)
            self.assert_paths(instance,selected)
            self.assertEqual(len(selected.paths),2)
            self.assertEqual([len(p) for p in selected.paths],[length+5]*2)
            self.assertEqual(len(selected.core),2*length+5)
            self.assertIsNone(selected.record()['path_length_cap'])
            self.assertEqual(selected.fixed_sources,[0])

    def test_two_paths_unlock_improvement_that_bfs_and_one_path_cannot(self):
        instance,seed,resets=long_diamond(64);checked=self.engine.evaluate(instance,seed)
        reference=c2.solve(instance,self.engine,time_limit=10,threads=1,max_scheduler_work=0)
        self.assertTrue(reference['certified_optimal']);self.assertEqual(reference['incumbent_objective'],1001)
        costs=[]
        for k in [0,1,2]:
            with d.DomainSession(instance,self.engine,seed,checked) as session:
                core=(d.select_domain(instance,seed,checked,resets[0],32,index=session.index) if k==0
                      else select_paths(instance,seed,checked,resets[0],k,index=session.index).core)
                result=session.solve(core,time_limit=10,max_halo=10000,threads=1)
                self.assertTrue(result['certified_optimal']);costs.append(result['cost'])
                full=session.audit();self.assertTrue(full['feasible'])
                for v in set(range(len(instance.nodes)))-set(core):
                    self.assertEqual(session.schedule['vertices'][v],seed['vertices'][v])
                for e,(_,consumer,_) in enumerate(instance.edges):
                    if consumer not in core:self.assertEqual(session.schedule['edges'][e],seed['edges'][e])
        self.assertEqual(costs,[2000,2000,1001])

    def test_halo_budget_rejects_without_shortening_selected_paths(self):
        instance,seed,resets=long_diamond(256);checked=self.engine.evaluate(instance,seed)
        with d.DomainSession(instance,self.engine,seed,checked) as session:
            selected=select_paths(instance,seed,checked,resets[0],2,index=session.index)
            before=copy.deepcopy(selected.paths)
            result=session.solve(selected.core,time_limit=10,max_halo=512,threads=1)
            self.assertEqual(result['status'],'halo_limit');self.assertEqual(result['cost'],2000)
            self.assertEqual(selected.paths,before);self.assertEqual(len(selected.core),517)
            self.assertEqual(session.solve(selected.core,time_limit=10,max_halo=10000,threads=1)['cost'],1001)
            session.audit()

    def test_relabelled_ids_preserve_paths_and_joint_solution(self):
        instance,seed,resets=long_diamond(8);doc=instance.as_dict()
        perm=list(range(len(instance.nodes)));random.Random(20261101).shuffle(perm)
        nodes=[None]*len(perm);vertices=[None]*len(perm)
        for old,node in enumerate(doc['nodes']):
            node=copy.deepcopy(node);node['operands']=[perm[p] for p in node['operands']]
            nodes[perm[old]]=node;vertices[perm[old]]=seed['vertices'][old]
        doc['nodes']=nodes;other=c2.Instance.from_dict(doc)
        other_seed={'vertices':vertices,'edges':[[0,0,0] for _ in other.edges]}
        checked=self.engine.evaluate(other,other_seed)
        with d.DomainSession(other,self.engine,other_seed,checked) as session:
            selected=select_paths(other,other_seed,checked,perm[resets[0]],2,index=session.index)
            self.assert_paths(other,selected)
            self.assertEqual(session.solve(selected.core,time_limit=10,threads=1)['cost'],1001)
            session.audit()

    def test_cli_kpath_does_not_use_domain_nodes_as_path_length_cap(self):
        instance,seed,_=long_diamond(64)
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);source=folder/'input.json';seedfile=folder/'seed.json';report=folder/'report.json'
            source.write_text(json.dumps(instance.as_dict()));seedfile.write_text(json.dumps(seed))
            command=[sys.executable,str(ROOT/'tools/solve_c2_domains.py'),str(source),
                '--engine',self.engine.path,'--initial-schedule',str(seedfile),'--selection','kpath',
                '--paths','2','--domain-nodes','1','--max-halo','10000','--threads','1',
                '--passes','3','--local-seconds','10','--total-seconds','30','--output',str(report)]
            result=subprocess.run(command,capture_output=True,text=True,timeout=40)
            self.assertEqual(result.returncode,0,result.stderr)
            answer=json.loads(report.read_text());self.assertEqual(answer['final']['cost']['total_cost'],1001)
            self.assertGreater(answer['calls'][0]['path_domain']['path_lengths'][0],32)
            self.assertEqual(answer['calls'][0]['path_domain']['core_nodes'],133)
            self.assertIsNone(answer['statistics']['path_sizes']['path_length_cap'])

    def test_invalid_inputs(self):
        instance,seed,resets=long_diamond(1);checked=self.engine.evaluate(instance,seed)
        for anchor,k in [(-1,1),(999,1),(True,1),(resets[0],0),(resets[0],True)]:
            with self.assertRaises(ValueError):self.selection(instance,seed,checked,anchor,k)
        with self.assertRaises(ValueError):long_diamond(-1)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--engine',type=Path,required=True)
    args,rest=p.parse_known_args();PathTests.engine=c2.Engine(args.engine)
    unittest.main(argv=[sys.argv[0],*rest])
