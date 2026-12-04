#!/usr/bin/env python3
"""Real compiler graph export, public inputs, and fail-closed import checks."""
import argparse
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import import_heir_workloads as importer
import c2_reference as c2


class WorkloadImportTests(unittest.TestCase):
    def export(self,source):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory);ir=path/'input.mlir';output=path/'dag.json';ir.write_text(source)
            process=subprocess.run([str(self.driver),str(ir),
                f'--farkfhe-export-dag=function=network output={output}', '-o','/dev/null'],capture_output=True,text=True)
            if process.returncode or 'error:' in process.stderr:return None,process.stderr
            return json.loads(output.read_text()),process.stderr

    def test_mixed_public_weights_and_repeated_ciphertext_use(self):
        source=(ROOT/'integration/heir/tests/export_dag.mlir').read_text()
        graph,errors=self.export(source);self.assertIsNotNone(graph,errors)
        nodes=importer.canonical_graph(graph);self.assertEqual([n['op'] for n in nodes],['source','mul_plain','identity','mul','identity'])
        self.assertEqual(nodes[3]['operands'],[2,2])
        self.assertEqual(sum(n['op']=='source' for n in nodes),1)
        document=importer.instances(nodes)['c2'];instance=c2.Instance.from_dict(document)
        reference=c2.solve(instance,self.engine,time_limit=10)
        self.assertTrue(reference['certified_optimal']);self.assertTrue(reference['validation']['feasible'])
        enumeration=self.engine.run(instance,'enumerate',2000000)
        self.assertTrue(enumeration['enumeration_completed'])
        self.assertEqual(reference['incumbent_objective'],enumeration['cost']['total_cost'])
        stats=importer.graph_statistics(nodes);self.assertEqual(stats['use_edges'],5)
        high=importer.instances(nodes,10)['c2']
        self.assertEqual([t['level'] for t in high['bootstrap_targets']],[1,5,10])
        self.assertEqual(high['nodes'][0]['fresh_level'],10)
        with self.assertRaises(ValueError):importer.instances(nodes,2)

    def test_unsupported_ciphertext_operation_and_group_are_rejected(self):
        source=(ROOT/'integration/heir/tests/export_dag.mlir').read_text()
        unsupported=source.replace('arith.mulf %in, %w','arith.divf %in, %w')
        self.assertIn('unsupported encrypted operation',self.export(unsupported)[1])
        group=source.replace('tensor<1x8xf64>','tensor<2x8xf64>')
        self.assertIn('one packed ciphertext per value',self.export(group)[1])
        managed=source.replace('arith.mulf %in, %w : tensor<1x8xf64>',
                               'mgmt.bootstrap %in : tensor<1x8xf64>')
        self.assertIn('export pre-management IR',self.export(managed)[1])

    def test_pruning_preserves_only_actual_outputs_and_rejects_nonssa(self):
        graph={'schema':'farkfhe.arithmetic-dag.v1','nodes':[
            {'op':'source','operands':[],'origin_op':'arg'},
            {'op':'identity','operands':[0],'origin_op':'dead'},
            {'op':'mul','operands':[0,0],'origin_op':'square'}],'outputs':[2]}
        nodes=importer.canonical_graph(graph);self.assertEqual(len(nodes),3)
        self.assertEqual(nodes[-1]['origin_op'],'observable_output')
        bad=copy.deepcopy(graph);bad['nodes'][1]['operands']=[2]
        with self.assertRaises(ValueError):importer.canonical_graph(bad)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--driver',type=Path,required=True);p.add_argument('--engine',type=Path,required=True)
    args,rest=p.parse_known_args();WorkloadImportTests.driver=args.driver.resolve();WorkloadImportTests.engine=c2.Engine(args.engine)
    unittest.main(argv=[sys.argv[0],*rest])
