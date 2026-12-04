#!/usr/bin/env python3
"""Verify the actual pinned HEIR adapter with FileCheck and IR round trips."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def error_diagnostics(stderr):
    """Return MLIR/LLVM error diagnostics, including zero-exit failures.

    Use the first severity on each line so an expected skip warning mentioning
    'error:' in its message is still a warning. stdout is deliberately ignored.
    """
    plain = re.sub(r"\x1b\[[0-9;]*m", "", stderr)
    errors = []
    for line in plain.splitlines():
        severity = re.search(r"(?:^|:\s+)(?P<kind>fatal error|error|warning|remark|note):(?:\s|$)", line.lstrip())
        if severity and severity["kind"] in ("error", "fatal error"):
            errors.append(line)
    return errors


def run(command, **kwargs):
    result = subprocess.run([str(x) for x in command], text=True,
                            capture_output=True, **kwargs)
    if result.returncode or error_diagnostics(result.stderr):
        raise AssertionError("Command failed: " + " ".join(map(str, command))
                             + "\n" + result.stdout + result.stderr)
    return result


def canonicalize(driver, ir):
    """Provide the backend context required by Mgmt canonicalizations."""
    return run([driver, "--verify-each", "--annotate-module=backend=lattigo",
                "--apply-config-override=config=bootstrapLevelsConsumed=0",
                "--canonicalize", "--cse"], input=ir)


def audit_emission(text, public_args=(), input_level=2, reset_level=2,
                   target_costs=None, return_targets=False, bootstrap_input_min=0,
                   check_mgmt_annotations=False):
    """Independent remaining-level/dimension interpreter for the test subset.

    Arithmetic does not implicitly consume levels here: explicit emitted
    level_reduce ops must implement exactly one drop after each secret mul.
    Also checks operand alignment, linear key basis and bootstrap sharing.
    """
    values = {}
    selected = []
    selected_targets = {}
    total_cost = 0
    eligible = set()
    pending_target = None
    next_node = 0
    expected = None
    for line in text.splitlines():
        if line.lstrip().startswith("^"):
            for index, name in enumerate(re.findall(r"%\w+", line)):
                if index in public_args:
                    values[name] = None
                else:
                    values[name] = (input_level, 2, next_node)
                    next_node += 1
        if "secret.yield " in line:
            assert expected is None, ("Unfinished multiplication management", line)
            assert pending_target is None, ("Unfinished bootstrap target management", line)
            assert all(name in values for name in re.findall(r"%\w+", line))
        match = re.match(r"\s*(%\w+) = ([\w.]+) (.*)", line)
        if not match or match[2] == "secret.generic":
            continue
        result, op, rest = match.groups()
        names = re.findall(r"%\w+", rest)
        assert all(name in values for name in names), line
        states = [values[name] for name in names if values[name] is not None]
        if pending_target:
            source, target = pending_target
            assert op == "mgmt.level_reduce" and names == [source], ("Missing target drop", line)
            prop = re.search(r"levelToDrop = (\d+)", rest)
            drop = int(prop[1]) if prop else 1
            assert drop == reset_level - target, ("Wrong bootstrap target drop", line)
            pending_target = None
        if expected:
            kind, source = expected
            assert op == kind and names == [source], ("Missing mul management", line)
        if op.startswith("arith."):
            if not states:
                values[result] = None
                continue
            assert len({s[0] for s in states}) == 1, ("Unaligned operands", line)
            multiply = op in ("arith.mulf", "arith.muli")
            dimension = sum(s[1] - 1 for s in states) + 1 if multiply else states[0][1]
            values[result] = (states[0][0], dimension, next_node)
            if "farkfhe.bootstrap_eligible = false" not in rest:
                eligible.add(next_node)
            next_node += 1
            if multiply:
                expected = ("mgmt.relinearize" if len(states) == 2 else "mgmt.level_reduce", result)
        elif op == "mgmt.relinearize":
            assert len(states) == 1 and states[0][1] > 2, line
            level, _, node = states[0]
            values[result] = (level, 2, node)
            expected = ("mgmt.level_reduce", result)
        elif op == "mgmt.level_reduce":
            assert len(states) == 1 and states[0][1] == 2, line
            prop = re.search(r"levelToDrop = (\d+)", rest)
            drop = int(prop[1]) if prop else 1
            assert drop > 0 and (not expected or drop == 1), line
            level, dimension, node = states[0]
            assert level >= drop, ("Level underflow", line)
            values[result] = (level - drop, dimension, node)
            expected = None
        elif op == "mgmt.bootstrap":
            assert len(states) == 1 and states[0][0] >= bootstrap_input_min and states[0][1] == 2, line
            node = states[0][2]
            assert node in eligible and node not in selected, "Illegal/duplicate bootstrap at a producer"
            target_attr = re.search(r"farkfhe.target_level = (\d+)", rest)
            price_attr = re.search(r"farkfhe.target_cost = (\d+)", rest)
            assert target_attr and price_attr, "Missing bootstrap target/cost metadata"
            target, price = int(target_attr[1]), int(price_attr[1])
            assert 0 <= target <= reset_level
            if target_costs is not None:
                assert target in target_costs and price == target_costs[target]
            selected_targets[node] = target
            total_cost += price
            selected.append(node)
            values[result] = (reset_level, 2, node)
            if target < reset_level:
                pending_target = (result, target)
        else:
            raise AssertionError("Unrecognized emitted op: " + line)
        if check_mgmt_annotations and values.get(result) is not None:
            annotation = re.search(r"mgmt.mgmt = #mgmt.mgmt<level = (-?\d+)([^>]*)>", rest)
            assert annotation, ("Missing management annotation", line)
            dimension = re.search(r"dimension = (\d+)", annotation[2])
            assert int(annotation[1]) == values[result][0], ("Annotation level mismatch", line)
            assert (int(dimension[1]) if dimension else 2) == values[result][1], ("Annotation dimension mismatch", line)
    assert expected is None and pending_target is None
    count = re.search(r"farkfhe.bootstraps = (\d+)", text)
    assert count and int(count[1]) == len(selected), "Bootstrap metadata disagrees with IR"
    cost = re.search(r"farkfhe.bootstrap_cost = (\d+)", text)
    assert cost and int(cost[1]) == total_cost, "Cost metadata disagrees with IR"
    if return_targets:
        return [selected_targets.get(i, -1) for i in range(next_node)]
    return sorted(selected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--driver", type=Path, default=ROOT / "third_party/heir/bazel-bin/tools/farkfhe/farkfhe-opt")
    parser.add_argument("--filecheck", type=Path)
    parser.add_argument("--engine", type=Path, default=ROOT / "build/farkfhe-c0")
    parser.add_argument("--ilp", action="store_true", help="Also measure matched C0 ILP gaps (requires SciPy)")
    args = parser.parse_args()
    if args.filecheck is None:
        candidates = list((ROOT / "third_party/heir/bazel-bin/external").glob("*/llvm/FileCheck"))
        if len(candidates) != 1:
            raise SystemExit("Set --filecheck to the built LLVM FileCheck binary")
        args.filecheck = candidates[0]
    output = ROOT / "results/m4/ir"
    output.mkdir(parents=True, exist_ok=True)
    if args.ilp:
        sys.path.insert(0, str(ROOT / "tools"))
        import c0_reference as reference
        reference_engine = reference.Engine(args.engine)
    report = {
        "schema": "farkfhe.heir.c0.smoke.v1",
        "scope": "tiny synthetic straight-line DAGs; not paper workloads or CKKS backend validation",
        "heir_commit": json.loads((HERE / "lock.json").read_text())["commit"],
        "driver_sha256": hashlib.sha256(args.driver.read_bytes()).hexdigest(),
        "engine_sha256": hashlib.sha256(args.engine.read_bytes()).hexdigest(),
        "ilp_enabled": args.ilp,
        "trials": []}
    fixtures = ("chain", "long_chain", "join_plain", "unsupported", "ckks", "premanaged",
                "annotated", "unwrapped_secret", "generic_input_annotations", "generic_result_annotations")
    report["filecheck_fixtures"] = list(fixtures)
    for name in fixtures:
        source = HERE / "tests" / (name + ".mlir")
        result = run([args.driver, "--verify-each",
                      "--lk-bootstrap-placement=input-level=2 reset-level=2", source])
        run([args.filecheck, source], input=result.stdout)
        if name in ("unsupported", "ckks", "premanaged", "annotated", "unwrapped_secret",
                    "generic_input_annotations", "generic_result_annotations"):
            assert "skipped:" in result.stderr, result.stderr
            original = run([args.driver, source]).stdout
            assert result.stdout == original, "Skipped generic was mutated"
        else:
            audit_emission(result.stdout, public_args=(1,) if name == "join_plain" else ())
            # Canonicalization/CSE and the MLIR verifier must accept the result.
            canonicalize(args.driver, result.stdout)
            repeated = run([args.driver,
                            "--lk-bootstrap-placement=input-level=2 reset-level=2"], input=result.stdout)
            assert repeated.stdout == result.stdout, "Second invocation changed managed IR"
        (output / (name + ".mlir")).write_text(result.stdout)
        print("PASS", name)
    missing = subprocess.run([str(args.driver), "--lk-bootstrap-placement", str(HERE / "tests/chain.mlir")],
                             capture_output=True, text=True)
    assert missing.returncode and "requires input-level" in missing.stderr
    print("PASS missing input contract")
    chain_source = HERE / "tests/chain.mlir"
    limited = run([args.driver,
                   "--lk-bootstrap-placement=input-level=2 reset-level=2 max-evaluations=0",
                   chain_source])
    audit_emission(limited.stdout)
    assert 'farkfhe.search_status = "budget_exhausted"' in limited.stdout
    infeasible = run([args.driver,
                      "--lk-bootstrap-placement=input-level=0 reset-level=2", chain_source])
    assert "no feasible placement" in infeasible.stderr
    assert infeasible.stdout == run([args.driver, chain_source]).stdout
    print("PASS evaluation budget and infeasible seed leave valid IR")
    # Compare actual emitted producer choices with the same standalone engine,
    # then independently interpret every management op in the emitted MLIR.
    rng = random.Random(20261029)
    for trial in range(24):
        predecessors = [(rng.randrange(i), rng.randrange(i)) for i in range(1, 10)]
        multiplies = [rng.random() < 0.7 for _ in predecessors]
        body = []
        rows = ["0 0 2 0"]
        for i, ((a, b), multiply) in enumerate(zip(predecessors, multiplies), 1):
            op = "mulf" if multiply else "addf"
            body.append(f"    %n{i} = arith.{op} %n{a}, %n{b} : f32")
            rows.append(f"{int(multiply)} 1 -1 2 {a} {b}")
        source = ("func.func @random(%arg: !secret.secret<f32>) -> !secret.secret<f32> {\n"
                  "  %out = secret.generic(%arg: !secret.secret<f32>) {\n"
                  "  ^body(%n0: f32):\n" + "\n".join(body) +
                  "\n    secret.yield %n9 : f32\n  } -> !secret.secret<f32>\n"
                  "  return %out : !secret.secret<f32>\n}\n")
        result = run([args.driver, "--verify-each",
                      "--lk-bootstrap-placement=input-level=2 reset-level=2"], input=source)
        selected = audit_emission(result.stdout)
        transport = "FARKFHE_C0 1\n2 0 0 10\n" + "\n".join(rows) + "\n"
        native = json.loads(run([args.engine, "optimize", "chain", "100000", "8"], input=transport).stdout)
        assert native["feasible"] and selected == [i for i, bit in enumerate(native["bootstraps"]) if bit]
        (output / f"random-{trial}.mlir").write_text(result.stdout)
        inputs = output.parent / "inputs"
        inputs.mkdir(exist_ok=True)
        (inputs / f"random-{trial}.mlir").write_text(source)
        row = {"trial": trial, "selected_nodes": selected,
               "bootstrap_count": len(selected), "native": native}
        if args.ilp:
            document = {"schema": reference.SCHEMA,
                        "parameters": {"reset_level": 2, "bootstrap_input_min": 0,
                                       "sink_output_min": 0},
                        "nodes": [{"predecessors": [], "fresh_input_level": 2,
                                   "consume": 0, "bootstrap_eligible": False}] + [
                            {"predecessors": [a, b], "consume": int(multiply), "bootstrap_eligible": True}
                            for (a, b), multiply in zip(predecessors, multiplies)]}
            instance = reference.Instance.from_dict(document)
            solved = reference.solve(instance, reference_engine)
            assert solved["certified_optimal"], solved
            row.update(instance_sha256=instance.digest(), reference=solved,
                       gap=reference.optimality_gap(len(selected), solved))
            (inputs / f"random-{trial}.json").write_text(json.dumps(instance.as_dict(), indent=2) + "\n")
        report["trials"].append(row)
    (output.parent / "adapter-report.json").write_text(json.dumps(report, indent=2) + "\n")
    print("PASS 24 random DAGs: native choices + independent emitted IR evaluation")
    if args.ilp:
        optimal = sum(row["bootstrap_count"] == row["reference"]["incumbent_objective"] for row in report["trials"])
        print(f"C0 ILP: {optimal}/24 heuristic counts match certified optima; per-case gaps saved")


if __name__ == "__main__":
    main()
