#!/usr/bin/env python3
"""Reduced C2 ILP vs full conditional ILP and native branch-and-bound."""
import argparse
import copy
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import c2_reference as c2
import c2_domains as d
from summarize_c2_domains import summarize


def document(nodes,**params):
    p={'level_max':3,'scale_min':1,'scale_max':3,'rescale_bits':1,'bootstrap_scale':1,
       'sink_scale_min':2,'sink_scale_max':2};p.update(params)
    return {'schema':c2.SCHEMA,'parameters':p,'nodes':nodes,'bootstrap_targets':[{'level':3,'cost':20}],
            'rescale_cost':2,'cost_metadata':{'kind':'synthetic','unit':'tick','description':'conditional C2 test'}}


class JointDomainReferenceTests(unittest.TestCase):
    def check(self,instance,seed,domain):
        verified=self.engine.evaluate(instance,seed);self.assertTrue(verified['feasible'])
        full=d.solve_restricted_full(instance,self.engine,seed,domain,time_limit=10)
        local=d.solve_local(instance,self.engine,seed,domain,time_limit=10)
        self.assertTrue(full['certified_optimal'],full);self.assertTrue(local['certified_optimal'],local)
        self.assertEqual(local['cost'],full['incumbent_objective'])
        with d.DomainSession(instance,self.engine,seed,verified) as session:
            resident=session.solve(domain,time_limit=10)
            self.assertTrue(resident['certified_optimal'],resident)
            self.assertEqual(resident['cost'],local['cost'])
            session.audit()
        native=d.solve_native(instance,self.engine,seed,domain,max_work=2000000)
        self.assertTrue(native['feasible']);self.assertLessEqual(native['cost']['total_cost'],verified['cost']['total_cost'])
        if native['domain']['completed']:self.assertEqual(native['cost']['total_cost'],local['cost'])
        else:self.assertGreaterEqual(native['cost']['total_cost'],local['cost'])
        core=set(domain)
        for result in [local,native]:
            schedule=result['schedule']
            for i,action in enumerate(seed['vertices']):
                if i not in core:self.assertEqual(schedule['vertices'][i],action)
            for e,(_,consumer,_) in enumerate(instance.edges):
                if consumer not in core:self.assertEqual(schedule['edges'][e],seed['edges'][e])
        return local,native

    def test_flexible_exit_cut_sink_and_outside_constant(self):
        instance=c2.Instance.from_dict(document([
            {'op':'source','fresh_level':2,'fresh_scale':1},
            {'op':'identity','operands':[0],'bootstrap_eligible':True},
            {'op':'identity','operands':[1],'bootstrap_eligible':True},
            {'op':'mul','operands':[2,2]},
            {'op':'source','fresh_level':3,'fresh_scale':1},
            {'op':'identity','operands':[4],'bootstrap_eligible':True},
            {'op':'mul','operands':[5,5]}]))
        seed={'vertices':[[-1,0,0],[3,0,0],[3,0,0],[-1,0,0],[-1,0,0],[3,0,0],[-1,0,0]],
              'edges':[[0,0,0] for _ in instance.edges]}
        local,native=self.check(instance,seed,[1]);self.assertEqual(local['cost'],40)
        self.assertEqual(local['reduced_nodes'],3);self.assertEqual(local['outside_cost'],20)
        self.assertTrue(native['domain']['completed']);self.assertEqual(native['domain']['reduced_nodes'],3)
        verified=self.engine.evaluate(instance,seed)
        self.assertLess(local['validation']['node_output'][1][0],verified['node_output'][1][0])
        self.assertEqual(local['validation']['node_output'][2],verified['node_output'][2])
        limit=d.solve_local(instance,self.engine,seed,[1],max_halo=1)
        self.assertEqual(limit['status'],'halo_limit');self.assertEqual(limit['cost'],60)
        native=d.solve_native(instance,self.engine,seed,[1],max_work=0)
        self.assertEqual(native['status'],'local_limit');self.assertEqual(native['schedule'],seed)

    def test_joint_source_rescale_and_use_ownership(self):
        instance=c2.Instance.from_dict(document([
            {'op':'source','fresh_level':3,'fresh_scale':2},
            {'op':'identity','operands':[0]}, {'op':'identity','operands':[0]}],sink_scale_min=1,sink_scale_max=1))
        seed={'vertices':[[-1,0,0]]*3,'edges':[[1,0,0],[1,0,0]]}
        locked,_=self.check(instance,seed,[0]);self.assertEqual(locked['cost'],4)
        shared,native=self.check(instance,seed,[0,1,2]);self.assertEqual(shared['cost'],2)
        self.assertTrue(native['domain']['completed'])

    def test_plaintext_scale_survives_local_reduction(self):
        instance=c2.Instance.from_dict(document([
            {'op':'source','fresh_level':3,'fresh_scale':1},
            {'op':'mul_plain','operands':[0],'plain_scale':1},
            {'op':'identity','operands':[1]}, {'op':'identity','operands':[1]}],
            sink_scale_min=1,sink_scale_max=1))
        seed={'vertices':[[-1,0,0]]*4,'edges':[[0,0,0],[1,0,0],[1,0,0]]}
        result,native=self.check(instance,seed,[1,2,3]);self.assertEqual(result['cost'],2)
        self.assertTrue(native['domain']['completed'])

    def test_real_sink_and_invalid_domains(self):
        instance=c2.Instance.from_dict(document([
            {'op':'source','fresh_level':2,'fresh_scale':1},
            {'op':'identity','operands':[0],'bootstrap_eligible':True},
            {'op':'mul','operands':[1,1]}],sink_level_min=3))
        seed={'vertices':[[-1,0,0],[3,0,0],[-1,0,0]],'edges':[[0,0,0]]*3}
        locked,_=self.check(instance,seed,[1]);self.assertEqual(locked['cost'],20)
        empty,_=self.check(instance,seed,[]);self.assertEqual(empty['cost'],20)
        verified=self.engine.evaluate(instance,seed)
        for domain in [[-1],[100],[1,1]]:
            with self.assertRaises(ValueError):d.reduce_domain(instance,seed,verified,domain)

    def test_entry_and_next_bootstrap_constraints(self):
        # A bootstrap cannot hide an input level below its minimum.
        entry=c2.Instance.from_dict(document([
            {'op':'source','fresh_level':1,'fresh_scale':1},
            {'op':'identity','operands':[0],'bootstrap_eligible':True}],
            bootstrap_input_min=2,sink_scale_min=1,sink_scale_max=1))
        seed={'vertices':[[-1,0,0],[-1,0,0]],'edges':[[0,0,0]]}
        verified=self.engine.evaluate(entry,seed)
        reduced=d.reduce_domain(entry,seed,verified,[1])
        model=c2.build_model(reduced.instance,sinks=reduced.sinks)
        free={i for i,flag in enumerate(reduced.core) if flag};d.fix_actions(model,reduced.instance,reduced.seed,free)
        vertex=next(iter(free));d._fix(model,model.vertex_actions[vertex][0],1)
        result=c2.common.milp(**model.arrays(),options={'time_limit':10})
        self.assertEqual(result.status,2,'entry contract must forbid a reset on too-low input')

        # Removing a core reset leaves the next fixed reset below its input
        # minimum after an intervening fixed rescale, even though its target is 3.
        exit=c2.Instance.from_dict(document([
            {'op':'source','fresh_level':2,'fresh_scale':1},
            {'op':'identity','operands':[0],'bootstrap_eligible':True},
            {'op':'mul','operands':[1,1]},
            {'op':'identity','operands':[2],'bootstrap_eligible':True},
            {'op':'mul','operands':[3,3]}],bootstrap_input_min=2))
        seed={'vertices':[[-1,0,0],[3,0,0],[-1,1,0],[3,0,0],[-1,0,0]],
              'edges':[[0,0,0] for _ in exit.edges]}
        illegal=copy.deepcopy(seed);illegal['vertices'][1][0]=-1
        self.assertFalse(self.engine.evaluate(exit,illegal)['feasible'])
        local,native=self.check(exit,seed,[1]);self.assertEqual(local['cost'],42)
        self.assertTrue(native['domain']['completed'])

    def test_window_and_hybrid_cli_and_metrics(self):
        instance=c2.Instance.from_dict(document([
            {'op':'source','fresh_level':3,'fresh_scale':2},
            {'op':'identity','operands':[0]},
            {'op':'identity','operands':[1]}, {'op':'identity','operands':[1]}],
            sink_scale_min=1,sink_scale_max=1))
        self.assertEqual(list(d.window_domains(instance,2,1)),[[0,1],[1,2],[2,3]])
        with self.assertRaises(ValueError):list(d.window_domains(instance,2,3))
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory);source=path/'instance.json';seed=path/'seed.json'
            source.write_text(json.dumps(instance.as_dict()));seed.write_text(json.dumps(
                {'vertices':[[-1,0,0]]*4,'edges':[[0,0,0],[1,0,0],[1,0,0]]}))
            for selection in ['candidate','window','hybrid']:
                output=path/f'{selection}.json'
                process=subprocess.run([sys.executable,str(Path(__file__).resolve().parents[1]/'tools/solve_c2_domains.py'),
                    str(source),'--engine',self.engine.path,'--initial-schedule',str(seed),
                    '--selection',selection,'--domain-nodes','4','--window-nodes','3' if selection=='hybrid' else '4','--window-stride','1',
                    '--passes','3','--total-seconds','10','--output',str(output)],capture_output=True,text=True)
                self.assertEqual(process.returncode,0,process.stderr)
                report=json.loads(output.read_text());self.assertEqual(report['final']['cost']['total_cost'],2)
                stats=report['statistics'];self.assertEqual(stats['local_calls'],len(report['calls']))
                self.assertEqual(stats['termination'],'no_improvement_sweep')
                self.assertGreater(stats['sizes']['model_variables']['min'],0)
                self.assertEqual(stats,summarize(report))
                replay=summarize(report,instance,self.engine)
                self.assertEqual(stats['sizes'],replay['sizes'])
                if selection=='window':self.assertEqual(set(stats['calls_by_selection']),{'window'})
                if selection=='hybrid':self.assertEqual(set(stats['calls_by_selection']),{'candidate','window'})
            # A finite pass budget with a strict improvement is explicitly not
            # reported as convergence, even when its cost is independently optimal.
            report['termination']='pass_limit'
            self.assertFalse(d.search_statistics(report)['no_improvement_sweep'])

    def test_random_reconvergent_and_repeated_uses(self):
        rng=random.Random(20261031);completed=0
        for trial in range(20):
            nodes=[{'op':'source','fresh_level':3,'fresh_scale':1+rng.randrange(2)}]
            for i in range(1,4+rng.randrange(2)):
                a,b=rng.randrange(i),rng.randrange(i)
                nodes.append({'op':rng.choice(['mul','add']),'operands':[a,b],'bootstrap_eligible':True})
            permutation=list(range(len(nodes)));rng.shuffle(permutation)
            relabeled=[None]*len(nodes)
            for i,node in enumerate(nodes):
                node=copy.deepcopy(node)
                if 'operands' in node:node['operands']=[permutation[j] for j in node['operands']]
                relabeled[permutation[i]]=node
            nodes=relabeled
            doc=document(nodes,sink_scale_min=1,sink_scale_max=3)
            doc['bootstrap_targets']=[{'level':1,'cost':rng.randrange(2)}, {'level':2,'cost':3}, {'level':3,'cost':20}]
            instance=c2.Instance.from_dict(doc)
            seed=self.engine.run(instance,'optimize','greedy',0,0,100000)
            if not seed['feasible']:continue
            domain=rng.sample(list(range(len(nodes))),rng.randrange(min(3,len(nodes))+1))
            local,native=self.check(instance,seed['schedule'],domain)
            completed+=native['domain']['completed']
        self.assertGreaterEqual(completed,15,'tiny native conditional searches should finish')


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--engine',type=Path,required=True);args,rest=p.parse_known_args()
    JointDomainReferenceTests.engine=c2.Engine(args.engine)
    unittest.main(argv=[sys.argv[0],*rest])
