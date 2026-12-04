#!/usr/bin/env python3
"""Regression checks for the 2026-10-30 management-boundary/diagnostic review."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from run_tests import HERE, ROOT, canonicalize, error_diagnostics, run


def must_reject(command, **kwargs):
    try:
        run(command, **kwargs)
    except AssertionError:
        return
    raise AssertionError("Validation accepted a failing command: " + str(command))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--driver", type=Path, default=ROOT / "third_party/heir/bazel-bin/tools/heir-opt")
    parser.add_argument("--output", type=Path, default=ROOT / "results/review-fixes-2026-10-30/regressions.json")
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    echo_stderr = [sys.executable, "-c", "import sys; sys.stderr.write(sys.argv[1])"]
    errors = ["error: no location\n", "<stdin>:1:1: error: zero exit status\n",
              "tool: error: driver failure\n", "file.mlir:8: fatal error: failed\n",
              "  error: indented\n", "file.mlir:1:1:\terror: tab-separated\n",
              "<stdin>:1:1: \x1b[1;31merror:\x1b[0m color\n",
              "warning: first line\n<unknown>:0: error: second line\n"]
    for diagnostic in errors:
        must_reject([*echo_stderr, diagnostic])
    warnings = ["warning: expected skip\n", "<stdin>:2:3: warning: message mentions error: text\n",
                "note: quoted error: text\n", "remark: ordinary remark\n", ""]
    for diagnostic in warnings:
        run([*echo_stderr, diagnostic])
    run([sys.executable, "-c", "print('error: quoted stdout is not a diagnostic')"])
    must_reject([sys.executable, "-c", "raise SystemExit(7)"])
    print("PASS error/fatal diagnostics rejected at exit 0; warnings/stdout remain valid", flush=True)

    models = {
        "c0": "input-level=3 reset-level=3",
        "c1": "model=c1 input-level=3 reset-level=4 bootstrap-cost-model=" + str(HERE / "tests/c1_costs.json"),
        "c2": "model=c2 input-level=3 input-scale=4 joint-config=" + str(HERE / "tests/c2_bootstrap.json")}
    preserved = []
    for name in ("generic_input_annotations", "generic_result_annotations"):
        source = HERE / "tests" / (name + ".mlir")
        original = run([args.driver, source]).stdout
        for model, flags in models.items():
            result = run([args.driver, "--verify-each", "--lk-bootstrap-placement=" + flags, source])
            assert result.stdout == original, (model, name, "Managed generic was modified")
            assert "existing management annotations" in result.stderr
            assert "farkfhe.model" not in result.stdout
            (args.output.parent / (model + "-" + name + ".mlir")).write_text(result.stdout)
            preserved.append({"model": model, "fixture": name, "original_ir_sha256": hashlib.sha256(original.encode()).hexdigest()})
    print("PASS generic operand/op/result annotations preserved in C0/C1/C2", flush=True)

    placed = run([args.driver, "--lk-bootstrap-placement=input-level=2 reset-level=2", HERE / "tests/chain.mlir"])
    bare_command = [str(args.driver), "--verify-each", "--canonicalize", "--cse"]
    bare = subprocess.run(bare_command, input=placed.stdout, capture_output=True, text=True)
    # The pin emits errors without signaling pass failure. Both nonzero status
    # and zero-status diagnostics must be rejected if upstream changes later.
    assert bare.returncode or error_diagnostics(bare.stderr), "The diagnostic repro unexpectedly became valid"
    must_reject(bare_command, input=placed.stdout)
    configured = canonicalize(args.driver, placed.stdout)
    assert configured.returncode == 0 and not error_diagnostics(configured.stderr)
    (args.output.parent / "missing-backend.stderr").write_text(bare.stderr)
    (args.output.parent / "configured-roundtrip.mlir").write_text(configured.stdout)
    (args.output.parent / "configured-roundtrip.stderr").write_text(configured.stderr)
    print(f"PASS actual missing-backend repro rejected (exit={bare.returncode}, errors={len(error_diagnostics(bare.stderr))}); configured round trip accepted", flush=True)
    report = {"schema": "farkfhe.heir.review-regression.v1", "status": "passed",
              "driver_sha256": hashlib.sha256(args.driver.read_bytes()).hexdigest(),
              "error_diagnostic_cases": len(errors), "allowed_warning_cases": len(warnings),
              "generic_preservation": preserved,
              "bare_roundtrip": {"returncode": bare.returncode, "errors": error_diagnostics(bare.stderr)},
              "configured_roundtrip": {"returncode": configured.returncode, "errors": error_diagnostics(configured.stderr)}}
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
