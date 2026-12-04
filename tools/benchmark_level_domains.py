#!/usr/bin/env python3
"""Matched C0/C1 chain vs required-level micro-exact candidate benchmark."""
import argparse
import hashlib
import json
from pathlib import Path
import statistics

import c0_reference as c0
import c1_reference as c1
from benchmark_matrices import documents
ROOT=Path(__file__).resolve().parents[1]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,default=ROOT/'results/slack-domains-2026-10-30')
    p.add_argument('--repeats',type=int,default=5)
    p.add_argument('--max-evaluations',type=int,default=100000)
    p.add_argument('--time-limit',type=float,default=180)
    args=p.parse_args()
    if args.repeats<1:p.error('repeats must be positive')
    args.output.mkdir(parents=True,exist_ok=True)
    prior=ROOT/'results/completion-2026-10-30'
    references=json.loads((prior/'consolidated-references.json').read_text()) if (prior/'consolidated-references.json').exists() else []
    old_rows=json.loads((prior/'matrices/report.json').read_text())['rows'] if (prior/'matrices/report.json').exists() else []
    report={'schema':'farkfhe.level-domains.benchmark.v1','configuration':{'max_evaluations':args.max_evaluations,
            'domain_nodes':24,'domain_free_sites':8,'domain_work':4096,'repeats':args.repeats},
            'timing':'Release executable wall includes startup, parse, validation and output; 1 warmup per mode, alternating measured calls. Micro time is inside optimizeLevelDomain only, excluding selector/required updates/full verification.',
            'budget':'One domain solve counts as one outer candidate; DFS work is an extra bounded and reported cost, so equal outer evaluations are not equal compute.', 'rows':[]}
    lines=['# Required-level domain candidates','',report['timing'],'',report['budget'],'',
           '| Matrix | Model | ILP optimum | Chain cost | Domain cost | Chain ms | Domain ms | Mean micro µs | Complete local calls |',
           '|---|---|---:|---:|---:|---:|---:|---:|---|']
    for n in (2,3,4):
        for module,name in [(c0,'c0'),(c1,'c1')]:
            file=prior/f'matrices/matmul-{n}x{n}-depth5-{name}.json'
            doc=json.loads(file.read_text()) if file.exists() else next(d for m,d in documents(n,5) if m is module)
            inst=module.Instance.from_dict(doc);e=module.Engine(ROOT/f'build-release/farkfhe-{name}')
            matching=any(x['instance_sha256']==inst.digest() for x in old_rows)
            reference=next((x['reference'] for x in references if matching and x['model']==name and x['workload']==f'matmul-{n}x{n}-depth5'),None)
            if reference is None:reference=module.solve(inst,e,time_limit=args.time_limit)
            (args.output/f'matmul-{n}-{name}.json').write_text(json.dumps(doc,indent=2)+'\n')
            samples={mode:[] for mode in ('chain','domain')}
            def run(mode):
                result=e.run(inst,'optimize',mode,args.max_evaluations,8)
                field='bootstraps' if module is c0 else 'target_levels'
                if not result['feasible'] or not e.evaluate(inst,result[field])['feasible']:raise RuntimeError('invalid placement')
                return result
            for mode in samples:run(mode)
            for repeat in range(args.repeats):
                for mode in (('chain','domain') if repeat%2==0 else ('domain','chain')):samples[mode].append(run(mode))
            def cost(r):return r['bootstrap_count'] if module is c0 else r['bootstrap_cost']
            for mode,trials in samples.items():
                if any(cost(r)!=cost(trials[0]) for r in trials):raise RuntimeError('nondeterministic objective')
            chain=samples['chain'][-1];domain=samples['domain'][-1]
            a=1000*statistics.median(r['wall_seconds'] for r in samples['chain']);b=1000*statistics.median(r['wall_seconds'] for r in samples['domain'])
            micro=statistics.median(r['stats']['domain']['nanoseconds']/max(1,r['stats']['domain']['calls'])/1000 for r in samples['domain'])
            d=domain['stats']['domain'];gap=c0.optimality_gap(cost(domain),reference)
            row={'n':n,'model':name,'instance_sha256':inst.digest(),'engine_sha256':e.sha256,'chain':chain,'domain':domain,
                 'chain_median_ms':a,'domain_median_ms':b,'micro_mean_us':micro,'samples':samples,'reference':reference,'gap':gap}
            reftext=str(reference['incumbent_objective']) if reference['certified_optimal'] else f"{reference['incumbent_objective']} ({reference['status']}, LB={reference['best_bound']})"
            report['rows'].append(row);lines.append(f"| {n}×{n} | {name.upper()} | {reftext} | {cost(chain)} | {cost(domain)} | {a:.2f} | {b:.2f} | {micro:.2f} | {d['completed']}/{d['calls']} |")
            (args.output/'benchmark.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n');(args.output/'benchmark.md').write_text('\n'.join(lines)+'\n');print(lines[-1],flush=True)

if __name__=='__main__':main()
