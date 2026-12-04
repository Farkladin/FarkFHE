#!/usr/bin/env python3
"""Materialize the pinned HEIR checkout and install the reviewable overlay.

--fetch permits network access. Otherwise use already available tools/sources.
Refuse to overwrite source changes not produced by a previous installation.
"""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import tempfile
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
HEIR = ROOT / "third_party/heir"
LOCK = json.loads((HERE / "lock.json").read_text())
ENGINE = ("PlacementGraph", "LevelEvaluator", "PlacementState",
          "PlacementOptimizer", "WeightedPlacementOptimizer",
          "BootstrapCostModel", "EjectionSearch", "LevelScalePlacement",
          "LevelRequirements", "LevelDomainSearch")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def run(*args, cwd=None):
    return subprocess.check_output(args, cwd=cwd, text=True).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--no-register", action="store_true",
                        help="Install only new files; preserve clean baseline driver")
    args = parser.parse_args()
    if not HEIR.exists():
        if not args.fetch:
            raise SystemExit("Missing third_party/heir; run setup.py --fetch")
        HEIR.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=HEIR.parent) as temporary:
            checkout = Path(temporary) / "checkout"
            run("git", "init", str(checkout))
            run("git", "remote", "add", "origin", LOCK["repository"], cwd=checkout)
            run("git", "fetch", "--depth=1", "origin", LOCK["commit"], cwd=checkout)
            run("git", "checkout", "--detach", "FETCH_HEAD", cwd=checkout)
            checkout.rename(HEIR)
    if run("git", "rev-parse", "HEAD", cwd=HEIR) != LOCK["commit"]:
        raise SystemExit("Wrong HEIR revision; refusing to edit")
    if (HEIR / ".bazelversion").read_text().strip() != LOCK["bazel_version"]:
        raise SystemExit("Wrong Bazel version in checkout")
    bazelisk = ROOT / ".tools/bazelisk"
    supported = (platform.system(), platform.machine()) == ("Darwin", "arm64")
    if not bazelisk.exists():
        if not args.fetch or not supported:
            raise SystemExit("Install pinned Bazelisk at .tools/bazelisk first")
        url = ("https://github.com/bazelbuild/bazelisk/releases/download/"
               + LOCK["bazelisk"]["version"] + "/bazelisk-darwin-arm64")
        data = urllib.request.urlopen(url, timeout=120).read()
        if digest(data) != LOCK["bazelisk"]["darwin_arm64_sha256"]:
            raise SystemExit("Bazelisk checksum mismatch")
        bazelisk.parent.mkdir(exist_ok=True)
        bazelisk.write_bytes(data)
        bazelisk.chmod(0o755)
    if supported and digest(bazelisk.read_bytes()) != LOCK["bazelisk"]["darwin_arm64_sha256"]:
        raise SystemExit("Installed Bazelisk checksum mismatch")

    replacements = {}
    for file in (HERE / "overlay").rglob("*"):
        if file.is_file():
            replacements[file.relative_to(HERE / "overlay").as_posix()] = file.read_bytes()
    for name in ENGINE:
        for extension in ("h", "cpp"):
            file = ROOT / "FarkFHE/Placement" / (name + "." + extension)
            replacements["lib/Transforms/LKBootstrapPlacement/Engine/" + file.name] = file.read_bytes()
    for file in (HERE / "tests").glob("*.mlir"):
        replacements["tests/Transforms/lk_bootstrap_placement/" + file.name] = (
            file.read_text().replace("farkfhe-opt", "heir-opt").encode())
    for file in (HERE / "tests").glob("*.json"):
        replacements["tests/Transforms/lk_bootstrap_placement/" + file.name] = file.read_bytes()

    edits = {
        "tools/heir-opt.cpp": [
            ('#include "lib/Transforms/ILPBootstrapPlacement/ILPBootstrapPlacement.h"',
             '#include "lib/Transforms/LKBootstrapPlacement/LKBootstrapPlacement.h"'),
            ("  registerILPBootstrapPlacementPasses();", "  registerLKBootstrapPlacementPasses();")],
        "tools/BUILD": [
            ('        "@heir//lib/Transforms/ILPBootstrapPlacement",',
             '        "@heir//lib/Transforms/LKBootstrapPlacement",')]
    }
    for relative, anchors in ({} if args.no_register else edits).items():
        source = run("git", "show", "HEAD:" + relative, cwd=HEIR) + "\n"
        for anchor, addition in anchors:
            if source.count(anchor) != 1:
                raise SystemExit("Registration anchor is not unique: " + relative)
            source = source.replace(anchor, anchor + "\n" + addition)
        replacements[relative] = source.encode()

    mgmt_path = "lib/Dialect/Mgmt/IR/MgmtOps.cpp"
    mgmt = subprocess.check_output(["git", "show", "HEAD:" + mgmt_path], cwd=HEIR).decode()
    helper_anchor = "static bool cannotEmitAdjustScale(Operation* op) {"
    pattern_anchor = "PatternRewriter& rewriter) const override {"
    if mgmt.count(helper_anchor) != 1 or mgmt.count(pattern_anchor) != 6:
        raise SystemExit("Pinned Mgmt canonicalization anchors changed")
    guard = (HERE / "patches/C2MgmtGuards.inc").read_text()
    mgmt = mgmt.replace(helper_anchor, guard + "\n" + helper_anchor)
    mgmt = mgmt.replace(pattern_anchor, pattern_anchor + "\n    if (hasExplicitC2Schedule(op)) return failure();")
    replacements[mgmt_path] = mgmt.encode()

    # The pinned CKKS lowering accepts secret negf but omitted its LWE unary
    # conversion to the already supported Lattigo negate operation.
    negate_path = "lib/Dialect/LWE/Conversions/LWEToLattigo/LWEToLattigo.cpp"
    source = subprocess.check_output(["git", "show", "HEAD:" + negate_path], cwd=HEIR).decode()
    alias_anchor = "// CKKS\n"
    registration_anchor = "ConvertCKKSAddOp, ConvertCKKSSubOp, ConvertCKKSMulOp,"
    if source.count(alias_anchor) != 1 or source.count(registration_anchor) != 1:
        raise SystemExit("Pinned CKKS negate anchors changed")
    source = source.replace(alias_anchor, alias_anchor +
        "using ConvertCKKSNegateOp = ConvertRlweUnaryOp<lattigo::CKKSEvaluatorType,\n"
        "    lwe::RNegateOp, lattigo::RLWENegateNewOp>;\n")
    source = source.replace(registration_anchor, registration_anchor + " ConvertCKKSNegateOp,")
    replacements[negate_path] = source.encode()

    manifest = HEIR / ".farkfhe-overlay.json"
    prior = json.loads(manifest.read_text()) if manifest.exists() else {}
    # Preflight every destination before making any changes.
    for relative, data in replacements.items():
        destination = HEIR / relative
        if not destination.exists() or destination.read_bytes() == data:
            continue
        old = destination.read_bytes()
        if relative in edits or relative in (mgmt_path, negate_path):
            pristine = subprocess.check_output(["git", "show", "HEAD:" + relative], cwd=HEIR)
            safe = old == pristine or digest(old) == prior.get(relative)
        else:
            safe = digest(old) == prior.get(relative)
        if not safe:
            raise SystemExit("Local changes would be overwritten: " + str(destination))
    for relative, data in replacements.items():
        destination = HEIR / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.exists() or destination.read_bytes() != data:
            destination.write_bytes(data)
    manifest.write_text(json.dumps({p: digest(d) for p, d in sorted(replacements.items())}, indent=2) + "\n")
    print("Installed", len(replacements), "files on HEIR", LOCK["commit"])


if __name__ == "__main__":
    main()
