#!/usr/bin/env python3
"""Reproduce selected upstream baselines; record smoke data, not paper timings.

Upstream Orbit-inspired ILP and greedy CKKS are separate baseline models.
Only run_tests.py --ilp computes the matched C0 optimality gap.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time

from run_tests import error_diagnostics

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
HEIR = ROOT / "third_party/heir"


def sha(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--driver", type=Path, default=HEIR / "bazel-bin/tools/heir-opt")
    parser.add_argument("--filecheck", type=Path)
    args = parser.parse_args()
    if args.filecheck is None:
        candidates = list((HEIR / "bazel-bin/external").glob("*/llvm/FileCheck"))
        if len(candidates) != 1:
            raise SystemExit("Specify --filecheck")
        args.filecheck = candidates[0]
    directory = HEIR / "tests/Transforms/ilp_bootstrap_placement"
    comparison = directory / "bootstrap_placement_comparison.mlir"
    common = ["--annotate-module=backend=lattigo",
              "--apply-config-override=config=bootstrapLevelsConsumed=0"]
    cases = [
        ("upstream-ilp", comparison, common + ["--ilp-bootstrap-placement=bootstrap-waterline=3"], "CHECK-ILP"),
        ("upstream-cost-model", comparison, common + [
            "--ilp-bootstrap-placement=bootstrap-waterline=3 orbit-cost-model=" + str(directory / "orbit_cost_model.json")],
         "CHECK-COST-MODEL"),
        ("upstream-greedy", comparison, common + [
            "--secret-insert-mgmt-ckks=bootstrap-waterline=3 level-budget=6"], "CHECK-GREEDY"),
        ("ckks-hamming", HEIR / "tests/Dialect/Secret/Conversions/secret_to_ckks/hamming_distance_1024.mlir",
         ["--annotate-module=backend=lattigo", "--mlir-to-ckks=enable-split-preprocessing"], "CHECK")]
    output = ROOT / "results/m0"
    output.mkdir(parents=True, exist_ok=True)
    report = {"schema": "farkfhe.heir.baseline-smoke.v1",
              "heir_commit": json.loads((HERE / "lock.json").read_text())["commit"],
              "driver_sha256": sha(args.driver), "filecheck_sha256": sha(args.filecheck),
              "cost_model_sha256": sha(directory / "orbit_cost_model.json"),
              "scope": "Single-run upstream smoke reproduction. Different model contracts; no cross-model optimality gaps.",
              "cases": []}
    for name, source, flags, prefix in cases:
        command = [str(args.driver), "--verify-each", *flags, str(source)]
        started = time.perf_counter()
        result = subprocess.run(command, text=True, capture_output=True)
        elapsed = time.perf_counter() - started
        checked = subprocess.run([str(args.filecheck), str(source), "--check-prefix=" + prefix],
                                 input=result.stdout, text=True, capture_output=True)
        errors = error_diagnostics(result.stderr) + error_diagnostics(checked.stderr)
        passed = result.returncode == 0 and checked.returncode == 0 and not errors
        (output / (name + ".mlir")).write_text(result.stdout)
        (output / (name + ".stderr")).write_text(result.stderr + checked.stderr)
        (output / (name + ".input.mlir")).write_bytes(source.read_bytes())
        counts = {op: len(re.findall(r"\b" + re.escape(op) + r"\b", result.stdout))
                  for op in ("mgmt.bootstrap", "mgmt.modreduce", "mgmt.level_reduce",
                             "ckks.bootstrap", "ckks.rescale", "ckks.mul")}
        report["cases"].append({"name": name, "source_sha256": sha(source),
                                 "argv": command, "driver_returncode": result.returncode,
                                 "filecheck_returncode": checked.returncode,
                                 "error_diagnostics": errors,
                                 "passed": passed, "wall_seconds": elapsed,
                                 "op_counts": counts})
        print("PASS" if passed else "FAIL", name, counts, flush=True)
    (output / "baseline-report.json").write_text(json.dumps(report, indent=2) + "\n")
    if not all(row["passed"] for row in report["cases"]):
        raise SystemExit("Some upstream baseline checks failed; see results/m0/*.stderr")


if __name__ == "__main__":
    main()
