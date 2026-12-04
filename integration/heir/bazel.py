#!/usr/bin/env python3
"""Run pinned HEIR Bazel with workspace-local caches and no remote services."""
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
HEIR = ROOT / "third_party/heir"
LOCK = json.loads((Path(__file__).parent / "lock.json").read_text())


def main():
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=HEIR, text=True).strip()
    if revision != LOCK["commit"]:
        raise SystemExit("HEIR checkout differs from integration/heir/lock.json")
    if (HEIR / ".bazelversion").read_text().strip() != LOCK["bazel_version"]:
        raise SystemExit("HEIR Bazel version differs from lock")
    if len(sys.argv) < 2:
        raise SystemExit("usage: bazel.py COMMAND [ARGS...]")
    env = dict(os.environ, BAZELISK_HOME=str(ROOT / ".heir-cache/bazelisk"),
               USE_BAZEL_VERSION=LOCK["bazel_version"])
    command = [str(ROOT / ".tools/bazelisk"), "--ignore_all_rc_files",
               "--output_user_root=" + str(ROOT / ".heir-cache/bazel"),
               "--host_jvm_args=-DBAZEL_TRACK_SOURCE_DIRECTORIES=1",
               sys.argv[1]]
    if sys.argv[1] in ("build", "test", "run", "coverage"):
        command += ["--enable_bzlmod", "--incompatible_strict_action_env",
                    "--cxxopt=-std=c++20", "--host_cxxopt=-std=c++20",
                    "--repo_env=BAZEL_DO_NOT_DETECT_CPP_TOOLCHAIN=1",
                    "--repo_env=BAZEL_DO_NOT_DETECT_SWIFT_TOOLCHAIN=1",
                    "--repo_env=BAZEL_NO_APPLE_CPP_TOOLCHAIN=1",
                    "--@rules_python//python/config_settings:bootstrap_impl=script",
                    "--jobs=4"]
    command += sys.argv[2:]
    return subprocess.call(command, cwd=HEIR, env=env)


if __name__ == "__main__":
    sys.exit(main())
