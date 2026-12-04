#!/usr/bin/env python3
"""Validate C1 target emission, native choices, and optional matched ILP gaps."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import random
import re
import subprocess
import sys

from run_tests import HERE, ROOT, audit_emission, canonicalize, run


def sha(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def cost_document(targets):
    return {"schema": "farkfhe.c1.costs.v1", "bootstrap_targets": targets,
            "cost_metadata": {"kind": "synthetic", "unit": "tick",
                              "description": "Adapter regression prices, not backend timings."}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--driver", type=Path, default=ROOT / "third_party/heir/bazel-bin/tools/heir-opt")
    parser.add_argument("--engine", type=Path, default=ROOT / "build/farkfhe-c1")
    parser.add_argument("--filecheck", type=Path)
    parser.add_argument("--ilp", action="store_true")
    args = parser.parse_args()
    if args.filecheck is None:
        candidates = list((ROOT / "third_party/heir/bazel-bin/external").glob("*/llvm/FileCheck"))
        assert len(candidates) == 1, "Specify --filecheck"
        args.filecheck = candidates[0]
    output = ROOT / "results/m4-c1"
    output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT / "tools"))
    # SciPy is optional for this runner. Native transport does not need it.
    if args.ilp:
        import c1_reference as reference
        import c0_reference as common
        reference_engine = reference.Engine(args.engine)
    report = {"schema": "farkfhe.heir.c1.smoke.v1",
              "heir_lock": json.loads((HERE / "lock.json").read_text()),
              "driver_sha256": sha(args.driver), "engine_sha256": sha(args.engine),
              "scope": "Logical target costs; reset then level-reduce. No backend latency or CKKS execution claim.",
              "ilp_enabled": args.ilp, "trials": []}

    def emit(source, costs, input_level, reset_level, minimum=0, budget=100000):
        file = output / "active-costs.json"
        file.write_text(json.dumps(costs, indent=2) + "\n")
        flags = (f"model=c1 input-level={input_level} reset-level={reset_level} "
                 f"bootstrap-input-min={minimum} max-evaluations={budget} bootstrap-cost-model={file}")
        return run([args.driver, "--verify-each", "--lk-bootstrap-placement=" + flags], input=source)

    def check_case(name, source, nodes, costs, input_level, reset_level, minimum=0):
        emitted = emit(source, costs, input_level, reset_level, minimum)
        records = costs["bootstrap_targets"]
        transport = ["FARKFHE_C1 1", str(len(records))]
        transport += [f"{record['level']} {record['cost']}" for record in records]
        maximum = max((record["level"] for record in records), default=0)
        transport += ["FARKFHE_C0 1", f"{maximum} {minimum} 0 {len(nodes)}"]
        for node in nodes:
            pred = node["predecessors"]
            transport.append(" ".join(map(str, [node.get("consume", 0),
                int(node.get("bootstrap_eligible", False)), node.get("fresh_input_level", -1), len(pred), *pred])))
        native = json.loads(run([args.engine, "optimize", "chain", "100000", "8"],
                                input="\n".join(transport) + "\n").stdout)
        row = {"name": name, "input_level": input_level, "physical_reset_level": reset_level,
               "native": native, "cost_model_canonical_sha256": hashlib.sha256(json.dumps(costs, sort_keys=True).encode()).hexdigest(),
               "cost_file_sha256": hashlib.sha256((json.dumps(costs, indent=2) + "\n").encode()).hexdigest(),
               "source_sha256": hashlib.sha256(source.encode()).hexdigest()}
        if native["feasible"]:
            table = {record["level"]: record["cost"] for record in records}
            targets = audit_emission(emitted.stdout, input_level=input_level, reset_level=reset_level,
                                     bootstrap_input_min=minimum, target_costs=table, return_targets=True)
            assert targets == native["target_levels"], (name, targets, native)
            assert native["bootstrap_cost"] <= native["seed_bootstrap_cost"]
            canonicalize(args.driver, emitted.stdout)
            repeated = emit(emitted.stdout, costs, input_level, reset_level, minimum)
            assert repeated.stdout == emitted.stdout, "Repeated C1 pass changed managed IR"
            row["target_levels"] = targets
        else:
            assert "no feasible placement" in emitted.stderr
            assert emitted.stdout == run([args.driver], input=source).stdout
        instance = {"schema": "farkfhe.c1.v1", "parameters": {"bootstrap_input_min": minimum, "sink_output_min": 0},
                    "nodes": nodes, "bootstrap_targets": records, "cost_metadata": costs["cost_metadata"]}
        if args.ilp:
            parsed = reference.Instance.from_dict(instance)
            solved = reference.solve(parsed, reference_engine)
            assert solved["certified_optimal"] if native["feasible"] else solved["status"] == "infeasible"
            row.update(instance_sha256=parsed.digest(), reference=solved,
                       gap=common.optimality_gap(native["bootstrap_cost"] if native["feasible"] else None, solved))
        for suffix, content in (("input.mlir", source), ("mlir", emitted.stdout),
                                ("costs.json", json.dumps(costs, indent=2) + "\n"),
                                ("instance.json", json.dumps(instance, indent=2) + "\n")):
            (output / (name + "." + suffix)).write_text(content)
        report["trials"].append(row)
        return emitted, native

    source = (HERE / "tests/weighted.mlir").read_text()
    costs = json.loads((HERE / "tests/c1_costs.json").read_text())
    nodes = [{"predecessors": [], "fresh_input_level": 1}]
    nodes += [{"predecessors": [i - 1], "consume": 1, "bootstrap_eligible": i <= 2} for i in range(1, 5)]
    weighted, native = check_case("weighted", source, nodes, costs, 1, 4)
    run([args.filecheck, HERE / "tests/weighted.mlir"], input=weighted.stdout)
    assert native["bootstrap_cost"] == 2 and native["bootstrap_count"] == 2
    baseline = run([args.driver, "--lk-bootstrap-placement=input-level=1 reset-level=4"], input=source)
    baseline_targets = audit_emission(baseline.stdout, input_level=1, reset_level=4, return_targets=True)
    assert sum(t >= 0 for t in baseline_targets) == 1
    assert sum({2: 1, 4: 10}[t] for t in baseline_targets if t >= 0) == 10
    report["restricted_max_target_baseline"] = {"bootstrap_count": 1, "c1_cost": 10}
    print("PASS weighted: cost 10 with one max-target bootstrap -> cost 2 with two cheap targets", flush=True)

    limited = emit(source, costs, 1, 4, budget=0)
    audit_emission(limited.stdout, input_level=1, reset_level=4, target_costs={2: 1, 4: 10})
    assert 'farkfhe.search_status = "budget_exhausted"' in limited.stdout
    assert 'farkfhe.bootstrap_cost = 20 : i64' in limited.stdout
    print("PASS zero budget preserves verified C1 seed", flush=True)

    # Equal fresh/reset level lets HEIR's downstream level-budget contract
    # check every annotated state against the explicit transition interpreter.
    annotation_nodes = [{"predecessors": [], "fresh_input_level": 4}]
    annotation_nodes += [{"predecessors": [i - 1], "consume": 1, "bootstrap_eligible": True} for i in range(1, 8)]
    body = "\n".join(f"    %n{i} = arith.mulf %n{i-1}, %n{i-1} : f32" for i in range(1, 8))
    annotation_source = ("func.func @annotation(%arg: !secret.secret<f32>) -> !secret.secret<f32> {\n"
                         "  %out = secret.generic(%arg: !secret.secret<f32>) {\n  ^body(%n0: f32):\n" + body +
                         "\n    secret.yield %n7 : f32\n  } -> !secret.secret<f32>\n  return %out : !secret.secret<f32>\n}\n")
    annotated_case, _ = check_case("annotation", annotation_source, annotation_nodes, costs, 4, 4)
    annotated = run([args.driver, "--verify-each", "--annotate-module=backend=lattigo",
                     "--apply-config-override=config=bootstrapLevelsConsumed=0", "--canonicalize", "--cse",
                     "--annotate-mgmt=level-budget=4"], input=annotated_case.stdout)
    audit_emission(annotated.stdout, input_level=4, reset_level=4, target_costs={2: 1, 4: 10},
                   check_mgmt_annotations=True)
    (output / "annotation-checked.mlir").write_text(annotated.stdout)
    print("PASS HEIR annotations match every emitted remaining level and dimension", flush=True)

    # Validate file/schema/price errors before any generic can be modified.
    invalid = []
    bad = copy.deepcopy(costs); bad["bootstrap_targets"].append({"level": 2, "cost": 7}); invalid.append(bad)
    for level, price in ((5, 1), (2, -1), (2, 2**53), (2, 1.5)):
        bad = copy.deepcopy(costs); bad["bootstrap_targets"] = [{"level": level, "cost": price}]; invalid.append(bad)
    bad = copy.deepcopy(costs); bad["cost_metadata"]["kind"] = "profiled"; invalid.append(bad)
    bad = copy.deepcopy(costs); bad["cost_metadata"]["unit"] = ""; invalid.append(bad)
    bad = copy.deepcopy(costs); bad["typo"] = 1; invalid.append(bad)
    bad_file = output / "invalid-costs.json"
    for bad in invalid:
        bad_file.write_text(json.dumps(bad))
        result = subprocess.run([str(args.driver), "--lk-bootstrap-placement=model=c1 input-level=1 reset-level=4 bootstrap-cost-model=" + str(bad_file)],
                                input=source, text=True, capture_output=True)
        assert result.returncode and "invalid configuration" in result.stderr, result.stderr
    print(f"PASS {len(invalid)} malformed cost configurations rejected", flush=True)
    for options in ("model=c1 input-level=1", "model=bad input-level=1",
                    f"model=c0 input-level=1 bootstrap-cost-model={HERE / 'tests/c1_costs.json'}",
                    f"model=c1 input-level=1 bootstrap-cost-model={output / 'missing.json'}"):
        result = subprocess.run([str(args.driver), "--lk-bootstrap-placement=" + options],
                                input=source, text=True, capture_output=True)
        assert result.returncode and "invalid configuration" in result.stderr
    bad_file.write_text("{ malformed json")
    result = subprocess.run([str(args.driver), f"--lk-bootstrap-placement=model=c1 input-level=1 reset-level=4 bootstrap-cost-model={bad_file}"],
                            input=source, text=True, capture_output=True)
    assert result.returncode and "invalid configuration" in result.stderr
    overflow = copy.deepcopy(costs)
    overflow["bootstrap_targets"] = [{"level": 4, "cost": 2**53 - 1}]
    rejected = emit(source, overflow, 1, 4)
    assert "objective can exceed" in rejected.stderr
    assert rejected.stdout == run([args.driver], input=source).stdout
    print("PASS configuration/file errors and whole-objective overflow preserve IR", flush=True)

    rng = random.Random(20261030)
    tables = [[(1, 1), (3, 10)], [(1, 4), (2, 0), (3, 2)], [(1, 5), (3, 1)], [(2, 2)], []]
    for trial in range(30):
        level = 1 + trial % 3
        minimum = int(trial % 6 == 0)
        table = [{"level": target, "cost": price} for target, price in tables[trial % len(tables)]]
        nodes = [{"predecessors": [], "fresh_input_level": level}]
        body = []
        for i in range(1, 9):
            a, b = rng.randrange(i), rng.randrange(i)
            multiply = rng.random() < 0.8
            eligible = rng.random() < 0.8
            nodes.append({"predecessors": [a, b], "consume": int(multiply), "bootstrap_eligible": eligible})
            marker = "" if eligible else " {farkfhe.bootstrap_eligible = false}"
            body.append(f"    %n{i} = arith.{'mulf' if multiply else 'addf'} %n{a}, %n{b}{marker} : f32")
        source = ("func.func @random(%arg: !secret.secret<f32>) -> !secret.secret<f32> {\n"
                  "  %out = secret.generic(%arg: !secret.secret<f32>) {\n  ^body(%n0: f32):\n" +
                  "\n".join(body) + "\n    secret.yield %n8 : f32\n  } -> !secret.secret<f32>\n"
                  "  return %out : !secret.secret<f32>\n}\n")
        check_case(f"random-{trial}", source, nodes, cost_document(table), level, 3, minimum)
    report["feasible_cases"] = sum(row["native"]["feasible"] for row in report["trials"])
    if args.ilp:
        report["matched_optima"] = sum(row["reference"]["certified_optimal"] and row["gap"]["absolute"] == 0 for row in report["trials"])
    report["status"] = "passed"
    (output / "adapter-report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"PASS 30 random DAGs, {report['feasible_cases']}/{len(report['trials'])} total cases feasible; emitted targets match native engine", flush=True)
    if args.ilp:
        print(f"C1 ILP: {report['matched_optima']}/{report['feasible_cases']} feasible cases match certified optima", flush=True)


if __name__ == "__main__":
    main()
