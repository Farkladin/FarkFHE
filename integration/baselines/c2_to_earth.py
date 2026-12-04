"""Emit a validated C2 plan onto the shared Earth arithmetic graph.

Bootstrap normalization to (remaining level=1, log-scale=scale_bits) is explicit and
counted in the emitted plan. C2's abstract bootstrap did not charge this work.
"""


def emit_plan(document, schedule, validation, *, scale_bits=40):
    types = {}
    states = {}
    lines = []
    next_id = 0
    preparation_rescales = 0

    def type_string(state, plaintext=False):
        level, scale = state
        return f'tensor<1x!earth.{"pl" if plaintext else "ci"}<{scale * scale_bits} * {3-level}>>'

    def emit(op, operands, state, attrs='', plaintext=False):
        nonlocal next_id
        label = f'%{next_id}'
        next_id += 1
        ty = type_string(state, plaintext)
        lines.append(f'    {label} = "earth.{op}"({", ".join(operands)}) {attrs} : '
                     f'({", ".join(types[p] for p in operands)}) -> {ty}')
        states[label] = state
        types[label] = ty
        return label

    def manage(label, rescales=0, drop=0, upscale=0):
        level, scale = states[label]
        for _ in range(rescales):
            level -= 1
            scale -= 1
            label = emit('rescale', [label], (level, scale))
        if drop:
            level -= drop
            label = emit('modswitch', [label], (level, scale), f'<{{downFactor = {drop} : i64}}>')
        if upscale:
            scale += upscale
            label = emit('upscale', [label], (level, scale), f'<{{upFactor = {upscale*scale_bits} : i64}}>')
        return label

    def vertex(label, index):
        nonlocal preparation_rescales
        target, rescale, upscale = schedule['vertices'][index]
        if target >= 0:
            level, scale = states[label]
            preparation_rescales += scale - 1
            label = manage(label, scale - 1, level - scale, 0)
            label = emit('bootstrap', [label], (3, 1), '<{targetLevel = 0 : i64}>')
            label = manage(label, drop=3-target)
        else:
            label = manage(label, rescale, 0, upscale)
        if list(states[label]) != validation['node_output'][index]:
            raise ValueError('emitted C2 vertex state mismatch')
        return label

    nodes = document['nodes']
    node_map = {}
    current = 0
    edge = 0
    for old, node in enumerate(nodes):
        if node['op'] == 'constant':
            continue
        if node['op'] == 'input':
            label = '%arg0'
            states[label] = (3, 1)
            types[label] = type_string((3, 1))
        else:
            operands = []
            raw = tuple(validation['node_raw'][current])
            for producer in node['operands']:
                if nodes[producer]['op'] == 'constant':
                    continue
                r, d, u = schedule['edges'][edge]
                label = manage(node_map[producer], r, d, u)
                if list(states[label]) != validation['edge_output'][edge]:
                    raise ValueError('emitted C2 edge state mismatch')
                operands.append(label)
                edge += 1
            for slot, producer in enumerate(node['operands']):
                if nodes[producer]['op'] != 'constant':
                    continue
                constant = nodes[producer]
                state = (raw[0], 1 if node['op'] == 'mul' else raw[1])
                label = emit('constant', [], state,
                    f'<{{rms_var = {constant["rms_var"]:.8e} : f64, value = {constant["value"]} : i64}}>', True)
                operands.insert(slot, label)
            attrs = f'<{{offset = array<i64: {node["offset"]}>}}>' if node['op'] == 'rotate' else ''
            label = emit(node['op'], operands, raw, attrs)
        node_map[old] = vertex(label, current)
        current += 1
    outputs = []
    for old in document['outputs']:
        r, d, u = schedule['edges'][edge]
        label = manage(node_map[old], r, d, u)
        edge += 1
        label = vertex(label, current)
        current += 1
        outputs.append(label)
    if edge != len(schedule['edges']) or current != len(schedule['vertices']):
        raise ValueError('C2 plan size mismatch')
    output_types = ', '.join(types[label] for label in outputs)
    headers = ['"builtin.module"() ({',
        '  "func.func"() <{sym_name = "' + document['function'] + '", function_type = (' + types['%arg0'] + ') -> (' + output_types + ')}> ({',
        '^bb0(%arg0: ' + types['%arg0'] + '):']
    footers = ['    "func.return"(' + ', '.join(outputs) + ') : (' + output_types + ') -> ()',
               '  }) : () -> ()', '}) : () -> ()']
    return '\n'.join(headers + lines + footers) + '\n', preparation_rescales
