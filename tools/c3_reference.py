"""C2 legality plus arbitrary measured state-dependent C3 factor costs."""
import itertools
import time
import c0_reference as common
import c2_reference as c2
import c2_domains as domains
from c3_profile import state, management, factor_costs, UnsupportedTransition


def decode(model, integers):
    vertices = []
    for choices, (_, r, up) in zip(model.target_choices, model.vertex_actions):
        selected = [level for z, level in choices.items() if integers[z]]
        vertices.append([selected[0] if selected else -1, integers[r], integers[up]])
    return {'vertices': vertices, 'edges': [[integers[c] for c in a] for a in model.edge_actions]}


def factor(model, name, columns, options):
    """One-hot finite relation: exact lookup, no linear/monotone price assumption."""
    selectors = []
    for values, price in options:
        selectors.append((model.variable(f'{name}_{len(selectors)}', 1, cost=price), values))
    model.row(f'{name}_one', {z: 1 for z, _ in selectors}, 1, 1)
    for pos, col in enumerate(columns):
        terms = {z: -values[pos] for z, values in selectors}
        terms[col] = terms.get(col, 0) + 1
        model.row(f'{name}_bind_{pos}', terms, 0, 0)
    model.cost_factors.append({'name': name, 'rows': len(selectors)})


def build_model(instance, profile, *, sinks=None, operations=None):
    profile.validate_instance(instance)
    if operations is not None and len(operations) != len(instance.nodes):
        raise ValueError('C3 operation specification size mismatch')
    model = c2.build_model(instance, sinks=sinks)
    model.objective = [0] * len(model.names)
    model.cost_factors = []
    index = domains.GraphIndex(instance)
    states = [s for s in profile.states if c2.valid_state(instance.parameters, s[:2])]
    p = instance.parameters
    limit = p['level_max']
    # Candidate relations are shared across nodes. The C2 rows enforce precise
    # preconditions; this layer prices only supported physical implementations.
    vertex_options = {}
    for eligible in (False, True):
        options = []
        for incoming in states:
            actions = [(-1, r, up) for r in range(limit) for up in range(p['scale_max'] - p['scale_min'] + 1)]
            if eligible:
                actions += [(target, 0, 0) for target, _ in instance.targets]
            for action in actions:
                if action[0] < 0:
                    out = (incoming[0] - action[1], incoming[1] - action[1] + action[2], 1)
                    if incoming[1] - action[1] < p['scale_min'] or out not in states:
                        continue
                else:
                    out = (action[0], p['bootstrap_scale'], 1)
                    if out not in states:
                        continue
                try:
                    price, computed = management(profile, incoming, action, vertex=True)
                except UnsupportedTransition:
                    continue
                if computed != out:
                    raise RuntimeError('profile vertex relation mismatch')
                options.append((incoming, out, action, price))
        vertex_options[eligible] = options
    edge_options = []
    for incoming in states:
        for r, drop, up in itertools.product(range(limit), range(limit), range(p['scale_max'] - p['scale_min'] + 1)):
            out = (incoming[0] - r - drop, incoming[1] - r + up, 1)
            if incoming[1] - r < p['scale_min'] or out not in states:
                continue
            try:
                price, computed = management(profile, incoming, (r, drop, up), vertex=False)
            except UnsupportedTransition:
                continue
            if out != computed:
                raise RuntimeError('profile edge relation mismatch')
            edge_options.append(((*incoming[:2], *out[:2], r, drop, up), price))
    for i, node in enumerate(instance.nodes):
        choices = model.target_choices[i]
        options = []
        for incoming, out, action, price in vertex_options[node.eligible]:
            values = (*incoming[:2], *out[:2], int(action[0] >= 0), action[1], action[2],
                      *(int(level == action[0]) for level in choices.values()))
            options.append((values, price))
        factor(model, f'vertex_cost_{i}', [*model.raw_states[i], *model.output_states[i],
               *model.vertex_actions[i], *choices], options)
        if operations is not None and operations[i] is not None:
            if node.operation != 'identity':
                raise ValueError('extra C3 unary kernel requires identity legality node')
            options = []
            for s in states:
                try:
                    price = profile.lookup(operations[i], [s], s)
                except UnsupportedTransition:
                    continue
                options.append((s[:2], price))
            factor(model, f'unary_cost_{i}', list(model.raw_states[i]), options)
            continue
        if node.operation in ('source', 'identity'):
            continue
        options = []
        for ins in itertools.product(states, repeat=len(node.operands)):
            if len({s[0] for s in ins}) != 1:
                continue
            if node.operation == 'add':
                if ins[0] != ins[1]:
                    continue
                out = ins[0]
            else:
                out = (ins[0][0], sum(s[1] for s in ins) + (node.plain_scale if node.operation == 'mul_plain' else 0), 1)
            if out not in states:
                continue
            try:
                price = profile.lookup(node.operation, ins, out)
            except UnsupportedTransition:
                continue
            options.append((tuple(x for s in ins for x in s[:2]) + out[:2], price))
        columns = [c for e in index.incoming[i] for c in model.edge_states[e]] + list(model.raw_states[i])
        factor(model, f'arithmetic_cost_{i}', columns, options)
    for e, (producer, _, _) in enumerate(instance.edges):
        factor(model, f'use_cost_{e}', [*model.output_states[producer], *model.edge_states[e],
                                      *model.edge_actions[e]], edge_options)
    max_price = max(model.objective, default=0)
    if max_price * len(model.cost_factors) > 2**53 - 1:
        raise ValueError('profile/model objective may exceed exact integer range')
    return model


def validate(instance, model, result, engine, profile, tolerance, operations=None):
    integers = common.validate_integer_primal(model, result, tolerance)
    schedule = decode(model, integers)
    checked = engine.evaluate(instance, schedule)
    if not checked['feasible']:
        raise RuntimeError('C3 schedule fails independent native legality')
    for name, columns in [('node_raw', model.raw_states), ('node_output', model.output_states), ('edge_output', model.edge_states)]:
        if checked[name] != [[integers[c] for c in cols] for cols in columns]:
            raise RuntimeError('C3 model/native state mismatch')
    costs = factor_costs(profile, instance, schedule, checked, domains.GraphIndex(instance), operations)
    objective = common.validate_primal_objective(model, result, integers, tolerance)
    if costs['total_ticks'] != objective:
        raise RuntimeError('C3 model/independent lookup cost mismatch')
    return objective, schedule, {**checked, 'c3_cost': costs}


class NoFeasibilityOracle:
    def run(self, *args, **kwargs):
        return {'feasible': False}


def solve(instance, engine, profile, *, domain=None, seed=None, time_limit=180, threads=1, operations=None):
    started = time.perf_counter()
    model = build_model(instance, profile, operations=operations)
    if domain is not None:
        if seed is None:
            raise ValueError('restricted full C3 oracle requires seed')
        if len(set(domain)) != len(domain) or any(type(i) is not int or not 0 <= i < len(instance.nodes) for i in domain):
            raise ValueError('invalid restricted C3 domain')
        checked_seed = engine.evaluate(instance, seed)
        factor_costs(profile, instance, seed, checked_seed, domains.GraphIndex(instance), operations)
        domains.fix_actions(model, instance, seed, set(domain))
    built = time.perf_counter() - started
    result = common.solve(instance, NoFeasibilityOracle(), model=model, time_limit=time_limit, threads=threads,
                          feasibility_oracle=False, placement_field='schedule',
                          validator=lambda i, m, r, e, t: validate(i, m, r, engine, profile, t, operations))
    if domain is not None and result['status'] == 'infeasible':
        raise RuntimeError('restricted C3 model excludes known valid profiled seed')
    return {**result, 'profile_id': profile.id, 'profile_sha256': profile.sha256,
            'tick_ns': profile.tick_ns, 'build_seconds': built,
            'cost_factor_count': len(model.cost_factors)}
