#!/usr/bin/env python3
"""Generate reproducible encrypted runtime fixtures through the actual C2 pass.

Scale coordinates are units of 45 log2 bits; the explicit grid is a restriction
of the integer-log-scale model. Backend timing is measured separately in Go.
"""
import json
import argparse
from pathlib import Path
import re
import sys

from run_tests import run
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT/'results/completion-2026-10-30/runtime'
OVERLAY = ROOT/'integration/heir/overlay/tests/Examples/farkfhe'
OPT = ROOT/'third_party/heir/bazel-bin/tools/heir-opt'
TRANSLATE = ROOT/'third_party/heir/bazel-bin/tools/heir-translate'
TYPE = 'tensor<8xf32>'
SECRET = f'!secret.secret<{TYPE}>'


def source(name,n=None,chain=False):
    count = 1 if chain or name == 'negate' else 2*n*n
    args = ', '.join(f'%arg{i}: {SECRET}' for i in range(count))
    inner = ', '.join(f'%x{i}: {TYPE}' for i in range(count))
    ops=[]
    def op(kind,a,b):
        v=f'%v{len(ops)}';ops.append(f'    {v} = arith.{kind} {a}, {b} : {TYPE}');return v
    if name == 'negate':
        ops.append(f'    %neg = arith.negf %x0 : {TYPE}'); outputs=['%neg']
    elif chain:
        v='%x0'
        for _ in range(4):
            v=op('mulf',v,v)
            v=op('addf',v,v)
        outputs=[v]
    else:
        outputs=[]
        for i in range(n):
            for j in range(n):
                terms=[op('mulf',f'%x{i*n+k}',f'%x{n*n+k*n+j}') for k in range(n)]
                while len(terms)>1:
                    terms=[op('addf',terms[k],terms[k+1]) if k+1<len(terms) else terms[k] for k in range(0,len(terms),2)]
                outputs.append(terms[0])
    types=', '.join(SECRET for _ in outputs)
    rawtypes=', '.join(TYPE for _ in outputs)
    results=', '.join(f'%r{i}' for i in range(len(outputs)))
    result_type=types if len(outputs)==1 else '('+types+')'
    return f'''module {{
  func.func @{name}({args}) -> {result_type} {{
    {results} = secret.generic({args}) {{
    ^body({inner}):
{chr(10).join(ops)}
      secret.yield {', '.join(outputs)} : {rawtypes}
    }} -> ({types})
    return {results} : {types}
  }}
}}\n'''


def main():
    global OUT
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=OUT)
    parser.add_argument('--domain-search',action='store_true')
    args=parser.parse_args();OUT=args.output.resolve()
    OUT.mkdir(parents=True,exist_ok=True);OVERLAY.mkdir(parents=True,exist_ok=True)
    fixtures=[]
    for n in (2,4):
        for mode,budget in [('base',0),('joint',1000)]:
            fixtures.append((f'matmul{n}_{mode}',n,False,budget))
    fixtures += [('chain_base',None,True,0),('chain_joint',None,True,1000),('negate',None,False,1000)]
    report=[]
    for name,n,chain,budget in fixtures:
        config={'schema':'farkfhe.c2.config.v1','scale_unit_bits':45,
                'parameters':{'level_max':3,'scale_min':1,'scale_max':3,'rescale_bits':1,
                              'bootstrap_scale':1,'sink_scale_min':1,'sink_scale_max':1,'bootstrap_scale_max':1},
                'bootstrap_targets':[{'level':3,'cost':1000}] if chain else [],'rescale_cost':1,
                'cost_metadata':{'kind':'synthetic','unit':'tick','description':'Runtime verification: bootstrap-heavy greedy vs joint schedule; costs are not measured latency.'}}
        configfile=OUT/f'{name}.json';configfile.write_text(json.dumps(config,indent=2)+'\n')
        src=source(name,n,chain);(OUT/f'{name}.input.mlir').write_text(src)
        flags=f'model=c2 input-level=3 input-scale=1 joint-config={configfile} max-evaluations={budget} ejection-chains=true'
        if args.domain_search:flags+=' domain-search=true'
        managed=run([OPT,'--verify-each','--lk-bootstrap-placement='+flags],input=src)
        if 'farkfhe.model = "c2"' not in managed.stdout: raise RuntimeError(managed.stderr)
        (OUT/f'{name}.managed.mlir').write_text(managed.stdout)
        pipeline=('builtin.module(annotate-module{backend=lattigo scheme=ckks},'
                  'generate-param-ckks{first-mod-bits=55 scaling-mod-bits=45 min-slot-count=1024},'
                  'validate-scale,secret-distribute-generic,secret-to-ckks{min-slot-count=1024},scheme-to-lattigo)')
        lowered=run([OPT,'--verify-each','--pass-pipeline='+pipeline],input=managed.stdout)
        (OUT/f'{name}.lattigo.mlir').write_text(lowered.stdout)
        code=run([TRANSLATE,'--emit-lattigo','--package-name=runtime'],input=lowered.stdout).stdout
        (OVERLAY/f'{name}.go').write_text(code)
        row={'name':name,'matrix_n':n,'budget':budget,
             'domain_search':args.domain_search,
             'bootstraps':int(re.search(r'farkfhe.bootstraps = (\d+)',managed.stdout)[1]),
             'rescales':int(re.search(r'farkfhe.rescales = (\d+)',managed.stdout)[1]),
             'code_bootstraps':code.count('.Bootstrap('), 'code_rescales':code.count('.Rescale('),
             'compiler_pipeline':pipeline}
        assert row['bootstraps']==row['code_bootstraps'] and row['rescales']==row['code_rescales'],row
        report.append(row);print(row,flush=True)
    (OUT/'compilation.json').write_text(json.dumps(report,indent=2)+'\n')

if __name__=='__main__': main()
