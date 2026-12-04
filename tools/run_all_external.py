#!/usr/bin/env python3
"""Sequential Orbit+HiGHS baselines after the local-search timing campaign."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from compare_orbit_domain import clear_orbit_outputs, timed_process

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'results/all-methods-2026-11-02'


def main():
    p=argparse.ArgumentParser();p.add_argument('--wait',action='store_true');p.add_argument('--seconds',type=float,default=10)
    a=p.parse_args()
    if a.wait:
        end=time.monotonic()+3600
        while not (BASE/'provenance.json').exists():
            if time.monotonic()>end:raise RuntimeError('local campaign did not finish')
            time.sleep(2)
    manifest=json.loads((BASE/'shared/manifest.json').read_text())['cases']
    out=BASE/'external';out.mkdir(exist_ok=True);rows=[]
    for case in manifest:
        if not case['external_graph_available']:
            rows.append({'case':case['name'],'method':'orbit-highs','status':'not_run_no_multiinput_bridge'});continue
        name=case['name'];output=out/f'orbit-{name}.json';earth=out/f'orbit-{name}.mlir'
        clear_orbit_outputs(output, earth)
        command=[ROOT/'.venv-baselines/bin/python',ROOT/'integration/baselines/run_orbit.py',
            BASE/'shared'/f'{name}.mlir',earth,BASE/'shared'/f'{name}.profile.json',output,
            '--solver','highs','--threads','1','--ilp-seconds',str(a.seconds),
            '--deadline',str(time.monotonic()+a.seconds)]
        print('START Orbit',name,flush=True)
        row={'case':name,'method':'orbit-highs','budget_seconds':a.seconds,'command':list(map(str,command))}
        row.update(timed_process(command,out/f'orbit-{name}.log',a.seconds+30))
        answer=json.loads(output.read_text()) if output.exists() else None
        if answer:
            row.update(structure=answer.get('structure'),optimizer_seconds=answer.get('optimizer_seconds'),
                emission=answer.get('emission'),solver_records=answer.get('solver_records',[]))
        else:
            checkpoint=output.with_suffix('.solves.json')
            if checkpoint.exists():row['solver_records']=json.loads(checkpoint.read_text())['solver_records']
        if answer and answer.get('status')=='completed' and earth.exists():
            verification_start=time.perf_counter();validated=out/f'orbit-{name}.validated.json'
            command2=[ROOT/'.venv-baselines/bin/python',ROOT/'integration/baselines/evaluate_earth.py',earth,
                BASE/'shared'/f'{name}.profile.json',validated]
            if case['ideal_arithmetic_supported']:command2+=['--source-json',BASE/'shared'/f'{name}.json']
            result=subprocess.run(list(map(str,command2)),capture_output=True,text=True,timeout=300,
                env={**os.environ,'MPLCONFIGDIR':'/tmp/farkfhe-matplotlib'})
            normalized=answer.get('sink_scale40_normalization',{})
            if result.returncode==0 and normalized.get('feasible'):
                row.update(status='validated',common_cost=normalized['normalized_management_cost'],
                    foreign_validation=json.loads(validated.read_text()))
            else:row.update(status='no_verified_result',diagnostic=result.stderr[-1500:])
            row['verification_seconds']=time.perf_counter()-verification_start
        else:row['status']='no_emitted_whole_plan'
        rows.append(row);(out/'orbit-report.json').write_text(json.dumps({'rows':rows},indent=2)+'\n')
        print('DONE Orbit',name,row['status'],row.get('common_cost'),flush=True)
    (out/'orbit-report.json').write_text(json.dumps({'rows':rows},indent=2)+'\n')
    print('ORBIT COMPLETED',flush=True)


if __name__=='__main__':main()
