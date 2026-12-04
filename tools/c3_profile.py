"""Validated, platform-bound empirical CKKS transition tables (no price fallback)."""
import hashlib
import json
import math
import statistics
from pathlib import Path

SCHEMA = 'farkfhe.ckks-profile.v1'


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def state(value):
    if isinstance(value, dict):
        value = (value['level'], value['scale'], value['degree'])
    else:
        value = tuple(value)
        if len(value) == 2:
            value += (1,)
    if len(value) != 3 or any(type(v) is not int or v < 1 for v in value):
        raise ValueError('invalid profile state')
    return tuple(value)


def key(op, inputs, output):
    return op, tuple(state(s) for s in inputs), state(output)


class UnknownTransition(ValueError):
    pass


class UnsupportedTransition(ValueError):
    pass


def compile_raw(raw, provenance, *, tick_ns=1000):
    if raw.get('schema') != 'farkfhe.ckks-profile.raw.v1' or raw.get('policy', {}).get('status') != 'complete':
        raise ValueError('need a completed physical profiling run')
    if type(tick_ns) is not int or tick_ns < 1:
        raise ValueError('invalid tick size')
    context = {k: v for k, v in raw['context'].items() if k != 'setup_seconds'}
    context.update(provenance)
    cells = []
    implementations = {}
    for original in raw['cells']:
        cell = dict(original)
        op, impl = cell['operation'], cell['implementation']
        if op in implementations and implementations[op] != impl:
            raise ValueError('explicit implementation selection required')
        implementations[op] = impl
        if cell['status'] == 'measured':
            samples = cell.get('samples_ns', [])
            if not samples or any(type(x) is not int or x < 0 for x in samples):
                raise ValueError('invalid physical timing samples')
            med = statistics.median(samples)
            cell.update(median_ns=med, min_ns=min(samples), max_ns=max(samples),
                        stdev_ns=statistics.stdev(samples) if len(samples) > 1 else 0,
                        cost_ticks=int(math.floor(med / tick_ns + .5)))
        cells.append(cell)
    document = {'schema': SCHEMA, 'context': context, 'profile_id': digest(context),
                'tick_ns': tick_ns, 'quantization': 'median_ns/tick_ns rounded half up',
                'implementations': implementations, 'states': raw['states'], 'cells': cells,
                'measurement': {'setup_seconds': raw['context']['setup_seconds'], 'policy': raw['policy']}}
    Profile(document)  # Validate before publishing the lookup file.
    return document


class Profile:
    def __init__(self, document, *, allow_estimated=False):
        if document.get('schema') != SCHEMA:
            raise ValueError('unsupported C3 profile schema')
        if document['profile_id'] != digest(document['context']):
            raise ValueError('profile context fingerprint mismatch')
        if document['context'].get('bootstrap_cost_policy') not in (None, 'earth_normalized_full_then_drop_v1'):
            raise ValueError('unknown bootstrap execution cost policy')
        if type(document['tick_ns']) is not int or document['tick_ns'] < 1:
            raise ValueError('invalid integer cost unit')
        self.document = document
        self.sha256 = digest(document)
        self.id = document['profile_id']
        self.tick_ns = document['tick_ns']
        self.allow_estimated = allow_estimated
        self.states = tuple(state(s) for s in document['states'])
        if not self.states or len(set(self.states)) != len(self.states):
            raise ValueError('duplicate profile states')
        self.cells = {}
        for cell in document['cells']:
            op = cell['operation']
            if cell['implementation'] != document['implementations'].get(op):
                continue
            k = key(op, cell['inputs'], cell['output'])
            if k in self.cells:
                raise ValueError('duplicate active transition')
            status = cell['status']
            if status not in ('measured', 'estimated', 'unmeasured', 'unsupported'):
                raise ValueError('invalid transition status')
            if status in ('measured', 'estimated'):
                price = cell.get('cost_ticks')
                if type(price) is not int or not 0 <= price <= 2**53 - 1:
                    raise ValueError('invalid integer transition price')
                if status == 'measured':
                    samples = cell.get('samples_ns', [])
                    if not samples or any(type(x) is not int or x < 0 for x in samples):
                        raise ValueError('measured cell lacks physical samples')
                    expected = int(math.floor(statistics.median(samples) / self.tick_ns + .5))
                    if price != expected:
                        raise ValueError('lookup price inconsistent with raw samples')
                    for field, limit in [('max_abs_error', document['context']['precision_abs_limit']),
                                         ('max_scale_bin_error_bits', document['context']['scale_bin_tolerance_bits'])]:
                        value = cell.get(field)
                        if not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= limit:
                            raise ValueError('measured cell violates precision/state contract')
                elif not cell.get('estimator'):
                    raise ValueError('estimated cell requires estimator provenance')
            elif cell.get('cost_ticks') is not None:
                raise ValueError('unknown/unsupported transition must not carry a usable price')
            self.cells[k] = cell

    @classmethod
    def load(cls, path, **options):
        return cls(json.loads(Path(path).read_text()), **options)

    def lookup(self, op, inputs, output):
        k = key(op, inputs, output)
        cell = self.cells.get(k)
        if cell is None or cell['status'] == 'unmeasured':
            raise UnknownTransition(f'unmeasured CKKS transition: {k}')
        if cell['status'] == 'unsupported':
            raise UnsupportedTransition(f'unsupported CKKS transition: {k}: {cell.get("diagnostic", "")}')
        if cell['status'] == 'estimated' and not self.allow_estimated:
            raise UnknownTransition('estimated transition requires explicit opt-in')
        return cell['cost_ticks']

    def validate_instance(self, instance):
        p = instance.parameters
        if any(s[2] != 1 for s in self.states):
            raise ValueError('first C3 solver does not optimize ciphertext degree; use degree1/mul-relin profile')
        if (p['level_max'] > 3 or p['rescale_bits'] != 1 or p['bootstrap_scale'] != 1
                or p['scale_min'] < 1 or p['scale_max'] > 3):
            raise ValueError('instance is outside first C3 profile physical grid')
        if any(n.operation == 'mul_plain' and n.plain_scale != 1 for n in instance.nodes):
            raise ValueError('first C3 CtPt kernel has fixed plaintext scale 45 bits')


def management(profile, incoming, action, *, vertex):
    """Canonical C2 management sequence, priced by each actual state transition."""
    current = state(incoming)
    if vertex and action[0] >= 0:
        out = (action[0], 1, 1)
        if profile.document['context'].get('bootstrap_cost_policy') == 'earth_normalized_full_then_drop_v1':
            components = bootstrap_components(current, out)
            return sum(profile.lookup(op, [src], dst) for op, src, dst in components), out
        return profile.lookup('bootstrap', [current], out), out
    r, d, up = (action[1], 0, action[2]) if vertex else action
    cost = 0
    for _ in range(r):
        out = (current[0] - 1, current[1] - 1, 1)
        cost += profile.lookup('rescale', [current], out)
        current = out
    for op, out in [('modswitch', (current[0] - d, current[1], 1)),
                    ('upscale', (current[0] - d, current[1] + up, 1))]:
        if out != current:
            cost += profile.lookup(op, [current], out)
            current = out
    return cost, current


def bootstrap_components(incoming, output):
    """Exactly the emitted rescale/drop/full-to-L3/drop implementation.

    These are composed costs, not independently measured arbitrary-input BS cells.
    The external IR scorer sees these same primitive calls and prices them once.
    """
    current, output = state(incoming), state(output)
    if current[1] > current[0] or output[1:] != (1, 1) or not 1 <= output[0] <= 3:
        raise UnsupportedTransition('bootstrap cannot be normalized to L1/S1 in this implementation')
    parts = []
    while current[1] > 1:
        target = (current[0]-1, current[1]-1, 1)
        parts.append(('rescale', current, target)); current = target
    if current[0] > 1:
        parts.append(('modswitch', current, (1, 1, 1)))
    parts.append(('bootstrap', (1, 1, 1), (3, 1, 1)))
    if output[0] < 3:
        parts.append(('modswitch', (3, 1, 1), output))
    return parts


def arithmetic(profile, instance, checked, index, i, operations=None):
    node = instance.nodes[i]
    if operations is not None and operations[i] is not None:
        if node.operation != 'identity':
            raise ValueError('extra unary cost requires an identity legality node')
        s = checked['node_raw'][i]
        return profile.lookup(operations[i], [s], s)
    if node.operation in ('source', 'identity'):
        return 0  # Logical input/value alias, no physical kernel.
    inputs = [checked['edge_output'][e] for e in index.incoming[i]]
    return profile.lookup(node.operation, inputs, checked['node_raw'][i])


def factor_costs(profile, instance, schedule, checked, index, operations=None):
    profile.validate_instance(instance)
    if not checked['feasible']:
        raise ValueError('cannot price an infeasible schedule')
    vertices = []
    for i, action in enumerate(schedule['vertices']):
        price, out = management(profile, checked['node_raw'][i], action, vertex=True)
        if list(out[:2]) != checked['node_output'][i]:
            raise RuntimeError('profile vertex management and native state disagree')
        vertices.append(price+arithmetic(profile, instance, checked, index, i, operations))
    edges = []
    for e, (producer, _, _) in enumerate(instance.edges):
        price, out = management(profile, checked['node_output'][producer], schedule['edges'][e], vertex=False)
        if list(out[:2]) != checked['edge_output'][e]:
            raise RuntimeError('profile management and native state disagree')
        edges.append(price)
    total = sum(vertices) + sum(edges)
    if total > 2**53 - 1:
        raise ValueError('profile objective exceeds exact integer range')
    return {'vertices': vertices, 'edges': edges, 'total_ticks': total}
