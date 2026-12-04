"""Strict bridge for the single-input packed HEIR examples used in this study.

This is a compiler-planning input, not an executable plaintext constant store.
Public SSA values get stable opaque IDs and declared rms_var=1 for both tools.
Subtraction is lowered to negate + add; rotation offsets are preserved exactly.
Unknown encrypted operations, dynamic rotations and multiple regions fail closed.
"""
import hashlib
import json
from pathlib import Path
import re

SSA = r'%[A-Za-z0-9_]+'


def convert(source, function, expected_dag):
    source = Path(source)
    parts = re.split(r'^  func.func(?: public| private)? @' + re.escape(function) + r'\(',
                     source.read_text(), flags=re.M)
    if len(parts) != 2:
        raise ValueError('expected one entry function')
    text = re.split(r'^  func.func ', parts[1], maxsplit=1, flags=re.M)[0]
    if text.count('secret.generic(') != 1 or text.count('^body(') != 1:
        raise ValueError('bridge requires one straight-line secret.generic')
    body = text.split('^body(', 1)[1]
    header, body = body.split('):', 1)
    args = re.findall(r'(' + SSA + r'):', header)
    if len(args) != 1:
        raise ValueError('bridge requires one packed ciphertext input')
    index_constants = {m[1]: int(m[2]) for m in re.finditer(
        r'(' + SSA + r') = arith.constant (-?\d+) : index', text)}
    nodes = [{'op': 'input', 'operands': [], 'ssa': args[0]}]
    mapping = {args[0]: 0}
    source_ids = {args[0]: 0}
    public_ids = {}
    cipher_origins = []
    cipher_operands = []

    def emit(op, operands, **extra):
        nodes.append({'op': op, 'operands': operands, **extra})
        return len(nodes) - 1

    def public(value, negated=False):
        key = ('-' if negated else '+') + value
        if key not in public_ids:
            public_ids[key] = len(public_ids)
        # Each use is a distinct constant node, as required by Orbit compression.
        return emit('constant', [], value=public_ids[key], rms_var=1.0,
                    public_ssa=value, negated_plaintext=negated)

    yielded = None
    yielded_origin = None
    for line in body.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith('secret.yield '):
            values = re.findall(SSA, line.split(':', 1)[0])
            if len(values) != 1 or values[0] not in mapping:
                raise ValueError('expected one encrypted output')
            yielded = mapping[values[0]]
            yielded_origin = source_ids[values[0]]
            break
        match = re.match(r'(' + SSA + r') = ([\w.]+) (.*?)\s*:', line)
        if not match:
            raise ValueError('unsupported generic statement: ' + line[:160])
        result, op, expression = match.groups()
        values = re.findall(SSA, expression.split('{', 1)[0])
        encrypted = [v for v in values if v in mapping]
        if not encrypted:
            continue
        cipher_origins.append(op)
        cipher_operands.append([source_ids[v] for v in encrypted])
        if op == 'tensor_ext.rotate':
            if len(values) != 2 or values[0] not in mapping or values[1] not in index_constants:
                raise ValueError('unsupported dynamic rotation')
            new = emit('rotate', [mapping[values[0]]], offset=index_constants[values[1]])
        elif op == 'arith.negf':
            if len(values) != 1:
                raise ValueError('negation arity')
            new = emit('negate', [mapping[values[0]]])
        elif op in ('arith.addf', 'arith.subf', 'arith.mulf'):
            if len(values) != 2:
                raise ValueError('arithmetic arity')
            operands = [mapping[v] if v in mapping else public(v, op == 'arith.subf' and j == 1)
                        for j, v in enumerate(values)]
            if op == 'arith.subf':
                if values[1] in mapping:
                    operands[1] = emit('negate', [operands[1]])
            new = emit('mul' if op == 'arith.mulf' else 'add', operands)
        else:
            raise ValueError('unsupported encrypted operation ' + op)
        mapping[result] = new
        source_ids[result] = len(cipher_origins)
    if yielded is None:
        raise ValueError('missing encrypted yield')
    expected = json.loads(Path(expected_dag).read_text())
    origins = [n['origin_op'] for n in expected['nodes'] if n['op'] != 'source']
    if origins != cipher_origins:
        raise ValueError('bridge operation sequence differs from MLIR SSA exporter')
    exported_cipher = [n for n in expected['nodes'] if n['op'] != 'source']
    if len(expected['nodes']) - len(exported_cipher) != 1:
        raise ValueError('bridge requires exactly one ciphertext source')
    if [n['operands'] for n in exported_cipher] != cipher_operands:
        raise ValueError('bridge dependency edges differ from MLIR SSA exporter')
    if expected['outputs'] != [yielded_origin]:
        raise ValueError('bridge observable output differs from MLIR SSA exporter')
    return {'schema': 'farkfhe.external-input.v1', 'nodes': nodes, 'outputs': [yielded],
            'source_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
            'function': function, 'source_cipher_operations': len(cipher_origins),
            'public_contract': 'Opaque public SSA IDs; rms_var=1 proxy for compiler planning only. '
                               'No encrypted numerical execution or accuracy claim.'}


def earth(document):
    nodes = document['nodes']
    types = ['tensor<1x!earth.' + ('pl' if n['op'] == 'constant' else 'ci') + '<0 * 0>>' for n in nodes]
    labels = ['%arg0' if n['op'] == 'input' else f'%{i}' for i, n in enumerate(nodes)]
    output_types = ', '.join(types[i] for i in document['outputs'])
    lines = ['"builtin.module"() ({',
             '  "func.func"() <{sym_name = "' + document['function'] + '", function_type = (' + types[0] + ') -> (' + output_types + ')}> ({',
             '^bb0(%arg0: ' + types[0] + '):']
    for i, n in enumerate(nodes):
        if n['op'] == 'input':
            continue
        attributes = ''
        if n['op'] == 'constant':
            attributes = f' <{{rms_var = {n["rms_var"]:.8e} : f64, value = {n["value"]} : i64}}>'
        elif n['op'] == 'rotate':
            attributes = f' <{{offset = array<i64: {n["offset"]}>}}>'
        elif n['op'] == 'bootstrap':
            attributes = ' <{targetLevel = 0 : i64}>'
        operands = ', '.join(labels[p] for p in n['operands'])
        inputs = ', '.join(types[p] for p in n['operands'])
        lines.append(f'    {labels[i]} = "earth.{n["op"]}"({operands}){attributes} : ({inputs}) -> {types[i]}')
    lines += ['    "func.return"(' + ', '.join(labels[i] for i in document['outputs']) + ') : (' + output_types + ') -> ()',
              '  }) : () -> ()', '}) : () -> ()']
    return '\n'.join(lines) + '\n'


def c2_instance(document):
    """Integer-grid management ablation on the identical normalized operations."""
    nodes = []
    mapping = {}
    for i, n in enumerate(document['nodes']):
        if n['op'] == 'constant':
            continue
        preds = [mapping[p] for p in n['operands'] if document['nodes'][p]['op'] != 'constant']
        op = n['op']
        mapped = 'source' if op == 'input' else 'mul_plain' if op == 'mul' and len(preds) == 1 and len(n['operands']) == 2 and any(document['nodes'][p]['op'] == 'constant' for p in n['operands']) else 'mul' if op == 'mul' else 'add' if len(preds) == 2 else 'identity'
        node = {'op': mapped, 'operands': preds, 'bootstrap_eligible': op != 'input'}
        if mapped == 'mul_plain':
            node['plain_scale'] = 1
        if mapped == 'source':
            node.update(fresh_level=3, fresh_scale=1)
        mapping[i] = len(nodes)
        nodes.append(node)
    for i in document['outputs']:
        nodes.append({'op': 'identity', 'operands': [mapping[i]], 'bootstrap_eligible': False})
    return {'schema': 'farkfhe.c2.v1', 'parameters': {'level_max': 3, 'scale_min': 1, 'scale_max': 3,
        'rescale_bits': 1, 'bootstrap_scale': 1, 'bootstrap_input_min': 1,
        'sink_level_min': 1, 'sink_scale_min': 1, 'sink_scale_max': 1},
        'nodes': nodes, 'bootstrap_targets': [{'level': 3, 'cost': 1000}], 'rescale_cost': 1,
        'cost_metadata': {'kind': 'synthetic', 'unit': 'tick', 'description': 'Shared-input fixed-price management ablation: 1000/bootstrap, 1/rescale. Integer scales correspond to 40-bit units; not the native Orbit continuous integer-bit formulation.'}}
