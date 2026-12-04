"""Check one-time grouping, weighted conditional objectives and original schedules."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))

import c2_domains
import c2_reference as c2
import c3_domains
from c2_seed import rescale_greedy
from orbit_precompress import WholeGraph, make_session
from test_c3_reference import instance, synthetic


class PrecompressionTests(unittest.TestCase):
    engine = c2.Engine(ROOT/'build-release/farkfhe-c2')

    def test_repeated_uses_nonuniform_weights_and_original_audit(self):
        nodes = [{'op': 'source', 'fresh_level': 3, 'fresh_scale': 1}]
        for _ in range(3):
            i = len(nodes)
            nodes.extend([{'op': 'mul', 'operands': [0, 0], 'bootstrap_eligible': True},
                          {'op': 'mul', 'operands': [i, i], 'bootstrap_eligible': True},
                          {'op': 'identity', 'operands': [i+1]}])
        graph = instance(nodes, level=3, scale=3)
        seed = rescale_greedy(graph)
        checked = self.engine.evaluate(graph, seed)
        for profile in (None, synthetic(lambda op, ins, out: 100 if op == 'bootstrap' else 2)):
            with self.subTest(c3=bool(profile)):
                base = (c3_domains.Session(graph, self.engine, seed, checked, profile) if profile else
                        c2_domains.DomainSession(graph, self.engine, seed, checked))
                with base, make_session(graph, self.engine, seed, checked, profile) as session:
                    comp = session.compression
                    self.assertEqual(sorted(comp.node_weights.values()), [1, 3, 3, 3])
                    self.assertEqual(comp.lift(comp.seed), seed)
                    # All three repeated-square vertices are in the free group.
                    domain = [comp.vertices[2]]
                    original = [i for i, v in enumerate(comp.vertices) if v in domain]
                    oracle = base.solve(original, threads=1)
                    with patch('orbit_precompress.group_graph', side_effect=AssertionError('second grouping')):
                        result = session.solve(domain, threads=1)
                        self.assertEqual(result['cost'], oracle['cost'])
                        self.assertFalse(result['certified_optimal'])
                        self.assertIsNone(result['best_bound'])
                        session.solve(domain, threads=1)
                        schedule, full = comp.restore(session, session.audit())
                    self.assertTrue(full['feasible'])
                    for i in set(range(len(graph.nodes))) - set(original):
                        self.assertEqual(schedule['vertices'][i], seed['vertices'][i])
                    for e, (_, consumer, _) in enumerate(graph.edges):
                        if consumer not in original:
                            self.assertEqual(schedule['edges'][e], seed['edges'][e])

    def test_seed_asymmetry_plaintext_and_operation_boundaries(self):
        graph = instance([{'op': 'source', 'fresh_level': 3, 'fresh_scale': 1},
                          *[{'op': 'identity', 'operands': [0], 'bootstrap_eligible': True}
                            for _ in range(3)]], level=3, scale=3)
        seed = rescale_greedy(graph)
        seed['vertices'][1] = [3, 0, 0]
        comp = WholeGraph(graph, seed, [None, None, 'negate', None])
        self.assertEqual(len(set(comp.vertices)), 4)
        self.assertEqual(comp.lift(comp.seed), seed)
        plain = instance([{'op': 'source', 'fresh_level': 3, 'fresh_scale': 1},
                          {'op': 'mul_plain', 'operands': [0], 'plain_scale': 0},
                          {'op': 'mul_plain', 'operands': [0], 'plain_scale': 1}], level=3, scale=3)
        self.assertEqual(len(WholeGraph(plain, None, None).graph.nodes), 3)

    def test_seed_created_after_compression_and_timeout(self):
        graph = instance([{'op': 'source', 'fresh_level': 3, 'fresh_scale': 1},
                          *[{'op': 'mul', 'operands': [0, 0], 'bootstrap_eligible': True}
                            for _ in range(3)]], level=3, scale=3)
        comp = WholeGraph(graph, None, None)
        self.assertEqual(len(comp.graph.nodes), 2)
        seed = comp.initialize_seed(rescale_greedy(comp.graph))
        checked = self.engine.evaluate(graph, seed)
        with make_session(graph, self.engine, seed, checked, compression=comp) as session:
            answer = session.solve([1], time_limit=0, threads=1)
            self.assertEqual(answer['cost'], checked['cost']['total_cost'])
            self.assertFalse(answer['accepted'])
            schedule, restored = comp.restore(session, session.audit())
            self.assertEqual(schedule, seed)
            self.assertEqual(restored['cost'], checked['cost'])


if __name__ == '__main__':
    unittest.main()
