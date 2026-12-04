#!/usr/bin/env python3
"""Timed legacy native optimizer, retaining an explicit initial checkpoint."""
import argparse
import json
from pathlib import Path
import subprocess
import time
import c2_reference as c2


def main():
    entered=time.monotonic();p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('instance',type=Path);p.add_argument('--engine',type=Path,required=True)
    p.add_argument('--seed',type=Path,required=True);p.add_argument('--mode',choices=['greedy','rescale','joint','chain'],required=True)
    p.add_argument('--fresh',action='store_true');p.add_argument('--output',type=Path,required=True)
    args=p.parse_args();instance=c2.Instance.from_dict(json.loads(args.instance.read_text()));engine=c2.Engine(args.engine)
    seed=json.loads(args.seed.read_text());checked=engine.evaluate(instance,seed)
    if not checked['feasible']:raise ValueError('invalid shared seed')
    # No internal wall deadline or progress callback exists in this optimizer.
    # The parent kills its process group at the common deadline. Never report
    # this initial checkpoint as an optimizer-produced incumbent on timeout.
    checkpoint={'status':'initial_checkpoint_only','initial_cost':checked['cost'],
        'initialization_seconds':time.monotonic()-entered,'instance_sha256':instance.digest(),
        'engine_sha256':engine.sha256,'optimizer_returned':False}
    args.output.write_text(json.dumps(checkpoint)+'\n')
    arguments=['optimize',args.mode,1000000 if args.mode!='greedy' else 0,8,5000000,5,6,16]
    if not args.fresh:arguments.append('seed')
    started=time.perf_counter()
    result=subprocess.run([engine.path,*map(str,arguments)],
        input=instance.transport()+('' if args.fresh else c2.schedule_transport(instance,seed)),
        text=True,capture_output=True)
    if result.returncode:raise RuntimeError(result.stderr)
    answer=json.loads(result.stdout)
    checkpoint.update(status=answer['status'],optimizer_returned=True,
        optimizer_seconds=time.perf_counter()-started,result=answer)
    if answer['feasible']:checkpoint['schedule']=answer['schedule']
    args.output.write_text(json.dumps(checkpoint)+'\n')


if __name__=='__main__':main()
