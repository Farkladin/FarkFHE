"""Validate the new initializer, durable deadline results and progress replay."""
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
from c2_seed import rescale_greedy
from generate_asymmetric_workloads import recurrence
from heir_to_earth import c2_instance
from compare_orbit_domain import clear_orbit_outputs,replay_progress,timed_process


class ComparisonHarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine=c2.Engine(ROOT/'build-release/farkfhe-c2')

    def test_linear_seed_is_native_feasible_for_both_structures(self):
        for rounds in [3,8,24]:
            for braided in [False,True]:
                instance=c2.Instance.from_dict(c2_instance(recurrence(rounds,braided)))
                seed=rescale_greedy(instance)
                result=self.engine.evaluate(instance,seed)
                self.assertTrue(result['feasible'])
                self.assertTrue(all(scale==1 and level in [2,3] for level,scale in result['node_output']))

    def test_initializer_rejects_unsupported_contract_without_infeasibility_claim(self):
        doc=c2_instance(recurrence(3,True));doc['parameters']['bootstrap_input_min']=3
        instance=c2.Instance.from_dict(doc)
        with self.assertRaises(ValueError):rescale_greedy(instance)

    def test_expired_deadline_keeps_seed_and_replay_checks_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);instance_path=folder/'instance.json'
            instance_path.write_text(json.dumps(c2_instance(recurrence(3,True))))
            instance=c2.Instance.from_dict(json.loads(instance_path.read_text()))
            output=folder/'report.json';progress=folder/'progress.jsonl'
            command=[sys.executable,str(ROOT/'tools/solve_c2_domains.py'),str(instance_path),
                '--engine',self.engine.path,'--seed-policy','rescale-greedy','--threads','1',
                '--deadline','0','--compact-report','--output',str(output),
                '--progress',str(progress),'--save-initial-schedule',str(folder/'seed.json')]
            result=subprocess.run(command,capture_output=True,text=True,timeout=20)
            self.assertEqual(result.returncode,0,result.stderr)
            answer=json.loads(output.read_text())
            self.assertTrue(answer['final']['feasible'])
            self.assertEqual(answer['termination'],'time_limit')
            self.assertEqual(answer['statistics']['local_calls'],0)
            recovered=replay_progress(progress,instance,self.engine)
            self.assertEqual(recovered['final']['cost'],answer['final']['cost'])
            events=[json.loads(line) for line in progress.read_text().splitlines()]
            events[0]['instance_sha256']='wrong'
            progress.write_text('\n'.join(json.dumps(x) for x in events)+'\n')
            with self.assertRaises(ValueError):replay_progress(progress,instance,self.engine)

    def test_rerun_drops_previous_orbit_plan_and_checkpoints(self):
        with tempfile.TemporaryDirectory() as folder:
            report = Path(folder)/'case.orbit.json'
            earth = report.with_suffix('.mlir')
            artifacts = (report, earth, report.with_suffix('.solves.json'))
            for path in artifacts:
                path.write_text('previous run')
            clear_orbit_outputs(report, earth)
            self.assertFalse(any(path.exists() for path in artifacts))

    def test_docker_start_failure_cannot_validate_a_previous_run(self):
        import run_c3_large_dacapo as runner
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            shared = base/'shared'
            shared.mkdir()
            (shared/'manifest.json').write_text(json.dumps({'rows': [{'name': 'demo'}]}))
            out = base/'external'
            out.mkdir()
            (out/'demo.dacapo.exit').write_text('0')
            (out/'demo.dacapo.mlir').write_text('previous plan')
            args = ['runner', '--base', str(base), '--dacapo-only']
            with patch.object(runner, 'BASE', base), patch.object(sys, 'argv', args), patch.object(
                    subprocess, 'run', return_value=subprocess.CompletedProcess([], 125)) as run:
                runner.main()
            run.assert_called_once()
            row, = json.loads((out/'dacapo-report.json').read_text())['rows']
            self.assertEqual(row['status'], 'container_failed')
            self.assertNotIn('common_c3_ticks', row)

    def test_process_measurement_uses_own_child_status_and_timeout(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'child.log'
            answer=timed_process([sys.executable,'-c','print(123)'],path,5)
            self.assertEqual(answer['exit_code'],0)
            self.assertEqual(answer['process_status'],'completed')
            self.assertGreater(answer['max_rss_bytes'],0)
            answer=timed_process([sys.executable,'-c','import time; time.sleep(2)'],path,0.05)
            self.assertEqual(answer['process_status'],'process_timeout')


if __name__=='__main__':unittest.main()
