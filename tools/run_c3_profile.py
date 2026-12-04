#!/usr/bin/env python3
"""Freeze profiler provenance, execute physical kernels, publish measured lookup."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--hardware', required=True)
    p.add_argument('--samples', type=int, default=7)
    p.add_argument('--bootstrap-samples', type=int, default=3)
    p.add_argument('--log-n', type=int, default=14)
    p.add_argument('--rotations', action='store_true')
    p.add_argument('--warmup', type=int, default=1)
    p.add_argument('--measurement-seed', type=int, default=1)
    p.add_argument('--canonical-bootstrap', action='store_true')
    p.add_argument('--full-slots', action='store_true')
    p.add_argument('--validate-bootstrap', action='store_true')
    a = p.parse_args(); a.output = a.output.resolve(); a.output.mkdir(parents=True, exist_ok=True)
    if any((a.output/name).exists() for name in ('profile.raw.json', 'profile.json', 'profile.log', 'run-provenance.json')):
        raise ValueError('choose a fresh output directory; existing measurements/provenance are never overwritten')
    binary = ROOT/'third_party/heir/bazel-bin/tests/Examples/farkfhe_profile/profile_/profile'
    source = ROOT/'integration/heir/overlay/tests/Examples/farkfhe_profile/profile.go'
    installed = ROOT/'third_party/heir/tests/Examples/farkfhe_profile/profile.go'
    if source.read_bytes() != installed.read_bytes():
        raise ValueError('build the current profiler overlay before measuring')
    provenance = {'hardware': a.hardware, 'host_platform': platform.platform(),
                  'profiler_source_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
                  'profiler_binary_sha256': hashlib.sha256(binary.read_bytes()).hexdigest(),
                  'heir_lock': json.loads((ROOT/'integration/heir/lock.json').read_text()),
                  'source_scope': 'C2 legality grid with fixed mul-relin; optional priced rotation, negate, public-add kernels; no independent relinearization placement'}
    manifest = a.output/'run-provenance.json'
    manifest.write_text(json.dumps(provenance, indent=2)+'\n')
    (a.output/'profiler.go.source').write_bytes(source.read_bytes())
    raw = a.output/'profile.raw.json'
    with (a.output/'profile.log').open('w') as log:
        subprocess.run([binary, '--output', raw, '--samples', str(a.samples),
                        '--bootstrap-samples', str(a.bootstrap_samples), '--warmup', str(a.warmup), '--log-n', str(a.log_n),
                        '--measurement-seed', str(a.measurement_seed),
                        *(['--rotations'] if a.rotations else []),
                        *(['--canonical-bootstrap'] if a.canonical_bootstrap else []),
                        *(['--full-slots'] if a.full_slots else []),
                        *(['--validate-bootstrap'] if a.validate_bootstrap else [])],
                       stdout=log, stderr=subprocess.STDOUT, check=True)
    if hashlib.sha256(binary.read_bytes()).hexdigest() != provenance['profiler_binary_sha256'] or hashlib.sha256(source.read_bytes()).hexdigest() != provenance['profiler_source_sha256']:
        raise ValueError('profiler changed during measurement')
    subprocess.run([sys.executable, ROOT/'tools/build_c3_profile.py', raw, a.output/'profile.json',
                    '--provenance', manifest], check=True)


if __name__ == '__main__':
    main()
