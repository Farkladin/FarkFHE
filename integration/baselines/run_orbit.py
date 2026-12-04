#!/usr/bin/env python3
"""Execute pinned Orbit with its Gurobi backend or the validated HiGHS port."""
import argparse
import copy
from collections import Counter
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / 'third_party/orbit'))
from scripts.optimizer.orbit.orbit_core import orbit_core
from scripts.params.params import Params
from scripts.tdag import (build_from_mlir, check_tdag, addition_squash,
    addition_desquash_bypass, auto_compress, tdag_to_mlir)
from evaluate_earth import sink_normalization
from scripts.assignment import decode_assign
from scripts.latency_estimator import LatencyEstimator, estimate_tdag_latency_breakdown
from scripts.utils.fix_random import set_global_seed
from scripts.optimizer.orbit.siso_partition import rdag_siso_partition, handle_bypass


def emit_earth(dag, output):
    # The optimizer's DiGraph stores a single edge for x*x and x+x. Earth
    # requires two SSA operands and two input types for these instructions.
    # Give only the writer the operand list; retain graph degrees for sorting.
    writer_graph = copy.copy(dag)
    def operands(node):
        parents = list(dag.predecessors(node))
        if dag.nodes[node]['op'] in ('mul', 'add') and len(parents) == 1:
            if dag.nodes[node]['op_descr'].get('double') != 1:
                raise ValueError(f'cannot reconstruct binary operands of {node}')
            return parents * 2
        return parents
    writer_graph.predecessors = operands
    tdag_to_mlir(writer_graph, str(output))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('profile', type=Path)
    parser.add_argument('report', type=Path)
    parser.add_argument('--no-compress', action='store_true')
    parser.add_argument('--analyze-only', action='store_true')
    parser.add_argument('--source-json', type=Path)
    parser.add_argument('--solver', choices=['gurobi', 'highs'], default='gurobi')
    parser.add_argument('--ilp-seconds', type=float, default=180,
                        help='HiGHS seconds per partial problem. Use inf for no time limit.')
    parser.add_argument('--mip-gap', type=float, default=0.01)
    parser.add_argument('--threads', type=int)
    parser.add_argument('--deadline',type=float,help='Absolute monotonic optimization deadline, including input preparation.')
    parser.add_argument('--waterline', type=int, help='Defaults to the supplied profile rescaling factor')
    parser.add_argument('--guard-desquash', action='store_true', help='Restore the intact squashed DAG and skip the optional bypass desquash stage on upstream KeyError')
    args = parser.parse_args()
    set_global_seed(42)
    threads = args.threads if args.threads is not None else 1 if args.solver == 'highs' else 4
    scale_bits = int(json.loads(args.profile.read_text()).get('rescalingFactor', 40))
    waterline = args.waterline if args.waterline is not None else scale_bits
    kwargs = dict(Sw=waterline, CSw=waterline, bpsdepth=15, threads=threads, comp=not args.no_compress, part=True,
                  reqbp=False, netname=args.input.stem)
    params = Params(str(args.profile), 'Orbit', 'compile', **kwargs)
    if not args.analyze_only and (params.bts_lb != 1 or params.bts_ub != 3 or waterline != scale_bits):
        raise ValueError('this comparison adapter requires level3, bootstrap minimum1, and waterline=rescale bits')
    backend_import_started = time.perf_counter()
    solver_records = []
    if args.solver == 'highs' and not args.analyze_only:
        from orbit_highs import install
        solver_records = install(args.ilp_seconds, args.mip_gap,deadline=args.deadline,
            record_path=args.report.with_suffix('.solves.json'))
    backend_import_seconds = time.perf_counter() - backend_import_started
    started = time.perf_counter()
    # Same upstream stages as optimizer.run; retain the in-memory result even
    # when the upstream serializer rejects a squashed addition descriptor.
    timestamps = {}
    then = time.perf_counter()
    original = build_from_mlir(str(args.input), params)
    original.squash_ops(['rescale', 'upscale', 'modswitch', 'bootstrap'])
    raw_nodes, raw_edges = len(original.nodes), len(original.edges)
    timestamps['DAG Load Time'] = time.perf_counter() - then
    then = time.perf_counter()
    preprocessing = {'status': 'original', 'fallback': False}
    if params.comp:
        addition_squash(original)
        if args.guard_desquash:
            from orbit_preprocess import guarded_desquash
            original, preprocessing = guarded_desquash(original, addition_desquash_bypass)
        else:
            addition_desquash_bypass(original)
        compressed, mapping = auto_compress(original, is_ignore_weight=True)
    else:
        compressed, mapping = original.copy_tdag(), {node: node for node in original.nodes}
    timestamps['DAG Compression Time'] = time.perf_counter() - then
    analysis_started = time.perf_counter()
    partitions = rdag_siso_partition(compressed, 100)
    analysis = {'raw_nodes': raw_nodes, 'raw_edges': raw_edges,
        'preprocessing': preprocessing,
        'squashed_nodes': len(original.nodes), 'compressed_nodes': len(compressed.nodes),
        'compressed_edges': len(compressed.edges),
        'compressed_fraction': len(compressed.nodes) / max(1, raw_nodes),
        'siso_partitions': [{'name': p.name, 'nodes': len(p.nodes), 'edges': len(p.edges)} for p in partitions],
        'largest_siso_partition_nodes': max((len(p.nodes) for p in partitions), default=0)}
    for record, partition in zip(analysis['siso_partitions'], partitions):
        # Count explicit variables in upstream VarPool without solving a model.
        record['base_integer_variables'] = (6 * sum(partition.nodes[n]['op'] != 'constant' for n in partition.nodes)
            + sum(partition.nodes[u]['op'] != 'constant' for u, v in partition.edges)
            + sum(partition.nodes[v]['op'] == 'mul' for u, v in partition.edges))
        main, bypass = handle_bypass(partition, params.bpsdepth)
        record['bypass_split'] = bypass is not None
        if bypass is not None:
            record.update(main_nodes=len(main.nodes), bypass_nodes=len(bypass.nodes))
    # Save structural evidence before solver execution, including on license or
    # process time-limit failures. These calls do not change upstream DAGs.
    args.report.write_text(json.dumps({'status': 'analyzed', 'structure': analysis}, indent=2) + '\n')
    analysis_seconds = time.perf_counter() - analysis_started
    if args.analyze_only:
        return
    try:
        assign, ilp_times = orbit_core(compressed, LatencyEstimator(params), params)
        if assign is None:
            raise RuntimeError('Orbit did not return a whole-DAG assignment')
    except Exception as error:
        args.report.write_text(json.dumps({'status': 'optimizer_failed', 'solver': args.solver,
            'structure': analysis, 'solver_records': solver_records, 'diagnostic': str(error)}, indent=2) + '\n')
        raise
    timestamps.update(ilp_times)
    then = time.perf_counter()
    dag = decode_assign(assign, original, mapping)
    check_tdag(dag)
    timestamps['DAG Decode Time'] = time.perf_counter() - then
    emission = {'status': 'completed'}
    then = time.perf_counter()
    try:
        emit_earth(dag, args.output)
    except (AssertionError, ValueError) as error:
        emission = {'status': 'upstream_emission_failed', 'diagnostic': str(error)}
        args.output.unlink(missing_ok=True)
    timestamps['DAG Write Time'] = time.perf_counter() - then
    optimizer_seconds = time.perf_counter() - started - analysis_seconds
    params = Params(str(args.profile), 'Orbit', 'execute', **kwargs)
    estimator = LatencyEstimator(params)
    counts, costs = estimate_tdag_latency_breakdown(dag, estimator)
    counts = {op: sum(values.values()) for op, values in counts.items()}
    costs = {op: sum(values.values()) for op, values in costs.items()}
    result = {'status': 'completed', 'optimizer_seconds': optimizer_seconds,
              'solver': args.solver, 'solver_records': solver_records, 'threads': threads,
              'backend_import_seconds': backend_import_seconds,
              'structure': analysis,
              'structure_analysis_seconds': analysis_seconds,
              'validation': 'Upstream check_tdag passed on decoded in-memory plan; no plaintext numerical equivalence claim.',
              'emission': emission, 'upstream_timestamps': timestamps,
              'counts': counts, 'management_cost': costs.get('bootstrap_single', 0) + costs.get('rescale_single', 0),
              'estimated_total_cost': sum(costs.values()),
              'costs': costs, 'output_states': [dag.nodes[n] for n in sorted(dag.outputs)],
              'input_states': [dag.nodes[n] for n in sorted(dag.inputs)],
              'raw_operation_counts': dict(Counter(n['op'] for _, n in dag.nodes(data=True)))}
    # Explicit evaluation-only sink normalization. It is not optimizer time or
    # a repair of the upstream algorithm. No bootstrap is silently inserted.
    normalization = sink_normalization(result['output_states'], estimator, scale_bits, result['management_cost'])
    result['sink_normalization'] = normalization
    if scale_bits == 40:
        result['sink_scale40_normalization'] = normalization
    result['plan'] = [{'id': node, **data, 'operands': list(dag.predecessors(node))} for node, data in dag.nodes(data=True)]
    result['output_ids'] = sorted(dag.outputs)
    if args.source_json:
        from ideal_arithmetic import compare
        result['ideal_arithmetic_check'] = compare(json.loads(args.source_json.read_text()), result['plan'], result['output_ids'])
    args.report.write_text(json.dumps(result, indent=2) + '\n')


if __name__ == '__main__':
    main()
