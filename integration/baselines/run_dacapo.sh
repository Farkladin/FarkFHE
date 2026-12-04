#!/bin/bash
# Run inside the pinned offline container. The sequence is the Earth portion of
# tools/optimizer.cpp's --dacapo pipeline, stopping before CKKS/HEVM lowering.
set -u
pipeline='builtin.module(func.func(remove-bootstrap,bypass-detection{waterline=40 threshold=0.5},candidate-selection{waterline=40 output_val=10},dacapo-planner{waterline=40 output_val=10},bootstrapping-placement,proactive-rescaling{waterline=40 output_val=10},early-modswitch),canonicalize,cse)'
profile=${1:-management-profile.json}
prefix=${2:-dacapo}
shift "$(( $# >= 2 ? 2 : $# ))"
if [ "$#" -eq 0 ]; then set -- conv1d conv2d sigmoid relu mnist batchnorm; fi
for name in "$@"; do
  TIMEFORMAT='FARKFHE_PROCESS_SECONDS %R'
  { time timeout 180 /opt/dacapo-build/bin/hecate-opt "/data/shared/$name.mlir" \
      "--ckks-config=/data/shared/$profile" \
      "--pass-pipeline=$pipeline" --mlir-print-op-generic --mlir-timing \
      -o "/data/$prefix-$name.mlir"; } > "/data/$prefix-$name.log" 2>&1
  code=$?
  echo "$code" > "/data/$prefix-$name.exit"
  echo "$name exit=$code"
done
