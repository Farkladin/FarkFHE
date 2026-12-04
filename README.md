# FarkFHE

FarkFHE is an experimental C++20 prototype for trying out ideas about bootstrap placement and CKKS level and scale management on arithmetic graphs.

This repository shares the idea and makes the source code public for anyone who wants to inspect it or try it out. It is an informal coding experiment intended to test an idea. It makes no claim of a formal academic contribution. **The implementation and its behavior are still under review and verification.**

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
