"""Independent finite-field spot checks of ideal arithmetic DAG semantics.

Management operations preserve the represented value here. This catches wiring,
rotation and multiplicity errors, but does not check CKKS rounding or precision.
It is a randomized spot check, not a symbolic equivalence proof.
"""
import random
from collections import deque


def evaluate(nodes, outputs, input_vector, prime, *, plan=False):
    records = {n['id'] if plan else i: n for i, n in enumerate(nodes)}
    values = {}
    users = {key: [] for key in records}
    indegree = {}
    for key, node in records.items():
        parents = set(node.get('operands', []))
        if any(parent not in records for parent in parents):
            raise ValueError('unmapped arithmetic dependency')
        indegree[key] = len(parents)
        for parent in parents:
            users[parent].append(key)
    ready = deque(key for key in records if indegree[key] == 0)
    processed = 0
    while ready:
        key = ready.popleft()
        processed += 1
        n = records[key]
        op = n['op']
        operands = [values[p] for p in n.get('operands', [])]
        if op in ('input', 'source'):
            value = list(input_vector)
        elif op == 'constant':
            if 'literal' not in n:
                raise ValueError('an executable public literal is required')
            value = [n['literal'] % prime] * len(input_vector)
        elif op in ('identity', 'rescale', 'modswitch', 'upscale', 'bootstrap'):
            value = operands[0]
        elif op == 'rotate':
            offset = (n.get('offset', n.get('op_descr', {}).get('offset', 0))) % len(input_vector)
            value = operands[0][offset:] + operands[0][:offset]
        elif op == 'negate':
            value = [(-x) % prime for x in operands[0]]
        elif op == 'mul':
            a, b = (operands[0], operands[0]) if len(operands) == 1 else operands
            value = [(x * y) % prime for x, y in zip(a, b)]
        elif op == 'add':
            if len(operands) == 1:
                count = sum(n.get('op_descr', {}).get(k, 0) for k in ('single', 'double')) + 1
                value = [(max(2, count) * x) % prime for x in operands[0]]
            else:
                value = [sum(xs) % prime for xs in zip(*operands)]
        else:
            raise ValueError('unsupported ideal arithmetic operation ' + op)
        values[key] = value
        for child in users[key]:
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)
    if processed != len(records):
        raise ValueError('cyclic arithmetic dependency')
    return [values[key] for key in outputs]


def compare(document, plan, output_ids, trials=8):
    rng = random.Random(20261031)
    checked = 0
    for prime in (1000000007, 1000000009):
        for _ in range(trials):
            vector = [rng.randrange(1, prime) for _ in range(8)]
            expected = evaluate(document['nodes'], document['outputs'], vector, prime)
            actual = evaluate(plan, output_ids, vector, prime, plan=True)
            checked += 1
            if expected != actual:
                return {'status': 'mismatch', 'trials_checked': checked, 'prime': prime,
                        'description': 'Ideal arithmetic spot check failed; no CKKS rounding involved.'}
    return {'status': 'passed', 'trials_checked': checked, 'slots': 8,
            'description': 'Two finite fields, deterministic random vectors; management is ideal identity. Not a proof or a CKKS accuracy check.'}
