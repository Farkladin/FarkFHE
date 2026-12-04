#!/usr/bin/env python3
"""Independent upstream state checking followed by full measured C3 coverage."""
import argparse
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'third_party/orbit'))
from scripts.params.params import Params
from scripts.tdag import build_from_mlir, check_tdag
from c3_profile import Profile
from c3_external_score import score_plan


def main():
    p = argparse.ArgumentParser(); p.add_argument('input', type=Path); p.add_argument('--planner-profile', type=Path, required=True)
    p.add_argument('--profile', type=Path, required=True); p.add_argument('--output', type=Path, required=True)
    a = p.parse_args(); start = time.perf_counter()
    params = Params(str(a.planner_profile), 'Orbit', 'execute', Sw=45, CSw=45)
    dag = build_from_mlir(str(a.input), params); check_tdag(dag)
    plan = [{'id': n, **d, 'operands': list(dag.predecessors(n))} for n, d in dag.nodes(data=True)]
    result = score_plan(Profile.load(a.profile), plan, sorted(dag.outputs))
    result.update(foreign_state_check=True, verification_seconds=time.perf_counter()-start,
                  whole_plan_nodes=len(plan))
    a.output.write_text(json.dumps(result, indent=2)+'\n'); print(result['total_ticks'])


if __name__ == '__main__':
    main()
