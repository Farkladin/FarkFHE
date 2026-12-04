# Upstream planning baselines

Pinned, unmodified algorithm sources:

- https://github.com/cmu-cryptosystems/Orbit at `ec4c2a3ef98ef2f6811772c3834f3f27e1b2c6ad`
- https://github.com/corelab-src/dacapo at `4616402710f39df3e5f5bd7930a6c036025aaac3`

Clone them into `third_party/orbit` and `third_party/dacapo`, then check out these
commits. This compiler/planning experiment does not execute encrypted inference.
`tools/compare_orbit_domain.py` runs both optimizers sequentially, retains
validated incumbents through an action journal, and times independent export
and verification separately. `--seed-policy rescale-greedy` is a restricted
level-3 initializer for the large pilots, not a general optimization oracle.

## Python

```sh
python3.13 -m venv .venv-baselines
.venv-baselines/bin/python -m pip install -r integration/baselines/requirements.txt
cd third_party/orbit
MPLCONFIGDIR=/tmp/farkfhe-matplotlib ../../.venv-baselines/bin/python -m pytest
```

Gurobi's bundled license is size-limited; it handled the compressed graphs, but
the uncompressed MNIST run was rejected. This was not an infeasibility result.
Only numpy/matplotlib dependency versions were changed for Python 3.13 support.

## DaCapo compiler

```sh
docker build -f integration/baselines/Dockerfile.dacapo -t farkfhe-dacapo:46164027 .
```

The Dockerfile builds the original compiler with LLVM/MLIR 18.1.3 and SEAL 4.0.0.
The upstream setup asks for LLVM 18.1.2; record this patch-version deviation.
No algorithm compatibility patch was needed. The image context excludes the
workspace except DaCapo sources, and excludes `.git`.

On the recorded host, the daemon could not fetch registry metadata. The optional
`fetch_ubuntu_image.py` downloads Canonical's public arm64 Ubuntu OCI image using
the host network, verifies all SHA256 digests and creates a Docker-load archive:

```sh
python3 integration/baselines/fetch_ubuntu_image.py
docker load -i .tools/baselines/ubuntu-24.04/image.tar
docker build --build-arg UBUNTU_IMAGE=farkfhe-ubuntu:24.04 \
  -f integration/baselines/Dockerfile.dacapo -t farkfhe-dacapo:46164027 .
```

## Shared input and execution

First generate the six source lowerings with `tools/import_heir_workloads.py`.

```sh
python3 tools/prepare_external_comparison.py
python3 tools/run_orbit_comparison.py
python3 tools/run_orbit_comparison.py --no-compress --cases sigmoid relu mnist
cp integration/baselines/run_dacapo.sh results/baselines-2026-10-31/run_dacapo.sh
docker run --rm --network none --entrypoint /bin/bash \
  -v "$PWD/results/baselines-2026-10-31:/data" \
  farkfhe-dacapo:46164027 /data/run_dacapo.sh
python3 tools/summarize_dacapo_comparison.py
```

`run_dacapo.sh` uses precisely the Earth planning passes in the native `--dacapo`
pipeline, stopping before CKKS/HEVM lowering. Its process timers run inside the
container and exclude image startup. Public values are opaque SSA IDs with an
explicit RMS proxy, rather than an executable constant store. The bridge checks
operation sequence, dependency edges and output against the SSA exporter.

`run_orbit.py` calls the same upstream load/squash/compress/partition/ILP/decode/
write functions as the CLI and retains the decoded plan when its writer fails.
Such an in-memory result is explicitly marked in the report. The `--no-compress`
fallback corresponds to the upstream supported option, rather than an algorithm
patch. Emitted plans are reparsed and checked with `evaluate_earth.py`.

The target-normalization adapter preserves all outgoing use states;
the native evaluator and dedicated regression check this invariant. Local ILPs
always use the actual common fixed price, and report core/halo/proxy sizes,
factor rows, local calls, accepted changes and termination separately.

## Asymmetric controlled kernels

`tools/generate_asymmetric_workloads.py` generates matched nonlinear recurrences
with equal operations and different cross-round lags. They are synthetic kernels,
not imported application workloads. `tools/benchmark_asymmetric_orbit.py` runs
the upstream optimizer and records structural evidence even on solver failure.
`tools/audit_orbit_benchmarks.py` audits the shipped CompPart/ResNet/SqueezeNet
graphs without solving them. The explicit base variable count follows VarPool;
it excludes solver-internal presolve variables.

The optional `--source-json` check evaluates ideal arithmetic in two finite
fields. It catches dependency, rotation and multiplicity changes, treating
management as value preserving. This is not a symbolic equivalence proof or a
CKKS precision check. The controlled source has no opaque public constants.

## Local licensing diagnostic

The official [Orbit artifact](https://zenodo.org/records/21815580) declares BSD
3-Clause. Gurobi Optimizer is a separate proprietary dependency; pip's bundled
license limits model size. `probe_solver_license.py` checks local 2000/2001
variable/row boundaries and reconstructs the failed Orbit partition without
reading or logging credentials.

## Orbit with the FarkFHE SciPy/HiGHS backend

`run_orbit.py --solver highs --ilp-seconds 60` routes Orbit partition solves to
`orbit_highs.py`. It reuses FarkFHE's IntegerModel/sparse arrays/primal checks and
the upstream Orbit objective builder and decoder. The runtime dependency list
`requirements-highs.txt` does not include Gurobi. Use `--solver gurobi` for the
original backend. The HiGHS port serializes native solves and uses one solver
thread; do not compare its timing to a multi-threaded Gurobi run as a controlled
solver speedup. Limits are per I/O-budget partition request, shared across any
bypass boundary enumeration and final selected-boundary re-solve.

Indicators are translated using finite bounds. The additional rescale auxiliary
bound `r<=Lmax-1` is implied for edges and non-bootstrap nodes; bootstrap-node r
can be zero without changing states or increasing its nonnegative objective.
Original active indicators are checked again on the rounded integer primal.

The adapted Orbit formulation's BSD-3-Clause notice is retained in
`ORBIT_LICENSE.txt`. The upstream repository itself is left unmodified.
