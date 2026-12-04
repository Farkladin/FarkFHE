#!/usr/bin/env python3
"""Validated full/restricted C3 reference under one empirical platform profile."""
import argparse
import json
from pathlib import Path
import c2_reference as c2
import c3_reference as c3
from c3_profile import Profile


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('instance', type=Path)
    p.add_argument('--profile', type=Path, required=True)
    p.add_argument('--engine', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--seconds', type=float, default=180)
    p.add_argument('--threads', type=int, default=1)
    p.add_argument('--fixed-domain', type=int, nargs='+')
    p.add_argument('--initial-schedule', type=Path)
    p.add_argument('--operations', type=Path)
    a = p.parse_args()
    if (a.fixed_domain is None) != (a.initial_schedule is None):
        p.error('fixed-domain and initial-schedule must be supplied together')
    inst = c2.Instance.from_dict(json.loads(a.instance.read_text()))
    profile = Profile.load(a.profile)
    seed = json.loads(a.initial_schedule.read_text()) if a.initial_schedule else None
    if seed is not None:
        seed = seed.get('schedule', seed)
    result = c3.solve(inst, c2.Engine(a.engine), profile, domain=a.fixed_domain,
                      seed=seed, time_limit=a.seconds, threads=a.threads,
                      operations=json.loads(a.operations.read_text()) if a.operations else None)
    result['instance_sha256'] = inst.digest()
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(result, indent=2, allow_nan=False)+'\n')
    print(result['status'], result['incumbent_objective'], 'ticks', result['runtime_seconds'], 'solver seconds')


if __name__ == '__main__':
    main()
