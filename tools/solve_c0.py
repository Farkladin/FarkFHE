#!/usr/bin/env python3
"""Run the matched C0 ILP and heuristic comparison; save a reproducible report."""

import argparse
import json
from pathlib import Path

try:
    from c0_reference import Engine, Instance, benchmark, build_model
except ModuleNotFoundError as error:
    raise SystemExit(f"C0 reference requires Python dependencies from requirements-ilp.txt: {error}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("instance", type=Path)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--time-limit", type=float, default=180.0)
    parser.add_argument("--node-limit", type=int)
    parser.add_argument("--max-evaluations", type=int, default=100000)
    parser.add_argument("--max-neutral-moves", type=int, default=8)
    parser.add_argument("--chain-depth", type=int, default=5)
    parser.add_argument("--chain-beam-width", type=int, default=6)
    parser.add_argument("--chain-candidates", type=int, default=16)
    parser.add_argument("--initial-placement", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--export-model", type=Path)
    args = parser.parse_args()
    try:
        instance = Instance.from_dict(json.loads(args.instance.read_text()))
        model = build_model(instance)
        report = benchmark(instance, Engine(args.engine), time_limit=args.time_limit,
                           node_limit=args.node_limit, max_evaluations=args.max_evaluations,
                           max_neutral_moves=args.max_neutral_moves, model=model,
                           chain_depth=args.chain_depth, chain_beam_width=args.chain_beam_width,
                           chain_candidates=args.chain_candidates,
                           initial_placement=json.loads(args.initial_placement.read_text()) if args.initial_placement else None)
        if args.export_model:
            args.export_model.write_text(json.dumps(model.as_dict(), indent=2, allow_nan=False) + "\n")
        text = json.dumps(report, indent=2, allow_nan=False) + "\n"
        if args.output:
            args.output.write_text(text)
        else:
            print(text, end="")
    except (ValueError, RuntimeError, OSError) as error:
        parser.exit(2, f"C0 reference: {error}\n")


if __name__ == "__main__":
    main()
