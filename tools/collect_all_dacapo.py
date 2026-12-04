#!/usr/bin/env python3
"""Reparse DaCapo output after the fixed offline container benchmark."""
import json
import os
from pathlib import Path
import re
import subprocess
import time

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'results/all-methods-2026-11-02'


def main():
    out=BASE/'external';rows=[]
    for case in json.loads((BASE/'shared/manifest.json').read_text())['cases']:
        name=case['name'];row={'case':name,'method':'dacapo','budget_seconds':10,
            'timing_scope':'compiler process in pinned Docker VM, excludes container startup; one CPU, network disabled'}
        exitfile=out/f'dacapo-{name}.exit'
        if not exitfile.exists():row['status']='not_run_no_multiinput_bridge';rows.append(row);continue
        code=int(exitfile.read_text());row['exit_code']=code
        log=(out/f'dacapo-{name}.log').read_text();seconds=re.findall(r'FARKFHE_PROCESS_SECONDS ([0-9.]+)',log)
        row['process_seconds']=float(seconds[-1]) if seconds else None
        earth=out/f'dacapo-{name}.mlir';validated=out/f'dacapo-{name}.validated.json'
        if code==0 and earth.exists():
            verification_start=time.perf_counter()
            command=[ROOT/'.venv-baselines/bin/python',ROOT/'integration/baselines/evaluate_earth.py',earth,
                BASE/'shared'/f'{name}.profile.json',validated]
            if case['ideal_arithmetic_supported']:command+=['--source-json',BASE/'shared'/f'{name}.json']
            checked=subprocess.run(list(map(str,command)),capture_output=True,text=True,timeout=300,
                env={**os.environ,'MPLCONFIGDIR':'/tmp/farkfhe-matplotlib'})
            if checked.returncode==0:
                answer=json.loads(validated.read_text())
                normalized=answer['sink_normalization']
                if normalized['feasible']:
                    row.update(status='validated',common_cost=normalized['normalized_management_cost'],validation=answer)
                else:
                    row.update(status='failed_validation',diagnostic='infeasible output normalization')
            else:row.update(status='failed_validation',diagnostic=checked.stderr[-1500:])
            row['verification_seconds']=time.perf_counter()-verification_start
        else:row['status']='time_limit_no_plan' if code==124 else 'compiler_failed'
        rows.append(row)
    (out/'dacapo-report.json').write_text(json.dumps({'rows':rows},indent=2)+'\n')
    print([(r['case'],r['status'],r.get('common_cost')) for r in rows])


if __name__=='__main__':main()
