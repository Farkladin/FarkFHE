#!/usr/bin/env python3
"""Reproducible unrolled dense-matrix workload and matched-objective ILP suite."""
import argparse
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import platform
import statistics
import subprocess
import sys

import c0_reference as c0
import c1_reference as c1
import c2_reference as c2

ROOT = Path(__file__).resolve().parents[1]


def matrix_graph(n, depth):
    nodes = [{"op": "source", "fresh_level": 3, "fresh_scale": 1} for _ in range(2*n*n)]
    a = [[i*n+j for j in range(n)] for i in range(n)]
    b = [[n*n+i*n+j for j in range(n)] for i in range(n)]
    def append(op, operands):
        nodes.append({"op": op, "operands": operands, "bootstrap_eligible": True})
        return len(nodes)-1
    for _ in range(depth):
        out = []
        for i in range(n):
            row = []
            for j in range(n):
                products = [append("mul", [a[i][k], b[k][j]]) for k in range(n)]
                while len(products) > 1:
                    products = [append("add", products[k:k+2]) if k+1 < len(products) else products[k]
                                for k in range(0, len(products), 2)]
                row.append(products[0])
            out.append(row)
        a = out
    nodes += [{"op": "identity", "operands": [v]} for row in a for v in row]
    return nodes


def documents(n, depth):
    nodes = matrix_graph(n, depth)
    level_nodes = [({"fresh_input_level": 2, "predecessors": []} if x["op"] == "source" else
                    {"predecessors": x["operands"], "consume": int(x["op"] == "mul"),
                     "bootstrap_eligible": x.get("bootstrap_eligible", False)}) for x in nodes]
    metadata = {"kind": "synthetic", "unit": "tick", "description":
                "Unrolled dense matrix multiplication; abstract integer costs, not runtime latency or paper benchmark reproduction."}
    targets = [{"level": 1, "cost": 1}, {"level": 2, "cost": 3}, {"level": 3, "cost": 10}]
    return [
        (c0, {"schema": "farkfhe.c0.v1", "parameters": {"reset_level": 3, "bootstrap_input_min": 0}, "nodes": level_nodes}),
        (c1, {"schema": "farkfhe.c1.v1", "parameters": {"bootstrap_input_min": 0},
              "nodes": level_nodes, "bootstrap_targets": targets, "cost_metadata": metadata}),
        (c2, {"schema": "farkfhe.c2.v1", "parameters": {"level_max": 3, "scale_min": 1,
              "scale_max": 3, "rescale_bits": 1, "bootstrap_scale": 1, "sink_scale_min": 1, "sink_scale_max": 1},
              "nodes": nodes, "bootstrap_targets": targets, "cost_metadata": metadata, "rescale_cost": 2})]


def measure(module, instance, engine, mode, args):
    command = ["optimize", mode, min(args.max_evaluations, args.c2_max_evaluations) if module is c2 else args.max_evaluations, 8]
    if module is c2: command += [args.scheduler_work]
    command += [5, 6, 16]
    engine.run(instance, *command)  # warm process/file cache
    trials = [engine.run(instance, *command) for _ in range(args.repeats)]
    last = trials[-1]
    stable = [{k: v for k, v in row.items() if k != "wall_seconds"} for row in trials]
    if any(x != stable[0] for x in stable): raise RuntimeError("nondeterministic optimizer")
    if last["feasible"]:
        placement = last["schedule"] if module is c2 else last["target_levels"] if module is c1 else last["bootstraps"]
        if not engine.evaluate(instance, placement)["feasible"]: raise RuntimeError("invalid native result")
    return {"result": last, "median_ms": 1000*statistics.median(t["wall_seconds"] for t in trials),
            "samples_ms": [1000*t["wall_seconds"] for t in trials]}


def objective(module, result):
    if not result["feasible"]: return None
    return result["cost"]["total_cost"] if module is c2 else result["bootstrap_cost"] if module is c1 else result["bootstrap_count"]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--engine-dir", type=Path, default=ROOT/"build-release")
    p.add_argument("--output", type=Path, default=ROOT/"results/completion-2026-10-30/matrices")
    p.add_argument("--sizes", type=int, nargs="+", default=[2, 3, 4])
    p.add_argument("--depth", type=int, default=5)
    p.add_argument("--time-limit", type=float, default=180)
    p.add_argument("--repeats", type=int, default=5)
    p.add_argument("--max-evaluations", type=int, default=100000)
    p.add_argument("--c2-max-evaluations", type=int, default=1000)
    p.add_argument("--scheduler-work", type=int, default=100000)
    args = p.parse_args(); args.output.mkdir(parents=True, exist_ok=True)
    report = {"schema": "farkfhe.matrices.v1", "configuration": {k: str(v) if isinstance(v,Path) else v for k,v in vars(args).items()},
              "environment": {"platform": platform.platform(), "python": sys.version,
              "compiler": subprocess.check_output(["c++", "--version"], text=True).splitlines()[0]},
              "timing": "Release; native wall includes process startup, input parse and JSON output; 1 warmup and median repeats. ILP time is solver only, excludes model construction and validation.", "rows": []}
    cases = []
    for n in args.sizes:
        for module, doc in documents(n,args.depth):
            cases.append((f"matmul-{n}x{n}-depth{args.depth}", module, doc))
            if module is c2:
                cases.append((f"matmul-{n}x{n}-depth{args.depth}-rescale0", module, {**doc,"rescale_cost":0}))
    for model, file in [(c1,"examples/c1/heir_weighted_gap.json"),(c2,"examples/c2/heir_rescale_upscale_gap.json")]:
        cases.append((Path(file).stem,model,json.loads((ROOT/file).read_text())))
    lines = ["# Matrix performance comparison", "", report["timing"], "", "Costs are synthetic and only comparable within a row. A limit is not an optimum.", "",
             "| Workload | Model | Nodes | Greedy cost | Chain cost | ILP objective / bound | ILP status | Gap | Chain ms | ILP ms |", "|---|---|---:|---:|---:|---|---|---:|---:|---:|"]
    for name,module,doc in cases:
        model_name = doc["schema"].split('.')[1]
        inst = module.Instance.from_dict(doc); engine = module.Engine(args.engine_dir/f"farkfhe-{model_name}")
        greedy = measure(module,inst,engine,"greedy",args)
        full = measure(module,inst,engine,"chain",args)
        kwargs = {"time_limit":args.time_limit}
        if module is c2: kwargs["max_scheduler_work"]=args.scheduler_work
        ref = module.solve(inst,engine,**kwargs)
        value = objective(module,full["result"]); gap=c0.optimality_gap(value,ref)
        row={"workload":name,"model":model_name,"nodes":len(doc["nodes"]),"instance_sha256":inst.digest(),
             "engine_sha256":engine.sha256,"greedy":greedy,"chain":full,"reference":ref,"gap":gap}
        report["rows"].append(row)
        (args.output/f"{name}-{model_name}.json").write_text(json.dumps(doc,indent=2)+"\n")
        gap_text = str(gap['absolute']) if gap['absolute'] is not None else str(gap['absolute_interval'])
        lines.append(f"| {name} | {model_name.upper()} | {len(doc['nodes'])} | {objective(module,greedy['result'])} | {value} | {ref['incumbent_objective']} / {ref['best_bound']} | {ref['status']} | {gap_text} | {full['median_ms']:.2f} | {1000*ref['runtime_seconds']:.2f} |")
        (args.output/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
        (args.output/"report.md").write_text("\n".join(lines)+"\n")
        print(lines[-1],flush=True)

if __name__ == "__main__": main()
