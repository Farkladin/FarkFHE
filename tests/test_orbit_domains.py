"""Check conditional costs, lifting, boundary DP, and unrestricted certificates."""
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))

import c2_domains
import c2_reference as c2
from c2_seed import rescale_greedy
from c3_domains import Session
from orbit_domains import OrbitC2Session, OrbitC3Session
from test_c3_reference import instance, synthetic


class OrbitDomainTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = c2.Engine(ROOT/'build-release/farkfhe-c2')

    def compare(self, graph, core, *, spacing=100, profile=None, ops=None):
        seed = rescale_greedy(graph)
        verified = self.engine.evaluate(graph, seed)
        classes = ((Session, OrbitC3Session) if profile else (c2_domains.DomainSession, OrbitC2Session))
        extra = (profile, ops) if profile else ()
        answers = []
        for cls in classes:
            with cls(graph, self.engine, seed, verified, *extra) as session:
                session.partition_size = spacing
                result = session.solve(core, time_limit=15, threads=1)
                self.assertTrue(session.audit()['feasible'])
                for i, action in enumerate(session.schedule['vertices']):
                    if i not in core:
                        self.assertEqual(action, seed['vertices'][i])
                for e, (_, consumer, _) in enumerate(graph.edges):
                    if consumer not in core:
                        self.assertEqual(session.schedule['edges'][e], seed['edges'][e])
                answers.append(result)
        self.assertTrue(answers[0]['certified_optimal'])
        self.assertEqual(answers[0]['cost'], answers[1]['cost'])
        return answers[1]

    def test_weighted_lift_with_repeated_operands_multiple_outputs_and_fixed_halo(self):
        nodes = [{'op': 'source', 'fresh_level': 3, 'fresh_scale': 1}]
        for i in (1, 4):
            nodes.extend([{'op': 'identity', 'operands': [0], 'bootstrap_eligible': True},
                          {'op': 'mul', 'operands': [i, i], 'bootstrap_eligible': True},
                          {'op': 'identity', 'operands': [i + 1]}])
        graph = instance(nodes, level=3, scale=3)
        for profile in (None, synthetic(lambda op, ins, out: 100 if op == 'bootstrap' else 2)):
            with self.subTest(profile=bool(profile)):
                result = self.compare(graph, [1, 2, 4, 5], profile=profile)
                self.assertLess(result['orbit']['compressed_nodes'], result['orbit']['local_nodes'])
                self.assertFalse(result['certified_optimal'])
                self.assertIsNone(result['best_bound'])

    def test_distinct_unary_prices_at_otherwise_identical_nodes(self):
        from c3_profile import Profile
        profile = synthetic(lambda *args: 1)
        doc = copy.deepcopy(profile.document)
        for op, price in [('negate', 2), ('rotate_1', 5)]:
            doc['implementations'][op] = 'synthetic-regression'
            for level, scale, degree in doc['states']:
                state = dict(level=level, scale=scale, degree=degree)
                doc['cells'].append(dict(operation=op, implementation='synthetic-regression',
                                         inputs=[state], output=state, status='estimated',
                                         estimator='synthetic-regression-only', cost_ticks=price))
        graph = instance([{'op': 'source', 'fresh_level': 3, 'fresh_scale': 1},
                          {'op': 'identity', 'operands': [0]}, {'op': 'identity', 'operands': [0]}],
                         level=3, scale=3)
        result = self.compare(graph, [1, 2], profile=Profile(doc, allow_estimated=True),
                              ops=[None, 'negate', 'rotate_1'])
        self.assertTrue(result['certified_optimal'])
        self.assertEqual(result['cost'], 7)

    def test_nonunit_scale_and_independently_fixed_square_inputs(self):
        doc = json.loads((ROOT/'examples/c2/bootstrap_or_rescale.json').read_text())
        doc['parameters']['sink_scale_min'] = 9
        doc['parameters']['sink_scale_max'] = 9
        graph = c2.Instance.from_dict(doc)
        seed = {'vertices': [[-1, 0, 0], [-1, 0, 0]], 'edges': [[0, 0, 0], [0, 0, 1]]}
        checked = self.engine.evaluate(graph, seed)
        self.assertTrue(checked['feasible'])
        for domain in ([], [0], list(graph.topo)):
            with self.subTest(domain=domain):
                with OrbitC2Session(graph, self.engine, seed, checked) as session:
                    result = session.solve(domain, threads=1)
                    self.assertEqual(result['cost'], 0)
                    self.assertTrue(result['certified_optimal'])
                    self.assertEqual(session.audit()['edge_output'], checked['edge_output'])

    def test_repeated_fixed_domain_reuses_only_the_same_boundary_model(self):
        graph = instance([{'op': 'source', 'fresh_level': 3, 'fresh_scale': 1},
                          {'op': 'identity', 'operands': [0]}], level=3, scale=3)
        seed = rescale_greedy(graph)
        with OrbitC2Session(graph, self.engine, seed, self.engine.evaluate(graph, seed)) as session:
            first = session.solve([1], threads=1)
            second = session.solve([1], threads=1)
            different = session.solve([0], threads=1)
            self.assertEqual(first['orbit']['leaf_solves'], 1)
            self.assertEqual(second['orbit']['leaf_solves'], 0)
            self.assertEqual(second['orbit']['cache_hits'], 1)
            self.assertEqual(different['orbit']['cache_hits'], 0)
            self.assertEqual(session.audit()['cost']['total_cost'], first['cost'])

    def test_siso_boundary_table_matches_whole_ilp(self):
        nodes = [{'op': 'source', 'fresh_level': 3, 'fresh_scale': 1}]
        for i in range(1, 11):
            nodes.append({'op': 'mul_plain', 'operands': [i-1], 'plain_scale': 1,
                          'bootstrap_eligible': True})
        graph = instance(nodes, level=3, scale=3)
        for profile in (None, synthetic(lambda op, ins, out: 30 if op == 'bootstrap' else 1)):
            with self.subTest(profile=bool(profile)):
                answer = self.compare(graph, list(graph.topo), spacing=5, profile=profile)
                self.assertGreater(answer['orbit']['partitions'], 1)
                self.assertGreater(answer['orbit']['leaf_solves'], 1)
                self.assertTrue(answer['certified_optimal'])
        seed = rescale_greedy(graph)
        with OrbitC2Session(graph, self.engine, seed, self.engine.evaluate(graph, seed)) as session:
            session.partition_size = 5
            result = session.solve(list(graph.topo), time_limit=0, threads=1)
            self.assertFalse(result['certified_optimal'])
            self.assertFalse(result['accepted'])
            self.assertEqual(seed, session.schedule)
            self.assertTrue(session.audit()['feasible'])


if __name__ == '__main__':
    unittest.main()
