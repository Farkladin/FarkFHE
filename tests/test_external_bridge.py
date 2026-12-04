"""Semantic import checks and an independent native state-preservation check."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'integration/baselines'))
from heir_to_earth import convert, c2_instance, earth
from benchmark_external_seed_portfolio import raise_targets
import c2_reference as c2


class ExternalBridgeTests(unittest.TestCase):
    def convert(self, body, origins, prefix='', predecessors=None):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            source = folder / 'source.mlir'
            source.write_text('  func.func @network(%arg0: !secret.secret<tensor<1x8xf32>>) {\n' + prefix + '\n'
                ' %result = secret.generic(%arg0: !secret.secret<tensor<1x8xf32>>) {\n'
                ' ^body(%input0: tensor<1x8xf32>):\n' + body + '\n secret.yield %out : tensor<1x8xf32>\n }\n }\n')
            dag = folder / 'dag.json'
            predecessors = predecessors or [[i] for i in range(len(origins))]
            dag.write_text(json.dumps({'nodes': [{'op': 'source'}] + [{'op': 'identity', 'origin_op': op, 'operands': p} for op, p in zip(origins, predecessors)], 'outputs': [len(origins)]}))
            return convert(source, 'network', dag)

    def test_subtraction_order_plaintext_sign_and_repeated_uses(self):
        doc = self.convert('%a = arith.subf %plain, %input0 : tensor<1x8xf32>\n'
            '%b = arith.subf %a, %plain : tensor<1x8xf32>\n'
            '%out = arith.mulf %b, %b : tensor<1x8xf32>', ['arith.subf', 'arith.subf', 'arith.mulf'], predecessors=[[0], [1], [2, 2]])
        nodes = doc['nodes']
        neg = next(i for i, n in enumerate(nodes) if n['op'] == 'negate')
        self.assertEqual(nodes[neg]['operands'], [0])
        constants = [n for n in nodes if n['op'] == 'constant']
        self.assertNotEqual(constants[0]['value'], constants[1]['value'])
        self.assertEqual([c['negated_plaintext'] for c in constants], [False, True])
        self.assertEqual(nodes[-1]['operands'][0], nodes[-1]['operands'][1])
        self.assertEqual(c2_instance(doc)['nodes'][-2]['operands'][0], c2_instance(doc)['nodes'][-2]['operands'][1])

    def test_signed_rotation_offset_preserved(self):
        doc = self.convert('%out = tensor_ext.rotate %input0, %offset : tensor<1x8xf32>, index',
            ['tensor_ext.rotate'], '%offset = arith.constant -3 : index')
        self.assertEqual(doc['nodes'][1]['offset'], -3)
        self.assertIn('offset = array<i64: -3>', earth(doc))

    def test_dynamic_rotation_and_mismatched_source_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'dynamic rotation'):
            self.convert('%out = tensor_ext.rotate %input0, %offset : tensor<1x8xf32>, index', ['tensor_ext.rotate'])
        with self.assertRaisesRegex(ValueError, 'sequence differs'):
            self.convert('%out = arith.mulf %input0, %input0 : tensor<1x8xf32>', ['arith.addf'])
        with self.assertRaisesRegex(ValueError, 'dependency edges differ'):
            self.convert('%out = arith.mulf %input0, %input0 : tensor<1x8xf32>', ['arith.mulf'], predecessors=[[0]])

    def test_raising_seed_target_preserves_all_use_states(self):
        engine_path = ROOT / 'build-release/farkfhe-c2'
        if not engine_path.exists():
            self.skipTest('release native evaluator not built')
        doc = c2_instance({'nodes': [{'op': 'input', 'operands': []},
            {'op': 'constant', 'operands': [], 'value': 0, 'rms_var': 1},
            {'op': 'mul', 'operands': [0, 1]}], 'outputs': [2]})
        auxiliary = {**doc, 'bootstrap_targets': [{'level': 1, 'cost': 1000}, {'level': 3, 'cost': 1500}]}
        before = {'vertices': [[-1, 0, 0], [1, 0, 0], [-1, 0, 0]], 'edges': [[0, 0, 0], [0, 0, 0]]}
        engine = c2.Engine(engine_path)
        original = engine.evaluate(c2.Instance.from_dict(auxiliary), before)
        instance = c2.Instance.from_dict(doc)
        after = raise_targets(instance, before)
        checked = engine.evaluate(instance, after)
        self.assertTrue(original['feasible'])
        self.assertTrue(checked['feasible'])
        self.assertEqual(original['edge_output'], checked['edge_output'])
        self.assertEqual(original['node_raw'], checked['node_raw'])
        self.assertEqual(checked['node_output'][1], [3, 1])


if __name__ == '__main__':
    unittest.main()
