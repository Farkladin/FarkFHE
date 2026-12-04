"""Rescore complete, state-checked Earth plans with one physical C3 table."""
from c3_profile import state, management, UnknownTransition


def score_plan(profile, plan, outputs, *, scale_bits=45, normalize_sinks=True):
    nodes = {n['id']: n for n in plan}; costs = {}; counts = {}
    def st(n):
        bits = n['scale']
        if type(bits) is not int or bits % scale_bits:
            raise UnknownTransition(f'off-grid scale {bits}; no measured-cell substitution')
        return state((int(n['level']), bits//scale_bits, 1))
    for n in plan:
        op = n['op']; price = 0; weight = int(n.get('weight', 1))
        preds = [nodes[p] for p in n['operands']]
        ct = [p for p in preds if p['op'] != 'constant']
        descr = n.get('op_descr', {})
        if op in ('input', 'constant'):
            continue
        out = st(n)
        if op == 'add':
            single, double = descr.get('single', int(any(p['op'] == 'constant' for p in preds))), descr.get('double', int(all(p['op'] != 'constant' for p in preds)))
            if single:
                price += single*profile.lookup('add_plain', [out], out)
            if double:
                price += double*profile.lookup('add', [out, out], out)
        elif op == 'mul':
            if len(ct) == 1 and descr.get('double', 0) == 0:
                price = profile.lookup('mul_plain', [st(ct[0])], out)
            else:
                ins = [st(p) for p in ct]
                if len(ins) == 1:
                    ins *= 2
                price = profile.lookup('mul', ins, out)
        elif op == 'rotate':
            price = profile.lookup('rotate_'+str(descr['offset']), [st(ct[0])], out)
        elif op == 'bootstrap':
            price, actual = management(profile, st(ct[0]), (out[0], 0, 0), vertex=True)
            if actual != out:
                raise ValueError('bootstrap output scale/degree mismatch')
        elif op in ('negate', 'rescale', 'modswitch', 'upscale'):
            price = profile.lookup(op, [st(ct[0])], out)
        else:
            raise ValueError('unpriced external operation: '+op)
        costs[op] = costs.get(op, 0)+weight*price
        counts[op] = counts.get(op, 0)+weight
    extra = 0
    if normalize_sinks:
        for i in outputs:
            s = st(nodes[i])
            weight = nodes[i].get('weight', 1)
            while s[1] > 1:
                out = (s[0]-1, s[1]-1, 1)
                extra += weight * profile.lookup('rescale', [s], out); s = out
    return {'total_ticks': sum(costs.values())+extra, 'by_operation_ticks': costs,
            'operation_counts': counts, 'sink_normalization_ticks': extra,
            'predicted_seconds': (sum(costs.values())+extra)*profile.tick_ns/1e9,
            'profile_sha256': profile.sha256, 'status': 'complete_measured_coverage'}
