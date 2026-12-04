#!/usr/bin/env python3
"""Add local-call/size statistics to a saved run without rerunning its solver."""
import argparse
import copy
import json
from pathlib import Path

import c2_domains as local
import c2_reference as c2


def summarize(report,instance=None,engine=None):
    report=copy.deepcopy(report)
    if instance is not None:
        if instance.digest()!=report['instance_sha256']:raise ValueError('instance hash mismatch')
        seed=copy.deepcopy(report['initial']['schedule'])
        for step,call in enumerate(report['calls'],1):
            # Reconstruct dimensions only. Output states of a changed incumbent
            # must come from its evaluator, not from the initial solution.
            verified=engine.evaluate(instance,seed)
            if not verified['feasible']:raise ValueError('invalid replay incumbent')
            reduced=local.reduce_domain(instance,seed,verified,call['domain'],
                                        report['configuration']['max_halo'])
            if reduced is not None:
                model=c2.build_model(reduced.instance,sinks=reduced.sinks)
                call['solver'].update(local.reduction_metrics(reduced,model))
            call['step']=step
            for i,old,new in call.get('vertex_changes',[]):
                if seed['vertices'][i]!=old:raise ValueError('vertex replay mismatch')
                seed['vertices'][i]=new
            for e,old,new in call.get('edge_changes',[]):
                if seed['edges'][e]!=old:raise ValueError('edge replay mismatch')
                seed['edges'][e]=new
        if seed!=report['schedule']:raise ValueError('final schedule replay mismatch')
    return local.search_statistics(report)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('report',type=Path);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--engine',type=Path,help='Reconstruct ILP dimensions by replaying saved action changes.')
    args=p.parse_args();report=json.loads(args.report.read_text());instance=engine=None
    if args.engine:
        instance=c2.Instance.from_dict(json.loads(Path(report['configuration']['instance']).read_text()))
        engine=c2.Engine(args.engine)
    result={'schema':'farkfhe.c2.local-metrics.v1','source_report':str(args.report),
            'instance_sha256':report['instance_sha256'],'recorded_wall_seconds':report['wall_seconds'],
            'dimensions_reconstructed':instance is not None,'statistics':summarize(report,instance,engine)}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()
