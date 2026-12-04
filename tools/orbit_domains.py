"""Orbit grouping and SISO partitioning for a resident FarkFHE neighborhood.

The Orbit DAG is structural. Multi-input and multi-output neighborhoods get
artificial terminals which never acquire management actions or costs. The
leaf ILPs use FarkFHE legality and prices, including all fixed halo actions.
"""
# Orbit structural routines and VarPool conventions come from the BSD-3-Clause
# Orbit artifact. See integration/baselines/ORBIT_LICENSE.txt.
from collections import Counter, OrderedDict
import hashlib
from pathlib import Path
import sys
import time

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, OptimizeResult, milp
from scipy.sparse import coo_array, vstack

import c0_reference as common
import c2_domains
import c2_reference as c2
import c3_domains
import c3_reference as c3

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'third_party/orbit'))
from scripts.tdag import Tdag
from scripts.tdag.auto_compression import _initial_grouping

ENTRY, EXIT = -1, -2
PARTITION_SIZE = 100  # upstream solve_partition cut spacing


def topology(instance, roles):
    dag = Tdag(None, 'conditional')
    for i, role in [(ENTRY, 'input'), *enumerate(roles), (EXIT, 'output')]:
        dag.add_node(i, op=role, level=None, scale=None, weight=1, op_descr={}, comment='')
    dag.inputs.add(ENTRY)
    dag.outputs.add(EXIT)
    for i, node in enumerate(instance.nodes):
        for parent in node.operands or (ENTRY,):
            dag.add_edge(parent, i, weight=1)
    for i in instance.sinks:
        dag.add_edge(i, EXIT, weight=1)
    return dag


def quotient(reduced, operations):
    return group_graph(reduced.instance, reduced.seed, reduced.core, reduced.sinks, operations)


def group_graph(graph, seed, core, sinks, operations):
    incoming = c2_domains.adjacency(graph)[1]
    # Include the incumbent in the restricted search space even if actions on
    # otherwise interchangeable branches differ. Keep each operand occurrence.
    roles = [(node.operation, node.eligible, node.fresh, node.plain_scale,
              core[i], i in sinks, operations[i] if operations else None,
              tuple(seed['vertices'][i]) if seed is not None else None,
              tuple(tuple(seed['edges'][e]) for e in incoming[i]) if seed is not None else None)
             for i, node in enumerate(graph.nodes)]
    grouping = _initial_grouping(topology(graph, roles), is_ignore_weight=True)
    groups, representatives, mapped = {}, [], [None] * len(graph.nodes)
    for i in graph.topo:
        key = (grouping[i], roles[i], tuple(mapped[p] for p in graph.nodes[i].operands))
        if key not in groups:
            groups[key] = len(representatives)
            representatives.append(i)
        mapped[i] = groups[key]
    if len(representatives) == len(mapped):
        return graph, list(range(len(mapped))), list(range(len(graph.edges))), sinks, operations
    doc = graph.as_dict()
    nodes = [doc['nodes'][i] for i in representatives]
    for node in nodes:
        node['operands'] = [mapped[p] for p in node['operands']]
    doc['nodes'] = nodes
    compressed = c2.Instance.from_dict(doc)
    compact_incoming = c2_domains.adjacency(compressed)[1]
    edge_map = [compact_incoming[mapped[v]][pos] for _, v, pos in graph.edges]
    return (compressed, mapped, edge_map, {mapped[i] for i in sinks},
            [operations[i] for i in representatives] if operations else None)


def partitions(graph, spacing):
    # Below the threshold the upstream filter cannot emit an interior cut.
    if len(graph.nodes) + 2 < spacing or not graph.nodes:
        return [set(range(len(graph.nodes)))], []
    from scripts.optimizer.orbit.siso_partition import rdag_siso_partition
    dag = topology(graph, [n.operation for n in graph.nodes])
    parts = rdag_siso_partition(dag, spacing)
    owned, cuts = [], []
    for part in parts:
        nodes = set(part) - part.inputs - {EXIT}
        if nodes:
            owned.append(nodes)
            cut = next(iter(part.outputs))
            if cut != EXIT:
                cuts.append(cut)
    # The synthetic output may have a partition to itself.
    return owned, cuts[:len(owned) - 1]


def weight_model(model, graph, weights, profile, part_of=None, owners=None):
    for v, (raw, out, acts, targets) in enumerate(zip(model.raw_states, model.output_states,
                                                      model.vertex_actions, model.target_choices)):
        for col in (*raw, *out, *acts, *targets):
            if owners is not None:
                owners[col] = part_of[v]
            model.objective[col] *= weights[v]
    for e, (_, v, _) in enumerate(graph.edges):
        for col in (*model.edge_states[e], *model.edge_actions[e]):
            if owners is not None:
                owners[col] = part_of[v]
            model.objective[col] *= weights[v]  # one occurrence per consumer per slot
    if profile is not None:
        factor_maxima = {}
        # Every lookup selector belongs to its arithmetic/management factor.
        for col, name in enumerate(model.names):
            if '_cost_' in name:
                kind, index, _ = name.rsplit('_', 2)
                v = graph.edges[int(index)][1] if kind == 'use_cost' else int(index)
                if owners is not None:
                    owners[col] = part_of[v]
                model.objective[col] *= weights[v]
                factor = (kind, index)
                factor_maxima[factor] = max(factor_maxima.get(factor, 0), model.objective[col])
        if sum(factor_maxima.values()) > 2**53 - 1:
            raise ValueError('weighted C3 objective may exceed exact integer range')


def prepare_model(reduced, profile, operations, spacing):
    graph, vertices, edges, sinks, ops = quotient(reduced, operations)
    model = (c2.build_model(graph, sinks=sinks) if profile is None else
             c3.build_model(graph, profile, sinks=sinks, operations=ops))
    parts, cuts = partitions(graph, spacing)
    weights = Counter(vertices)
    part_of = {v: k for k, nodes in enumerate(parts) for v in nodes}
    owners = np.zeros(len(model.names), dtype=int)
    if len(graph.nodes) < len(vertices) or cuts:
        weight_model(model, graph, weights, profile, part_of, owners)

    model.substitutions = operand_substitutions(model, graph)
    boundary = [model.output_states[v] for v in cuts]
    # Existing validators and action fixes address the uncompressed local graph.
    for attr, indices in [('raw_states', vertices), ('output_states', vertices),
                          ('vertex_actions', vertices), ('target_choices', vertices),
                          ('edge_states', edges), ('edge_actions', edges)]:
        values = getattr(model, attr)
        setattr(model, attr, [values[i] for i in indices])
    model.orbit = {'local_nodes': len(vertices), 'compressed_nodes': len(graph.nodes),
                   'partitions': len(parts), 'leaf_solves': 0, 'cache_hits': 0}
    model.column_parts = owners
    model.boundary = boundary
    model.parameters = graph.parameters
    return model


def operand_substitutions(model, graph):
    """Orbit VarPool aliases and implicit modswitch/upscale, per operand slot.

    FarkFHE squares have two independently managed uses. The plaintext scale
    is also per operation. Both survive projection to the compact variables.
    """
    subs = {}
    bits = graph.parameters['rescale_bits']
    for e, (producer, consumer, _) in enumerate(graph.edges):
        op = graph.nodes[consumer]
        level, raw_scale = model.raw_states[consumer]
        source_level, source_scale = model.output_states[producer]
        operand_level, operand_scale = model.edge_states[e]
        r, drop, up = model.edge_actions[e]
        subs[operand_level] = (0, ((level, 1),))
        subs[drop] = (0, ((source_level, 1), (level, -1), (r, -1)))
        scale, offset = operand_scale, 0
        if op.operation != 'mul':
            scale, offset = raw_scale, -op.plain_scale
            subs[operand_scale] = (offset, ((scale, 1),))
        subs[up] = (offset, ((scale, 1), (source_scale, -1), (r, bits)))
    return subs


def solve_compact(model, leaf, *, c, bounds, constraints, integrality, options):
    started = time.monotonic()
    n = len(c)
    kept = np.ones(n, dtype=bool)
    kept[list(model.substitutions)] = False
    new_ids = np.cumsum(kept) - 1
    rows = np.flatnonzero(kept).tolist()
    cols = list(range(len(rows)))
    values = [1] * len(rows)
    offset = np.zeros(n)
    for original, (constant, terms) in model.substitutions.items():
        offset[original] = constant
        for src, coefficient in terms:
            rows.append(original)
            cols.append(new_ids[src])
            values.append(coefficient)
    # Full assignment = projection @ compact assignment + offset.
    projection = coo_array((np.array(values, dtype=float), (rows, cols)), shape=(n, int(kept.sum()))).tocsr()
    eq = constraints
    eliminated = np.flatnonzero(~kept)
    projected = projection[eliminated]
    lower, upper = bounds.lb[eliminated] - offset[eliminated], bounds.ub[eliminated] - offset[eliminated]
    if eq is not None:
        shift = eq.A @ offset
        projected = vstack((eq.A @ projection, projected), format='csr')
        lower = np.concatenate((eq.lb - shift, lower))
        upper = np.concatenate((eq.ub - shift, upper))
    projected.eliminate_zeros()
    nonempty = np.diff(projected.indptr) > 0
    if (lower[~nonempty] > 0).any() or (upper[~nonempty] < 0).any():
        raise RuntimeError('Orbit projection contradicts a fixed conditional equality')
    compact_eq = LinearConstraint(projected[nonempty].tocsc(), lower[nonempty], upper[nonempty])
    if np.any(c[eliminated]):
        raise RuntimeError('unexpected direct price on an implicit operand action')
    model.orbit.update(variables=int(kept.sum()), constraints=int(nonempty.sum()))
    remaining = max(0, options['time_limit'] - (time.monotonic() - started))
    kwargs = dict(c=c[kept], integrality=integrality[kept], bounds=Bounds(bounds.lb[kept], bounds.ub[kept]),
                  constraints=compact_eq, options={**options, 'time_limit': remaining})
    if model.boundary:
        boundary = [tuple(new_ids[list(pair)]) for pair in model.boundary]
        result = combine_partitions(model, leaf, model.column_parts[kept], boundary, **kwargs)
    else:
        result = leaf(**kwargs)
    if result.x is not None:
        result = OptimizeResult(result)
        result.x = projection @ result.x + offset
    return result


def combine_partitions(model, solve_leaf, owners, boundary, *, c, integrality, bounds, constraints, options):
    """Min-plus DP over the output level and scale of each single-live cut."""
    deadline = time.monotonic() + options['time_limit']
    matrix = constraints.A.tocsr()
    # Every cross-partition row may reference only the preceding cut state.
    row_parts = np.maximum.reduceat(owners[matrix.indices], matrix.indptr[:-1])
    frontier = {None: (0, None)}
    complete = True
    for stage in range(len(boundary) + 1):
        entry = boundary[stage - 1] if stage else ()
        exit_cols = boundary[stage] if stage < len(boundary) else ()
        owned = np.flatnonzero(owners == stage)
        cols = np.concatenate((owned, np.asarray(entry, dtype=int)))
        rows = np.flatnonzero(row_parts == stage)
        stage_matrix = matrix[rows]
        if not np.isin(stage_matrix.indices, cols).all():
            raise RuntimeError('an Orbit cut crosses more than its declared output state')
        eq = LinearConstraint(stage_matrix[:, cols], constraints.lb[rows], constraints.ub[rows])
        positions = {col: i for i, col in enumerate(cols)}
        objective = c[cols].copy()
        objective[len(owned):] = 0
        next_frontier = {}
        for state_in, (prefix_cost, previous) in frontier.items():
            lower, upper = bounds.lb[cols].copy(), bounds.ub[cols].copy()
            for col, value in zip(entry, state_in or ()):
                lower[positions[col]] = upper[positions[col]] = value
            outputs = (boundary_states(model.parameters, bounds, exit_cols) if exit_cols else (None,))
            for state_out in outputs:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    complete = False
                    break
                for col, value in zip(exit_cols, state_out or ()):
                    lower[positions[col]] = upper[positions[col]] = value
                result = solve_leaf(c=objective, integrality=integrality[cols], bounds=Bounds(lower, upper),
                                    constraints=eq, options={**options, 'time_limit': remaining})
                if result.status == 2:
                    continue
                if result.status not in (0, 1):
                    raise RuntimeError(f'Orbit partition solve failed: {result.message}')
                complete &= result.status == 0 and result.x is not None and (
                    result.mip_dual_bound is not None and
                    abs(result.fun - result.mip_dual_bound) <= common.VALIDATION_TOLERANCE)
                if result.x is None:
                    continue
                integers = np.rint(result.x)
                if (np.any(np.abs(result.x - integers) > common.VALIDATION_TOLERANCE)
                        or np.any(integers < lower) or np.any(integers > upper)):
                    raise RuntimeError('invalid integer assignment for Orbit partition')
                activity = eq.A @ integers
                if np.any(activity < eq.lb) or np.any(activity > eq.ub):
                    raise RuntimeError('rounded partition assignment violates its boundary model')
                leaf_cost = sum(int(objective[j]) * int(integers[j]) for j in np.flatnonzero(objective))
                if leaf_cost != round(result.fun):
                    raise RuntimeError('partition objective disagrees with integer assignment')
                cost = prefix_cost + leaf_cost
                if state_out not in next_frontier or cost < next_frontier[state_out][0]:
                    next_frontier[state_out] = (cost, (previous, owned, integers[:len(owned)]))
            if time.monotonic() >= deadline:
                complete = False
                break
        frontier = next_frontier
        if not frontier:
            return OptimizeResult(status=2 if complete else 1, x=None, fun=None,
                                  message='empty Orbit boundary frontier')
    cost, trace = frontier[None]
    primal = np.empty_like(c)
    while trace is not None:
        trace, cols, values = trace
        primal[cols] = values
    return OptimizeResult(status=0 if complete else 1, fun=float(cost), x=primal,
                          mip_dual_bound=cost if complete else None, mip_gap=0 if complete else None,
                          message='complete Orbit boundary table' if complete else 'partial Orbit boundary table')


def boundary_states(parameters, bounds, cols):
    level, scale = cols
    for value in range(int(bounds.lb[level]), int(bounds.ub[level]) + 1):
        capacity = parameters['rescale_bits'] * (value + 1) - parameters['capacity_margin']
        for exponent in range(int(bounds.lb[scale]), min(int(bounds.ub[scale]), capacity) + 1):
            yield value, exponent


class LeafCache:
    """Reuse a solved conditional table entry only for an identical integer model."""
    def __init__(self):
        self.entries = OrderedDict()
        self.bytes = 0

    def solve(self, metrics, *, c, integrality, bounds, constraints, options):
        digest = hashlib.sha256()
        arrays = [c, integrality, bounds.lb, bounds.ub]
        if constraints is not None:
            matrix = constraints.A
            digest.update(matrix.format.encode())
            arrays.extend((matrix.indptr, matrix.indices, matrix.data, constraints.lb, constraints.ub))
        for array in arrays:
            array = np.ascontiguousarray(array)
            digest.update(array.dtype.str.encode())
            digest.update(array.nbytes.to_bytes(8, 'little'))
            digest.update(array.view(np.uint8))
        key = digest.digest()
        if key in self.entries:
            metrics['cache_hits'] += 1
            self.entries.move_to_end(key)
            return self.entries[key]
        metrics['leaf_solves'] += 1
        result = milp(c=c, integrality=integrality, bounds=bounds, constraints=constraints, options=options)
        if (result.status == 0 and result.x is not None and result.mip_dual_bound is not None
                and abs(result.fun - result.mip_dual_bound) <= common.VALIDATION_TOLERANCE):
            self.entries[key] = result
            self.bytes += result.x.nbytes
            while self.bytes > 16 * 1024**2 or len(self.entries) > 256:
                self.bytes -= self.entries.popitem(last=False)[1].x.nbytes
        return result


class OrbitLocal:
    partition_size = PARTITION_SIZE

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.leaves = LeafCache()

    def build_local_model(self, reduced, operations=None):
        return prepare_model(reduced, getattr(self, 'profile', None), operations, self.partition_size)

    def solve_model(self, *args, model, **kwargs):
        def leaf(**arrays):
            return self.leaves.solve(model.orbit, **arrays)

        def solve(**arrays):
            return solve_compact(model, leaf, **arrays)

        result = common.solve(*args, model=model, solver=solve, **kwargs)
        if model.orbit['compressed_nodes'] < model.orbit['local_nodes']:
            # Tied actions may exclude a better asymmetric solution.
            result['best_bound'] = None
            result['certified_optimal'] = False
            result['status'] = 'compressed_' + result['status']
        self.last_orbit = model.orbit
        return result

    def solve(self, domain, **limits):
        self.last_orbit = None
        result = super().solve(domain, **limits)
        if self.last_orbit is not None:
            result['orbit'] = self.last_orbit
            result['model_variables'] = self.last_orbit['variables']
            result['model_constraints'] = self.last_orbit['constraints']
        return result


class OrbitC2Session(OrbitLocal, c2_domains.DomainSession):
    pass


class OrbitC3Session(OrbitLocal, c3_domains.Session):
    pass
