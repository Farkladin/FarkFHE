#!/usr/bin/env python3
"""Conditional neighborhood oracle versus enumeration and native boundaries."""
import argparse
import itertools
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import c0_reference as c0
import c1_reference as c1
import c2_reference as c2
from audit_local_search import restrict,neighborhood


class LocalOracleTests(unittest.TestCase):
    def test_c0_free_actions_not_induced_states(self):
        i=c0.Instance.from_dict({'schema':c0.SCHEMA,'parameters':{'reset_level':2},'nodes':[
            {'predecessors':[],'fresh_input_level':1},
            {'predecessors':[0],'consume':1,'bootstrap_eligible':True},
            {'predecessors':[1],'consume':1,'bootstrap_eligible':True},
            {'predecessors':[2],'consume':1}]})
        old=self.c0.evaluate(i,[False,True,True,False])
        for domain in ([],[1],[2],[1,2]):
            ref=c0.solve(i,self.c0,model=restrict(c0,i,old,domain))
            values=[]
            for choices in itertools.product((False,True),repeat=len(domain)):
                bits=old['bootstraps'].copy()
                for n,v in zip(domain,choices):bits[n]=v
                r=self.c0.evaluate(i,bits)
                if r['feasible']:values.append(r['bootstrap_count'])
            self.assertTrue(ref['certified_optimal']);self.assertEqual(ref['incumbent_objective'],min(values))
            for n,v in enumerate(old['bootstraps']):
                if n not in domain:self.assertEqual(ref['validation']['bootstraps'][n],v)
            if domain==[2]:self.assertNotEqual(ref['validation']['levels'][3],old['levels'][3])
        with self.assertRaises(ValueError):restrict(c0,i,old,[100])

    def test_c1_joint_local_replacement_increases_count(self):
        i=c1.Instance.from_dict({'schema':c1.SCHEMA,'parameters':{},
            'bootstrap_targets':[{'level':2,'cost':1},{'level':4,'cost':10}],
            'cost_metadata':{'kind':'synthetic','unit':'tick','description':'conditional solve test'},
            'nodes':[{'predecessors':[],'fresh_input_level':1},
                     {'predecessors':[0],'consume':1,'bootstrap_eligible':True},
                     {'predecessors':[1],'consume':1,'bootstrap_eligible':True},
                     {'predecessors':[2],'consume':1},{'predecessors':[3],'consume':1}]})
        old=self.c1.evaluate(i,[-1,4,-1,-1,-1]);domain=[1,2]
        ref=c1.solve(i,self.c1,model=restrict(c1,i,old,domain))
        costs=[]
        for a,b in itertools.product((-1,2,4),repeat=2):
            r=self.c1.evaluate(i,[-1,a,b,-1,-1])
            if r['feasible']:costs.append(r['bootstrap_cost'])
        self.assertTrue(ref['certified_optimal']);self.assertEqual(ref['incumbent_objective'],min(costs))
        self.assertEqual(ref['incumbent_objective'],2)
        self.assertEqual(ref['validation']['bootstrap_count'],2)
        self.assertEqual(ref['validation']['target_levels'][3:],[-1,-1])

    def test_c2_fix_all_vertex_and_edge_actions_outside_domain(self):
        i=c2.Instance.from_dict({'schema':c2.SCHEMA,
            'parameters':{'level_max':2,'scale_min':2,'scale_max':4,'rescale_bits':2,
                          'bootstrap_scale':2,'sink_scale_min':2,'sink_scale_max':2},
            'bootstrap_targets':[{'level':2,'cost':20}], 'rescale_cost':2,
            'cost_metadata':{'kind':'synthetic','unit':'tick','description':'conditional joint test'},
            'nodes':[{'op':'source','fresh_level':2,'fresh_scale':2},
                     {'op':'mul','operands':[0,0],'bootstrap_eligible':True}]})
        old=self.c2.evaluate(i,{'vertices':[[-1,0,0],[2,0,0]],'edges':[[0,0,0],[0,0,0]]})
        locked=c2.solve(i,self.c2,model=restrict(c2,i,old,[]))
        self.assertTrue(locked['certified_optimal']);self.assertEqual(locked['incumbent_objective'],20)
        self.assertEqual(locked['validation']['schedule'],old['schedule'])
        local=c2.solve(i,self.c2,model=restrict(c2,i,old,[1]))
        self.assertTrue(local['certified_optimal']);self.assertEqual(local['incumbent_objective'],2)
        self.assertEqual(local['validation']['schedule']['vertices'][0],old['schedule']['vertices'][0])
        self.assertTrue(self.c2.evaluate(i,local['schedule'])['feasible'])

    def test_shared_fresh_source_is_an_interface(self):
        nodes=[{'predecessors':[]},{'predecessors':[0]},{'predecessors':[0]},
               {'predecessors':[1]},{'predecessors':[2]}]
        self.assertEqual(neighborhood(nodes,1,10),[1,3])


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--c0-engine',type=Path,required=True)
    p.add_argument('--c1-engine',type=Path,required=True);p.add_argument('--c2-engine',type=Path,required=True)
    args,rest=p.parse_known_args()
    LocalOracleTests.c0=c0.Engine(args.c0_engine);LocalOracleTests.c1=c1.Engine(args.c1_engine)
    LocalOracleTests.c2=c2.Engine(args.c2_engine)
    unittest.main(argv=[sys.argv[0],*rest])
