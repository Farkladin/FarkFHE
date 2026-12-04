#!/usr/bin/env python3
"""Prepare identical normalized Earth inputs for upstream planning baselines."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'integration/baselines'))
from heir_to_earth import convert, earth, c2_instance
from import_heir_workloads import CASES, graph_statistics
import c2_reference as c2


def main():
    folder = ROOT / 'results/baselines-2026-10-31/shared'
    folder.mkdir(parents=True, exist_ok=True)
    inputs = ROOT / 'results/nonmatrix-2026-10-31'
    rows = []
    imports = []
    for name in ['conv1d', 'conv2d', 'sigmoid', 'relu', 'mnist', 'batchnorm']:
        doc = convert(inputs / f'{name}.secret.mlir', CASES[name][1], inputs / f'{name}.dag.json')
        instance = c2_instance(doc)
        c2.Instance.from_dict(instance)
        (folder / f'{name}.json').write_text(json.dumps(doc, indent=2) + '\n')
        (folder / f'{name}.mlir').write_text(earth(doc))
        (folder / f'{name}.c2.json').write_text(json.dumps(instance, indent=2) + '\n')
        row = {'name': name, 'source_operations': doc['source_cipher_operations'],
               'normalized_cipher_nodes': len(instance['nodes']),
               'source_sha256': doc['source_sha256']}
        rows.append(row)
        imports.append({**row, 'status': 'imported', 'import_seconds': 0,
            'graph': graph_statistics([{**node, 'origin_op': 'external_normalized'} for node in instance['nodes']])})
        print(row)
    # Both compilers load this same table. Tick values have no wall-time meaning.
    operations = ['add_single', 'add_double', 'mul_single', 'mul_double', 'rotate_single',
                  'negate_single', 'rescale_single', 'bootstrap_single', 'modswitch_single', 'upscale_single']
    table = {f'earth.{op}': ([1000] * 3 if op == 'bootstrap_single' else [1] * 3 if op == 'rescale_single' else [0] * 3) for op in operations}
    profile = {'runtime': 'Lattigo', 'poly_deg': 8192, 'polynomialDegree': 8192,
               'bootstrapLevelLowerBound': 1, 'bootstrapLevelUpperBound': 3,
               'levelLowerBound': 1, 'levelUpperBound': 3, 'rescalingFactor': 40,
               'latencyTable': table, 'noiseTable': {},
               'experiment': 'Synthetic low-budget management-only ablation. 40-bit scales, fixed bootstrap 1000, rescale 1. Not a measured hardware profile.'}
    (folder / 'management-profile.json').write_text(json.dumps(profile, indent=2) + '\n')
    (folder / 'inputs.json').write_text(json.dumps({'rows': rows, 'scale_contract': 'Native tools: Sw=40, Sf=40, Lmax=3; C2 grid uses 40-bit units. Native feasibility sets differ; do not claim certified common optimum.'}, indent=2) + '\n')
    (folder / 'imports.json').write_text(json.dumps({'rows': imports,
        'timing': 'import_seconds=0 placeholder: original source lowering was measured in the nonmatrix experiment, not timed again here.'}, indent=2) + '\n')


if __name__ == '__main__':
    main()
