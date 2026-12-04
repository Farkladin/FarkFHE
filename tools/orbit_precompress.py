"""Run domain selection and ordinary local ILPs on one permanent Orbit quotient."""
from collections import Counter
import time

import c2_domains
import c3_domains
from c3_profile import factor_costs
from orbit_domains import group_graph, weight_model


def project_actions(actions, group_ids, count):
    compact = [None] * count
    for action, group in zip(actions, group_ids, strict=True):
        if compact[group] is not None and compact[group] != action:
            raise RuntimeError('incompatible incumbent actions in Orbit group')
        compact[group] = action
    return compact


class WholeGraph:
    def __init__(self, instance, seed, operations):
        started = time.perf_counter()
        self.original = instance
        self.original_ops = operations
        if operations is not None and len(operations) != len(instance.nodes):
            raise ValueError('C3 operation specification size mismatch')
        graph, vertices, edges, sinks, self.operations = group_graph(
            instance, seed, [True] * len(instance.nodes), set(instance.sinks), operations)
        if set(graph.sinks) != sinks:
            raise RuntimeError('Orbit group lost a sink constraint')
        self.graph = graph
        self.vertices, self.edges = vertices, edges
        self.node_weights, self.edge_weights = Counter(vertices), Counter(edges)
        if any(self.edge_weights[e] != self.node_weights[v] for e, (_, v, _) in enumerate(graph.edges)):
            raise RuntimeError('Orbit group lost an operand occurrence')
        self.seed = None if seed is None else {
            'vertices': project_actions(seed['vertices'], vertices, len(graph.nodes)),
            'edges': project_actions(seed['edges'], edges, len(graph.edges))}
        self.report = dict(original_nodes=len(vertices), compressed_nodes=len(graph.nodes),
                           original_edges=len(edges), compressed_edges=len(graph.edges),
                           compression_seconds=time.perf_counter() - started, passes=1,
                           local_solver='ilp', call_coordinates='compressed',
                           seed_source='quotient' if seed is None else 'original',
                           original_to_compressed_vertices=vertices, original_to_compressed_edges=edges)

    def lift(self, schedule):
        return {'vertices': [schedule['vertices'][v] for v in self.vertices],
                'edges': [schedule['edges'][e] for e in self.edges]}

    def initialize_seed(self, compact_seed):
        self.seed = compact_seed
        return self.lift(compact_seed)

    def restore(self, session, compact):
        started = time.perf_counter()
        schedule = self.lift(session.schedule)
        full = session.engine.evaluate(self.original, schedule)
        if not full['feasible']:
            raise RuntimeError('lifted Orbit schedule failed original native evaluation')
        for key, groups in [('node_raw', self.vertices), ('node_output', self.vertices), ('edge_output', self.edges)]:
            if any(full[key][i] != compact[key][group] for i, group in enumerate(groups)):
                raise RuntimeError('lifted state differs from original native evaluation: ' + key)
        if hasattr(session, 'profile'):
            original_cost = factor_costs(session.profile, self.original, schedule, full,
                                         c2_domains.GraphIndex(self.original), self.original_ops)
            if original_cost['total_ticks'] != session.costs['total_ticks']:
                raise RuntimeError('lifted C3 prices differ from the weighted quotient')
        elif full['cost'] != compact['cost']:
            raise RuntimeError('lifted management counts or prices differ from the weighted quotient')
        self.report.update(restore_audit_seconds=time.perf_counter() - started, original_audited=True)
        return schedule, full


class WeightedLocal:
    def build_local_model(self, reduced, *args):
        model = super().build_local_model(reduced, *args)
        weights = [self.compression.node_weights[i] for i in reduced.original_nodes]
        weight_model(model, reduced.instance, weights, getattr(self, 'profile', None))
        return model

    def solve(self, domain, **limits):
        result = super().solve(domain, **limits)
        # Outside groups have fixed actions. Tying a free group can exclude a
        # better untied schedule in the corresponding original neighborhood.
        if any(self.compression.node_weights[i] > 1 for i in domain):
            result['quotient_certified_optimal'] = result['certified_optimal']
            result['best_bound'] = None
            result['certified_optimal'] = False
            result['status'] = 'quotient_' + result['status']
            # Even the nested local reference is only a quotient bound.
            result.pop('reference', None)
        return result


class WeightedC2(WeightedLocal, c2_domains.DomainSession):
    def __init__(self, compression, engine, checked):
        self.compression = compression
        self.prices = dict(compression.graph.targets)
        super().__init__(compression.graph, engine, compression.seed, checked)
        self.checked['cost'] = self.audit_cost(checked['cost'])

    def counts(self, schedule, nodes, edges):
        boots = price = rescales = 0
        for i, (target, r, _) in zip(nodes, schedule['vertices'], strict=True):
            w = self.compression.node_weights[i]
            if target >= 0:
                boots += w
                price += w * self.prices[target]
            rescales += w * r
        rescales += sum(self.compression.edge_weights[e] * a[0]
                        for e, a in zip(edges, schedule['edges'], strict=True))
        return self.cost_counts(boots, price, rescales)

    def cost_counts(self, boots, price, rescales):
        rescale_cost = rescales * self.instance.rescale_cost
        return dict(bootstrap_count=boots, bootstrap_cost=price, rescale_count=rescales,
                    rescale_cost=rescale_cost, total_cost=price + rescale_cost)

    def audit_cost(self, native_cost):
        return self.counts(self.schedule, range(len(self.instance.nodes)), range(len(self.instance.edges)))

    def local_seed_cost(self, reduced):
        return self.counts(reduced.seed, reduced.original_nodes, reduced.original_edges)['total_cost']

    def trial_cost(self, native_cost, changes):
        current = self.checked['cost']
        boots, price, rescales = current['bootstrap_count'], current['bootstrap_cost'], current['rescale_count']
        for i, old, new in changes['vertices']:
            w = self.compression.node_weights[i]
            boots += w * (int(new[0] >= 0) - int(old[0] >= 0))
            price += w * (self.prices.get(new[0], 0) - self.prices.get(old[0], 0))
            rescales += w * (new[1] - old[1])
        rescales += sum(self.compression.edge_weights[e] * (new[0] - old[0])
                        for e, old, new in changes['edges'])
        return self.cost_counts(boots, price, rescales)


class WeightedC3(WeightedLocal, c3_domains.Session):
    def __init__(self, compression, engine, checked, profile):
        self.compression = compression
        super().__init__(compression.graph, engine, compression.seed, checked, profile, compression.operations)

    def price_factors(self, instance, schedule, checked, index, operations, reduced=None):
        costs = super().price_factors(instance, schedule, checked, index, operations)
        nodes = reduced.original_nodes if reduced else range(len(instance.nodes))
        edges = reduced.original_edges if reduced else range(len(instance.edges))
        vertices = [self.compression.node_weights[i] * v for i, v in zip(nodes, costs['vertices'], strict=True)]
        uses = [self.compression.edge_weights[e] * v for e, v in zip(edges, costs['edges'], strict=True)]
        return {'vertices': vertices, 'edges': uses, 'total_ticks': sum(vertices) + sum(uses)}

    def price_updates(self, node_prices, edge_prices):
        return ({i: self.compression.node_weights[i] * v for i, v in node_prices.items()},
                {e: self.compression.edge_weights[e] * v for e, v in edge_prices.items()})


def make_session(instance, engine, seed, checked, profile=None, operations=None, *, compression=None):
    if compression is None:
        compression = WholeGraph(instance, seed, operations)
    compact = engine.evaluate(compression.graph, compression.seed)
    if profile is None:
        session = WeightedC2(compression, engine, compact)
        matches = checked['cost'] == session.checked['cost']
    else:
        original = factor_costs(profile, instance, seed, checked, c2_domains.GraphIndex(instance), operations)
        session = WeightedC3(compression, engine, compact, profile)
        matches = original['total_ticks'] == session.costs['total_ticks']
    if not matches:
        session.native.close()
        raise RuntimeError('precompression changed the initial cost')
    return session
