"""Structural controls and independent ideal-arithmetic fault detection."""
from collections import Counter
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'integration/baselines'))
from generate_asymmetric_workloads import recurrence
from ideal_arithmetic import compare, evaluate
from heir_to_earth import c2_instance
from import_heir_workloads import graph_statistics
import c2_reference as c2


class AsymmetricWorkloadTests(unittest.TestCase):
    def test_matched_operations_live_graph_and_wider_frontier(self):
        for rounds in [3, 8, 24]:
            a, b = recurrence(rounds, False), recurrence(rounds, True)
            self.assertEqual(Counter(n['op'] for n in a['nodes']), Counter(n['op'] for n in b['nodes']))
            self.assertEqual(len(a['nodes']), 1 + 17 * rounds)
            frontiers = []
            for doc in [a, b]:
                live = set(doc['outputs'])
                for i in reversed(range(len(doc['nodes']))):
                    if i in live:
                        live.update(doc['nodes'][i]['operands'])
                self.assertEqual(len(live), len(doc['nodes']))
                instance = c2_instance(doc)
                c2.Instance.from_dict(instance)
                frontiers.append(graph_statistics([{**n, 'origin_op': 'test'} for n in instance['nodes']])['topological_live_frontier_peak'])
            self.assertGreater(frontiers[1], frontiers[0])

    def test_recurrence_uses_intended_lags(self):
        doc = recurrence(8, True)
        # Each round begins with rotate followed by 1/2/3/4 squares.
        for step in range(1, 9):
            for lane, offset in enumerate([0, 2, 5, 9]):
                index = 1 + (step - 1) * 17 + offset
                previous = max(0, step - [1, 2, 4, 8][lane])
                self.assertEqual(doc['nodes'][index]['operands'], [17 * previous])

    def test_checks_detect_cross_wiring_and_preserve_ideal_management(self):
        doc = recurrence(3, True)
        plan = [{'id': str(i), **n, 'operands': [str(p) for p in n['operands']]} for i, n in enumerate(doc['nodes'])]
        output = str(doc['outputs'][0])
        plan.append({'id': 'managed', 'op': 'bootstrap', 'operands': [output]})
        self.assertEqual(compare(doc, plan, ['managed'])['status'], 'passed')
        # A real dependency change must be caught independently of scale states.
        plan[-2] = {**plan[-2], 'operands': ['0', '0']}
        self.assertEqual(compare(doc, plan, ['managed'])['status'], 'mismatch')

    def test_check_handles_square_and_repeated_add(self):
        doc = {'nodes': [{'op': 'input', 'operands': []}, {'op': 'mul', 'operands': [0, 0]},
                        {'op': 'add', 'operands': [1, 1]}], 'outputs': [2]}
        plan = [{'id': 'in', 'op': 'input', 'operands': []}, {'id': 'sq', 'op': 'mul', 'operands': ['in']},
                {'id': 'out', 'op': 'add', 'operands': ['sq'], 'op_descr': {'double': 1, 'single': 0}}]
        self.assertEqual(compare(doc, plan, ['out'])['status'], 'passed')

    def test_generated_dag_matches_direct_recurrence_formula(self):
        prime = 1000000007
        initial = list(range(1, 9))
        for braided in [False, True]:
            history = [initial]
            for step in range(1, 9):
                terms = []
                for depth, lag, shift in zip([1, 2, 3, 4], [1, 2, 4, 8], [1, 3, 5, 7]):
                    previous = history[max(0, step - (lag if braided else 1))]
                    rotated = previous[shift:] + previous[:shift]
                    terms.append([pow(x, 2**depth, prime) for x in rotated])
                history.append([sum(xs) % prime for xs in zip(*terms)])
            doc = recurrence(8, braided)
            self.assertEqual(evaluate(doc['nodes'], doc['outputs'], initial, prime), [history[-1]])

    def test_long_chain_ideal_validation_and_invalid_dependencies(self):
        nodes=[{'op':'input','operands':[]}]
        nodes += [{'op':'rotate','operands':[i-1],'offset':1} for i in range(1,10001)]
        vector=list(range(8))
        self.assertEqual(evaluate(nodes,[10000],vector,1000000007),[vector])
        with self.assertRaises(ValueError):
            evaluate([{'op':'identity','operands':[1]}],[0],vector,101)
        with self.assertRaises(ValueError):
            evaluate([{'op':'identity','operands':[0]}],[0],vector,101)


if __name__ == '__main__':
    unittest.main()
