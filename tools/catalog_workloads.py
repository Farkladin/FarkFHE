#!/usr/bin/env python3
"""Inventory real non-matrix workload sources; optionally verify MLIR parsing.

This does not import graphs, optimize schedules, or claim encrypted execution.
External repositories are discovery references, not pinned local checkouts.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
HEIR = ROOT / 'third_party/heir'
EXAMPLES = 'tests/Examples/'

# name, family, source, backend context, status, import work required
LOCAL = [
    ('mnist_mlp', 'ML inference', 'common/mnist/mnist.mlir', 'CKKS/Lattigo', 'active_target',
     ['tensor/packing lowering', 'CtPt weights and biases', 'polynomial ReLU']),
    ('lenet', 'ML inference', 'common/lenet/lenet.mlir', 'CKKS/OpenFHE', 'target_commented_out',
     ['tensor convolution/pooling lowering', 'CtPt weights and biases', 'polynomial ReLU']),
    ('lola_cnn', 'ML inference', 'common/lola.mlir', 'CKKS/Lattigo', 'active_target',
     ['tensor convolution lowering', 'CtPt weights and biases', 'activation lowering']),
    ('orion_mlp', 'ML inference', 'orion/mlp/mlp.mlir', 'CKKS/Lattigo', 'active_target_premanaged_ir',
     ['Orion linear-transform lowering', 'CtPt and rotation semantics', 'recover pre-management graph']),
    ('conv1d', 'ML kernel', 'common/conv1d_ncw.mlir', 'CKKS/Lattigo', 'active_target',
     ['tensor/packing lowering', 'CtPt filter operations']),
    ('conv2d', 'ML kernel', 'common/conv2d_nchw_padded.mlir', 'CKKS/Lattigo', 'active_target',
     ['tensor convolution/padding lowering', 'CtPt filter operations']),
    ('sigmoid', 'nonlinear arithmetic', 'common/sigmoid.mlir', 'CKKS/Lattigo', 'active_target',
     ['polynomial exp/division approximation', 'CtPt coefficients', 'tensor lowering']),
    ('composite_relu', 'nonlinear arithmetic', 'common/relu_composite.mlir', 'CKKS/Lattigo', 'active_target',
     ['composite polynomial lowering', 'CtPt coefficients', 'tensor lowering']),
    ('softmax', 'nonlinear arithmetic', 'lattigo/ckks/softmax/softmax.mlir', 'CKKS/Lattigo', 'active_target',
     ['softmax-to-cgf-softmax', 'polynomial approximation', 'CtPt and rotation semantics']),
    ('chebyshev', 'polynomial evaluation', 'orion/chebyshev/chebyshev.mlir', 'CKKS/Lattigo', 'active_target_premanaged_ir',
     ['Orion polynomial lowering', 'CtPt coefficients', 'recover pre-management graph']),
    ('batchnorm', 'ML kernel', 'common/batchnorm1d.mlir', 'CKKS/Lattigo', 'active_target',
     ['tensor lowering', 'CtPt constants', 'linear/shallow negative control']),
    ('box_blur', 'image processing', 'common/box_blur_16x16.mlir', 'BGV/OpenFHE or Lattigo', 'active_target',
     ['static loop/tensor lowering', 'integer/bitwidth semantics', 'shallow negative control']),
    ('roberts_cross', 'image processing', 'common/roberts_cross_16x16.mlir', 'BGV/OpenFHE or Lattigo', 'active_target',
     ['static loop/tensor lowering', 'integer/bitwidth semantics']),
    ('aes_sub_bytes', 'cryptography', 'common/aes/sub_bytes.mlir', 'TFHE/tfhe-rs', 'yosys_tagged_target',
     ['Boolean/bitwise lowering', 'TFHE noise and PBS model; C2 rescale is inapplicable']),
    ('aes_full', 'cryptography', 'tfhe_rust/src/main_aes.rs', 'TFHE/tfhe-rs', 'manual_yosys_binary',
     ['compose/unroll rounds and component MLIR', 'TFHE noise and PBS model; C2 rescale is inapplicable']),
]

EXTERNAL = [
    {'id': 'orion_resnet20', 'family': 'ML inference', 'scheme': 'CKKS',
     'url': 'https://github.com/baahl-nyu/orion/blob/main/examples/run_resnet.py',
     'note': 'ResNet20/CIFAR-10; residual joins. Preserve exported layout and public-weight operations.'},
    {'id': 'openfhe_logreg_training', 'family': 'ML training', 'scheme': 'CKKS',
     'url': 'https://github.com/openfheorg/openfhe-logreg-training-examples',
     'note': 'Nesterov accelerated gradient training; unroll actual training iterations and retain bootstrap trace.'},
    {'id': 'fhe_applications_sources_and_traces', 'family': 'ML/training/sorting traces', 'scheme': 'CKKS',
     'url': 'https://github.com/FHE-Applications/FHE-Applications',
     'trace_url': 'https://github.com/FHE-Applications/FHE-Applications/tree/master/trace',
     'note': 'HELR, ResNet20, Sorting and LSTM-named simplified RNN; README explicitly says it is not a full LSTM. Trace level is consumed depth (fresh=0), not remaining level. Reused addresses require SSA versioning; trace does not specify a full C2 scale contract.'},
    {'id': 'ckks_bitonic_sort', 'family': 'sorting', 'scheme': 'CKKS',
     'url': 'https://github.com/lorenzorovida/Lightweight-Sorting-In-Approximate-Homomorphic-Encryption',
     'note': 'Paper implementation of bitonic compare/swap using approximate ReLU in OpenFHE.'},
    {'id': 'fetch_by_similarity', 'family': 'private search', 'scheme': 'CKKS/OpenFHE reference',
     'url': 'https://github.com/fhe-benchmarking/fetch-by-similarity',
     'note': 'Use the open-source local submission, not a remote opaque backend, for graph extraction.'},
    {'id': 'aes_transciphering', 'family': 'cryptography', 'scheme': 'TFHE',
     'url': 'https://github.com/fhe-benchmarking/transciphering',
     'details_url': 'https://github.com/fhe-benchmarking/transciphering/blob/main/submission/README.md',
     'note': 'tfhe-rs AES-128 decryption reference. Reference supports toy/small/medium and maximum mini-workload; large and inner-product verification are not implemented by this reference.'},
    {'id': 'bert_mrpc', 'family': 'ML inference', 'scheme': 'FHE/desilofhe reference',
     'url': 'https://github.com/fhe-benchmarking/BERT',
     'note': 'BERT-Base/MRPC; begin with exported block traces. No full local model/dependency download or runtime execution performed.'},
]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--driver', type=Path, help='Optional full heir-opt; only parse/verify input MLIR.')
    p.add_argument('--output', type=Path, default=ROOT/'results/workload-catalog-2026-10-31/catalog.json')
    args = p.parse_args()
    revision = subprocess.run(['git', '-C', str(HEIR), 'rev-parse', 'HEAD'], check=True,
                              capture_output=True, text=True).stdout.strip()
    rows = []
    for name, family, source, scheme, status, needs in LOCAL:
        relative = EXAMPLES + source
        path = HEIR / relative
        contents = path.read_bytes()
        row = {'id': name, 'family': family, 'backend_context': scheme, 'upstream_target_status': status,
               'path': str(path.relative_to(ROOT)), 'source_bytes': len(contents),
               'sha256': hashlib.sha256(contents).hexdigest(),
               'source_url': f'https://github.com/google/heir/blob/{revision}/{relative}',
               'required_import_work': needs, 'farkfhe_graph_imported': False,
               'runtime_verified_this_task': False, 'parse_status': 'not_run'}
        if args.driver and path.suffix == '.mlir':
            result = subprocess.run([str(args.driver.resolve()), str(path), '-o', '/dev/null'],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=30)
            ok = result.returncode == 0 and not re.search(r'\b(?:error|fatal):', result.stderr)
            row['parse_status'] = 'passed' if ok else 'failed'
            if not ok: row['diagnostic'] = result.stderr[:2000]
        elif path.suffix != '.mlir':
            row['parse_status'] = 'not_mlir'
        rows.append(row)
        print(name, row['parse_status'], flush=True)
    report = {'schema': 'farkfhe.workload-catalog.v1', 'checked_date': '2026-10-31',
              'heir_revision': revision, 'heir_license': 'Apache-2.0',
              'driver_sha256': hashlib.sha256(args.driver.read_bytes()).hexdigest() if args.driver else None,
              'scope': 'Source inventory and optional MLIR parse verification; no FarkFHE import/optimization/encrypted-runtime claim.',
              'local_sources': rows, 'external_discovery_references': EXTERNAL,
              'external_revisions_pinned': False, 'external_sources_downloaded': False}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + '\n')
    if any(row['parse_status'] == 'failed' for row in rows): raise SystemExit(1)


if __name__ == '__main__': main()
