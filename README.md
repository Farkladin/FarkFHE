# FarkFHE

FarkFHE is an experimental C++20 prototype for trying out ideas about bootstrap placement and CKKS level and scale management on arithmetic graphs.

This repository shares the idea and makes the source code public for anyone who wants to inspect it or try it out. It is an informal coding experiment intended to test an idea. It makes no claim of a formal academic contribution.

**The implementation and its behavior are still under review and verification.**

## Performance

### Measured CKKS evaluation

The October 30, 2026 experiments compared FarkFHE's greedy and optimized C2 schedules on the same inputs, keys, and parameters. HEIR emitted Go code for Lattigo v6.1.0. Measurements used an Apple M3 Pro, `logN = 14`, and a 45-bit scale. Evaluation times are medians after one warmup, with five runs per matrix workload and three for the chain. Key generation, encryption, and decryption were timed separately.

| Workload | Greedy (ms) | Optimized (ms) | Speedup | Bootstraps (greedy → optimized) | Rescales (greedy → optimized) | Optimized max absolute error |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2×2 matrix multiply | 38.26 | 34.39 | 1.11× | 0 → 0 | 8 → 4 | 1.86e-10 |
| 4×4 matrix multiply | 303.02 | 262.59 | 1.15× | 0 → 0 | 64 → 16 | 4.58e-10 |
| Four-bootstrap chain | 4,641.93 | 1,214.35 | 3.82× | 4 → 1 | 4 → 4 | 1.39e-08 |

Each matrix entry was represented by one ciphertext with eight independent lanes.

### Large-DAG planning and estimated evaluation

The December 4, 2026 reevaluation used a 900-second planning budget per workload and one HiGHS thread per run. FarkFHE used C3 BFS12 with Orbit for local subproblems, a shared initial schedule, and a two-second limit per local solve. Those runs shared the host with other jobs. The standalone Orbit+HiGHS rerun processed one workload at a time with a 1% relative MIP gap.

| Workload | FarkFHE planning wall time (s) | FarkFHE estimated evaluation (s) | Orbit+HiGHS planning wall time (s) | Orbit+HiGHS estimated evaluation (s) |
| --- | ---: | ---: | ---: | ---: |
| ResNetReLU16k | 166.2 | 1,825.34 | 818.4 | 1,719.14 |
| SqueezeNetReLU16k | 901.1 | 6,877.92 | 900.3 | No complete plan at deadline |
| VGG16ReLU16k | 902.4 | 19,709.07 | 900.6 | No complete plan at deadline |
| multi-net-service | 903.0 | 38,762.41 | 908.1 | 49,813.19 (in-memory plan only) |

Planning wall time is observed process time, including any deadline handling. All FarkFHE rows produced validated Earth MLIR. The same calibrated C3 operation-cost profile was used to estimate CKKS evaluation time for both planners.

## Build and run

Use CMake 3.20 or later and a C++20 compiler.

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --parallel
ctest --test-dir build --output-on-failure
./build/FarkFHE
```

The core engine and demo use the C++ standard library. CMake also enables the optional integer linear programming (ILP) reference tests when it finds Python with SciPy.

## Try the reference solvers

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-ilp.txt

python tools/solve_c0.py examples/c0/fork.json --engine build/farkfhe-c0
python tools/solve_c1.py examples/c1/split_saves_cost.json --engine build/farkfhe-c1
python tools/solve_c2.py examples/c2/rescale_after_add.json --engine build/farkfhe-c2
```

To run the optional reference tests through CTest, configure the build with `-DPython3_EXECUTABLE="$(command -v python)"` while the virtual environment is active.

## Source layout

- `FarkFHE/Placement/` contains the C++ engine for bootstrap count, weighted bootstrap cost, and joint level and scale scheduling.
- `tools/` contains the command-line adapters, Python reference solvers, and experiment scripts.
- `examples/` and `tests/` contain sample inputs and regression tests.
- `integration/` contains the HEIR overlay and adapters for the Orbit and DaCapo baselines. These integrations use separate upstream checkouts. The baseline setup is documented in [the integration guide](integration/baselines/README.md).
