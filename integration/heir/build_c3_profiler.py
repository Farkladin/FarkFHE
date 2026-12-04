#!/usr/bin/env python3
"""Install/build only the standalone C3 target, preserving unrelated HEIR edits."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SOURCE = HERE/'overlay/tests/Examples/farkfhe_profile'
TARGET = ROOT/'third_party/heir/tests/Examples/farkfhe_profile'
MANIFEST = ROOT/'third_party/heir/.farkfhe-c3-profiler.json'


def main():
    previous = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}
    entries = {}
    for source in SOURCE.iterdir():
        if not source.is_file():
            continue
        dest = TARGET/source.name
        data = source.read_bytes()
        if dest.exists() and dest.read_bytes() != data:
            if hashlib.sha256(dest.read_bytes()).hexdigest() != previous.get(source.name):
                raise RuntimeError(f'Unowned source change: {dest}')
        entries[source.name] = hashlib.sha256(data).hexdigest()
    TARGET.mkdir(parents=True, exist_ok=True)
    for source in SOURCE.iterdir():
        if source.is_file():
            (TARGET/source.name).write_bytes(source.read_bytes())
    MANIFEST.write_text(json.dumps(entries, indent=2)+'\n')
    subprocess.run([sys.executable, HERE/'bazel.py', 'build', '//tests/Examples/farkfhe_profile:profile'], check=True)


if __name__ == '__main__':
    main()
