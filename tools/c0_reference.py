"""C0 integer model and validated SciPy/HiGHS reference adapter.

The on-disk instance is JSON. The dependency-free C++ engine receives the same
normalized instance through the FARKFHE_C0 v1 text transport, without a shell.
"""

from __future__ import annotations

import hashlib
import heapq
import json
import math
import platform
import subprocess
import sys
import time
import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import scipy
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_array

INT32_MAX = 2**31 - 1
VALIDATION_TOLERANCE = 1e-6
SCHEMA = "farkfhe.c0.v1"


def integer(value, name, lower=0, upper=INT32_MAX):
    if type(value) is not int or not lower <= value <= upper:
        raise ValueError(f"{name} must be an integer in [{lower}, {upper}]")
    return value


def fields(value, allowed, name):
    if not isinstance(value, dict) or set(value) - set(allowed):
        raise ValueError(f"invalid/unknown fields in {name}")


@dataclass(frozen=True)
class Node:
    predecessors: tuple[int, ...]
    consume: int
    eligible: bool
    fresh: int | None


@dataclass(frozen=True)
class Instance:
    nodes: tuple[Node, ...]
    reset: int
    minimum: int
    sink_minimum: int
    topo: tuple[int, ...]
    sinks: tuple[int, ...]

    @classmethod
    def from_dict(cls, document):
        fields(document, ["schema", "parameters", "nodes"], "instance")
        if document.get("schema") != SCHEMA:
            raise ValueError(f"expected instance schema {SCHEMA}")
        parameters = document.get("parameters")
        fields(parameters, ["reset_level", "bootstrap_input_min", "sink_output_min"], "parameters")
        reset = integer(parameters.get("reset_level"), "reset_level")
        minimum = integer(parameters.get("bootstrap_input_min", 0), "bootstrap_input_min")
        sink_minimum = integer(parameters.get("sink_output_min", 0), "sink_output_min")
        records = document.get("nodes")
        if not isinstance(records, list) or len(records) >= 2**32 - 1:
            raise ValueError("nodes must be a list with fewer than 2**32-1 nodes")
        nodes = []
        for i, record in enumerate(records):
            fields(record, ["predecessors", "consume", "bootstrap_eligible", "fresh_input_level"], f"node {i}")
            predecessors = record.get("predecessors")
            if not isinstance(predecessors, list):
                raise ValueError("predecessors must be a list")
            predecessors = tuple(sorted(set(integer(p, "predecessor", 0, len(records) - 1)
                                            for p in predecessors)))
            consume = integer(record.get("consume", 0), "consume")
            eligible = record.get("bootstrap_eligible", False)
            if type(eligible) is not bool:
                raise ValueError("bootstrap_eligible must be boolean")
            if not predecessors:
                fresh = integer(record.get("fresh_input_level"), "fresh_input_level")
            else:
                if "fresh_input_level" in record:
                    raise ValueError("only source nodes can have fresh_input_level")
                fresh = None
            nodes.append(Node(predecessors, consume, eligible, fresh))
        successors = [[] for _ in nodes]
        indegrees = [len(node.predecessors) for node in nodes]
        for i, node in enumerate(nodes):
            for pred in node.predecessors:
                successors[pred].append(i)
        ready = [i for i, degree in enumerate(indegrees) if degree == 0]
        heapq.heapify(ready)
        topo = []
        while ready:
            i = heapq.heappop(ready)
            topo.append(i)
            for succ in successors[i]:
                indegrees[succ] -= 1
                if indegrees[succ] == 0:
                    heapq.heappush(ready, succ)
        if len(topo) != len(nodes):
            raise ValueError("instance graph contains a cycle")
        return cls(tuple(nodes), reset, minimum, sink_minimum, tuple(topo),
                   tuple(i for i, succs in enumerate(successors) if not succs))

    def as_dict(self):
        nodes = []
        for node in self.nodes:
            record = {"predecessors": list(node.predecessors), "consume": node.consume,
                      "bootstrap_eligible": node.eligible}
            if node.fresh is not None:
                record["fresh_input_level"] = node.fresh
            nodes.append(record)
        return {"schema": SCHEMA, "parameters": {"reset_level": self.reset,
                "bootstrap_input_min": self.minimum, "sink_output_min": self.sink_minimum},
                "nodes": nodes}

    def transport(self):
        lines = ["FARKFHE_C0 1", f"{self.reset} {self.minimum} {self.sink_minimum} {len(self.nodes)}"]
        for node in self.nodes:
            values = [node.consume, int(node.eligible), node.fresh if node.fresh is not None else -1,
                      len(node.predecessors), *node.predecessors]
            lines.append(" ".join(map(str, values)))
        return "\n".join(lines) + "\n"

    def digest(self):
        canonical = json.dumps(self.as_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()


class Engine:
    def __init__(self, path):
        self.path = str(Path(path).resolve(strict=True))
        self.sha256 = hashlib.sha256(Path(self.path).read_bytes()).hexdigest()

    def run(self, instance, *arguments, input_suffix=""):
        started = time.perf_counter()
        completed = subprocess.run([self.path, *map(str, arguments)], input=instance.transport() + input_suffix,
                                   text=True, capture_output=True, check=False)
        if completed.returncode:
            raise RuntimeError(f"C++ validation failed: {completed.stderr.strip()}")
        result = json.loads(completed.stdout)
        if not isinstance(result, dict) or result.get("schema") != getattr(instance, "result_schema", "farkfhe.c0.result.v1"):
            raise RuntimeError("unsupported C++ engine response schema")
        result["wall_seconds"] = time.perf_counter() - started
        return result

    def evaluate(self, instance, bits):
        if len(bits) != len(instance.nodes) or any(type(bit) is not bool for bit in bits):
            raise ValueError("placement must contain exactly one boolean per node")
        return self.run(instance, "evaluate", "".join("1" if bit else "0" for bit in bits) or "-")

    def placement_token(self, bits):
        return "".join("1" if bit else "0" for bit in bits) or "-"


class IntegerModel:
    def __init__(self):
        self.names, self.lower, self.upper, self.objective = [], [], [], []
        self.rows = []
        self.levels = []
        self.bootstraps = []

    def variable(self, name, upper, lower=0, cost=0):
        i = len(self.names)
        self.names.append(name)
        self.lower.append(lower)
        self.upper.append(upper)
        self.objective.append(cost)
        return i

    def row(self, name, terms, lower=-math.inf, upper=math.inf):
        self.rows.append((name, {i: value for i, value in terms.items() if value}, lower, upper))

    def arrays(self):
        row_ids, column_ids, values = [], [], []
        for r, (_, terms, _, _) in enumerate(self.rows):
            for c, value in terms.items():
                row_ids.append(r)
                column_ids.append(c)
                values.append(float(value))
        matrix = coo_array((values, (row_ids, column_ids)),
                           shape=(len(self.rows), len(self.names))).tocsc()
        constraints = (LinearConstraint(matrix, [r[2] for r in self.rows], [r[3] for r in self.rows])
                       if self.rows else None)
        return dict(c=np.asarray(self.objective, dtype=float),
                    integrality=np.ones(len(self.names), dtype=np.uint8),
                    bounds=Bounds(self.lower, self.upper), constraints=constraints)

    def as_dict(self):
        finite = lambda x: x if math.isfinite(x) else None
        return {"schema": "farkfhe.integer-model.v1", "objective_sense": "minimize",
                "variables": [{"name": n, "lower": l, "upper": u, "integer": True, "cost": c}
                              for n, l, u, c in zip(self.names, self.lower, self.upper, self.objective)],
                "constraints": [{"name": n, "terms": {self.names[i]: v for i, v in terms.items()},
                                 "lower": finite(l), "upper": finite(u)} for n, terms, l, u in self.rows]}


def build_model(instance):
    """Exact min joins and exact conditional reset; no relaxed level slack."""
    model = IntegerModel()
    input_bounds = [0] * len(instance.nodes)
    output_bounds = [0] * len(instance.nodes)
    for i in instance.topo:
        node = instance.nodes[i]
        input_bounds[i] = (node.fresh if node.fresh is not None else
                           min(output_bounds[p] for p in node.predecessors))
        raw_bound = max(0, input_bounds[i] - node.consume)
        output_bounds[i] = max(raw_bound, instance.reset if node.eligible else 0)
    for i, node in enumerate(instance.nodes):
        incoming = model.variable(f"input_{i}", input_bounds[i], node.fresh or 0)
        raw = model.variable(f"raw_{i}", max(0, input_bounds[i] - node.consume))
        outgoing = model.variable(f"output_{i}", output_bounds[i])
        bootstrap = model.variable(f"bootstrap_{i}", int(node.eligible), cost=1)
        model.levels.append((incoming, raw, outgoing))
        model.bootstraps.append(bootstrap)
    for i, node in enumerate(instance.nodes):
        incoming, raw, outgoing = model.levels[i]
        bootstrap = model.bootstraps[i]
        model.row(f"consume_{i}", {incoming: 1, raw: -1}, node.consume, node.consume)
        model.row(f"bootstrap_input_{i}", {raw: 1, bootstrap: -instance.minimum}, 0)
        big_m = max(input_bounds[i], instance.reset)
        model.row(f"no_reset_upper_{i}", {outgoing: 1, raw: -1, bootstrap: -big_m}, upper=0)
        model.row(f"no_reset_lower_{i}", {outgoing: 1, raw: -1, bootstrap: big_m}, lower=0)
        model.row(f"reset_upper_{i}", {outgoing: 1, bootstrap: big_m}, upper=instance.reset + big_m)
        model.row(f"reset_lower_{i}", {outgoing: 1, bootstrap: -big_m}, lower=instance.reset - big_m)
        if len(node.predecessors) == 1:
            pred = model.levels[node.predecessors[0]][2]
            model.row(f"single_input_{i}", {incoming: 1, pred: -1}, 0, 0)
        elif node.predecessors:
            selectors = []
            for p in node.predecessors:
                pred = model.levels[p][2]
                selected = model.variable(f"minimum_{p}_{i}", 1)
                selectors.append(selected)
                model.row(f"min_upper_{p}_{i}", {incoming: 1, pred: -1}, upper=0)
                m = output_bounds[p]
                model.row(f"min_lower_{p}_{i}", {incoming: 1, pred: -1, selected: -m}, lower=-m)
            model.row(f"min_choice_{i}", {s: 1 for s in selectors}, 1, 1)
    for i in instance.sinks:
        model.row(f"sink_{i}", {model.levels[i][2]: 1}, lower=instance.sink_minimum)
    if not model.names:
        model.variable("empty_instance", 0)
    return model


def finite_or_none(value):
    return float(value) if value is not None and math.isfinite(value) else None


def backend_version():
    # Metadata only; solving uses the public scipy.optimize.milp API.
    try:
        from scipy.optimize._highspy import _core
        return ".".join(str(getattr(_core, f"HIGHS_VERSION_{part}"))
                        for part in ("MAJOR", "MINOR", "PATCH"))
    except (ImportError, AttributeError):
        return None


def backend_default_tolerances():
    try:
        from scipy.optimize._highspy import _core
        highs = _core._Highs()
        return {name: float(highs.getOptionValue(name)[1]) for name in (
            "mip_feasibility_tolerance", "primal_feasibility_tolerance",
            "dual_feasibility_tolerance", "mip_abs_gap")}
    except (ImportError, AttributeError, TypeError, ValueError):
        return None


def validate_integer_primal(model, result, tolerance):
    x = np.asarray(result.x, dtype=float)
    if x.shape != (len(model.names),) or not np.all(np.isfinite(x)):
        raise RuntimeError("solver returned malformed/nonfinite primal variables")
    rounded = np.rint(x)
    if np.any(np.abs(x - rounded) > tolerance):
        raise RuntimeError("solver primal variables violate integrality tolerance")
    if np.any(rounded < np.asarray(model.lower)) or np.any(rounded > np.asarray(model.upper)):
        raise RuntimeError("rounded primal variables violate bounds")
    # Exact integer arithmetic checks all rows after rounding. Do not let a
    # tiny binary residual multiplied by big-M pass as a valid solution.
    integers = [int(v) for v in rounded]
    for name, terms, lower, upper in model.rows:
        value = sum(coefficient * integers[i] for i, coefficient in terms.items())
        if not lower <= value <= upper:
            raise RuntimeError(f"rounded solver solution violates {name}")
    return integers


def validate_primal_objective(model, result, integers, tolerance):
    """Check reported objective against raw x, then return exact rounded cost.

    A binary residual within integrality tolerance can be amplified by a large
    integer price. Feasibility is still checked on exact rounded integer rows;
    do not mistake that price-scaled residual for a different native cost.
    """
    raw = math.fsum(float(c)*float(x) for c,x in zip(model.objective,result.x))
    reported = finite_or_none(getattr(result, 'fun', None))
    if reported is None or not math.isfinite(raw) or abs(reported-raw)>tolerance+16*math.ulp(raw):
        raise RuntimeError('solver objective disagrees with its raw primal')
    return sum(c*v for c,v in zip(model.objective,integers))


def validate_incumbent(instance, model, result, engine, tolerance):
    integers = validate_integer_primal(model, result, tolerance)
    bits = [bool(integers[i]) for i in model.bootstraps]
    checked = engine.evaluate(instance, bits)
    expected_levels = [[integers[c] for c in columns] for columns in model.levels]
    if not checked["feasible"] or checked["levels"] != expected_levels:
        raise RuntimeError("ILP solution disagrees with independent C++ level evaluator")
    objective = sum(bits)
    if validate_primal_objective(model,result,integers,tolerance) != objective:
        raise RuntimeError("solver objective disagrees with validated bootstrap count")
    return objective, bits, checked


def solve(instance, engine, *, time_limit=60.0, node_limit=None, presolve=True,
          model=None, solver=milp, validator=None, placement_field="bootstraps",
          feasibility_oracle=True, baseline_arguments=("optimize", "greedy", 0, 0), threads=None):
    if not math.isfinite(time_limit) or time_limit < 0:
        raise ValueError("time_limit must be finite and nonnegative")
    if node_limit is not None:
        integer(node_limit, "node_limit", upper=2**63 - 1)
    model = model or build_model(instance)
    options = {"time_limit": time_limit, "mip_rel_gap": 0.0, "presolve": bool(presolve)}
    if threads is not None:
        integer(threads, 'threads', lower=1)
        options['threads'] = threads
    if node_limit is not None:
        options["node_limit"] = node_limit
    arrays = model.arrays()
    started = time.perf_counter()
    with warnings.catch_warnings():
        warnings.filterwarnings('ignore', message='Unrecognized options detected.*', category=RuntimeWarning)
        result = solver(**arrays, options=options)
    runtime = time.perf_counter() - started
    bound = finite_or_none(getattr(result, "mip_dual_bound", None))
    gap = finite_or_none(getattr(result, "mip_gap", None))
    count = bits = validation = None
    if getattr(result, "x", None) is not None:
        count, bits, validation = (validator or validate_incumbent)(
            instance, model, result, engine, VALIDATION_TOLERANCE)
    reported_bound = bound
    bound_issue = None
    reported_objective = finite_or_none(getattr(result, 'fun', None))
    if bound is not None and count is not None and bound > count + VALIDATION_TOLERANCE:
        if (reported_objective is not None and reported_objective-count>VALIDATION_TOLERANCE
                and bound<=reported_objective+VALIDATION_TOLERANCE):
            # The exact feasible incumbent contradicts this numerical bound.
            # Retain the incumbent, but do not use/round/clamp the bound or
            # certify optimality from it. Preserve the solver value for audit.
            bound = None
            bound_issue = 'reported bound exceeds the exact rounded-primal incumbent'
        else:raise RuntimeError("solver lower bound exceeds its validated incumbent")
    certified = (result.status == 0 and count is not None and bound is not None
                 and abs(count - bound) <= VALIDATION_TOLERANCE
                 and gap is not None and 0 <= gap <= VALIDATION_TOLERANCE)
    statuses = {0: "optimal" if certified else "solver_optimal_uncertified",
                1: "limit_feasible" if count is not None else "limit_no_incumbent",
                2: "infeasible", 3: "unbounded", 4: "solver_error"}
    # A0 independently decides feasibility in these monotone level-only models.
    seed = engine.run(instance, *baseline_arguments)
    if (result.status == 2 and seed["feasible"]) or (feasibility_oracle and count is not None and not seed["feasible"]):
        raise RuntimeError("ILP feasibility contradicts maximal-level C++ scheduler")
    if result.status in (3, 4) or result.status not in statuses:
        raise RuntimeError(f"placement solver failure: {result.message}")
    return {"backend": "scipy.optimize.milp/HiGHS", "scipy_version": scipy.__version__,
            "highs_version": backend_version(), "solver_status": int(result.status),
            "status": statuses[result.status], "message": str(result.message),
            "certified_optimal": certified, "incumbent_objective": count,
            "best_bound": bound, "mip_gap": gap, placement_field: bits,
            "reported_solver_bound":reported_bound,"reported_solver_objective":reported_objective,
            "bound_issue":bound_issue,
            "validation": validation, "runtime_seconds": runtime,
            "mip_node_count": finite_or_none(getattr(result, "mip_node_count", None)),
            "options": options, "validation_tolerance": VALIDATION_TOLERANCE,
            "backend_default_tolerances": backend_default_tolerances(),
            "model_variables": len(model.names), "model_constraints": len(model.rows),
            "baseline_feasible": seed["feasible"],
            "baseline_is_feasibility_oracle": feasibility_oracle}


def optimality_gap(heuristic_cost, reference, feasible_upper_bound=None):
    if heuristic_cost is None:
        return {"absolute": None, "relative": None, "absolute_interval": None}
    lower = reference["best_bound"]
    if lower is not None and lower > heuristic_cost + VALIDATION_TOLERANCE:
        raise RuntimeError("solver lower bound exceeds a validated heuristic solution")
    if reference["certified_optimal"]:
        optimum = reference["incumbent_objective"]
        difference = heuristic_cost - optimum
        if difference < 0:
            raise RuntimeError("heuristic beat a claimed optimum: model mismatch")
        return {"absolute": difference,
                "relative": difference / optimum if optimum else None,
                "absolute_interval": [difference, difference]}
    uppers = [heuristic_cost]
    if reference["incumbent_objective"] is not None:
        uppers.append(reference["incumbent_objective"])
    if feasible_upper_bound is not None:
        uppers.append(feasible_upper_bound)
    upper = min(uppers)
    lower = max(0.0, lower) if lower is not None else 0.0
    if lower > upper + VALIDATION_TOLERANCE:
        raise RuntimeError("reference bound interval is inconsistent")
    return {"absolute": None, "relative": None,
            "absolute_interval": [max(0, heuristic_cost - upper), max(0, heuristic_cost - lower)]}


def benchmark(instance, engine, *, time_limit=60.0, node_limit=None,
              max_evaluations=100000, max_neutral_moves=8, model=None,
              model_name="C0", validator=None, placement_field="bootstraps",
              objective_field="bootstrap_count", modes=None, initial_placement=None,
              chain_depth=5, chain_beam_width=6, chain_candidates=16):
    integer(max_evaluations, "max_evaluations", upper=2**63 - 1)
    integer(max_neutral_moves, "max_neutral_moves", upper=2**63 - 1)
    chain = chain_configuration(chain_depth, chain_beam_width, chain_candidates)
    if initial_placement is not None and not engine.evaluate(instance, initial_placement)["feasible"]:
        raise ValueError("initial placement must be feasible for the shared model")
    reference = solve(instance, engine, time_limit=time_limit, node_limit=node_limit, model=model,
                      validator=validator, placement_field=placement_field)
    heuristics = {}
    for mode in (modes if modes is not None else ["greedy", "cleanup", "pairs", "shifts", "chain"]):
        arguments = ["optimize", mode, max_evaluations, max_neutral_moves,
                     chain_depth, chain_beam_width, chain_candidates]
        if initial_placement is not None:
            arguments.append(engine.placement_token(initial_placement))
        result = engine.run(instance, *arguments)
        if result["feasible"] != reference["baseline_feasible"]:
            raise RuntimeError("heuristic result disagrees with model feasibility")
        if result["feasible"] and not engine.evaluate(instance, result[placement_field])["feasible"]:
            raise RuntimeError("heuristic returned an invalid placement")
        heuristics[mode] = result
    upper_candidates = [r[objective_field] for r in heuristics.values() if r["feasible"]]
    if reference["incumbent_objective"] is not None:
        upper_candidates.append(reference["incumbent_objective"])
    upper = min(upper_candidates) if upper_candidates else None
    for result in heuristics.values():
        result["optimality_gap"] = optimality_gap(
            result[objective_field] if result["feasible"] else None, reference, upper)
    return {"schema": f"farkfhe.{model_name.lower()}.benchmark.v1", "instance_sha256": instance.digest(),
            "instance": instance.as_dict(), "model": model_name, "reference": reference,
            "heuristics": heuristics, "configuration": {"max_evaluations": max_evaluations,
            "max_neutral_moves": max_neutral_moves, "chain": chain,
            "initial_placement": initial_placement}, "environment": {"python": sys.version,
            "platform": platform.platform(), "machine": platform.machine()},
            "engine": {"path": engine.path, "binary_sha256": engine.sha256},
            "certification": "Solver optimality under reported numerical tolerances; integer primal and C++ recurrence validated, not a formal proof artifact."}


def chain_configuration(depth, beam, candidates):
    integer(depth, "chain_depth", lower=1, upper=16)
    integer(beam, "chain_beam_width", lower=1, upper=64)
    integer(candidates, "chain_candidates", lower=1, upper=1024)
    return {"max_depth": depth, "beam_width": beam, "candidate_limit": candidates,
            "radius": 6, "max_visited_states": 4096}
