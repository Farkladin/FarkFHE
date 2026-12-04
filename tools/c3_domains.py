"""Resident conditional ILP with empirical costs, including fixed external actions."""
import time
import c0_reference as common
import c2_domains as c2d
import c3_reference as c3
from c3_profile import arithmetic, management, factor_costs


class Overlay:
    def __init__(self, original, changes):
        self.original, self.changes = original, changes

    def __getitem__(self, key):
        return self.changes[key] if key in self.changes else self.original[key]


class Session(c2d.DomainSession):
    def __init__(self, instance, engine, seed, checked, profile, operations=None):
        self.profile = profile
        self.operations = operations
        if operations is not None and len(operations) != len(instance.nodes):
            raise ValueError('C3 operation specification size mismatch')
        profile.validate_instance(instance)
        super().__init__(instance, engine, seed, checked)
        try:
            self.costs = self.price_factors(instance, self.schedule, self.checked, self.index, operations)
            self.outgoing = [[] for _ in instance.nodes]
            for e, (producer, _, _) in enumerate(instance.edges):
                self.outgoing[producer].append(e)
        except BaseException:
            self.native.close()
            raise

    def audit(self):
        full = super().audit()
        costs = self.price_factors(self.instance, self.schedule, full, self.index, self.operations)
        if costs != self.costs:
            raise RuntimeError('incremental C3 costs differ from full independent lookup')
        return {**full, 'c3_cost': costs}

    def price_factors(self, instance, schedule, checked, index, operations, reduced=None):
        return factor_costs(self.profile, instance, schedule, checked, index, operations)

    def price_updates(self, node_prices, edge_prices):
        return node_prices, edge_prices

    def build_local_model(self, reduced, operations):
        return c3.build_model(reduced.instance, self.profile, sinks=reduced.sinks, operations=operations)

    def solve(self, domain, *, time_limit=3, max_halo=512, threads=1):
        start = time.perf_counter()
        instance, seed, checked = self.instance, self.schedule, self.checked
        before = self.costs['total_ticks']
        reduced = c2d.reduce_domain(instance, seed, checked, domain, max_halo,
                                    index=self.index, _resident=True)
        timing = {'reduction_seconds': time.perf_counter()-start, 'model_seconds': 0,
                  'solver_seconds': 0, 'validation_seconds': 0, 'commit_seconds': 0}
        if reduced is None:
            return {'status': 'halo_limit', 'certified_optimal': False, 'accepted': False,
                    'before': before, 'cost': before, 'best_bound': None,
                    'core_nodes': len(domain), 'reduced_nodes': 0, 'halo_nodes': 0, 'timing': timing}
        local = reduced.instance
        local_ops = [None if i in reduced.proxies else self.operations[i] for i in reduced.original_nodes] if self.operations is not None else None
        local_checked = {'feasible': True,
                         'node_raw': [checked['node_output'][i] if i in reduced.proxies else checked['node_raw'][i]
                                      for i in reduced.original_nodes],
                         'node_output': [checked['node_output'][i] for i in reduced.original_nodes],
                         'edge_output': [checked['edge_output'][e] for e in reduced.original_edges]}
        # All state-dependent costs until the fixed reset cuts are INCLUDED.
        # Only costs whose states cannot change are left in this constant.
        current_local = self.price_factors(local, reduced.seed, local_checked, c2d.GraphIndex(local), local_ops, reduced)
        outside = before-current_local['total_ticks']
        started = time.perf_counter()
        model = self.build_local_model(reduced, local_ops)
        c2d.fix_actions(model, local, reduced.seed, {i for i, flag in enumerate(reduced.core) if flag})
        timing['model_seconds'] = time.perf_counter()-started
        trial = None
        updates = None
        vertex_changes, edge_changes = [], []

        def validate(_i, _m, result, _engine, tolerance):
            nonlocal trial, updates, vertex_changes, edge_changes
            validation_start = time.perf_counter()
            try:
                integers = common.validate_integer_primal(model, result, tolerance)
                candidate = c3.decode(model, integers)
                for i, action in enumerate(candidate['vertices']):
                    if reduced.core[i]:
                        old = reduced.original_nodes[i]
                        if action != seed['vertices'][old]:
                            vertex_changes.append([old, seed['vertices'][old], action])
                    elif action != reduced.seed['vertices'][i]:
                        raise RuntimeError('C3 modified an external vertex action')
                for e, (_, consumer, _) in enumerate(local.edges):
                    action = candidate['edges'][e]
                    if reduced.core[consumer]:
                        old = reduced.original_edges[e]
                        if action != seed['edges'][old]:
                            edge_changes.append([old, seed['edges'][old], action])
                    elif action != reduced.seed['edges'][e]:
                        raise RuntimeError('C3 modified an external use action')
                trial = self.native.apply([(i, new) for i, _, new in vertex_changes],
                                          [(i, new) for i, _, new in edge_changes])
                self.trials += 1
                self.evaluated_nodes += len(trial['nodes'])
                self.evaluated_edges += len(trial['edges'])
                if not trial['feasible']:
                    raise RuntimeError('C3 model violates incremental native legality')
                raws = {i: raw for i, raw, out in trial['nodes']}
                outs = {i: out for i, raw, out in trial['nodes']}
                uses = dict(trial['edges'])
                if any(i not in reduced.halo for i in raws):
                    raise RuntimeError('C3 change escaped external boundary constraints')
                view = {'node_raw': Overlay(checked['node_raw'], raws),
                        'node_output': Overlay(checked['node_output'], outs),
                        'edge_output': Overlay(checked['edge_output'], uses)}
                vertex_actions = Overlay(seed['vertices'], {i: new for i, _, new in vertex_changes})
                edge_actions = Overlay(seed['edges'], {i: new for i, _, new in edge_changes})
                changed_edges = set(uses) | {i for i, _, _ in edge_changes}
                for i, out in outs.items():
                    if out != checked['node_output'][i]:
                        changed_edges.update(self.outgoing[i])
                changed_nodes = set(raws) | {i for i, _, _ in vertex_changes}
                changed_nodes.update(instance.edges[e][1] for e in changed_edges)
                node_prices = {}
                edge_prices = {}
                for i in changed_nodes:
                    price, out = management(self.profile, view['node_raw'][i], vertex_actions[i], vertex=True)
                    if list(out[:2]) != view['node_output'][i]:
                        raise RuntimeError('C3 vertex lookup/native output mismatch')
                    node_prices[i] = price + arithmetic(self.profile, instance, view, self.index, i, self.operations)
                for e in changed_edges:
                    producer = instance.edges[e][0]
                    price, out = management(self.profile, view['node_output'][producer], edge_actions[e], vertex=False)
                    if list(out[:2]) != view['edge_output'][e]:
                        raise RuntimeError('C3 use lookup/native output mismatch')
                    edge_prices[e] = price
                node_prices, edge_prices = self.price_updates(node_prices, edge_prices)
                total = before + sum(v-self.costs['vertices'][i] for i, v in node_prices.items()) + sum(v-self.costs['edges'][e] for e, v in edge_prices.items())
                objective = common.validate_primal_objective(model, result, integers, tolerance)
                if total != objective+outside:
                    raise RuntimeError('C3 local objective excludes a changed external cost')
                for i, old in enumerate(reduced.original_nodes):
                    raw = checked['node_output'][old] if old in reduced.proxies else view['node_raw'][old]
                    if ([integers[c] for c in model.raw_states[i]] != raw or
                            [integers[c] for c in model.output_states[i]] != view['node_output'][old]):
                        raise RuntimeError('C3 local/native state mismatch')
                for e, old in enumerate(reduced.original_edges):
                    if [integers[c] for c in model.edge_states[e]] != view['edge_output'][old]:
                        raise RuntimeError('C3 local/native operand mismatch')
                updates = node_prices, edge_prices, total
                return objective, {'vertices': vertex_changes, 'edges': edge_changes}, {'total_ticks': total}
            finally:
                timing['validation_seconds'] += time.perf_counter()-validation_start

        try:
            reference = self.solve_model(instance, c3.NoFeasibilityOracle(), model=model,
                                     validator=validate, placement_field='action_changes',
                                     feasibility_oracle=False, threads=threads,
                                     time_limit=max(0, time_limit-(time.perf_counter()-start)))
            timing['solver_seconds'] = reference['runtime_seconds']
            if reference['best_bound'] is not None and reference['best_bound']+outside > before+common.VALIDATION_TOLERANCE:
                raise RuntimeError('C3 local bound excludes valid incumbent')
            if reference['status'] == 'infeasible':
                raise RuntimeError('C3 local model excludes known profiled incumbent')
            accepted = updates is not None and updates[2] < before
            commit_start = time.perf_counter()
            if accepted:
                self.native.commit()
                for i, _, new in vertex_changes:
                    seed['vertices'][i] = new
                for e, _, new in edge_changes:
                    seed['edges'][e] = new
                for i, raw, out in trial['nodes']:
                    checked['node_raw'][i], checked['node_output'][i] = raw, out
                for e, out in trial['edges']:
                    checked['edge_output'][e] = out
                checked['cost'] = trial['cost']
                node_prices, edge_prices, total = updates
                for i, price in node_prices.items():
                    self.costs['vertices'][i] = price
                for e, price in edge_prices.items():
                    self.costs['edges'][e] = price
                self.costs['total_ticks'] = total
            elif self.native.pending:
                self.native.rollback()
            timing['commit_seconds'] = time.perf_counter()-commit_start
            return {'status': reference['status'], 'certified_optimal': reference['certified_optimal'],
                    'accepted': accepted, 'before': before, 'cost': self.costs['total_ticks'],
                    'best_bound': reference['best_bound']+outside if reference['best_bound'] is not None else None,
                    'outside_cost': outside, 'cost_factor_count': len(model.cost_factors),
                    'vertex_changes': vertex_changes if accepted else [], 'edge_changes': edge_changes if accepted else [],
                    **c2d.reduction_metrics(reduced, model), 'timing': timing}
        finally:
            if self.native.pending:
                self.native.rollback()
