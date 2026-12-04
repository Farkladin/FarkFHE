"""Differential checks against the original Gurobi formulation, not C2."""
import json
from pathlib import Path
import random
import sys
import unittest
import tempfile
import subprocess
import os

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'third_party/orbit'))
sys.path.insert(0, str(ROOT / 'integration/baselines'))
try:
    import gurobipy as gp
    from scripts.optimizer.orbit.ilp_gurobi import VarPool as GurobiVarPool, add_ilp_constraints, add_ilp_io_budgets
except ImportError:
    gp = None
import numpy as np
from scipy.optimize import milp
from scripts.params.params import Params
from scripts.tdag import Tdag
from scripts.latency_estimator import LatencyEstimator
from scripts.optimizer.orbit.ilp_core import add_ilp_linear_cost
from orbit_highs import Model, build_model, _optimize, solve_ilp


def params():
    p = Params(None, 'Orbit', 'compile')
    p.poly_deg, p.max_slot, p.bts_ub, p.bts_lb = 8192, 4096, 3, 1
    p.lvl_ub, p.lvl_lb, p.Sf, p.backend = 3, 1, 10, 'Lattigo'
    p.mode, p.sysname, p.Sw, p.Csw, p.trunc_val = 'compile', 'Orbit', 8, 4, 1
    p.threads, p.comp, p.part, p.reqbp, p.bpsdepth = 1, False, False, False, 15
    p.netname, p.dacapo_mlir_in, p.dacapo_mlir_out = 'test', True, True
    ops = ['add_single', 'add_double', 'mul_single', 'mul_double', 'rotate_single', 'negate_single',
           'rescale_single', 'bootstrap_single', 'modswitch_single', 'upscale_single']
    p.latency_table = {f'earth.{op}': [100, 100, 100] if op == 'bootstrap_single' else [1, 1, 1] if op == 'rescale_single' else [0, 0, 0] for op in ops}
    return p


def tiny_dag(p, seed):
    rng = random.Random(seed)
    g = Tdag(p, f'tiny{seed}')
    def add(name, op, parents=(), **descr):
        g.add_node(name, op=op, level=None, scale=None, weight=1, op_descr=descr, comment='')
        for parent in parents:
            g.add_edge(parent, name, weight=1)
    add('x', 'input')
    g.inputs.add('x')
    previous = 'x'
    for i in range(2 + seed % 3):
        v = f'v{i}'
        if i == 0 or rng.randrange(2):
            add(v, 'mul', [previous, previous], single=0, double=1)
        else:
            add(v, 'add', [previous, 'x'], single=0, double=1)
        previous = v
    if seed % 2:
        add('c', 'constant', value=0, rms_var=1)
        add('plain', 'mul', [previous, 'c'], single=1, double=0)
        previous = 'plain'
    g.outputs.add(previous)
    return g


class OrbitHighsTests(unittest.TestCase):
    def original(self, dag, p, le, budgets):
        if gp is None:
            self.skipTest('Gurobi is optional and only needed for native differential checks')
        model = gp.Model()
        model.Params.OutputFlag = 0
        vp = GurobiVarPool(dag, p, model)
        add_ilp_constraints(dag, vp)
        add_ilp_linear_cost(dag, vp, le)
        add_ilp_io_budgets(dag, vp, budgets)
        model.setObjective(gp.quicksum(vp.total_cost))
        model.Params.MIPGap = 0
        model.Params.Threads = 1
        model.Params.TimeLimit = 15
        model.update()
        return model, vp

    def test_indicator_linearization_enumerated(self):
        # Exhaust both binary branches over their full finite integer ranges.
        import itertools
        for active in (0, 1):
            for sense in ('upper', 'lower'):
                m = Model()
                b, x, y = m.var('b', 0, 1), m.var('x', -2, 3), m.var('y', 1, 4)
                expr = 2*x - 3*y + 5
                bounds = {'upper': 1} if sense == 'upper' else {'lower': 1}
                m.indicator('implication', b, active, expr, **bounds)
                for binary, xv, yv in itertools.product(range(2), range(-2, 4), range(1, 5)):
                    point = [binary, xv, yv]
                    expected = binary != active or (2*xv-3*yv+5 <= 1 if sense == 'upper' else 2*xv-3*yv+5 >= 1)
                    actual = all(lo <= sum(c*point[i] for i, c in terms.items()) <= hi for _, terms, lo, hi in m.rows)
                    self.assertEqual(expected, actual)

    def test_highs_gap_and_bound_include_the_objective_intercept(self):
        model = Model()
        x = model.var('x', 1, 4)
        model.set_objective([2*x + 100])
        result, _, _ = _optimize(model, 10, .01)
        self.assertEqual(result.fun, 102)
        self.assertEqual(result.mip_dual_bound, 102)

    def test_small_models_match_native_objective_and_cross_feasibility(self):
        p = params()
        le = LatencyEstimator(p)
        for seed in range(8):
            dag = tiny_dag(p, seed)
            for out_level in (1, 2, 3):
                budgets = {'in_lvl': 3, 'in_scl': 8, 'out_lvl': out_level}
                h, _ = build_model(dag, p, le, budgets)
                result, primal, _ = _optimize(h, 15, 0)
                with self.original(dag, p, le, budgets)[0] as g:
                    g.optimize()
                    self.assertEqual(primal is None, g.SolCount == 0)
                    if primal is None:
                        self.assertEqual(result.status, 2)
                        self.assertEqual(g.Status, gp.GRB.INFEASIBLE)
                        continue
                    self.assertEqual(result.status, 0)
                    self.assertEqual(g.Status, gp.GRB.OPTIMAL)
                    self.assertAlmostEqual(result.fun, g.ObjVal, places=5)
                    # Validate the original solver's primal in translated rows.
                    values = {v.VarName: v.X for v in g.getVars()}
                    values['objective_intercept'] = 1
                    x = np.asarray([values[name] for name in h.names])
                    from types import SimpleNamespace
                    h.validate(SimpleNamespace(x=x, fun=float(np.dot(h.objective, np.rint(x)))))
                    # Fix HiGHS's primal in the untouched original indicator
                    # model; Gurobi must independently find it feasible.
                    for v in g.getVars():
                        index = h.names.index(v.VarName)
                        v.LB = v.UB = primal[index]
                    g.optimize()
                    self.assertEqual(g.Status, gp.GRB.OPTIMAL)

    def test_infeasible_fixed_input_and_output_budget(self):
        p = params()
        dag = tiny_dag(p, 0)
        budgets = {'in_lvl': 1, 'in_scl': 26, 'out_lvl': 1}
        model, _ = build_model(dag, p, LatencyEstimator(p), budgets)
        result, primal, _ = _optimize(model, 15, 0)
        self.assertIsNone(primal)
        self.assertEqual(result.status, 2)

    def test_exhausted_budget_is_not_reported_as_infeasible(self):
        p = params()
        records = []
        assignment, cost = solve_ilp(tiny_dag(p, 0), {'in_lvl': 3, 'in_scl': 8, 'out_lvl': 2},
            LatencyEstimator(p), 'no_budget', 1, p, seconds=0, records=records)
        self.assertIsNone(assignment)
        self.assertIsNone(cost)
        self.assertEqual(records[0]['status'], 'no_incumbent')
        # An expired whole-process deadline must not even construct a model.
        from unittest.mock import patch
        records = []
        with patch('orbit_highs.build_model', side_effect=AssertionError('model built after deadline')):
            assignment, cost = solve_ilp(tiny_dag(p, 0), {}, LatencyEstimator(p),
                'expired_global', 1, p, seconds=60, deadline=0, records=records)
        self.assertIsNone(assignment)
        self.assertIsNone(cost)
        self.assertEqual(records[0]['stop_reason'], 'global_budget_exhausted')
        self.assertEqual(records[0]['runs'], [])

    def test_native_scale_and_nonzero_arithmetic_prices(self):
        p = params()
        p.lvl_ub = p.bts_ub = 6
        p.bts_lb, p.Sf, p.Sw, p.Csw = 3, 51, 40, 20
        for op in p.latency_table:
            p.latency_table[op] = ([1000] * 6 if 'bootstrap' in op else [3] * 6 if 'rescale' in op
                                  else list(range(2, 8)) if any(x in op for x in ['mul', 'add', 'rotate']) else [0] * 6)
        le = LatencyEstimator(p)
        for seed in [0, 1]:
            dag = tiny_dag(p, seed)
            budgets = {'in_lvl': 6, 'in_scl': 40, 'out_lvl': 3}
            h, _ = build_model(dag, p, le, budgets)
            result, primal, _ = _optimize(h, 15, 0)
            with self.original(dag, p, le, budgets)[0] as g:
                g.optimize()
                self.assertIsNotNone(primal)
                self.assertEqual(g.Status, gp.GRB.OPTIMAL)
                self.assertEqual(result.status, 0)
                self.assertAlmostEqual(g.ObjVal, result.fun, places=5)

    def test_complete_optimizer_runs_with_gurobi_import_blocked(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            source = folder / 'square.mlir'
            source.write_text('''"builtin.module"() ({
  "func.func"() <{sym_name = "square", function_type = (tensor<1x!earth.ci<0 * 0>>) -> tensor<1x!earth.ci<0 * 0>>}> ({
^bb0(%arg0: tensor<1x!earth.ci<0 * 0>>):
    %0 = "earth.mul"(%arg0, %arg0) : (tensor<1x!earth.ci<0 * 0>>, tensor<1x!earth.ci<0 * 0>>) -> tensor<1x!earth.ci<0 * 0>>
    "func.return"(%0) : (tensor<1x!earth.ci<0 * 0>>) -> ()
  }) : () -> ()
}) : () -> ()
''')
            report = folder / 'report.json'
            blocker = '''import sys,runpy
from importlib.abc import MetaPathFinder
class BlockGurobi(MetaPathFinder):
 def find_spec(self,fullname,path=None,target=None):
  if fullname.split('.')[0]=='gurobipy': raise ImportError('gurobipy blocked for dependency test')
sys.meta_path.insert(0,BlockGurobi())
sys.argv=sys.argv[1:]
runpy.run_path(sys.argv[0],run_name='__main__')
'''
            command = [sys.executable, '-c', blocker, str(ROOT / 'integration/baselines/run_orbit.py'),
                str(source), str(folder / 'output.mlir'), str(ROOT / 'results/asymmetric-2026-10-31/shared/management-profile.json'),
                str(report), '--solver', 'highs', '--ilp-seconds', '5']
            process = subprocess.run(command, capture_output=True, text=True, timeout=30,
                env={**os.environ, 'MPLCONFIGDIR': '/tmp/farkfhe-matplotlib'})
            self.assertEqual(process.returncode, 0, process.stderr)
            answer = json.loads(report.read_text())
            self.assertEqual(answer['status'], 'completed')
            self.assertEqual(answer['emission']['status'], 'completed')
            self.assertEqual(answer['solver'], 'highs')
            wrong_source = folder/'wrong.json'
            wrong_source.write_text(json.dumps({'nodes': [{'op': 'input'}], 'outputs': [0]}))
            checked = folder/'checked.json'
            verify = subprocess.run([sys.executable, ROOT/'integration/baselines/evaluate_earth.py',
                folder/'output.mlir', ROOT/'results/asymmetric-2026-10-31/shared/management-profile.json',
                checked, '--source-json', wrong_source], capture_output=True, text=True)
            self.assertNotEqual(verify.returncode, 0)
            self.assertEqual(json.loads(checked.read_text())['status'], 'arithmetic_mismatch')
            self.assertRegex((folder/'output.mlir').read_text(),
                             r'"earth\.mul"\((%\w+), \1\)')

    def test_bypass_boundary_enumeration_matches_original_selection(self):
        p = params()
        le = LatencyEstimator(p)
        # Upstream bypass DAGs expose the main path's output as a fake input
        # (an input op that is not the partition's external input).
        dag = Tdag(p, 'bypass')
        for name, op, parents, descr in [
            ('x', 'input', [], {}), ('main', 'input', [], {}),
            ('square', 'mul', ['x'], {'single': 0, 'double': 1}),
            ('out', 'add', ['square', 'main'], {'single': 0, 'double': 1})]:
            dag.add_node(name, op=op, level=None, scale=None, weight=1, op_descr=descr, comment='')
            for parent in parents:
                dag.add_edge(parent, name, weight=1)
        dag.inputs, dag.outputs = {'x'}, {'out'}
        choices = {(2, 16): 7, (3, 16): 12, (3, 20): 3}
        budgets = {'in_lvl': 3, 'in_scl': 8, 'out_lvl': 2,
            'maino_v': 'main', 'main_dag_size': 5, 'main_qbp_cost': choices}
        records = []
        assign, cost = solve_ilp(dag, budgets, le, 'bypass_test', 1, p, seconds=30, gap=0, records=records)
        self.assertIsNotNone(assign)
        best = float('inf')
        with self.original(dag, p, le, budgets)[0] as model:
            for (level, scale), main_cost in choices.items():
                a = model.addConstr(model.getVarByName('v_lvl_in_main') == level)
                b = model.addConstr(model.getVarByName('v_scl_in_main') == scale)
                model.optimize()
                if model.SolCount:
                    output = next(iter(dag.outputs))
                    score = model.ObjVal + main_cost + 0.2 * le.lin_op_lmaps['rescale_single'][1] * 5 * model.getVarByName(f'v_scl_out_{output}').X
                    best = min(best, score)
                model.remove([a, b])
                model.update()
        selected = records[0]['selected_boundary']
        output = next(iter(dag.outputs))
        selected_score = records[0]['selected_model_objective'] + choices[selected] + 0.2 * le.lin_op_lmaps['rescale_single'][1] * 5 * assign.v_scl_out[output]
        self.assertAlmostEqual(best, selected_score, places=5)
        self.assertEqual(records[0]['boundary_variants_attempted'], len(choices))


if __name__ == '__main__':
    unittest.main()
