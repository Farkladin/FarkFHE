#!/usr/bin/env python3
"""Sequential stateless/resident fixed-prefix comparison, then 60s pilots."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from compare_orbit_domain import timed_process

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ROOT/'results/c2-resident-2026-11-01')
    parser.add_argument('--calls',type=int,default=12)
    parser.add_argument('--skip-quality',action='store_true')
    args=parser.parse_args();args.output=args.output.resolve();args.output.mkdir(parents=True,exist_ok=True)
    rows=[]
    for name in ['braided24','braided588','braided5882']:
        shared=(ROOT/'results/asymmetric-2026-10-31/shared' if name=='braided24'
                else ROOT/'results/orbit-domain-2026-11-01/scale/shared')
        pair=[]
        for execution in ['stateless','resident']:
            tag=f'{name}.{execution}';output=args.output/f'{tag}.json'
            command=[sys.executable,ROOT/'tools/solve_c2_domains.py',shared/f'{name}.c2.json',
                '--engine',ROOT/'build-release/farkfhe-c2','--seed-policy','rescale-greedy',
                '--execution',execution,'--threads','1','--selection','candidate','--domain-nodes','32',
                '--local-seconds','10','--total-seconds','300','--passes','1000',
                '--max-local-calls',str(args.calls),'--compact-report','--output',output]
            print('START prefix',tag,flush=True)
            measured=timed_process(command,args.output/f'{tag}.log',360)
            if measured['exit_code']!=0:raise RuntimeError(f'failed prefix {tag}: {measured}')
            detail=json.loads(output.read_text())
            row={'name':name,'execution':execution,'command':list(map(str,command)),**measured,
                'initialization_seconds':detail['initialization_seconds'],
                'seed_seconds':detail['seed_seconds'],'local_seconds':detail['wall_seconds'],
                'final_audit_seconds':detail['final_audit_seconds'],
                'initial_cost':detail['initial']['cost']['total_cost'],
                'final_cost':detail['final']['cost']['total_cost'],
                'statistics':detail['statistics'],'execution_statistics':detail['execution'],
                'instance_sha256':detail['instance_sha256'],'engine_sha256':detail['engine_sha256']}
            rows.append(row);pair.append(detail)
            (args.output/'prefix-report.json').write_text(json.dumps({'rows':rows},indent=2)+'\n')
            print('DONE prefix',tag,round(row['local_seconds'],3),row['statistics']['local_calls'],row['final_cost'],flush=True)
        old,new=pair
        for key in ['instance_sha256','engine_sha256','schedule']:assert old[key]==new[key],(name,key)
        signature=lambda d:[(c['domain'],c['before'],c['after'],c['accepted']) for c in d['calls']]
        assert signature(old)==signature(new),name
        assert all(c['certified_local_optimum'] for d in pair for c in d['calls']),name
        assert len(old['calls'])==args.calls,name
    files=['build-release/farkfhe-c2','tools/c2_domains.py','tools/c2_reference.py',
        'tools/solve_c2_domains.py','FarkFHE/Placement/LevelScalePlacement.cpp','tools/c2_engine.cpp']
    (args.output/'provenance.json').write_text(json.dumps({'python':sys.version,
        'solver_threads':1,'fixed_prefix_calls':args.calls,
        'all_prefix_domains_objectives_decisions_and_final_schedules_match':True,
        'file_sha256':{f:hashlib.sha256((ROOT/f).read_bytes()).hexdigest() for f in files},
        'notes':['One sequential observation per input/method, no repeated statistical timing sample.',
            'Stateless reference uses the shared new index/reduction code but retains whole-graph evaluation and copying.',
            'Resident whole-process time includes graph upload and a mandatory final native/cache/independent audit.',
            'Native branch-and-bound CLI remains a separate stateless reference; this campaign optimizes the default local ILP execution path.']},indent=2)+'\n')
    if not args.skip_quality:
        command=[sys.executable,ROOT/'tools/compare_orbit_domain.py',
            '--shared',ROOT/'results/orbit-domain-2026-11-01/scale/shared',
            '--output',args.output/'quality60','--cases','closed588','braided588','braided5882',
            '--seconds','60','--seed-policy','rescale-greedy','--methods','domain32']
        print('START quality',flush=True)
        subprocess.run(list(map(str,command)),check=True)


if __name__=='__main__':main()
