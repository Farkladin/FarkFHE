#!/usr/bin/env python3
"""Evaluate an emitted Earth plan using the upstream Orbit state checker."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'third_party/orbit'))
from scripts.params.params import Params
from scripts.tdag import build_from_mlir, check_tdag
from scripts.latency_estimator import LatencyEstimator, estimate_tdag_latency_breakdown


def sink_normalization(output_states, estimator, scale_bits, management_cost):
    import math
    extra_rescales = 0
    normalization_cost = 0
    possible = True
    for state in output_states:
        r = max(0, math.ceil((state['scale'] - scale_bits) / scale_bits))
        target_level = state['level'] - r
        weight = state['weight']
        extra_rescales += weight * r
        if target_level < 1:
            possible = False
        else:
            normalization_cost += weight * estimator.res_cost(
                state['level'], state['scale'], target_level, scale_bits)
    return {'feasible': bool(possible), 'scale_bits': scale_bits,
        'additional_rescales': extra_rescales, 'normalized_management_cost': management_cost + normalization_cost if possible else None,
        'description': f'Append upscale if needed, then rescale to log-scale {scale_bits}, retaining level>=1. Evaluation adapter, no bootstrap repair.'}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('input', type=Path)
    parser.add_argument('profile', type=Path)
    parser.add_argument('report', type=Path)
    parser.add_argument('--source-json', type=Path)
    args = parser.parse_args()
    bits = int(json.loads(args.profile.read_text()).get('rescalingFactor', 40))
    params = Params(str(args.profile), 'Orbit', 'execute', Sw=bits, CSw=bits)
    text = args.input.read_text()
    levels = re.findall(r'init_level = (\d+) : i64', text)
    if levels and (len(levels) != 1 or int(levels[0]) != params.bts_ub):
        raise ValueError('explicit adapter needed for nonstandard initial level')
    dag = build_from_mlir(str(args.input), params)
    check_tdag(dag)
    estimator = LatencyEstimator(params)
    counts, costs = estimate_tdag_latency_breakdown(dag, estimator)
    counts = {op: sum(v.values()) for op, v in counts.items()}
    costs = {op: sum(v.values()) for op, v in costs.items()}
    result = {'status': 'validated', 'counts': counts, 'costs': costs,
              'management_cost': costs.get('bootstrap_single', 0) + costs.get('rescale_single', 0),
              'estimated_total_cost': sum(costs.values()),
              'validation': 'Upstream Orbit check_tdag passed on emitted Earth IR.',
              'output_states': [dag.nodes[n] for n in sorted(dag.outputs)],
              'raw_operation_counts': dict(Counter(n['op'] for _, n in dag.nodes(data=True)))}
    result['sink_normalization'] = sink_normalization(result['output_states'], estimator, bits, result['management_cost'])
    if args.source_json:
        from ideal_arithmetic import compare
        plan = [{'id': node, **data, 'operands': list(dag.predecessors(node))} for node, data in dag.nodes(data=True)]
        returns = [line for line in text.splitlines() if line.strip().startswith(('return', '"func.return"'))]
        if len(returns) != 1:
            raise ValueError('expected a single return in the Earth benchmark')
        ordered_outputs = re.findall(r'%(\d+|arg\d+)', returns[0])
        result['ideal_arithmetic_check'] = compare(json.loads(args.source_json.read_text()), plan, ordered_outputs)
        if result['ideal_arithmetic_check']['status'] != 'passed':
            result['status'] = 'arithmetic_mismatch'
    args.report.write_text(json.dumps(result, indent=2) + '\n')

    if result['status'] != 'validated':
        raise SystemExit('emitted Earth arithmetic differs from the source')


if __name__ == '__main__':
    main()
