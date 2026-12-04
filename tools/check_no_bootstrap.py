#!/usr/bin/env python3
"""Check a conservative no-bootstrap schedule at a declared level budget.

This is a feasibility certificate, not an optimization or a backend experiment.
It keeps the exact imported graph/polynomial, uses one base-scale output after
each multiplication and aligns ciphertext levels at uses by modswitching.
"""
import argparse
import hashlib
import json
from pathlib import Path

import c2_reference as c2
from import_heir_workloads import canonical_graph, instances


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('dag',type=Path);p.add_argument('--engine',type=Path,required=True)
    p.add_argument('--level',type=int,default=30);p.add_argument('--output',type=Path,required=True)
    args=p.parse_args();raw=args.dag.read_bytes();nodes=canonical_graph(json.loads(raw))
    instance=c2.Instance.from_dict(instances(nodes,args.level)['c2']);levels=[];vertices=[];edges=[]
    underflow=False
    for node in instance.nodes:
        if node.operation=='source':level=args.level;rescales=0
        else:
            level=min(levels[i] for i in node.operands)
            for producer in node.operands:edges.append([0,levels[producer]-level,0])
            rescales=1 if node.operation=='mul' else node.plain_scale if node.operation=='mul_plain' else 0
            level-=rescales
        if level<1:underflow=True;break
        levels.append(level);vertices.append([-1,rescales,0])
    report={'schema':'farkfhe.no-bootstrap-certificate.v1','dag_sha256':hashlib.sha256(raw).hexdigest(),
            'level_budget':args.level,'instance':instance.as_dict(),
            'contract':'Rescale each multiplication back to scale 1; public multiplier scale is fixed by the imported DAG. No polynomial/shape/packing change.',
            'status':'builder_underflow' if underflow else 'not_checked',
            'certification':'A failed builder is not proof of model infeasibility. A feasible schedule is an upper bound, not a minimum-cost claim.'}
    if not underflow:
        engine=c2.Engine(args.engine);schedule={'vertices':vertices,'edges':edges}
        checked=engine.evaluate(instance,schedule)
        report.update(status='feasible' if checked['feasible'] else 'builder_invalid',
                      engine_sha256=engine.sha256,schedule=schedule,validation=checked)
        if checked['feasible'] and checked['cost']['bootstrap_count']!=0:raise RuntimeError('certificate contains a bootstrap')
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2)+'\n')
    print(args.dag.name,report['status'],report.get('validation',{}).get('cost'))


if __name__=='__main__':main()
