"""Small semantic checks for the calibration and guarded upstream stage."""
import copy
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
import networkx as nx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'integration/baselines'))
sys.path.insert(0, str(ROOT/'tools'))
from orbit_preprocess import guarded_desquash
from calibrate_c3_profile import quantile
from c3_profile import bootstrap_components


class RecalibrationTests(unittest.TestCase):
    def test_failed_optional_transform_restores_graph_and_nested_attributes(self):
        graph = nx.DiGraph(); graph.add_node('x', metadata={'op': 'input'}); graph.add_node('y')
        graph.add_edge('x', 'y'); graph.graph['outputs'] = {'y'}
        original = copy.deepcopy(graph)
        def broken(g):
            g.nodes['x']['metadata']['op'] = 'damaged'; g.remove_edge('x', 'y')
            g.graph['outputs'].clear(); raise KeyError('new_node_depth')
        restored, metadata = guarded_desquash(graph, broken)
        self.assertEqual(dict(restored.nodes(data=True)), dict(original.nodes(data=True)))
        self.assertEqual(list(restored.edges), list(original.edges))
        self.assertEqual(restored.graph, original.graph)
        self.assertTrue(metadata['fallback'])

    def test_successful_optional_transform_is_retained(self):
        graph = nx.DiGraph()
        result, metadata = guarded_desquash(graph, lambda g: g.add_node('ok'))
        self.assertIs(result, graph); self.assertIn('ok', result)
        self.assertFalse(metadata['fallback'])

    def test_bootstrap_recipe_follows_emitter_for_all_supported_states(self):
        for level in range(1, 4):
            for scale in range(1, level+1):
                for target in range(1, 4):
                    parts = bootstrap_components((level, scale), (target, 1))
                    self.assertEqual(sum(op == 'rescale' for op, _, _ in parts), scale-1)
                    self.assertEqual([p for p in parts if p[0] == 'bootstrap'],
                                     [('bootstrap', (1, 1, 1), (3, 1, 1))])
                    self.assertEqual(parts[-1][2], (target, 1, 1))

    def test_normalization_charges_each_output_level_and_ciphertext(self):
        from evaluate_earth import sink_normalization
        from scripts.latency_estimator import LatencyEstimator
        estimator = LatencyEstimator.__new__(LatencyEstimator)
        estimator.params = SimpleNamespace(Sf=45, Sw=45)
        estimator.op_lmaps = {'rescale_single': {1: 1935, 2: 2553},
                              'upscale_single': {1: 115, 2: 173, 3: 233}}
        output = {'level': 3, 'scale': 135, 'weight': 4}
        value = sink_normalization([output], estimator, 45, 17)
        self.assertEqual(value['additional_rescales'], 8)
        self.assertEqual(value['normalized_management_cost'], 17 + 4*(1935+2553))
        value = sink_normalization([{**output, 'level': 2}], estimator, 45, 17)
        self.assertFalse(value['feasible'])
        self.assertIsNone(value['normalized_management_cost'])

    def test_empirical_percentiles_are_interpolated(self):
        self.assertEqual(quantile([1, 2, 3, 4, 5], .5), 3)
        self.assertAlmostEqual(quantile([10, 20], .05), 10.5)


if __name__ == '__main__':
    unittest.main()
