#!/usr/bin/env python3
"""DAG-preserving heavy/light chains and bounded-width neighborhood growth."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import c2_reference as c2
import c2_domains as d
from c2_paths import long_diamond
from c2_chains import ChainIndex,select_chain_domain


def comb(length):
    instance,_,_=long_diamond(0);doc=instance.as_dict()
    nodes=[{'op':'source','fresh_level':3,'fresh_scale':1}]
    nodes.extend({'op':'identity','operands':[v-1]} for v in range(1,length+1))
    nodes.extend({'op':'identity','operands':[v]} for v in range(1,length+1))
    doc['nodes']=nodes;instance=c2.Instance.from_dict(doc)
    seed={'vertices':[[-1,0,0] for _ in nodes],'edges':[[0,0,0] for _ in instance.edges]}
    checked={'feasible':True,'node_output':[[3,1] for _ in nodes]}
    return instance,seed,checked


class ChainTests(unittest.TestCase):
    def test_forest_heavy_child_and_original_cross_edges_retained(self):
        instance,_,_=long_diamond(16);index=d.GraphIndex(instance);chains=ChainIndex(instance,index=index)
        self.assertEqual(len(chains.chain_lengths),2)
        for v in range(len(instance.nodes)):
            p=chains.parent[v]
            if p>=0:
                self.assertIn(p,instance.nodes[v].operands)
                if chains.heavy[p]!=v:self.assertLess(2*chains.subtree[v],chains.subtree[p])
            lo,hi=chains.offsets[v:v+2]
            self.assertEqual(set(chains.neighbor_nodes[lo:hi]),set(index.neighbors[v]))
            for c,a,b in chains.groups(v):
                self.assertEqual((a,b),chains.group_range(v,c))
                self.assertTrue(all(chains.chain_id[n]==c for n in chains.neighbor_nodes[a:b]))

    def test_same_total_nodes_reaches_farther_with_fewer_chains(self):
        instance,seed,checked=comb(256);index=d.GraphIndex(instance);chains=ChainIndex(instance,index=index)
        bfs=d.select_domain(instance,seed,checked,128,32,index=index)
        span=lambda core:max(chains.depth[v] for v in core)-min(chains.depth[v] for v in core)+1
        for k in [1,2,4]:
            result=select_chain_domain(instance,seed,checked,128,k,chains=chains,node_budget=32)
            self.assertEqual(len(result.core),32)
            self.assertLessEqual(len(result.chain_ids),k)
            self.assertEqual(sum(result.fragment_nodes),len(result.core))
            self.assertGreater(span(result.core),span(bfs))

    def test_whole_chain_mode_has_no_length_cap_and_joint_optimum(self):
        instance,seed,resets=long_diamond(256);initial=self.engine.evaluate(instance,seed)
        costs=[]
        for k in [1,2]:
            with d.DomainSession(instance,self.engine,seed,initial) as session:
                chains=ChainIndex(instance,index=session.index)
                selected=select_chain_domain(instance,seed,initial,resets[0],k,chains=chains,node_budget=None)
                self.assertGreater(max(selected.fragment_nodes),128)
                self.assertIsNone(selected.record()['per_chain_length_cap'])
                answer=session.solve(selected.core,time_limit=10,max_halo=10000,threads=1)
                self.assertTrue(answer['certified_optimal']);costs.append(answer['cost']);session.audit()
        self.assertEqual(costs,[2000,1001])

    def test_resource_refusal_does_not_change_whole_chain_membership(self):
        instance,seed,resets=long_diamond(256);initial=self.engine.evaluate(instance,seed)
        with d.DomainSession(instance,self.engine,seed,initial) as session:
            chains=ChainIndex(instance,index=session.index)
            selected=select_chain_domain(instance,seed,initial,resets[0],2,chains=chains,node_budget=None)
            self.assertEqual(len(selected.core),517)
            answer=session.solve(selected.core,time_limit=10,max_halo=512,threads=1)
            self.assertEqual(answer['status'],'halo_limit');self.assertEqual(answer['cost'],2000)
            self.assertEqual(len(selected.core),517);session.audit()

    def test_cli_reports_chain_budget_separately_from_total_nodes(self):
        instance,seed,_=long_diamond(64)
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);source=folder/'input.json';seedfile=folder/'seed.json';output=folder/'result.json'
            source.write_text(json.dumps(instance.as_dict()));seedfile.write_text(json.dumps(seed))
            command=[sys.executable,str(ROOT/'tools/solve_c2_domains.py'),str(source),'--engine',self.engine.path,
                '--initial-schedule',str(seedfile),'--selection','chain','--chain-count','2','--chain-whole',
                '--domain-nodes','1','--max-halo','1000','--threads','1','--passes','3',
                '--local-seconds','10','--total-seconds','30','--output',str(output)]
            result=subprocess.run(command,capture_output=True,text=True,timeout=40)
            self.assertEqual(result.returncode,0,result.stderr)
            report=json.loads(output.read_text());self.assertEqual(report['final']['cost']['total_cost'],1001)
            self.assertTrue(all(c['chain_domain']['actual_chains']<=2 for c in report['calls']))
            self.assertIsNone(report['calls'][0]['chain_domain']['total_node_budget'])
            self.assertGreater(len(report['calls'][0]['domain']),32)
            self.assertEqual(report['chain_map']['chains'],2)

    def test_high_fanout_does_not_admit_more_chains_than_requested(self):
        instance,seed,checked=comb(64);index=d.GraphIndex(instance);chains=ChainIndex(instance,index=index)
        for budget in [1,2,8,128]:
            result=select_chain_domain(instance,seed,checked,32,2,chains=chains,node_budget=budget)
            self.assertLessEqual(len(result.core),budget)
            self.assertLessEqual(len(set(chains.chain_id[v] for v in result.core)),2)
            self.assertIn(32,result.core)
        for k,budget in [(0,32),(True,32),(2,0),(2,True)]:
            with self.assertRaises(ValueError):select_chain_domain(instance,seed,checked,32,k,chains=chains,node_budget=budget)

    def test_price_amplified_residual_keeps_valid_incumbent_without_bad_bound(self):
        common=c2.common;model=common.IntegerModel()
        b=model.variable('bootstrap',1,cost=1000);r=model.variable('rescale',1,cost=1)
        model.row('fixed_bootstrap',{b:1},0,0);model.row('fixed_rescale',{r:1},1,1)
        x=[2e-8,1-2e-8];raw=1000*x[0]+x[1]
        result=SimpleNamespace(status=0,x=x,fun=raw,mip_dual_bound=raw,mip_gap=0,message='regression')
        class Feasible:
            def run(self,*_a,**_kw):return {'feasible':True}
        def validator(_i,m,res,_e,tol):
            integers=common.validate_integer_primal(m,res,tol)
            return common.validate_primal_objective(m,res,integers,tol),integers,{'feasible':True}
        answer=common.solve(None,Feasible(),model=model,solver=lambda **_kw:result,
            validator=validator,feasibility_oracle=False)
        self.assertEqual(answer['incumbent_objective'],1)
        self.assertIsNone(answer['best_bound']);self.assertFalse(answer['certified_optimal'])
        self.assertEqual(answer['reported_solver_bound'],raw)
        self.assertIsNotNone(answer['bound_issue'])
        result.fun+=1
        with self.assertRaisesRegex(RuntimeError,'raw primal'):
            common.solve(None,Feasible(),model=model,solver=lambda **_kw:result,
                validator=validator,feasibility_oracle=False)
        result.fun=raw;result.x=[0,0]
        with self.assertRaisesRegex(RuntimeError,'violates fixed_rescale'):
            common.validate_integer_primal(model,result,1e-6)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--engine',type=Path,required=True)
    args,rest=p.parse_known_args();ChainTests.engine=c2.Engine(args.engine)
    unittest.main(argv=[sys.argv[0],*rest])
