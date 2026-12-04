#!/usr/bin/env python3
"""Independent finite enumeration, nonmonotone costs and external-factor regressions."""
import argparse
import copy
import itertools
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))
import c2_reference as c2
import c3_reference as c3
from c3_profile import Profile, digest, factor_costs, compile_raw, management, bootstrap_components, UnknownTransition, UnsupportedTransition
from c3_domains import Session
import c2_domains as domains
from c3_external_score import score_plan

ENGINE = ROOT/'build-release/farkfhe-c2'


def synthetic(price):
    """Explicit estimated test fixture; never published as physical measurements."""
    states = [(l, s, 1) for l in range(1, 4) for s in range(1, 4) if s <= l+1]
    cells = []
    def add(op, ins, out):
        cells.append({'operation': op, 'implementation': 'synthetic-regression',
                      'inputs': [dict(zip(('level', 'scale', 'degree'), s)) for s in ins],
                      'output': dict(zip(('level', 'scale', 'degree'), out)),
                      'status': 'estimated', 'estimator': 'synthetic-regression-only',
                      'cost_ticks': price(op, ins, out)})
    for s in states:
        for target in range(1, 4):
            add('bootstrap', [s], (target, 1, 1))
        if (t := (s[0]-1, s[1]-1, 1)) in states:
            add('rescale', [s], t)
        for t in states:
            if s[1] == t[1] and s[0] > t[0]:
                add('modswitch', [s], t)
            if s[0] == t[0] and s[1] < t[1]:
                add('upscale', [s], t)
        add('add', [s, s], s)
        for t in states:
            out = (s[0], s[1]+t[1], 1)
            if s[0] == t[0] and out in states:
                add('mul', [s, t], out)
        if (t := (s[0], s[1]+1, 1)) in states:
            add('mul_plain', [s], t)
    context = {'kind': 'synthetic-unit-test', 'precision_abs_limit': 1e-4, 'scale_bin_tolerance_bits': 1e-3}
    doc = {'schema': 'farkfhe.ckks-profile.v1', 'context': context, 'profile_id': digest(context),
           'tick_ns': 1000, 'states': states, 'cells': cells,
           'implementations': {c['operation']: 'synthetic-regression' for c in cells}}
    return Profile(doc, allow_estimated=True)


def instance(nodes, *, level=2, scale=2, eligible=None):
    return c2.Instance.from_dict({'schema': c2.SCHEMA,
        'parameters': {'level_max': level, 'scale_min': 1, 'scale_max': scale,
                       'rescale_bits': 1, 'bootstrap_scale': 1, 'sink_scale_min': 1,
                       'sink_scale_max': 1, 'bootstrap_scale_max': 0},
        'nodes': nodes, 'bootstrap_targets': [{'level': x, 'cost': 1000} for x in range(1, level+1)],
        'rescale_cost': 1, 'cost_metadata': {'kind': 'synthetic', 'unit': 'tick', 'description': 'C3 regression legality only'}})


class ProfileTests(unittest.TestCase):
    def test_raw_samples_quantization_and_false_zero_price_rejected(self):
        # Artificial parser fixture, never saved as physical measurements.
        s = {'level': 2, 'scale': 1, 'degree': 1}
        raw = {'schema': 'farkfhe.ckks-profile.raw.v1', 'policy': {'status': 'complete'},
               'context': {'kind': 'synthetic-parser-fixture', 'setup_seconds': 0,
                           'precision_abs_limit': 1e-4, 'scale_bin_tolerance_bits': 1e-3},
               'states': [s], 'cells': [{'operation': 'add', 'implementation': 'parser-fixture',
                                       'inputs': [s, s], 'output': s, 'status': 'measured',
                                       'samples_ns': [1000, 2000, 3000], 'max_abs_error': 0,
                                       'max_scale_bin_error_bits': 0}]}
        doc = compile_raw(raw, {'fixture': True})
        self.assertEqual(Profile(doc).lookup('add', [s, s], s), 2)
        doc['cells'][0]['cost_ticks'] = 0
        with self.assertRaises(ValueError):
            Profile(doc)
        doc['cells'][0]['status'] = 'unmeasured'
        with self.assertRaises(ValueError):
            Profile(doc)

    def test_unknown_unsupported_estimated_are_distinct(self):
        p = synthetic(lambda *args: 3)
        with self.assertRaises(UnknownTransition):
            Profile(p.document).lookup('rescale', [(2, 2)], (1, 1))
        with self.assertRaises(UnknownTransition):
            p.lookup('rotate', [(2, 1)], (2, 1))
        doc = copy.deepcopy(p.document)
        row = next(c for c in doc['cells'] if c['operation'] == 'rescale')
        row['status'] = 'unsupported'; row.pop('cost_ticks')
        q = Profile(doc, allow_estimated=True)
        with self.assertRaises(UnsupportedTransition):
            q.lookup('rescale', row['inputs'], row['output'])

    def test_context_duplicate_and_bad_price_rejected(self):
        p = synthetic(lambda *args: 1)
        for change in ['fingerprint', 'duplicate', 'negative']:
            doc = copy.deepcopy(p.document)
            if change == 'fingerprint':
                doc['context']['hardware'] = 'changed'
            elif change == 'duplicate':
                doc['cells'].append(copy.deepcopy(doc['cells'][0]))
            else:
                doc['cells'][0]['cost_ticks'] = -1
            with self.assertRaises(ValueError):
                Profile(doc, allow_estimated=True)

    def test_external_scoring_includes_unary_plaintext_and_sink_costs(self):
        doc = copy.deepcopy(synthetic(lambda *args: 3).document)
        for op in ['negate', 'rotate_1', 'add_plain']:
            doc['implementations'][op] = 'synthetic-regression'
            for values in doc['states']:
                s = dict(zip(('level', 'scale', 'degree'), values))
                doc['cells'].append({'operation': op, 'implementation': 'synthetic-regression',
                                     'inputs': [s], 'output': s, 'status': 'estimated',
                                     'estimator': 'synthetic-regression-only', 'cost_ticks': 3})
        p = Profile(doc, allow_estimated=True)
        plan = [dict(id=0, op='input', level=2, scale=45, operands=[]),
                dict(id=1, op='constant', operands=[]),
                dict(id=2, op='mul', level=2, scale=90, operands=[0, 1]),
                dict(id=3, op='rescale', level=1, scale=45, operands=[2]),
                dict(id=4, op='rotate', level=1, scale=45, operands=[3], op_descr={'offset': 1}),
                dict(id=5, op='negate', level=1, scale=45, operands=[4]),
                dict(id=6, op='add', level=1, scale=45, operands=[5, 1]),
                dict(id=7, op='add', level=1, scale=45, operands=[6], op_descr={'single': 0, 'double': 1})]
        self.assertEqual(score_plan(p, plan, [7])['total_ticks'], 18)
        self.assertEqual(score_plan(p, plan[:3], [2])['sink_normalization_ticks'], 3)
        weighted_sink = [*plan[:2], {**plan[2], 'weight': 4}]
        self.assertEqual(score_plan(p, weighted_sink, [2])['sink_normalization_ticks'], 12)
        weighted = [plan[0], plan[1], dict(id=2, op='add', level=2, scale=45, operands=[0, 1],
                                        weight=2, op_descr={'single': 2, 'double': 3})]
        self.assertEqual(score_plan(p, weighted, [2])['total_ticks'], 30)
        offgrid = copy.deepcopy(plan); offgrid[2]['scale'] = 89
        with self.assertRaises(UnknownTransition):
            score_plan(p, offgrid, [7])


class SolverTests(unittest.TestCase):
    def setUp(self):
        self.engine = c2.Engine(ENGINE)

    def test_canonical_bootstrap_cost_matches_emitted_primitive_schedule(self):
        doc = copy.deepcopy(synthetic(lambda op, ins, out: 100 if op == 'bootstrap' else 1).document)
        doc['context']['bootstrap_cost_policy'] = 'earth_normalized_full_then_drop_v1'
        doc['profile_id'] = digest(doc['context'])
        doc['cells'] = [c for c in doc['cells'] if c['operation'] != 'bootstrap' or
                        (c['inputs'][0] == dict(level=1, scale=1, degree=1) and c['output'] == dict(level=3, scale=1, degree=1))]
        p = Profile(doc, allow_estimated=True)
        inst = instance([{'op': 'source', 'fresh_level': 3, 'fresh_scale': 1},
                         {'op': 'mul', 'operands': [0, 0], 'bootstrap_eligible': True},
                         {'op': 'identity', 'operands': [1]}], level=3, scale=3)
        seed = {'vertices': [[-1, 0, 0], [3, 0, 0], [-1, 0, 0]], 'edges': [[0, 0, 0]]*3}
        checked = self.engine.evaluate(inst, seed)
        self.assertEqual(management(p, (3, 2), (3, 0, 0), vertex=True)[0], 102)
        native = factor_costs(p, inst, seed, checked, domains.GraphIndex(inst))['total_ticks']
        emitted = [dict(id=0, op='input', level=3, scale=45, operands=[]),
                   dict(id=1, op='mul', level=3, scale=90, operands=[0, 0]),
                   dict(id=2, op='rescale', level=2, scale=45, operands=[1]),
                   dict(id=3, op='modswitch', level=1, scale=45, operands=[2]),
                   dict(id=4, op='bootstrap', level=3, scale=45, operands=[3])]
        self.assertEqual(native, 103)
        self.assertEqual(score_plan(p, emitted, [4])['total_ticks'], native)
        fixed = c3.solve(inst, self.engine, p, domain=[], seed=seed, time_limit=10)
        self.assertEqual(fixed['incumbent_objective'], native)
        with Session(inst, self.engine, seed, checked, p) as session:
            session.solve([1], time_limit=10)
            self.assertLess(session.costs['total_ticks'], native)
            session.audit()
        with self.assertRaises(UnsupportedTransition):
            bootstrap_components((1, 2), (3, 1))
        with self.assertRaises(UnknownTransition):
            p.lookup('bootstrap', [(3, 2)], (3, 1))

    def test_full_ilp_against_independent_enumeration(self):
        p = synthetic(lambda op, ins, out: 2*out[0] if op == 'bootstrap' else 10 if op == 'rescale' else 1)
        inst = instance([{'op': 'source', 'fresh_level': 2, 'fresh_scale': 1},
                         {'op': 'mul', 'operands': [0, 0], 'bootstrap_eligible': True}])
        def valid(s):
            return 1 <= s[0] <= 2 and 1 <= s[1] <= 2 and s[1] <= s[0]+1
        def managed(s, action, vertex=False):
            cost = 0
            if vertex and action[0] >= 0:
                if s[1] > s[0]:
                    return None
                out = (action[0], 1, 1)
                return out, p.lookup('bootstrap', [s], out)
            r, d, up = (action[1], 0, action[2]) if vertex else action
            if s[1]-r < 1:
                return None
            cur = s
            for _ in range(r):
                out = (cur[0]-1, cur[1]-1, 1)
                if not valid(out):
                    return None
                cost += p.lookup('rescale', [cur], out); cur = out
            for out, op in [((cur[0]-d, cur[1], 1), 'modswitch'), ((cur[0]-d, cur[1]+up, 1), 'upscale')]:
                if not valid(out):
                    return None
                if out != cur:
                    cost += p.lookup(op, [cur], out)
                cur = out
            return cur, cost
        normal = [(-1, r, up) for r in range(2) for up in range(2)]
        edge_actions = list(itertools.product(range(2), repeat=3))
        optimum = float('inf'); winner = None
        for va, e0, e1, vb in itertools.product(normal, edge_actions, edge_actions, normal+[(1, 0, 0), (2, 0, 0)]):
            src = managed((2, 1, 1), va, True)
            if src is None:
                continue
            a, b = managed(src[0], e0), managed(src[0], e1)
            if a is None or b is None or a[0][0] != b[0][0]:
                continue
            raw = (a[0][0], a[0][1]+b[0][1], 1)
            if not valid(raw):
                continue
            out = managed(raw, vb, True)
            if out is None or out[0][1] != 1:
                continue
            cost = src[1]+a[1]+b[1]+out[1]+p.lookup('mul', [a[0], b[0]], raw)
            if cost < optimum:
                optimum = cost; winner = {'vertices': [list(va), list(vb)], 'edges': [list(e0), list(e1)]}
        self.assertEqual(optimum, 3)
        self.assertTrue(self.engine.evaluate(inst, winner)['feasible'])
        solved = c3.solve(inst, self.engine, p, time_limit=10)
        self.assertTrue(solved['certified_optimal'])
        self.assertEqual(solved['incumbent_objective'], optimum)

    def outside_case(self):
        p = synthetic(lambda op, ins, out: (100 if ins[0][1] == 1 else 1) if op == 'bootstrap' else 1)
        inst = instance([{'op': 'source', 'fresh_level': 2, 'fresh_scale': 1},
                         {'op': 'identity', 'operands': [0]},
                         {'op': 'identity', 'operands': [1], 'bootstrap_eligible': True}])
        seed = {'vertices': [[-1, 0, 0], [-1, 0, 0], [2, 0, 0]], 'edges': [[0, 0, 0], [0, 0, 0]]}
        return p, inst, seed

    def test_fixed_external_bootstrap_cost_changes_and_matches_full_oracle(self):
        p, inst, seed = self.outside_case()
        full = c3.solve(inst, self.engine, p, domain=[1], seed=seed, time_limit=10)
        self.assertEqual(full['incumbent_objective'], 2)
        checked = self.engine.evaluate(inst, seed)
        with Session(inst, self.engine, seed, checked, p) as session:
            self.assertEqual(session.costs['total_ticks'], 100)
            with patch.object(self.engine, 'evaluate', side_effect=AssertionError('whole graph evaluation in local hot path')):
                result = session.solve([1], time_limit=10)
            self.assertTrue(result['accepted'])
            self.assertEqual(result['cost'], full['incumbent_objective'])
            self.assertEqual(session.schedule['vertices'][2], [2, 0, 0])
            self.assertEqual(session.audit()['c3_cost']['total_ticks'], 2)

    def test_operand_cost_changes_when_raw_state_is_unchanged(self):
        def price(op, ins, out):
            if op != 'mul':
                return 1
            if sum(s[1] for s in ins) == 2:
                return 100
            return 1 if ins[0][1] == 1 else 30
        p = synthetic(price)
        inst = instance([{'op': 'source', 'fresh_level': 3, 'fresh_scale': 1},
                         {'op': 'mul', 'operands': [0, 0]}], level=3, scale=3)
        seed = {'vertices': [[-1, 0, 0], [-1, 2, 0]], 'edges': [[0, 0, 1], [0, 0, 0]]}
        checked = self.engine.evaluate(inst, seed)
        with Session(inst, self.engine, seed, checked, p) as session:
            self.assertEqual(session.costs['total_ticks'], 33)
            result = session.solve([1], time_limit=10)
            self.assertEqual(result['cost'], 4)
            self.assertEqual(session.checked['node_raw'][1], [3, 3])
            session.audit()

    def test_failed_trial_rolls_back(self):
        p, inst, seed = self.outside_case()
        with Session(inst, self.engine, seed, self.engine.evaluate(inst, seed), p) as session:
            real_apply = session.native.apply
            def broken(*args):
                result = real_apply(*args); result['feasible'] = False; return result
            with patch.object(session.native, 'apply', side_effect=broken):
                with self.assertRaises(RuntimeError):
                    session.solve([1], time_limit=10)
            self.assertFalse(session.native.pending)
            self.assertEqual(session.schedule, seed)
            self.assertEqual(session.audit()['c3_cost']['total_ticks'], 100)

    def test_restricted_oracle_rejects_invalid_domain_and_seed(self):
        p, inst, seed = self.outside_case()
        for domain in [[-1], [len(inst.nodes)], [1, 1]]:
            with self.assertRaises(ValueError):
                c3.solve(inst, self.engine, p, domain=domain, seed=seed, time_limit=1)
        invalid = copy.deepcopy(seed); invalid['vertices'][0][1] = 1
        with self.assertRaises(ValueError):
            c3.solve(inst, self.engine, p, domain=[1], seed=invalid, time_limit=1)

    def test_unary_operation_cost_in_reduced_domain_matches_restricted_oracle(self):
        p = synthetic(lambda *args: 1)
        doc = copy.deepcopy(p.document)
        doc['implementations']['negate'] = 'synthetic-regression'
        for l, s, degree in doc['states']:
            state = dict(level=l, scale=s, degree=degree)
            doc['cells'].append({'operation': 'negate', 'implementation': 'synthetic-regression',
                                 'inputs': [state], 'output': state, 'status': 'estimated',
                                 'estimator': 'synthetic-regression-only',
                                 'cost_ticks': 2 if l == 1 else 20})
        p = Profile(doc, allow_estimated=True)
        inst = instance([{'op': 'source', 'fresh_level': 3, 'fresh_scale': 1},
                         {'op': 'identity', 'operands': [0]},
                         {'op': 'identity', 'operands': [1]},
                         {'op': 'identity', 'operands': [2]}], level=3, scale=3)
        seed = {'vertices': [[-1, 0, 0]]*4, 'edges': [[0, 0, 0]]*3}
        operations = [None, None, 'negate', None]
        oracle = c3.solve(inst, self.engine, p, domain=[2], seed=seed,
                          operations=operations, time_limit=10)
        self.assertTrue(oracle['certified_optimal'])
        self.assertEqual(oracle['incumbent_objective'], 3)
        with Session(inst, self.engine, seed, self.engine.evaluate(inst, seed), p, operations) as session:
            self.assertEqual(session.costs['total_ticks'], 20)
            with patch.object(self.engine, 'evaluate', side_effect=AssertionError('whole graph in local path')):
                result = session.solve([2], time_limit=10)
            self.assertTrue(result['accepted'])
            self.assertGreater(result['proxy_nodes'], 0)
            self.assertEqual(result['cost'], oracle['incumbent_objective'])
            self.assertEqual(session.audit()['c3_cost']['total_ticks'], 3)
        with self.assertRaises(ValueError):
            c3.build_model(inst, p, operations=operations[:-1])
        with self.assertRaises(UnknownTransition):
            factor_costs(p, inst, seed, self.engine.evaluate(inst, seed), domains.GraphIndex(inst),
                         [None, None, 'unknown_unary', None])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('--engine', type=Path, default=ENGINE)
    args, remaining = parser.parse_known_args(); ENGINE = args.engine
    unittest.main(argv=[sys.argv[0], *remaining])
