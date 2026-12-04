#!/usr/bin/env python3
"""Strict SSA import of published Orbit network DAGs; preserve packing and public operands."""
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'integration/baselines'))
from heir_to_earth import earth, c2_instance
from import_heir_workloads import graph_statistics
import c2_reference as c2

OUT = ROOT/'results/c3-large-2026-11-03/shared'
SLOTS = 16384


def rotation_steps(offset, slots=SLOTS):
    """Signed NAF using only the measured signed-power Galois keys."""
    x = offset % slots
    if x > slots//2:
        x -= slots
    steps = []; power = 1
    sign = -1 if x < 0 else 1; x = abs(x)
    while x:
        digit = (2-x % 4) if x & 1 else 0
        if digit:
            steps.append(sign*digit*power)
        x = (x-digit)//2; power *= 2
    return [slots//2 if abs(k) == slots//2 else k for k in steps]


def load_source(path):
    nodes = [{'op': 'input', 'operands': []}]; mapping = {'%arg0': 0}
    original = {}; stripped = {}; outputs = None
    def emit(op, operands, **extra):
        nodes.append({'op': op, 'operands': operands, **extra}); return len(nodes)-1
    for line in path.read_text().splitlines():
        if '"func.return"' in line:
            ids = re.search(r'"func.return"\(([^)]*)\)', line)[1]
            outputs = [mapping[x] for x in re.findall(r'%[\w]+', ids)]
            continue
        m = re.match(r'\s*(%[\w]+) = "earth\.([\w]+)"\(([^)]*)\)', line)
        if not m:
            continue
        name, op, inputs = m.groups(); pred = [mapping[x] for x in re.findall(r'%[\w]+', inputs)]
        if any(int(n) != 1 for n in re.findall(r'tensor<(\d+)x!earth\.', line)):
            raise ValueError('batched ciphertext tensor requires an explicit expansion adapter')
        original[op] = original.get(op, 0)+1
        if op in ('bootstrap', 'rescale', 'modswitch', 'upscale'):
            if len(pred) != 1:
                raise ValueError('management arity')
            mapping[name] = pred[0]; stripped[op] = stripped.get(op, 0)+1; continue
        if op == 'constant':
            value = re.search(r'value = (-?\d+) : i64', line)
            rms = re.search(r'rms_var = ([-+\deE.]+) : f64', line)
            if not value or not rms:
                raise ValueError('missing public constant metadata')
            result = emit(op, [], value=int(value[1]), rms_var=float(rms[1]))
        elif op == 'rotate':
            values = re.search(r'offset = array<i64: ([^>]+)>', line)
            if len(pred) != 1 or values is None or ',' in values[1]:
                raise ValueError('expected one packed ciphertext rotation')
            result = pred[0]
            for k in rotation_steps(int(values[1])):
                result = emit('rotate', [result], offset=k)
        elif op in ('add', 'mul'):
            if len(pred) != 2 or all(nodes[p]['op'] == 'constant' for p in pred):
                raise ValueError('unsupported public-only or nonbinary arithmetic')
            result = emit(op, pred)
        elif op == 'negate':
            if len(pred) != 1 or nodes[pred[0]]['op'] == 'constant':
                raise ValueError('unsupported negation')
            result = emit(op, pred)
        else:
            raise ValueError('unsupported Earth operation: '+op)
        mapping[name] = result
    if outputs is None or not outputs:
        raise ValueError('missing published network output')
    live = set(); pending = list(outputs)
    while pending:
        i = pending.pop()
        if i not in live:
            live.add(i); pending.extend(nodes[i]['operands'])
    remap = {old: new for new, old in enumerate(sorted(live))}
    graph = [{**nodes[i], 'operands': [remap[p] for p in nodes[i]['operands']]} for i in sorted(live)]
    if graph[0]['op'] != 'input':
        raise ValueError('unexpected source')
    return {'schema': 'farkfhe.external-input.v1', 'function': path.stem, 'nodes': graph,
            'outputs': [remap[i] for i in outputs], 'source_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
            'kind': 'published full packed network DAG', 'original_operations': original,
            'stripped_management': stripped, 'slots': SLOTS,
            'public_contract': 'Original opaque public IDs/rms metadata; literal weights not recovered. No classification accuracy claim.'}


def write(name, doc):
    native = c2_instance(doc)
    native['parameters']['capacity_margin'] = 1  # Conservative common 45-bit decryptability grid.
    native['bootstrap_targets'] = [{'level': 2, 'cost': 1000}, {'level': 3, 'cost': 1000}]
    native['cost_metadata']['description'] = 'Published packed DAG, 16k slots, declared level3 / 45-bit scale grid; synthetic C2 management baseline. C3 uses separate measured logN15 profile.'
    ops = []
    for n in doc['nodes']:
        if n['op'] == 'constant':
            continue
        if n['op'] == 'rotate':
            op = 'rotate_'+str(n['offset'])
        elif n['op'] == 'negate':
            op = 'negate'
        elif n['op'] == 'add' and any(doc['nodes'][i]['op'] == 'constant' for i in n['operands']):
            op = 'add_plain'
        else:
            op = None
        ops.append(op)
    ops += [None]*len(doc['outputs'])
    inst = c2.Instance.from_dict(native)
    if len(ops) != len(inst.nodes):
        raise ValueError('cost operations and native graph differ')
    for suffix, value in [('json', doc), ('c2.json', native), ('operations.json', ops)]:
        (OUT/f'{name}.{suffix}').write_text(json.dumps(value)+'\n')
    (OUT/f'{name}.mlir').write_text(earth(doc))
    return {'name': name, 'kind': doc['kind'], 'instance_sha256': inst.digest(), 'source_sha256': doc['source_sha256'],
            'nodes': len(inst.nodes), 'use_edges': len(inst.edges), 'slots': SLOTS,
            'graph': graph_statistics([{**n, 'origin_op': 'published_Earth_or_rotation_expansion'} for n in native['nodes']])}


def ensemble(components):
    # Constructed stress workload, not a claim of a published ensemble model.
    nodes = [{'op': 'input', 'operands': []}]; outs = []
    constant = 0
    for doc in components:
        mapping = {0: 0}
        for i, n in enumerate(doc['nodes'][1:], 1):
            out = {**n, 'operands': [mapping[p] for p in n['operands']]}
            if out['op'] == 'constant':
                out['value'] = constant; constant += 1
            nodes.append(out); mapping[i] = len(nodes)-1
        if len(doc['outputs']) != 1:
            raise ValueError('ensemble requires one output per component')
        outs.append(mapping[doc['outputs'][0]])
    result = outs[0]
    for j in outs[1:]:
        nodes.append({'op': 'add', 'operands': [result, j]}); result = len(nodes)-1
    source = ':'.join(d['source_sha256'] for d in components)
    return {'schema': 'farkfhe.external-input.v1', 'function': 'multi_net_service', 'nodes': nodes,
            'outputs': [result], 'slots': SLOTS, 'source_sha256': hashlib.sha256(source.encode()).hexdigest(),
            'kind': 'constructed multi-net fanout/reconvergence stress DAG from three published components',
            'components': [d['function'] for d in components],
            'public_contract': 'Opaque original constants; a constructed graph workload, not a trained or accuracy-validated ensemble.'}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    docs = []; rows = []
    for name in ['ResNetReLU16k', 'SqueezeNetReLU16k', 'VGG16ReLU16k']:
        doc = load_source(ROOT/'third_party/orbit/mlirs_input'/f'{name}.mlir')
        docs.append(doc); rows.append(write(name, doc)); print(rows[-1]['name'], rows[-1]['nodes'])
    rows.append(write('multi-net-service', ensemble(docs)))
    (OUT/'manifest.json').write_text(json.dumps({'rows': rows,
        'contract': 'Same full arithmetic graphs and 16k-slot packing for all methods. Native level3/rescale45 evaluation contract differs from paper level16/rescale51. Rotation NAF expansion shared by all methods.'}, indent=2)+'\n')
    print(rows[-1]['name'], rows[-1]['nodes'])


if __name__ == '__main__':
    main()
