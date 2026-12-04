#!/usr/bin/env python3
"""Differentially audit C2 domain emission on the existing saved input suite."""
import argparse
import json
from pathlib import Path
import re
import sys
from run_tests import run,canonicalize
from run_c2_tests import audit
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'))
import c2_reference as c2


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--driver',type=Path,default=ROOT/'third_party/heir/bazel-bin/tools/heir-opt')
    p.add_argument('--engine',type=Path,default=ROOT/'build-release/farkfhe-c2')
    p.add_argument('--output',type=Path,default=ROOT/'results/c2-domains-2026-10-31/adapter')
    args=p.parse_args();args.output.mkdir(parents=True,exist_ok=True);engine=c2.Engine(args.engine)
    cases=json.loads((ROOT/'results/m4-c2/adapter-report.json').read_text())['cases'];rows=[]
    for row in cases:
        name=row['name'];base=ROOT/'results/m4-c2'
        doc=json.loads((base/f'{name}.instance.json').read_text());source=(base/f'{name}.input.mlir').read_text()
        config=json.loads((base/f'{name}.config.json').read_text());configfile=args.output/f'{name}.json';configfile.write_text(json.dumps(config))
        instance=c2.Instance.from_dict(doc);first=next(n for n in doc['nodes'] if n['op']=='source')
        flags=f'model=c2 input-level={first["fresh_level"]} input-scale={first["fresh_scale"]} joint-config={configfile} domain-search=true max-evaluations=100'
        emitted=run([args.driver,'--verify-each','--lk-bootstrap-placement='+flags],input=source)
        native=engine.run(instance,'optimize','domain',100,8,100000)
        if native['feasible']:
            yielded=re.search(r'secret.yield ([^\n]+)',source)[1].split(':',1)[0]
            count=len(re.findall(r'%\w+',yielded));original=len(doc['nodes'])-count
            schedule,raw,outputs,edges=audit(emitted.stdout,doc,original)
            assert schedule==native['schedule'] and raw==native['node_raw'] and outputs==native['node_output'] and edges==native['edge_output'],name
            canonicalize(args.driver,emitted.stdout)
        else:
            assert native['status']=='seed_not_found' and 'seed_not_found' in emitted.stderr,name
            assert emitted.stdout==run([args.driver],input=source).stdout,name
        (args.output/f'{name}.mlir').write_text(emitted.stdout)
        rows.append({'name':name,'native':native});print('PASS',name,native['status'],native['cost'],flush=True)
    (args.output/'report.json').write_text(json.dumps(rows,indent=2)+'\n')

if __name__=='__main__':main()
