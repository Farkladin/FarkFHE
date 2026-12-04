#!/usr/bin/env python3
"""Compare the joint C2 ILP with independent C++ management heuristics."""

import argparse
from dataclasses import replace
import json
from pathlib import Path

try:
    from c2_reference import Instance, Engine, build_model, benchmark
except ModuleNotFoundError as error:
    raise SystemExit(f"C2 reference requires requirements-ilp.txt: {error}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("instance", type=Path)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--time-limit", type=float, default=180.0)
    parser.add_argument("--node-limit", type=int)
    parser.add_argument("--max-evaluations", type=int, default=1000)
    parser.add_argument("--max-neutral-moves", type=int, default=8)
    parser.add_argument("--max-scheduler-work", type=int, default=100000)
    parser.add_argument("--chain-depth", type=int, default=5)
    parser.add_argument("--chain-beam-width", type=int, default=6)
    parser.add_argument("--chain-candidates", type=int, default=16)
    parser.add_argument("--domain-nodes", type=int, default=12)
    parser.add_argument("--domain-work", type=int, default=100000)
    parser.add_argument("--domain-halo", type=int, default=512)
    parser.add_argument("--initial-schedule", type=Path)
    parser.add_argument("--ignore-rescale-cost", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--export-model", type=Path)
    args = parser.parse_args()
    try:
        instance = Instance.from_dict(json.loads(args.instance.read_text()))
        if args.ignore_rescale_cost:
            instance = replace(instance, rescale_cost=0)
        model = build_model(instance)
        report = benchmark(instance, Engine(args.engine), time_limit=args.time_limit, node_limit=args.node_limit,
            max_evaluations=args.max_evaluations, max_neutral_moves=args.max_neutral_moves,
            max_scheduler_work=args.max_scheduler_work, model=model,
            chain_depth=args.chain_depth, chain_beam_width=args.chain_beam_width,
            chain_candidates=args.chain_candidates,
            domain_nodes=args.domain_nodes, domain_work=args.domain_work, domain_halo=args.domain_halo,
            initial_schedule=json.loads(args.initial_schedule.read_text()) if args.initial_schedule else None)
        report["objective_ablation"] = "rescale_price_zero" if args.ignore_rescale_cost else None
        if args.export_model:
            args.export_model.write_text(json.dumps(model.as_dict(), indent=2, allow_nan=False) + "\n")
        text = json.dumps(report, indent=2, allow_nan=False) + "\n"
        if args.output:
            args.output.write_text(text)
        else:
            print(text, end="")
    except (ValueError, RuntimeError, OSError) as error:
        parser.exit(2, f"C2 reference: {error}\n")


if __name__ == "__main__":
    main()
