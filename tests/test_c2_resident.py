#!/usr/bin/env python3
"""Resident execution vs independent full evaluation and stateless local ILPs."""
import argparse
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
sys.path.insert(0,str(ROOT/'integration/baselines'))
import c2_reference as c2
import c2_domains as d
from c2_seed import rescale_greedy
from generate_asymmetric_workloads import recurrence
from heir_to_earth import c2_instance


class ResidentTests(unittest.TestCase):
    def instance(self,rounds=3):
        return c2.Instance.from_dict(c2_instance(recurrence(rounds,True)))

    def test_hot_call_has_no_full_transport_evaluation_or_schedule_copy(self):
        instance=self.instance(8);seed=rescale_greedy(instance)
        verified=self.engine.evaluate(instance,seed)
        with d.DomainSession(instance,self.engine,seed,verified) as session:
            def no_full_copy(value,*a,**kw):
                self.assertFalse(value is session.schedule or value is session.checked or value is seed)
                return original_copy(value,*a,**kw)
            original_copy=copy.deepcopy
            with patch.object(self.engine,'evaluate',side_effect=AssertionError('whole-graph evaluation in hot path')), \
                 patch.object(c2.Instance,'transport',side_effect=AssertionError('whole-graph transport in hot path')), \
                 patch.object(c2.Instance,'as_dict',side_effect=AssertionError('whole-graph dict in hot path')), \
                 patch.object(c2,'schedule_transport',side_effect=AssertionError('whole-schedule transport in hot path')), \
                 patch.object(d,'adjacency',side_effect=AssertionError('index rebuilt in hot path')), \
                 patch.object(copy,'deepcopy',side_effect=no_full_copy):
                domain=d.select_domain(instance,session.schedule,session.checked,5,12,index=session.index)
                answer=session.solve(domain,time_limit=10,threads=1)
                self.assertTrue(answer['certified_optimal'])
                self.assertTrue(answer['accepted'])
                self.assertLessEqual(answer['evaluated_nodes'],answer['halo_nodes'])
            full=session.audit()
            self.assertEqual(full['cost']['total_cost'],answer['cost'])
            self.assertEqual(session.execution_statistics()['full_graph_evaluations_inside_local_calls'],0)

    def test_bad_native_primal_response_rolls_back_transaction(self):
        instance=self.instance();seed=rescale_greedy(instance);verified=self.engine.evaluate(instance,seed)
        with d.DomainSession(instance,self.engine,seed,verified) as session:
            before=copy.deepcopy(session.schedule)
            domain=d.select_domain(instance,session.schedule,session.checked,5,12,index=session.index)
            original=session.native.apply
            def corrupted(*a,**kw):
                answer=original(*a,**kw)
                answer['cost']['total_cost']+=1
                return answer
            with patch.object(session.native,'apply',side_effect=corrupted):
                with self.assertRaisesRegex(RuntimeError,'feasibility/cost'):session.solve(domain,time_limit=10,threads=1)
            self.assertFalse(session.native.pending)
            self.assertEqual(session.schedule,before)
            session.audit()
            self.assertTrue(session.solve(domain,time_limit=10,threads=1)['accepted'])
            session.audit()

    def test_infeasible_trial_and_noop_do_not_change_seed(self):
        instance=self.instance();seed=rescale_greedy(instance)
        with c2.ResidentEngine(self.engine,instance,seed) as native:
            # Raising the source scale makes its repeated-square users illegal.
            answer=native.apply([(0,[-1,0,2])],[])
            self.assertFalse(answer['feasible'])
            native.rollback();self.assertTrue(native.verify()['identical'])
            self.assertEqual(native.revision,0)
            # A no-op transaction remains feasible and advances only on commit.
            answer=native.apply([],[])
            self.assertEqual(answer['nodes'],[])
            native.commit();self.assertEqual(native.revision,1)
            self.assertTrue(native.verify()['identical'])
        self.assertEqual(native.process.returncode,0)

    def test_high_fanout_selection_and_halo_stop_without_scanning_suffix(self):
        doc=c2_instance(recurrence(1,False))
        doc['nodes']=[{'op':'source','fresh_level':3,'fresh_scale':1}]+[
            {'op':'identity','operands':[0]} for _ in range(9999)]
        instance=c2.Instance.from_dict(doc)
        seed={'vertices':[[-1,0,0] for _ in instance.nodes],
              'edges':[[0,0,0] for _ in instance.edges]}
        verified=self.engine.evaluate(instance,seed);index=d.GraphIndex(instance)
        class Counted:
            def __init__(self,values):self.values=values;self.visits=0
            def __iter__(self):
                for value in self.values:
                    self.visits+=1;yield value
        neighbors=Counted(index.neighbors[0]);index.neighbors[0]=neighbors
        self.assertEqual(d.select_domain(instance,seed,verified,0,32,index=index),list(range(32)))
        self.assertEqual(neighbors.visits,31)
        successors=Counted(index.successors[0]);index.successors[0]=successors
        self.assertIsNone(d.reduce_domain(instance,seed,verified,[0],32,index=index,_resident=True))
        self.assertEqual(successors.visits,32)

    def test_cli_same_prefix_matches_stateless_and_records_stages(self):
        instance=self.instance()
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);source=folder/'input.json';source.write_text(json.dumps(instance.as_dict()))
            reports=[]
            for execution in ['stateless','resident']:
                output=folder/f'{execution}.json'
                command=[sys.executable,str(ROOT/'tools/solve_c2_domains.py'),str(source),
                    '--engine',self.engine.path,'--seed-policy','rescale-greedy','--threads','1',
                    '--execution',execution,'--domain-nodes','12','--selection','hybrid',
                    '--local-seconds','10','--total-seconds','60','--passes','3',
                    '--max-local-calls','8','--output',str(output)]
                result=subprocess.run(command,capture_output=True,text=True,timeout=30)
                self.assertEqual(result.returncode,0,result.stderr)
                reports.append(json.loads(output.read_text()))
            old,new=reports
            self.assertEqual(new['termination'],'call_limit')
            self.assertIsNone(new['statistics']['confirmed_no_improvement_step'])
            self.assertEqual(new['final']['cost'],old['final']['cost'])
            self.assertEqual(new['schedule'],old['schedule'])
            self.assertEqual([(c['domain'],c['before'],c['after']) for c in new['calls']],
                             [(c['domain'],c['before'],c['after']) for c in old['calls']])
            self.assertEqual(new['execution']['mode'],'persistent_native_delta')
            self.assertEqual(new['execution']['final_full_audits'],1)
            self.assertTrue(all(c['timing']['solver_seconds']>=0 for c in new['calls']))

    def test_zero_work_and_halo_limit_keep_resident_usable(self):
        instance=self.instance();seed=rescale_greedy(instance);verified=self.engine.evaluate(instance,seed)
        with d.DomainSession(instance,self.engine,seed,verified) as session:
            result=session.solve([5],max_halo=1,time_limit=10,threads=1)
            self.assertEqual(result['status'],'halo_limit');self.assertFalse(result['accepted'])
            empty=session.solve([],time_limit=10,threads=1)
            self.assertEqual(empty['cost'],verified['cost']['total_cost'])
            session.audit()
            domain=d.select_domain(instance,session.schedule,session.checked,5,12,index=session.index)
            limited=session.solve(domain,time_limit=0,threads=1)
            self.assertFalse(limited['certified_optimal'])
            self.assertFalse(session.native.pending)
            session.audit()


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--engine',type=Path,required=True)
    args,rest=parser.parse_known_args();ResidentTests.engine=c2.Engine(args.engine)
    unittest.main(argv=[sys.argv[0],*rest])
