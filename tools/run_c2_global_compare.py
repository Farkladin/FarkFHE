#!/usr/bin/env python3
"""A one-thread global reference with separately measured model construction."""
import argparse
import json
from pathlib import Path
import time
import c2_reference as c2


def main():
    p=argparse.ArgumentParser();p.add_argument('instance',type=Path)
    p.add_argument('--engine',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--seconds',type=float,default=180);a=p.parse_args()
    instance=c2.Instance.from_dict(json.loads(a.instance.read_text()));engine=c2.Engine(a.engine)
    started=time.perf_counter();model=c2.build_model(instance);build=time.perf_counter()-started
    reference=c2.solve(instance,engine,model=model,time_limit=a.seconds,threads=1,max_scheduler_work=0)
    a.output.write_text(json.dumps({'instance_sha256':instance.digest(),'engine_sha256':engine.sha256,
        'build_seconds':build,'reference':reference})+'\n')


if __name__=='__main__':main()
