#!/usr/bin/env python3
"""Lower pinned real HEIR programs and export packed pre-management DAGs.

Public weights stay public. C2 plaintext log-scales and all cost/level parameters
are explicit experiment contracts, not measurements of the upstream backend.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time

import c0_reference as c0
import c1_reference as c1
import c2_reference as c2

ROOT = Path(__file__).resolve().parents[1]
PREPROCESS = ['--inline-activations', '--activation-canonicalizations', '--linalg-canonicalizations',
              '--linalg-fuse-linear-ops', '--drop-unit-dims', '--fold-constant-tensors',
              '--canonicalize', '--symbol-dce', '--sccp', '--cse', '--linalg-canonicalizations',
              '--reduction-canonicalizations', '--softmax-canonicalizations']
CASES = {
    'conv1d': ('common/conv1d_ncw.mlir', 'conv1d_ncw', False),
    'conv2d': ('common/conv2d_nchw_padded.mlir', 'conv2d_nchw_padded', False),
    'sigmoid': ('common/sigmoid.mlir', 'sigmoid', False),
    'relu': ('common/relu_composite.mlir', 'relu_composite', True),
    'mnist': ('common/mnist/mnist.mlir', 'mnist', False),
    'lola': ('common/lola.mlir', 'lola', False),
    'lenet': ('common/lenet/lenet.mlir', 'lenet', False),
    'batchnorm': ('common/batchnorm1d.mlir', 'batchnorm1d', False),
    'softmax': ('lattigo/ckks/softmax/softmax.mlir', 'softmax', False),
}


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def canonical_graph(document):
    if document.get('schema') != 'farkfhe.arithmetic-dag.v1': raise ValueError('unsupported arithmetic DAG schema')
    nodes = document['nodes']; outputs = document['outputs']
    if not outputs: raise ValueError('empty exported outputs')
    for i,node in enumerate(nodes):
        if node['op'] not in c2.OPERATIONS: raise ValueError('unsupported exported operation')
        if any(type(p) is not int or not 0<=p<i for p in node['operands']): raise ValueError('exported graph is not SSA topological order')
    if any(type(i) is not int or not 0<=i<len(nodes) for i in outputs): raise ValueError('invalid exported output')
    live=set();pending=list(outputs)
    while pending:
        i=pending.pop()
        if i in live:continue
        live.add(i);pending.extend(nodes[i]['operands'])
    mapping={old:new for new,old in enumerate(sorted(live))}
    result=[{**nodes[i],'operands':[mapping[p] for p in nodes[i]['operands']]} for i in sorted(live)]
    # Observable outputs, not graph cuts, carry the final sink contract.
    for old in outputs:
        result.append({'op':'identity','operands':[mapping[old]],'origin_op':'observable_output'})
    return result


def graph_statistics(nodes):
    users=[[] for _ in nodes];depth=[];mul_depth=[]
    for i,n in enumerate(nodes):
        for p in n['operands']:users[p].append(i)
        depth.append(1+max((depth[p] for p in n['operands']),default=-1))
        consumes=n['op']=='mul' or n['op']=='mul_plain' and n['plain_scale']>0
        mul_depth.append(int(consumes)+max((mul_depth[p] for p in n['operands']),default=0))
    last=[max(u) if u else len(nodes) for u in users];frontier=set();peak=0
    for i in range(len(nodes)):
        frontier.add(i);peak=max(peak,len(frontier))
        for p in nodes[i]['operands']:
            if last[p]==i:frontier.discard(p)
    return {'nodes':len(nodes),'use_edges':sum(len(u) for u in users),
            'operations':dict(Counter(n['op'] for n in nodes)),
            'source_operations':dict(Counter(n['origin_op'] for n in nodes)),
            'path_depth':max(depth,default=0),'multiplication_depth':max(mul_depth,default=0),
            'max_use_fanout':max(map(len,users),default=0),
            'join_nodes':sum(len(set(n['operands']))>1 for n in nodes),
            'topological_live_frontier_peak':peak}


def instances(nodes,level=3):
    if type(level) is not int or level<3:raise ValueError('level_max must be at least 3')
    metadata={'kind':'synthetic','unit':'tick','description':'Declared level/scale experiment on a real packed HEIR DAG; target costs 1000/1200/1500, rescale 1, fixed public multiplier scale. Not profiled backend latency; bootstrap is more expensive than an ordinary rescale.'}
    plain_nodes=[];level_nodes=[]
    for n in nodes:
        source=n['op']=='source';eligible=not source and n['origin_op']!='observable_output'
        raw={'op':n['op'],'operands':n['operands'],'bootstrap_eligible':eligible}
        base={'predecessors':n['operands'],'bootstrap_eligible':eligible,
              'consume':int(n['op']=='mul' or n['op']=='mul_plain' and n['plain_scale']>0)}
        if n['op']=='mul_plain':raw['plain_scale']=n['plain_scale']
        if source:raw.update(fresh_level=level,fresh_scale=1);base['fresh_input_level']=level
        plain_nodes.append(raw);level_nodes.append(base)
    targets=[{'level':1,'cost':1000},{'level':(level+1)//2,'cost':1200},{'level':level,'cost':1500}]
    c2doc={'schema':c2.SCHEMA,'parameters':{'level_max':level,'scale_min':1,'scale_max':3,'rescale_bits':1,
        'bootstrap_scale':1,'bootstrap_input_min':1,'sink_level_min':1,'sink_scale_min':1,'sink_scale_max':1},
        'nodes':plain_nodes,'bootstrap_targets':targets,'rescale_cost':1,'cost_metadata':metadata}
    c1doc={'schema':c1.SCHEMA,'parameters':{'bootstrap_input_min':1,'sink_output_min':1},
           'nodes':level_nodes,'bootstrap_targets':targets,'cost_metadata':metadata}
    c0doc={'schema':c0.SCHEMA,'parameters':{'reset_level':level,'bootstrap_input_min':1,'sink_output_min':1},'nodes':level_nodes}
    # Parsing each exported model is part of import validation.
    c0.Instance.from_dict(c0doc);c1.Instance.from_dict(c1doc);c2.Instance.from_dict(c2doc)
    return {'c0':c0doc,'c1':c1doc,'c2':c2doc}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--driver',type=Path,default=ROOT/'third_party/heir/bazel-bin/tools/heir-opt')
    p.add_argument('--cases',nargs='+',choices=CASES,default=['conv1d','conv2d','sigmoid','relu','mnist','lola','batchnorm'])
    p.add_argument('--output',type=Path,default=ROOT/'results/nonmatrix-2026-10-31')
    p.add_argument('--slots',type=int,default=4096);p.add_argument('--timeout',type=float,default=120)
    p.add_argument('--plain-scale',type=int,choices=[0,1],default=1)
    p.add_argument('--level-max',type=int,default=3,help='Declared research level budget; does not change the original activation polynomial.')
    args=p.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    rows=[];revision=subprocess.check_output(['git','-C',str(ROOT/'third_party/heir'),'rev-parse','HEAD'],text=True).strip()
    for name in args.cases:
        relative,function,composite=CASES[name];source=ROOT/'third_party/heir/tests/Examples'/relative
        dag=args.output/f'{name}.dag.json';lowered=args.output/f'{name}.secret.mlir'
        dag.unlink(missing_ok=True);lowered.unlink(missing_ok=True)
        arguments=[str(args.driver.resolve()),str(source),'--annotate-module=backend=lattigo scheme=ckks',
                   '--apply-config-override=config=hasKernelChebyshev=0,hasKernelLinearTransform=0',*PREPROCESS]
        if name=='softmax':arguments.append('--softmax-to-cgf-softmax')
        arguments+=['--mlir-to-secret-arithmetic='+f'min-slot-count={args.slots} unroll-fhe-kernel-loops=true use-composite-relu={str(composite).lower()}',
                    '--farkfhe-export-dag='+f'function={function} plain-scale={args.plain_scale} output={dag.resolve()}', '-o',str(lowered)]
        start=time.perf_counter();row={'name':name,'source':str(source.relative_to(ROOT)),'source_sha256':sha(source),
            'upstream_revision':revision,'driver_sha256':sha(args.driver),'command':arguments,'status':'unresolved'}
        try:
            result=subprocess.run(arguments,capture_output=True,text=True,timeout=args.timeout)
            (args.output/f'{name}.lower.log').write_text(result.stderr)
            if result.returncode or re.search(r'\b(?:error|fatal):',result.stderr):
                row.update(status='lowering_failed',diagnostic=result.stderr[:2400])
            else:
                nodes=canonical_graph(json.loads(dag.read_text()));models=instances(nodes,args.level_max)
                for model,document in models.items():
                    (args.output/f'{name}.{model}.json').write_text(json.dumps(document,indent=2)+'\n')
                row.update(status='imported',graph=graph_statistics(nodes),exported_dag_sha256=sha(dag),
                           lowered_sha256=sha(lowered),plain_scale=args.plain_scale,level_max=args.level_max,slots=args.slots)
        except subprocess.TimeoutExpired as error:
            diagnostic=error.stderr or b''
            if isinstance(diagnostic,bytes):diagnostic=diagnostic.decode(errors='replace')
            (args.output/f'{name}.lower.log').write_text(diagnostic)
            row.update(status='lowering_timeout',diagnostic=f'Lowering exceeded {args.timeout} seconds; subprocess terminated.')
        except (ValueError,RuntimeError,OSError) as error:row.update(status='import_failed',diagnostic=str(error))
        row['import_seconds']=time.perf_counter()-start;rows.append(row)
        (args.output/'imports.json').write_text(json.dumps({'schema':'farkfhe.nonmatrix-import.v1','rows':rows,
            'scope':'Real packed source DAGs, declared abstract model parameters, no optimized encrypted-runtime claim.'},indent=2)+'\n')
        print(name,row['status'],row.get('graph',{}).get('nodes'),round(row['import_seconds'],2),flush=True)


if __name__=='__main__':main()
