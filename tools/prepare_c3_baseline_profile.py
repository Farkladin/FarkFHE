#!/usr/bin/env python3
"""Explicit level-only projection for existing planners, not the full C3 objective."""
import argparse
import json
from pathlib import Path
import statistics
from c3_profile import Profile, management

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT/'results/c3-large-2026-11-03'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', type=Path, default=BASE/'profile-n15-v2/profile.json')
    parser.add_argument('--output', type=Path, default=BASE/'shared/planner-profile.json')
    args = parser.parse_args()
    p = Profile.load(args.profile)
    table = {}
    for name, op in [('add_single', 'add_plain'), ('add_double', 'add'), ('mul_single', 'mul_plain'), ('mul_double', 'mul'), ('negate_single', 'negate')]:
        values = []
        for level in (1, 2, 3):
            s = (level, 1, 1); out = (level, 2 if op.startswith('mul') else 1, 1)
            ins = [s, s] if op in ('mul', 'add') else [s]
            values.append(p.lookup(op, ins, out))
        table['earth.'+name] = values
    basis = p.document['context']['rotation_basis']
    table['earth.rotate_single'] = [round(statistics.median(p.lookup('rotate_'+str(k), [(l, 1, 1)], (l, 1, 1)) for k in basis)) for l in (1, 2, 3)]
    table['earth.rescale_single'] = [p.lookup('rescale', [(l+1, 2, 1)], (l, 1, 1)) for l in (1, 2)]+[0]
    table['earth.modswitch_single'] = [p.lookup('modswitch', [(l+1, 1, 1)], (l, 1, 1)) for l in (1, 2)]+[0]
    table['earth.upscale_single'] = [p.lookup('upscale', [(l, 1, 1)], (l, 2, 1)) for l in (1, 2, 3)]
    table['earth.bootstrap_single'] = [management(p, (1, 1, 1), (l, 0, 0), vertex=True)[0] for l in (1, 2, 3)]
    profile = {'runtime': 'Lattigo', 'poly_deg': 32768, 'polynomialDegree': 32768,
               'bootstrapLevelLowerBound': 1, 'bootstrapLevelUpperBound': 3,
               'levelLowerBound': 1, 'levelUpperBound': 3, 'rescalingFactor': 45,
               'latencyTable': table, 'noiseTable': {}, 'c3_source_profile_sha256': p.sha256,
               'experiment': 'Measured logN15 platform data projected to the planners level-only table; rotation median across basis; bootstrap canonical input L1/S1. Final full plans are rescored with exact measured C3 cells.',
               'unused_entries': 'rescale/modswitch last array element0 is unreachable for a valid level3 schedule; these operations are indexed by OUTPUT level.'}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(profile, indent=2)+'\n')
    print('Prepared level-only projected planner profile; C3 fingerprint', p.sha256)


if __name__ == '__main__':
    main()
