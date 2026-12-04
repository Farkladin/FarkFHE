"""Orbit's partition formulation on FarkFHE's SciPy/HiGHS integer-model API.

The source DAG, partitioning, objective builder and assignment decoder stay
upstream. Indicator constraints use finite bounds, never a guessed big-M.
The only added bound is 0<=r<=Lmax-1: non-bootstrap/edge r already satisfies
it by level constraints; bootstrap-node r can be zero without changing states
or increasing a nonnegative rescale objective.
"""
# The Orbit variable/constraint formulation is adapted from the BSD-3-Clause
# Orbit artifact, Copyright (c) 2025, Orbit FHE Compiler Contributors.
# See ORBIT_LICENSE.txt and https://zenodo.org/records/21815580.
from dataclasses import dataclass
import math
from pathlib import Path
import threading
import time
import warnings
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import c0_reference as common
import numpy as np
from scipy.optimize import milp

# HiGHS's process-global scheduler is kept at one thread for this first port.
# Serial calls also avoid concurrent SciPy/native scheduler lifetime conflicts.
_SOLVE_LOCK = threading.RLock()


@dataclass
class Expression:
    terms: dict
    constant: float = 0

    def __add__(self, other):
        other = expression(other)
        terms = dict(self.terms)
        for col, coefficient in other.terms.items():
            terms[col] = terms.get(col, 0) + coefficient
        return Expression({i: c for i, c in terms.items() if c}, self.constant + other.constant)

    __radd__ = __add__

    def __neg__(self):
        return self * -1

    def __sub__(self, other):
        return self + -expression(other)

    def __rsub__(self, other):
        return expression(other) + -self

    def __mul__(self, coefficient):
        if not isinstance(coefficient, (int, float, np.number)) or not math.isfinite(coefficient):
            raise TypeError('finite scalar coefficient required')
        return Expression({i: c * coefficient for i, c in self.terms.items()}, self.constant * coefficient)

    __rmul__ = __mul__


class Variable(Expression):
    def __init__(self, model, index):
        super().__init__({index: 1})
        self.model, self.index = model, index

    @property
    def X(self):
        if self.model.primal is None:
            raise RuntimeError('no validated integer primal')
        return self.model.primal[self.index]


def expression(value):
    return value if isinstance(value, Expression) else Expression({}, value)


class Model(common.IntegerModel):
    def __init__(self):
        super().__init__()
        self.primal = None
        self.indicators = []
        self.big_ms = []

    def var(self, name, lower, upper):
        if not math.isfinite(lower) or not math.isfinite(upper) or lower > upper:
            raise ValueError('finite valid integer bounds required')
        return Variable(self, self.variable(name, upper, lower))

    def constrain(self, name, expr, lower=-math.inf, upper=math.inf):
        expr = expression(expr)
        self.row(name, expr.terms, lower - expr.constant, upper - expr.constant)

    def range(self, expr):
        expr = expression(expr)
        low = high = expr.constant
        for col, coefficient in expr.terms.items():
            a, b = coefficient * self.lower[col], coefficient * self.upper[col]
            low += min(a, b)
            high += max(a, b)
        return low, high

    def indicator(self, name, binary, active, expr, lower=-math.inf, upper=math.inf):
        expr = expression(expr)
        self.indicators.append((name, binary.index, active, expr, lower, upper))
        minimum, maximum = self.range(expr)
        inactive = 1 - binary if active else binary
        if math.isfinite(upper):
            big_m = max(0, maximum - upper)
            self.big_ms.append(big_m)
            self.constrain(name + '_upper', expr - big_m * inactive, upper=upper)
        if math.isfinite(lower):
            big_m = max(0, lower - minimum)
            self.big_ms.append(big_m)
            self.constrain(name + '_lower', expr + big_m * inactive, lower=lower)

    def set_objective(self, terms):
        objective = sum(terms, Expression({}))
        self.objective = [objective.terms.get(i, 0) for i in range(len(self.names))]
        # SciPy has no objective offset argument. Include the intercept in
        # the optimized value so the relative MIP stopping gap uses full cost.
        if objective.constant:
            self.variable('objective_intercept', 1, 1, cost=objective.constant)

    def validate(self, result):
        primal = common.validate_integer_primal(self, result, common.VALIDATION_TOLERANCE)
        for name, binary, active, expr, lower, upper in self.indicators:
            if primal[binary] == active:
                value = expr.constant + sum(c * primal[i] for i, c in expr.terms.items())
                if not lower <= value <= upper:
                    raise RuntimeError('original indicator violated: ' + name)
        objective = sum(c * v for c, v in zip(self.objective, primal))
        if not math.isclose(objective, result.fun, rel_tol=1e-9, abs_tol=1e-5):
            raise RuntimeError('validated objective differs from HiGHS primal')
        return primal


class VarPool:
    def __init__(self, dag, params, model):
        self.params, self.model = params, model
        self.Smax = params.Sf + 2 * params.Sw
        self.vars, self.total_cost = {}, []
        self.rescale_cost = None
        for v in dag.nodes:
            if dag.nodes[v]['op'] == 'constant':
                continue
            for direction in ('in', 'out'):
                for label, low, high in [('lvl', 1, params.lvl_ub), ('scl', params.Sw, self.Smax)]:
                    name = f'v_{label}_{direction}_{v}'
                    self.vars[name] = model.var(name, low, high)
            for label, high in [('r', params.lvl_ub - 1), ('b', 1)]:
                name = f'v_use_{label}_{v}'
                self.vars[name] = model.var(name, 0, high)
        for u, v in dag.edges:
            if dag.nodes[u]['op'] == 'constant':
                continue
            edge = self.get_edge_label(u, v)
            self.vars[f'e_lvl_in_{edge}'] = self.vars[f'v_lvl_out_{u}']
            self.vars[f'e_scl_in_{edge}'] = self.vars[f'v_scl_out_{u}']
            self.vars[f'e_lvl_out_{edge}'] = self.vars[f'v_lvl_in_{v}']
            self.vars[f'e_scl_out_{edge}'] = (model.var(f'e_scl_out_{edge}', params.Sw, self.Smax)
                if dag.nodes[v]['op'] == 'mul' else self.vars[f'v_scl_in_{v}'])
            self.vars[f'e_use_r_{edge}'] = model.var(f'e_use_r_{edge}', 0, params.lvl_ub - 1)
        for u in dag.nodes:
            if dag.nodes[u]['op'] != 'constant':
                continue
            if dag.out_degree(u) != 1:
                raise ValueError('Orbit constants must have one consumer')
            v = next(iter(dag.successors(u)))
            self.vars[f'v_lvl_out_{u}'] = self.vars[f'v_lvl_in_{v}']
            self.vars[f'v_scl_out_{u}'] = (model.var(f'v_scl_out_{u}', params.Csw, params.Csw)
                if dag.nodes[v]['op'] == 'mul' else self.vars[f'v_scl_in_{v}'])
            edge = self.get_edge_label(u, v)
            self.vars[f'e_lvl_out_{edge}'] = self.vars[f'v_lvl_out_{u}']
            self.vars[f'e_scl_out_{edge}'] = self.vars[f'v_scl_out_{u}']

    def get_edge_label(self, u, v):
        return f'({u}_{v})'

    def _get(self, label, value, direction):
        if isinstance(value, str):
            return self.vars[f'v_{label}_{direction}_{value}']
        return self.vars[f'e_{label}_{direction}_{self.get_edge_label(*value)}']

    def var_lvl(self, value, direction):
        return self._get('lvl', value, direction)

    def var_scl(self, value, direction):
        return self._get('scl', value, direction)

    def var_use(self, value, direction):
        return self._get('use', value, direction)


def build_model(dag, params, le, budgets):
    from scripts.optimizer.orbit.ilp_core import add_ilp_linear_cost
    model = Model()
    vp = VarPool(dag, params, model)
    for v in dag.nodes:
        if dag.nodes[v]['op'] == 'mul':
            parents = list(dag.predecessors(v))
            if len(parents) == 1:
                parents *= 2
            if len(parents) != 2:
                raise ValueError('multiplication arity')
            model.constrain(f'mul_{v}', vp.var_scl(v, 'in') - sum(vp.var_scl((u, v), 'out') for u in parents), 0, 0)
        if dag.nodes[v]['op'] == 'constant':
            continue
        b, r = vp.var_use(v, 'b'), vp.var_use(v, 'r')
        li, lo = vp.var_lvl(v, 'in'), vp.var_lvl(v, 'out')
        si, so = vp.var_scl(v, 'in'), vp.var_scl(v, 'out')
        model.indicator(f'boot_input_{v}', b, 1, si - params.Sf * li, upper=params.Sf * (1 - params.bts_lb))
        model.indicator(f'boot_level_{v}', b, 1, lo, lower=params.bts_lb + 1)
        model.indicator(f'boot_scale_{v}', b, 1, so, lower=params.Sf)
        model.indicator(f'normal_level_{v}', b, 0, lo - li + r, upper=0)
        model.indicator(f'normal_scale_{v}', b, 0, so - si + params.Sf * r, lower=0)
    for u, v in dag.edges:
        if dag.nodes[u]['op'] == 'constant':
            continue
        r = vp.var_use((u, v), 'r')
        model.constrain(f'edge_level_{u}_{v}', vp.var_lvl((u, v), 'out') - vp.var_lvl((u, v), 'in') + r, upper=0)
        model.constrain(f'edge_scale_{u}_{v}', vp.var_scl((u, v), 'out') - vp.var_scl((u, v), 'in') + params.Sf * r, lower=0)
    add_ilp_linear_cost(dag, vp, le)
    if vp.rescale_cost < 0:
        raise ValueError('nonnegative rescale price required for the derived r bound')
    vin, vout = next(iter(dag.inputs)), next(iter(dag.outputs))
    for key, value in [('in_lvl', vp.var_lvl(vin, 'in')), ('in_scl', vp.var_scl(vin, 'in')), ('out_lvl', vp.var_lvl(vout, 'out'))]:
        if key in budgets and budgets[key] >= 0:
            model.constrain(key, value, budgets[key], budgets[key])
    model.constrain('output_capacity', vp.var_scl(vout, 'out') - params.Sf * vp.var_lvl(vout, 'out'), upper=params.Sf - 7)
    vp.total_cost.append(0.2 * vp.rescale_cost * dag.get_full_size() * vp.var_scl(vout, 'out'))
    model.set_objective(vp.total_cost)
    return model, vp


def _optimize(model, seconds, gap):
    arrays = model.arrays()
    with _SOLVE_LOCK, warnings.catch_warnings():
        warnings.filterwarnings('ignore', message='Unrecognized options detected.*', category=RuntimeWarning)
        started = time.perf_counter()
        options = {'mip_rel_gap': gap, 'presolve': True, 'threads': 1}
        if math.isfinite(seconds):
            options['time_limit'] = max(0, seconds)
        result = milp(**arrays, options=options)
        elapsed = time.perf_counter() - started
    primal = model.validate(result) if getattr(result, 'x', None) is not None else None
    if result.status not in (0, 1, 2):
        raise RuntimeError('HiGHS failure: ' + str(result.message))
    return result, primal, elapsed


def solve_ilp(dag, budgets, le, task_name, num_threads, params, *, seconds=180, gap=0.01, records=None,deadline=None):
    from scripts.optimizer.orbit.ilp_core import decode_ilp_sol
    from scripts.latency_estimator import estimate_assign
    if math.isnan(seconds) or seconds < 0 or not math.isfinite(gap) or gap < 0:
        raise ValueError('nonnegative time limit and finite nonnegative mip gap required')
    if deadline is not None:
        seconds=min(seconds,max(0,deadline-time.monotonic()))
    if seconds<=0:
        if records is not None:records.append({'task':task_name,'status':'no_incumbent',
            'stop_reason':'global_budget_exhausted' if deadline is not None else 'budget_exhausted',
            'backend':'scipy.optimize.milp/HiGHS','variables':0,'linear_constraints':0,
            'runs':[],'solve_seconds':0,'build_seconds':0})
        return None,None
    started = time.perf_counter()
    model, vp = build_model(dag, params, le, budgets)
    build_seconds = time.perf_counter() - started
    base_rows = list(model.rows)
    variants = list(budgets['main_qbp_cost']) if 'maino_v' in budgets else [None]
    runs, best, best_score = [], None, math.inf
    solve_started = time.perf_counter()
    if deadline is not None:seconds=min(seconds,max(0,deadline-time.monotonic()))
    for choice in variants:
        remaining = seconds - (time.perf_counter() - solve_started)
        if remaining <= 0:
            break
        model.rows = list(base_rows)
        if choice is not None:
            mo = budgets['maino_v']
            model.constrain('main_level', vp.var_lvl(mo, 'in'), choice[0], choice[0])
            model.constrain('main_scale', vp.var_scl(mo, 'in'), choice[1], choice[1])
        result, primal, elapsed = _optimize(model, remaining, gap)
        objective = float(result.fun) if primal is not None else None
        bound = common.finite_or_none(getattr(result, 'mip_dual_bound', None))
        runs.append({'boundary_choice': choice, 'solver_status': int(result.status), 'message': str(result.message),
            'incumbent_objective': objective, 'best_bound': bound, 'mip_gap': common.finite_or_none(getattr(result, 'mip_gap', None)),
            'mip_node_count': common.finite_or_none(getattr(result, 'mip_node_count', None)),
            'solve_seconds': elapsed, 'has_validated_primal': primal is not None})
        if primal is None:
            continue
        score = objective
        if choice is not None:
            out = next(iter(dag.outputs))
            score += budgets['main_qbp_cost'][choice] + 0.2 * vp.rescale_cost * budgets['main_dag_size'] * primal[vp.var_scl(out, 'out').index]
        if score < best_score:
            best, best_score = (primal, choice), score
    attempted_variants = len(runs)
    # Match upstream's selected-boundary re-solve when budget remains. SciPy
    # has no warm-start input, so retain the earlier validated incumbent if a
    # restarted, limited solve fails to improve it.
    if best is not None and best[1] is not None:
        model.rows = list(base_rows)
        choice = best[1]
        mo = budgets['maino_v']
        model.constrain('main_level', vp.var_lvl(mo, 'in'), choice[0], choice[0])
        model.constrain('main_scale', vp.var_scl(mo, 'in'), choice[1], choice[1])
        remaining = seconds - (time.perf_counter() - solve_started)
        if remaining > 0:
            result, primal, elapsed = _optimize(model, remaining, gap)
            objective = float(result.fun) if primal is not None else None
            bound = common.finite_or_none(getattr(result, 'mip_dual_bound', None))
            runs.append({'phase': 'selected_boundary_resolve', 'boundary_choice': choice,
                'solver_status': int(result.status), 'message': str(result.message),
                'incumbent_objective': objective,
                'best_bound': bound,
                'mip_gap': common.finite_or_none(getattr(result, 'mip_gap', None)),
                'solve_seconds': elapsed, 'has_validated_primal': primal is not None})
            if primal is not None:
                out = next(iter(dag.outputs))
                score = (objective + budgets['main_qbp_cost'][choice] +
                         0.2 * vp.rescale_cost * budgets['main_dag_size'] * primal[vp.var_scl(out, 'out').index])
                if score <= best_score:
                    best = primal, choice
    record = {'task': task_name, 'backend': 'scipy.optimize.milp/HiGHS', 'dag_nodes': len(dag.nodes),
        'dag_edges': len(dag.edges), 'variables': len(model.names), 'linear_constraints': len(model.rows),
        'indicator_constraints': len(model.indicators), 'big_m_min': min(model.big_ms, default=0),
        'big_m_max': max(model.big_ms, default=0), 'build_seconds': build_seconds,
        'solve_seconds': sum(r['solve_seconds'] for r in runs), 'time_limit': common.finite_or_none(seconds), 'mip_rel_gap': gap,
        'solver_threads': 1, 'requested_worker_threads': num_threads, 'runs': runs,
        'boundary_variants': len(variants), 'boundary_variants_attempted': attempted_variants,
        'status': 'feasible' if best is not None else 'infeasible' if attempted_variants == len(variants) and all(r['solver_status'] == 2 for r in runs) else 'no_incumbent'}
    if records is not None:
        records.append(record)
    if best is None:
        return None, None
    model.primal, choice = best
    model.rows = list(base_rows)
    if choice is not None:
        mo = budgets['maino_v']
        model.constrain('main_level', vp.var_lvl(mo, 'in'), choice[0], choice[0])
        model.constrain('main_scale', vp.var_scl(mo, 'in'), choice[1], choice[1])
    from types import SimpleNamespace
    objective = sum(c * v for c, v in zip(model.objective, model.primal))
    model.primal = model.validate(SimpleNamespace(x=np.asarray(model.primal), fun=objective))
    record['selected_model_objective'] = objective
    record['selected_boundary'] = choice
    assign = decode_ilp_sol(dag, vp)
    if choice is not None:
        mo = budgets['maino_v']
        if (assign.v_lvl_in[mo], assign.v_scl_in[mo]) != choice:
            raise RuntimeError('bypass boundary decode mismatch')
    record['estimated_assign_cost'] = estimate_assign(assign, le)
    return assign, record['estimated_assign_cost']


def install(seconds=180, gap=0.01,deadline=None,record_path=None):
    """Route Orbit's partition worker to this backend; no upstream file edits."""
    import json
    from scripts.optimizer.orbit import ilp_worker
    records = []
    def dispatch(*args, **kwargs):
        with _SOLVE_LOCK:
            try:
                return solve_ilp(*args, **kwargs, seconds=seconds, gap=gap, records=records, deadline=deadline)
            finally:
                if record_path is not None:
                    target = Path(record_path)
                    pending = target.with_suffix('.tmp')
                    pending.write_text(json.dumps({'solver_records': records})+'\n')
                    pending.replace(target)
    ilp_worker.solve_ilp = dispatch
    return records
