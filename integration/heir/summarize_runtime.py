#!/usr/bin/env python3
"""Validate backend logs, produce tables, measured costs and matched ILP checks."""
import argparse
import re
import hashlib
import json
from pathlib import Path
import platform
import statistics
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'))
import benchmark_matrices as matrix
import c2_reference as c2
import c0_reference as common


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--hardware',default=platform.platform())
    args=parser.parse_args()
    out=ROOT/'results/completion-2026-10-30/runtime'
    logfile=out.parent/'runtime-test.log'
    rows=[json.loads(line.split('FARKFHE_RESULT ',1)[1]) for line in logfile.read_text().splitlines() if 'FARKFHE_RESULT ' in line]
    if len(rows)!=11 or not any('runtime_test' in line and 'PASSED' in line for line in logfile.read_text().splitlines()):
        raise RuntimeError('incomplete encrypted execution log')
    for row in rows:
        if row.get('max_abs_error',0)>1e-4: raise RuntimeError('CKKS numerical error')
    compilation=json.loads((out/'compilation.json').read_text())
    for row in compilation:
        path=ROOT/f"integration/heir/overlay/tests/Examples/farkfhe/{row['name']}.go"
        row['source_sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    report={'schema':'farkfhe.runtime.v1','backend':'Lattigo v6.1.0','heir_lock':json.loads((ROOT/'integration/heir/lock.json').read_text()),
            'platform':platform.platform(),'hardware':args.hardware,'rows':rows,'compilation':compilation,'reference':[]}
    cases=[]
    for n in (2,4):
        doc=matrix.documents(n,1)[2][1]
        doc['bootstrap_targets']=[];doc['rescale_cost']=1;doc['parameters']['bootstrap_scale_max']=1
        cases.append((f'matmul{n}',doc))
    nodes=[{'op':'source','fresh_level':3,'fresh_scale':1}]
    v=0
    for _ in range(4):
        nodes.append({'op':'mul','operands':[v,v],'bootstrap_eligible':True});v=len(nodes)-1
        nodes.append({'op':'add','operands':[v,v],'bootstrap_eligible':True});v=len(nodes)-1
    nodes.append({'op':'identity','operands':[v]})
    cfg=json.loads((out/'chain_joint.json').read_text());cfg.pop('scale_unit_bits')
    cases.append(('bootstrap-chain4',{**cfg,'schema':'farkfhe.c2.v1','nodes':nodes}))
    engine=c2.Engine(ROOT/'build-release/farkfhe-c2')
    for name,doc in cases:
        instance=c2.Instance.from_dict(doc);ref=c2.solve(instance,engine,time_limit=60)
        result=engine.run(instance,'optimize','chain',1000,8,100000)
        gap=common.optimality_gap(result['cost']['total_cost'] if result['feasible'] else None,ref)
        if not ref['certified_optimal'] or gap['absolute']!=0: raise RuntimeError(f'runtime model not optimal: {name}, {gap}')
        expected=next(x for x in compilation if x['name']==('chain_joint' if name=='bootstrap-chain4' else name+'_joint'))
        assert result['cost']['bootstrap_count']==expected['bootstraps'] and result['cost']['rescale_count']==expected['rescales']
        report['reference'].append({'workload':name,'instance':doc,'reference':ref,'native':result,'gap':gap})
    profile=[x for x in rows if x['workload']=='full-bootstrap-then-drop']
    samples=[y for x in profile for y in x['eval_samples_ms']]
    price=round(statistics.median(samples)*1000)
    metadata={'kind':'profiled','unit':'microsecond','description':'Measured full-bootstrap-then-drop path; a pooled constant price is used across output levels because no partial bootstrap is emitted. Round median milliseconds to integer microseconds.',
              'backend':'Lattigo','backend_version':'6.1.0','hardware':args.hardware,
              'parameters':{'logN':14,'log_default_scale':45,'physical_strategy':'full_bootstrap_then_drop','generated_go_sha256':next(x['source_sha256'] for x in compilation if x['name']=='chain_joint')},'samples':len(samples)}
    generated=(ROOT/'integration/heir/overlay/tests/Examples/farkfhe/chain_joint.go').read_text()
    for field in ('Q','P'):
        metadata['parameters'][field]=[int(x) for x in re.search(field+r': \[\]uint64\{([^}]+)\}',generated)[1].split(',')]
    metadata['parameters']['bootstrap_literal']={'LogN':14,'remaining_fields':'Lattigo v6.1.0 defaults'}
    costs={'schema':'farkfhe.c1.costs.v1','bootstrap_targets':[{'level':i,'cost':price} for i in (1,2,3)],'cost_metadata':metadata}
    (out/'profiled-c1-costs.json').write_text(json.dumps(costs,indent=2)+'\n')
    cfg=json.loads((out/'chain_joint.json').read_text())
    cfg['bootstrap_targets']=[{'level':3,'cost':price}];cfg['rescale_cost']=round(next(x['eval_median_ms'] for x in rows if x['workload']=='rescale')*1000);cfg['cost_metadata']=metadata
    (out/'profiled-c2-config.json').write_text(json.dumps(cfg,indent=2)+'\n')
    lines=['# Encrypted Lattigo execution','', 'Actual code emitted by the C2 pass, with HEIR-generated parameters (logN=14, 45-bit scale). Each matrix entry is a ciphertext holding 8 independent lanes. Baseline is the engine\'s greedy schedule. These are circuit evaluations; setup/encryption/decryption are recorded separately in JSON. Matrix medians: 5 measured runs after 1 warmup. Chain: 3 after 1 warmup.','',
           '| Workload | Baseline ms | Optimized ms | Speedup | Bootstrap before→after | Rescale before→after | Optimized max abs error | ILP gap |',
           '|---|---:|---:|---:|---:|---:|---:|---:|']
    for name,prefix in [('matmul2','matmul2'),('matmul4','matmul4'),('bootstrap-chain4','chain')]:
        base=next(x for x in rows if x['workload']==name and x.get('mode')=='base')
        joint=next(x for x in rows if x['workload']==name and x.get('mode')=='joint')
        a=next(x for x in compilation if x['name']==prefix+'_base');b=next(x for x in compilation if x['name']==prefix+'_joint')
        lines.append(f"| {name} | {base['eval_median_ms']:.2f} | {joint['eval_median_ms']:.2f} | {base['eval_median_ms']/joint['eval_median_ms']:.2f}× | {a['bootstraps']}→{b['bootstraps']} | {a['rescales']}→{b['rescales']} | {joint['max_abs_error']:.2e} | 0 |")
    profile_times = ', '.join(format(x['eval_median_ms'], '.2f') + ' ms' for x in profile)
    lines += ['',f"Full-bootstrap-then-drop targets 1/2/3: {profile_times}. These timings do not establish partial-bootstrap speedups. The measured cost file uses a pooled constant bootstrap price {price} µs; rescale {cfg['rescale_cost']} µs.",'']
    (out/'report.md').write_text('\n'.join(lines))
    (out/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    print('\n'.join(lines))

if __name__=='__main__':main()
