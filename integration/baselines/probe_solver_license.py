#!/usr/bin/env python3
"""Reproduce local solver size limits without reading or logging license files."""
import argparse
import json
from pathlib import Path
import platform
import sys

import gurobipy as gp

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'third_party/orbit'))


def optimize_record(model):
    model.update()
    row = {'variables': model.NumVars, 'linear_constraints': model.NumConstrs,
           'general_constraints': model.NumGenConstrs}
    try:
        model.optimize()
        row.update(status='solved', solver_status=model.Status, solutions=model.SolCount)
    except gp.GurobiError as error:
        row.update(status='solver_error', error_code=error.errno, message=str(error))
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'results/license-2026-11-01/probe.json')
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    result = {'schema': 'farkfhe.solver-license-probe.v1', 'date': '2026-11-01',
              'platform': platform.platform(), 'gurobi_version': gp.gurobi.version(), 'probes': []}
    # Gurobi handles its own license discovery internally. No credentials or
    # license file contents are inspected by this diagnostic.
    with gp.Env(empty=True) as environment:
        environment.setParam('OutputFlag', 0)
        environment.start()
        for variables, constraints in [(2000, 0), (2001, 0), (1, 2000), (1, 2001)]:
            with gp.Model(env=environment) as model:
                xs = model.addVars(variables, vtype=gp.GRB.BINARY)
                for i in range(constraints):
                    model.addConstr(xs[0] <= 1, name=f'row_{i}')
                row = {'name': f'boundary_{variables}vars_{constraints}rows', **optimize_record(model)}
                result['probes'].append(row)
        from scripts.tdag import build_from_mlir, addition_squash, addition_desquash_bypass, auto_compress
        from scripts.params.params import Params
        from scripts.latency_estimator import LatencyEstimator
        from scripts.optimizer.orbit.ilp_gurobi import VarPool, add_ilp_constraints, add_ilp_io_budgets
        from scripts.optimizer.orbit.ilp_core import add_ilp_linear_cost
        source = ROOT / 'results/asymmetric-2026-10-31/shared/braided24.mlir'
        profile = ROOT / 'results/asymmetric-2026-10-31/shared/management-profile.json'
        params = Params(str(profile), 'Orbit', 'compile', Sw=40, CSw=40, bpsdepth=15, threads=1)
        dag = build_from_mlir(str(source), params)
        dag.squash_ops(['rescale', 'upscale', 'modswitch', 'bootstrap'])
        addition_squash(dag)
        addition_desquash_bypass(dag)
        compressed, _ = auto_compress(dag, is_ignore_weight=True)
        with gp.Model(env=environment) as model:
            pool = VarPool(compressed, params, model)
            add_ilp_constraints(compressed, pool)
            add_ilp_linear_cost(compressed, pool, LatencyEstimator(params))
            add_ilp_io_budgets(compressed, pool, {'in_lvl': -1, 'in_scl': 40, 'out_lvl': 1})
            model.setObjective(gp.quicksum(pool.total_cost), gp.GRB.MINIMIZE)
            row = {'name': 'actual_orbit_braided24_partition', 'dag_nodes': len(compressed.nodes),
                   'dag_edges': len(compressed.edges), **optimize_record(model)}
            result['probes'].append(row)
    args.output.write_text(json.dumps(result, indent=2) + '\n')
    for row in result['probes']:
        print(row['name'], row['variables'], row['linear_constraints'], row['status'], row.get('error_code'))


if __name__ == '__main__':
    main()
