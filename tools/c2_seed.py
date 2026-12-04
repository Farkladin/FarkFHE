"""Linear-pass rescale-first initializer for the declared level-3 grid.

This is a feasible initializer, never an infeasibility oracle or an optimizer.
All outputs retain scale 1 and level >=2: a multiplication at level3 rescales
once, and one at level2 bootstraps to level3. It avoids a whole-graph search
during initialization on large DAGs. The native evaluator must still validate.
"""


def rescale_greedy(instance):
    p = instance.parameters
    if (p['level_max'], p['scale_min'], p['rescale_bits'], p['bootstrap_scale']) != (3, 1, 1, 1):
        raise ValueError('rescale-greedy initializer requires the level-3 / scale-unit-1 contract')
    if (p['scale_max']<2 or p['bootstrap_input_min']>2 or p['capacity_margin']>1
        or 0<p['bootstrap_scale_max']<2 or p['sink_level_min']>2
        or not p['sink_scale_min']<=1<=p['sink_scale_max']):
        raise ValueError('initializer does not support these bootstrap/capacity/sink contracts')
    if 3 not in dict(instance.targets):
        raise ValueError('initializer requires bootstrap target 3')
    incoming = [[] for _ in instance.nodes]
    for edge, (_, consumer, _) in enumerate(instance.edges):
        incoming[consumer].append(edge)
    vertices = [[-1, 0, 0] for _ in instance.nodes]
    edges = [[0, 0, 0] for _ in instance.edges]
    output = [None] * len(instance.nodes)
    for i in instance.topo:
        node = instance.nodes[i]
        if node.operation == 'source':
            if node.fresh != (3, 1):
                raise ValueError('initializer requires source (level,scale)=(3,1)')
            output[i] = (3, 1)
            continue
        level = min(output[parent][0] for parent in node.operands)
        for edge in incoming[i]:
            parent, _, _ = instance.edges[edge]
            edges[edge][1] = output[parent][0] - level
        if node.operation == 'mul' or node.operation == 'mul_plain' and node.plain_scale == 1:
            if level == 3:
                vertices[i][1] = 1
                output[i] = (2, 1)
            elif level == 2 and node.eligible:
                vertices[i][0] = 3
                output[i] = (3, 1)
            else:
                raise ValueError('initializer cannot manage this multiplication; supply another seed')
        elif node.operation in ('identity', 'add') or node.operation == 'mul_plain' and node.plain_scale == 0:
            output[i] = (level, 1)
        else:
            raise ValueError('unsupported initializer operation')
    return {'vertices': vertices, 'edges': edges}
