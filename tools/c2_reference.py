"""Joint integer level/log-scale model with explicit per-use management."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
import platform
import subprocess
import sys
import tempfile

import c0_reference as common
import c1_reference as c1

SCHEMA = "farkfhe.c2.v1"
PARAMETERS = ("level_max", "scale_min", "scale_max", "rescale_bits", "bootstrap_scale",
              "bootstrap_input_min", "sink_level_min", "sink_scale_min", "sink_scale_max", "capacity_margin", "bootstrap_scale_max")
OPERATIONS = ("source", "identity", "add", "mul", "mul_plain")


@dataclass(frozen=True)
class Node:
    operation: str
    operands: tuple[int, ...]
    eligible: bool
    fresh: tuple[int, int] | None
    plain_scale: int = 0


@dataclass(frozen=True)
class Instance:
    parameters: dict
    nodes: tuple[Node, ...]
    targets: tuple[tuple[int, int], ...]
    rescale_cost: int
    metadata: dict
    topo: tuple[int, ...]
    edges: tuple[tuple[int, int, int], ...]
    sinks: tuple[int, ...]
    result_schema = "farkfhe.c2.result.v1"

    @classmethod
    def from_dict(cls, document):
        common.fields(document, ["schema", "parameters", "nodes", "bootstrap_targets", "rescale_cost", "cost_metadata"], "C2 instance")
        if document.get("schema") != SCHEMA:
            raise ValueError(f"expected instance schema {SCHEMA}")
        raw = document.get("parameters")
        common.fields(raw, PARAMETERS, "C2 parameters")
        p = {key: common.integer(raw.get(key), key, lower=1) for key in PARAMETERS[:5]}
        defaults = {"bootstrap_input_min": 1, "sink_level_min": 1,
                    "sink_scale_min": p["scale_min"], "sink_scale_max": p["scale_max"], "capacity_margin": 0, "bootstrap_scale_max": 0}
        for key, default in defaults.items():
            p[key] = common.integer(raw.get(key, default), key, lower=0 if key in ("capacity_margin", "bootstrap_scale_max") else 1)
        if (p["scale_max"] < p["scale_min"] or not p["scale_min"] <= p["bootstrap_scale"] <= p["scale_max"]
                or p["bootstrap_input_min"] > p["level_max"] or p["sink_level_min"] > p["level_max"]
                or not p["scale_min"] <= p["sink_scale_min"] <= p["sink_scale_max"] <= p["scale_max"]):
            raise ValueError("inconsistent C2 parameter bounds")
        if 0 < p["bootstrap_scale_max"] < p["scale_min"]:
            raise ValueError("bootstrap_scale_max below precision floor")
        records = document.get("nodes")
        if not isinstance(records, list):
            raise ValueError("nodes must be a list")
        nodes, base_nodes = [], []
        for record in records:
            common.fields(record, ["op", "operands", "bootstrap_eligible", "fresh_level", "fresh_scale", "plain_scale"], "C2 node")
            op = record.get("op")
            if op not in OPERATIONS:
                raise ValueError("unsupported C2 operation")
            operands = record.get("operands", [])
            arity = 0 if op == "source" else 1 if op in ("identity", "mul_plain") else 2
            if not isinstance(operands, list) or len(operands) != arity:
                raise ValueError("C2 operation arity mismatch")
            operands = tuple(common.integer(i, "operand", upper=len(records) - 1) for i in operands)
            eligible = record.get("bootstrap_eligible", False)
            if type(eligible) is not bool:
                raise ValueError("bootstrap_eligible must be boolean")
            base = {"predecessors": list(operands), "bootstrap_eligible": eligible}
            if op == "source":
                fresh = (common.integer(record.get("fresh_level"), "fresh level", lower=1),
                         common.integer(record.get("fresh_scale"), "fresh scale", lower=1))
                base["fresh_input_level"] = fresh[0]
                if not valid_state(p, fresh):
                    raise ValueError("source violates C2 state bounds/capacity")
            else:
                if "fresh_level" in record or "fresh_scale" in record:
                    raise ValueError("only sources can have fresh state")
                fresh = None
            plain_scale = common.integer(record.get('plain_scale', 0), 'plain_scale', upper=p['scale_max'])
            if (op == 'mul_plain') != ('plain_scale' in record):
                raise ValueError('plain_scale is required only on mul_plain nodes')
            nodes.append(Node(op, operands, eligible, fresh, plain_scale))
            base_nodes.append(base)
        weighted = c1.Instance.from_dict({"schema": c1.SCHEMA,
            "parameters": {"bootstrap_input_min": p["bootstrap_input_min"], "sink_output_min": p["sink_level_min"]},
            "nodes": base_nodes, "bootstrap_targets": document.get("bootstrap_targets"),
            "cost_metadata": document.get("cost_metadata")})
        for level, _ in weighted.targets:
            if not valid_state(p, (level, p["bootstrap_scale"])):
                raise ValueError("bootstrap target violates C2 output capacity")
        edges = tuple((producer, consumer, position) for consumer, node in enumerate(nodes)
                      for position, producer in enumerate(node.operands))
        price = common.integer(document.get("rescale_cost"), "rescale_cost", upper=c1.MAX_EXACT_COST)
        upper = (max((cost for _, cost in weighted.targets), default=0) * len(nodes)
                 + price * (len(nodes) + len(edges)) * (p["level_max"] - 1))
        if upper > c1.MAX_EXACT_COST:
            raise ValueError("C2 objective can exceed exact double integer range")
        return cls(p, tuple(nodes), weighted.targets, price, weighted.metadata,
                   weighted.base.topo, edges, weighted.base.sinks)

    def as_dict(self):
        records = []
        for node in self.nodes:
            record = {"op": node.operation, "operands": list(node.operands), "bootstrap_eligible": node.eligible}
            if node.fresh is not None:
                record.update(fresh_level=node.fresh[0], fresh_scale=node.fresh[1])
            if node.operation == 'mul_plain':record['plain_scale'] = node.plain_scale
            records.append(record)
        return {"schema": SCHEMA, "parameters": self.parameters, "nodes": records,
                "bootstrap_targets": [{"level": level, "cost": cost} for level, cost in self.targets],
                "rescale_cost": self.rescale_cost, "cost_metadata": self.metadata}

    def digest(self):
        return hashlib.sha256(json.dumps(self.as_dict(), sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def transport(self):
        version = 3 if any(n.operation == 'mul_plain' for n in self.nodes) else 2
        lines = [f"FARKFHE_C2 {version}", " ".join(str(self.parameters[k]) for k in PARAMETERS), str(len(self.targets))]
        lines.extend(f"{level} {cost}" for level, cost in self.targets)
        lines.append(f"{self.rescale_cost} {len(self.nodes)}")
        for node in self.nodes:
            values = [OPERATIONS.index(node.operation), int(node.eligible),
                      *(node.fresh if node.fresh is not None else (-1, -1)),
                      *([node.plain_scale] if version >= 3 else []), len(node.operands), *node.operands]
            lines.append(" ".join(map(str, values)))
        return "\n".join(lines) + "\n"


def valid_state(p, state):
    level, scale = state
    return (1 <= level <= p["level_max"] and p["scale_min"] <= scale <= p["scale_max"]
            and scale <= p["rescale_bits"] * (level + 1) - p["capacity_margin"])


def schedule_transport(instance, schedule):
    common.fields(schedule, ["vertices", "edges"], "C2 schedule")
    vertices, edges = schedule.get("vertices"), schedule.get("edges")
    if not isinstance(vertices, list) or len(vertices) != len(instance.nodes) or not isinstance(edges, list) or len(edges) != len(instance.edges):
        raise ValueError("C2 schedule dimensions do not match graph")
    lines = ["SCHEDULE_C2 1"]
    legal = {-1, *(level for level, _ in instance.targets)}
    p = instance.parameters
    for values, vertex in [(a, True) for a in vertices] + [(a, False) for a in edges]:
        if not isinstance(values, list) or len(values) != 3 or any(type(v) is not int for v in values):
            raise ValueError("C2 management actions must be integer triples")
        first, second, third = values
        if vertex:
            if first not in legal or not 0 <= second < p["level_max"]:
                raise ValueError("illegal target or vertex rescale range")
        elif not 0 <= first < p["level_max"] or not 0 <= second < p["level_max"]:
            raise ValueError("invalid edge rescale/modswitch range")
        if not 0 <= third <= p["scale_max"] - p["scale_min"]:
            raise ValueError("invalid upscale range")
        lines.append(" ".join(map(str, values)))
    return "\n".join(lines) + "\n"


class Engine(common.Engine):
    def evaluate(self, instance, schedule):
        return self.run(instance, "evaluate", input_suffix=schedule_transport(instance, schedule))


class ResidentEngine:
    """One native graph/seed upload followed by revision-checked action deltas."""
    def __init__(self, engine, instance, seed):
        self.revision = 0
        self.pending = False
        self.requests = 0
        self.sent_characters = 0
        self.received_characters = 0
        self.stderr = tempfile.TemporaryFile(mode='w+t')
        self.process = subprocess.Popen([engine.path, 'session'], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=self.stderr, text=True, bufsize=1)
        try:
            payload = instance.transport() + schedule_transport(instance, seed)
            self.sent_characters += len(payload)
            self.process.stdin.write(payload); self.process.stdin.flush()
            self.ready = self._read('ready', 0)
        except BaseException:
            self.close()
            raise

    def _read(self, status, revision):
        line = self.process.stdout.readline()
        self.received_characters += len(line)
        if not line:
            self.process.wait(timeout=10)
            self.stderr.seek(0)
            raise RuntimeError('resident C2 process ended: ' + self.stderr.read().strip())
        answer = json.loads(line)
        if answer.get('status') != status or answer.get('revision') != revision:
            raise RuntimeError('unexpected/stale resident C2 response')
        return answer

    def _request(self, payload, status, revision=None):
        self.requests += 1; self.sent_characters += len(payload)
        self.process.stdin.write(payload); self.process.stdin.flush()
        return self._read(status, self.revision if revision is None else revision)

    def apply(self, vertices, edges):
        if self.pending:raise RuntimeError('resident C2 transaction already pending')
        lines = [f'apply {self.revision} {len(vertices)} {len(edges)}']
        lines += [' '.join(map(str, [i, *action])) for i, action in vertices]
        lines += [' '.join(map(str, [i, *action])) for i, action in edges]
        answer = self._request('\n'.join(lines)+'\n', 'trial')
        self.pending = True
        return answer

    def commit(self):
        if not self.pending:raise RuntimeError('no resident C2 transaction')
        answer = self._request(f'commit {self.revision}\n', 'committed', self.revision+1)
        self.pending = False; self.revision += 1
        return answer

    def rollback(self):
        if not self.pending:raise RuntimeError('no resident C2 transaction')
        answer = self._request(f'rollback {self.revision}\n', 'rolled_back')
        self.pending = False
        return answer

    def verify(self):
        answer = self._request(f'verify {self.revision}\n', 'audited')
        if not answer.get('identical'):raise RuntimeError('resident C2 full audit failed')
        return answer

    def close(self):
        process = self.process
        try:
            if process.poll() is None:
                try:self._request('quit\n', 'closed')
                except (BrokenPipeError, RuntimeError):pass
                process.stdin.close()
                try:process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill(); process.wait()
        finally:
            if process.stdin and not process.stdin.closed:process.stdin.close()
            process.stdout.close(); self.stderr.close()

    def __enter__(self):return self
    def __exit__(self, *_):self.close()


def build_model(instance, *, sinks=None):
    p = instance.parameters
    lm, sm, sx, bits = (p[k] for k in ["level_max", "scale_min", "scale_max", "rescale_bits"])
    model = common.IntegerModel()
    sinks = set(instance.sinks if sinks is None else sinks)
    model.raw_states, model.output_states, model.edge_states = [], [], []
    model.vertex_actions, model.edge_actions, model.target_choices = [], [], []
    incoming = [[] for _ in instance.nodes]

    def state(prefix):
        level = model.variable(prefix + "_level", lm, 1)
        scale = model.variable(prefix + "_scale", sx, sm)
        model.row(prefix + "_capacity", {scale: 1, level: -bits}, upper=bits - p["capacity_margin"])
        return level, scale

    def equality(name, expression, value=0):
        model.row(name, expression, value, value)

    for i, node in enumerate(instance.nodes):
        model.raw_states.append(state(f"raw_{i}"))
        model.output_states.append(state(f"output_{i}"))
        r = model.variable(f"vertex_rescales_{i}", lm - 1, cost=instance.rescale_cost)
        up = model.variable(f"vertex_upscale_{i}", sx - sm)
        b = model.variable(f"bootstrap_{i}", int(node.eligible))
        choices = {model.variable(f"target_{i}_{level}", int(node.eligible), cost=cost): level for level, cost in instance.targets}
        model.vertex_actions.append((b, r, up))
        model.target_choices.append(choices)
        equality(f"target_choice_{i}", {b: -1, **{z: 1 for z in choices}})
    for edge, (producer, consumer, _) in enumerate(instance.edges):
        el, es = state(f"edge_{edge}")
        r = model.variable(f"edge_rescales_{edge}", lm - 1, cost=instance.rescale_cost)
        drop = model.variable(f"edge_modswitch_{edge}", lm - 1)
        up = model.variable(f"edge_upscale_{edge}", sx - sm)
        pl, ps = model.output_states[producer]
        equality(f"edge_level_{edge}", {el: 1, pl: -1, r: 1, drop: 1})
        equality(f"edge_scale_{edge}", {es: 1, ps: -1, r: bits, up: -1})
        model.row(f"edge_precision_floor_{edge}", {ps: 1, r: -bits}, lower=sm)
        model.edge_states.append((el, es))
        model.edge_actions.append((r, drop, up))
        incoming[consumer].append(edge)
    for i, node in enumerate(instance.nodes):
        rl, rs = model.raw_states[i]
        ol, os = model.output_states[i]
        b, r, up = model.vertex_actions[i]
        if node.operation == "source":
            equality(f"source_level_{i}", {rl: 1}, node.fresh[0])
            equality(f"source_scale_{i}", {rs: 1}, node.fresh[1])
        else:
            for edge in incoming[i]:
                equality(f"operand_level_{i}_{edge}", {rl: 1, model.edge_states[edge][0]: -1})
            if node.operation == "mul":
                equality(f"multiply_scale_{i}", {rs: 1, **{model.edge_states[e][1]: -1 for e in incoming[i]}})
            elif node.operation == 'mul_plain':
                equality(f'plaintext_multiply_scale_{i}', {rs: 1, model.edge_states[incoming[i][0]][1]: -1}, node.plain_scale)
            else:
                for edge in incoming[i]:
                    equality(f"operand_scale_{i}_{edge}", {rs: 1, model.edge_states[edge][1]: -1})
        model.row(f"node_precision_floor_{i}", {rs: 1, r: -bits}, lower=sm)
        model.row(f"exclude_rescale_at_bootstrap_{i}", {r: 1, b: lm - 1}, upper=lm - 1)
        model.row(f"exclude_upscale_at_bootstrap_{i}", {up: 1, b: sx - sm}, upper=sx - sm)
        level_expression = {ol: 1, rl: -1, r: 1}
        scale_expression = {os: 1, rs: -1, r: bits, up: -1}
        for label, expression, big_m in [("level", level_expression, lm - 1), ("scale", scale_expression, sx - sm)]:
            model.row(f"normal_{label}_upper_{i}", {**expression, b: -big_m}, upper=0)
            model.row(f"normal_{label}_lower_{i}", {**expression, b: big_m}, lower=0)
        model.row(f"bootstrap_input_level_{i}", {rl: 1, b: -(p["bootstrap_input_min"] - 1)}, lower=1)
        big_m = max(0, sx - bits)
        model.row(f"bootstrap_input_scale_{i}", {rs: 1, rl: -bits, b: big_m}, upper=big_m)
        if p["bootstrap_scale_max"]:
            cap = p["bootstrap_scale_max"]
            model.row(f"bootstrap_backend_scale_{i}", {rs: 1, b: max(0, sx-cap)}, upper=max(sx, cap))
        target_expression = {ol: 1, **{z: -level for z, level in model.target_choices[i].items()}}
        model.row(f"bootstrap_level_upper_{i}", {**target_expression, b: lm}, upper=lm)
        model.row(f"bootstrap_level_lower_{i}", {**target_expression, b: -lm}, lower=-lm)
        reset = p["bootstrap_scale"]
        big_m = max(reset - sm, sx - reset)
        model.row(f"bootstrap_scale_upper_{i}", {os: 1, b: big_m}, upper=reset + big_m)
        model.row(f"bootstrap_scale_lower_{i}", {os: 1, b: -big_m}, lower=reset - big_m)
        if i in sinks:
            model.row(f"sink_level_{i}", {ol: 1}, lower=p["sink_level_min"])
            model.row(f"sink_scale_{i}", {os: 1}, p["sink_scale_min"], p["sink_scale_max"])
    if not model.names:
        model.variable("empty_instance", 0)
    return model


def validate_incumbent(instance, model, result, engine, tolerance):
    integers = common.validate_integer_primal(model, result, tolerance)
    schedule = {"vertices": [], "edges": []}
    for choices, (_, r, up) in zip(model.target_choices, model.vertex_actions):
        selected = [level for z, level in choices.items() if integers[z]]
        if len(selected) > 1:
            raise RuntimeError("multiple C2 bootstrap targets selected")
        schedule["vertices"].append([selected[0] if selected else -1, integers[r], integers[up]])
    schedule["edges"] = [[integers[c] for c in action] for action in model.edge_actions]
    checked = engine.evaluate(instance, schedule)
    if not checked["feasible"]:
        raise RuntimeError("C2 ILP schedule fails C++ management validation")
    for key, indices in [("node_raw", model.raw_states), ("node_output", model.output_states), ("edge_output", model.edge_states)]:
        if checked[key] != [[integers[c] for c in state] for state in indices]:
            raise RuntimeError(f"C2 ILP disagrees with C++ {key}")
    objective = checked["cost"]["total_cost"]
    if common.validate_primal_objective(model,result,integers,tolerance) != objective:
        raise RuntimeError("C2 solver objective does not match exact bootstrap/rescale cost")
    return objective, schedule, checked


def solve(instance, engine, *, max_scheduler_work=100000, **options):
    common.integer(max_scheduler_work, "max_scheduler_work", upper=2**63 - 1)
    return common.solve(instance, engine, model=options.pop("model", None) or build_model(instance),
        validator=validate_incumbent, placement_field="schedule", feasibility_oracle=False,
        baseline_arguments=("optimize", "greedy", 0, 0, max_scheduler_work), **options)


def benchmark(instance, engine, *, time_limit=60.0, node_limit=None, max_evaluations=1000,
              max_neutral_moves=8, max_scheduler_work=100000, model=None,
              initial_schedule=None, chain_depth=5, chain_beam_width=6, chain_candidates=16,
              domain_nodes=12, domain_work=100000, domain_halo=512):
    for name, value in [("max_evaluations", max_evaluations), ("max_neutral_moves", max_neutral_moves),
                        ("max_scheduler_work", max_scheduler_work)]:
        common.integer(value, name, upper=2**63 - 1)
    chain = common.chain_configuration(chain_depth, chain_beam_width, chain_candidates)
    for name,value,maximum in [('domain_nodes',domain_nodes,128),('domain_work',domain_work,2**63-1),('domain_halo',domain_halo,1000000)]:
        common.integer(value,name,lower=1,upper=maximum)
    if domain_halo<domain_nodes:raise ValueError('domain_halo must cover the core')
    if initial_schedule is not None and not engine.evaluate(instance, initial_schedule)["feasible"]:
        raise ValueError("initial C2 schedule must be feasible")
    reference = solve(instance, engine, time_limit=time_limit, node_limit=node_limit,
                       max_scheduler_work=max_scheduler_work, model=model)
    heuristics = {}
    for mode in ["greedy", "rescale", "joint", "chain", "domain"]:
        arguments = ["optimize", mode, max_evaluations, max_neutral_moves, max_scheduler_work,
                     *( [domain_nodes,domain_work,domain_halo] if mode=='domain' else [chain_depth,chain_beam_width,chain_candidates])]
        suffix = ""
        if initial_schedule is not None:
            arguments.append("seed")
            suffix = schedule_transport(instance, initial_schedule)
        result = engine.run(instance, *arguments, input_suffix=suffix)
        if result["feasible"]:
            checked = engine.evaluate(instance, result["schedule"])
            if not checked["feasible"] or checked["cost"] != result["cost"]:
                raise RuntimeError("C2 heuristic failed independent schedule/cost validation")
            if reference["status"] == "infeasible":
                raise RuntimeError("C2 heuristic contradicts solver infeasibility")
        heuristics[mode] = result
    bounds = [r["cost"]["total_cost"] for r in heuristics.values() if r["feasible"]]
    if reference["incumbent_objective"] is not None:
        bounds.append(reference["incumbent_objective"])
    upper = min(bounds) if bounds else None
    for result in heuristics.values():
        result["optimality_gap"] = common.optimality_gap(
            result["cost"]["total_cost"] if result["feasible"] else None, reference, upper)
    return {"schema": "farkfhe.c2.benchmark.v1", "model": "C2", "instance": instance.as_dict(),
            "instance_sha256": instance.digest(), "reference": reference, "heuristics": heuristics,
            "cost_unit": instance.metadata["unit"], "configuration": {"max_evaluations": max_evaluations,
            "max_neutral_moves": max_neutral_moves, "max_scheduler_work": max_scheduler_work,
            "chain": chain, "domain":{"nodes":domain_nodes,"work":domain_work,"halo":domain_halo},
            "initial_schedule": initial_schedule},
            "environment": {"python": sys.version, "platform": platform.platform(), "machine": platform.machine()},
            "engine": {"path": engine.path, "binary_sha256": engine.sha256},
            "certification": "Solver optimality under reported tolerances for the declared integer level/log-scale model; concrete abstract management schedule validated, no backend CKKS proof."}
