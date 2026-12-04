#!/usr/bin/env python3
"""Audit C2's emitted MLIR transitions against native schedules and joint ILP."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import random
import re
import subprocess
import sys

from run_tests import HERE, ROOT, canonicalize, run

PARAMETERS = ("level_max", "scale_min", "scale_max", "rescale_bits", "bootstrap_scale",
              "bootstrap_input_min", "sink_level_min", "sink_scale_min", "sink_scale_max", "capacity_margin", "bootstrap_scale_max")
OPERATIONS = ("source", "identity", "add", "mul")


def normalized(config):
    result = copy.deepcopy(config)
    p = result["parameters"]
    for key, value in {"bootstrap_input_min": 1, "sink_level_min": 1, "sink_scale_min": p["scale_min"],
                       "sink_scale_max": p["scale_max"], "capacity_margin": 0, "bootstrap_scale_max": 0}.items():
        p.setdefault(key, value)
    return result


def valid(p, state):
    level, scale = state[:2]
    return (1 <= level <= p["level_max"] and p["scale_min"] <= scale <= p["scale_max"]
            and scale <= p["rescale_bits"] * (level + 1) - p["capacity_margin"])


def transport(document):
    p, nodes = document["parameters"], document["nodes"]
    targets = document["bootstrap_targets"]
    lines = ["FARKFHE_C2 2", " ".join(str(p[k]) for k in PARAMETERS), str(len(targets))]
    lines += [f"{t['level']} {t['cost']}" for t in targets]
    lines += [f"{document['rescale_cost']} {len(nodes)}"]
    for node in nodes:
        operands = node.get("operands", [])
        lines.append(" ".join(map(str, [OPERATIONS.index(node["op"]), int(node.get("bootstrap_eligible", False)),
            node.get("fresh_level", -1), node.get("fresh_scale", -1), len(operands), *operands])))
    return "\n".join(lines) + "\n"


def attr_array(text, name):
    match = re.search(re.escape(name) + r" = array<i64(?:: ([^>]*))?>", text)
    assert match, ("Missing schedule array", name)
    return [int(v) for v in re.findall(r"-?\d+", match[1] or "")]


def audit(text, document, original_size):
    """Interpret actual op order, then independently evaluate the observed schedule.

    Opaque adjust_scale is interpreted only with its explicit delta AND its
    mgmt scale annotation. Bootstrap's physical max reset must be followed by
    the exact target drop. Repeated operand edges are counted independently.
    """
    p, nodes = document["parameters"], document["nodes"]
    table = {t["level"]: t["cost"] for t in document["bootstrap_targets"]}
    edges = [(producer, consumer, index) for consumer, node in enumerate(nodes)
             for index, producer in enumerate(node.get("operands", []))]
    vertices = [[-1, 0, 0] for _ in nodes]
    uses = [[0, 0, 0] for _ in edges]
    values, physical_raw, physical_operands = {}, {}, {}
    source_nodes = [i for i, node in enumerate(nodes) if node["op"] == "source"]
    pending = None
    yielded = None
    seen_adjust_ids = set()
    for line in text.splitlines():
        if line.lstrip().startswith("^"):
            names = re.findall(r"%\w+", line)
            assert len(names) == len(source_nodes)
            for name, i in zip(names, source_nodes):
                node = nodes[i]
                values[name] = (node["fresh_level"], node["fresh_scale"], 2)
                assert valid(p, values[name])
                physical_raw[i] = values[name][:2]
        if "secret.yield " in line:
            assert pending is None
            yielded = [values[name] for name in re.findall(r"%\w+", line)]
        match = re.match(r"\s*(%\w+) = ([\w.]+) (.*)", line)
        if not match or match[2] == "secret.generic":
            continue
        result, op, rest = match.groups()
        names = re.findall(r"%\w+", rest)
        states = [values[name] for name in names]
        node_tag = re.search(r"farkfhe.c2_node = (\d+)", rest)
        edge_tag = re.search(r"farkfhe.c2_edge = (\d+)", rest)
        node = int(node_tag[1]) if node_tag else None
        edge = int(edge_tag[1]) if edge_tag else None
        if pending:
            previous, target = pending
            assert op == "mgmt.level_reduce" and names == [previous] and "farkfhe.target_drop" in rest
        if op.startswith("arith."):
            assert node is not None and node < original_size
            assert len({state[0] for state in states}) == 1
            if op in ("arith.addf", "arith.subf"):
                assert len(states) == 2 and states[0][1] == states[1][1] and nodes[node]["op"] == "add"
                state = states[0]
            elif op == "arith.mulf":
                assert len(states) == 2 and nodes[node]["op"] == "mul"
                state = (states[0][0], states[0][1] + states[1][1], 3)
            elif op == "arith.negf":
                assert nodes[node]["op"] == "identity" and len(states) == 1
                state = states[0]
            else:
                raise AssertionError(line)
            physical_raw[node] = state[:2]
            physical_operands[node] = [s[:2] for s in states]
        else:
            assert len(states) == 1 and (node is not None) != (edge is not None), line
            before = states[0]
            group = uses[edge] if edge is not None else vertices[node]
            if op == "mgmt.relinearize":
                assert node is not None and before[2] == 3
                state = (*before[:2], 2)
            else:
                assert before[2] == 2, line
                level, scale, _ = before
                if op == "mgmt.modreduce":
                    state = (level - 1, scale - p["rescale_bits"], 2)
                    group[0 if edge is not None else 1] += 1
                elif op == "mgmt.level_reduce":
                    prop = re.search(r"levelToDrop = (\d+)", rest)
                    drop = int(prop[1]) if prop else 1
                    if "farkfhe.target_drop" in rest:
                        assert pending and drop == p["level_max"] - pending[1] and node is not None
                        pending = None
                    else:
                        assert edge is not None, "Only edges may have non-target modswitch"
                        group[1] += drop
                    state = (level - drop, scale, 2)
                elif op == "mgmt.adjust_scale":
                    delta = re.search(r"farkfhe.scale_delta = (\d+)", rest)
                    identifier = re.search(r"<id = (\d+)>", rest)
                    assert delta and int(delta[1]) > 0 and identifier
                    assert identifier[1] not in seen_adjust_ids
                    seen_adjust_ids.add(identifier[1])
                    state = (level, scale + int(delta[1]), 2)
                    group[2] += int(delta[1])
                elif op == "mgmt.bootstrap":
                    target = int(re.search(r"farkfhe.target_level = (\d+)", rest)[1])
                    price = int(re.search(r"farkfhe.target_cost = (\d+)", rest)[1])
                    assert node is not None and nodes[node].get("bootstrap_eligible", False)
                    assert group == [-1, 0, 0] and target in table and price == table[target]
                    assert level >= p["bootstrap_input_min"] and scale <= p["rescale_bits"] * level
                    assert not p["bootstrap_scale_max"] or scale <= p["bootstrap_scale_max"]
                    group[0] = target
                    state = (p["level_max"], p["bootstrap_scale"], 2)
                    if target < p["level_max"]:
                        pending = (result, target)
                else:
                    raise AssertionError(line)
        assert valid(p, state), ("Physical transition violates capacity/precision", line)
        annotation = re.search(r"mgmt.mgmt = #mgmt.mgmt<([^>]*)>", rest)
        assert annotation, ("Missing level/scale annotation", line)
        fields = {k: int(v) for k, v in re.findall(r"(level|scale|dimension) = (-?\d+)", annotation[1])}
        assert state == (fields["level"], fields["scale"], fields.get("dimension", 2)), line
        values[result] = state
    assert yielded is not None and pending is None
    flat_v = attr_array(text, "farkfhe.c2_vertices")
    flat_e = attr_array(text, "farkfhe.c2_edges")
    assert [v for action in vertices for v in action] == flat_v
    assert [v for action in uses for v in action] == flat_e

    # Second independent check: reconstruct all graph states from the actual
    # management operations rather than trusting their printed annotations.
    outputs, raw_states, edge_outputs = [], [], []
    incoming = [[] for _ in nodes]
    for i, (_, consumer, _) in enumerate(edges): incoming[consumer].append(i)
    def transition(before, r, d, u):
        after_r = (before[0] - r, before[1] - p["rescale_bits"] * r)
        assert valid(p, after_r)
        after_d = (after_r[0] - d, after_r[1]); assert valid(p, after_d)
        after_u = (after_d[0], after_d[1] + u); assert valid(p, after_u)
        return after_u
    boots = price = rescales = 0
    for i, node in enumerate(nodes):
        operands = []
        for edge in incoming[i]:
            producer = edges[edge][0]
            state = transition(outputs[producer], *uses[edge])
            operands.append(state); edge_outputs.append(list(state))
            rescales += uses[edge][0]
        if node["op"] == "source": raw = (node["fresh_level"], node["fresh_scale"])
        elif node["op"] == "identity": raw = operands[0]
        else:
            assert operands[0][0] == operands[1][0]
            if node["op"] == "add":
                assert operands[0][1] == operands[1][1]; raw = operands[0]
            else: raw = (operands[0][0], operands[0][1] + operands[1][1])
        assert valid(p, raw)
        if i < original_size: assert physical_raw[i] == raw
        if i in physical_operands: assert physical_operands[i] == operands
        target, r, u = vertices[i]
        if target >= 0:
            assert not r and not u and raw[0] >= p["bootstrap_input_min"] and raw[1] <= p["rescale_bits"] * raw[0]
            assert not p["bootstrap_scale_max"] or raw[1] <= p["bootstrap_scale_max"]
            state = (target, p["bootstrap_scale"]); boots += 1; price += table[target]
        else: state = transition(raw, r, 0, u)
        rescales += r
        raw_states.append(list(raw)); outputs.append(state)
    for result, node in zip(yielded, range(original_size, len(nodes))):
        assert result[:2] == outputs[node]
        assert result[0] >= p["sink_level_min"] and p["sink_scale_min"] <= result[1] <= p["sink_scale_max"]
    def integer_attr(key): return int(re.search(re.escape(key) + r" = (\d+) : i64", text)[1])
    assert integer_attr("farkfhe.bootstraps") == boots and integer_attr("farkfhe.bootstrap_cost") == price
    assert integer_attr("farkfhe.rescales") == rescales
    assert integer_attr("farkfhe.rescale_cost") == rescales * document["rescale_cost"]
    assert integer_attr("farkfhe.total_cost") == price + rescales * document["rescale_cost"]
    return {"vertices": vertices, "edges": uses}, raw_states, [list(s) for s in outputs], edge_outputs


def make_ir(nodes, yields, tensor=False):
    ty = "tensor<8xf32>" if tensor else "f32"
    sources = sum(node["op"] == "source" for node in nodes)
    args = ", ".join(f"%arg{i}: !secret.secret<{ty}>" for i in range(sources))
    result_type = f"!secret.secret<{ty}>"
    result_types = ", ".join([result_type] * len(yields))
    signature = result_types if len(yields) == 1 else "(" + result_types + ")"
    assignment = "%out" if len(yields) == 1 else f"%out:{len(yields)}"
    lines = [f"func.func @case({args}) -> {signature} {{", f"  {assignment} = secret.generic({args}) {{",
             "  ^body(" + ", ".join(f"%n{i}: {ty}" for i in range(sources)) + "): "]
    for i, node in enumerate(nodes):
        if node["op"] == "source": continue
        op = {"add": "addf", "mul": "mulf", "identity": "negf"}[node["op"]]
        operands = ", ".join(f"%n{j}" for j in node["operands"])
        attrs = "" if node.get("bootstrap_eligible", False) else " {farkfhe.bootstrap_eligible = false}"
        lines.append(f"    %n{i} = arith.{op} {operands}{attrs} : {ty}")
    lines += ["    secret.yield " + ", ".join(f"%n{i}" for i in yields) + " : " + ", ".join([ty] * len(yields)),
              f"  }} -> {signature}", "  return " + ("%out" if len(yields) == 1 else ", ".join(f"%out#{i}" for i in range(len(yields)))) + " : " + result_types, "}"]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--driver", type=Path, default=ROOT / "third_party/heir/bazel-bin/tools/heir-opt")
    parser.add_argument("--engine", type=Path, default=ROOT / "build/farkfhe-c2")
    parser.add_argument("--ilp", action="store_true")
    args = parser.parse_args()
    output = ROOT / "results/m4-c2"; output.mkdir(exist_ok=True, parents=True)
    if args.ilp:
        sys.path.insert(0, str(ROOT / "tools"))
        import c2_reference as reference
        import c0_reference as common
        engine = reference.Engine(args.engine)
    report = {"schema": "farkfhe.heir.c2.smoke.v1", "scope": "Integer level/log-scale model; no CKKS execution/precision claim",
              "driver_sha256": hashlib.sha256(args.driver.read_bytes()).hexdigest(),
              "engine_sha256": hashlib.sha256(args.engine.read_bytes()).hexdigest(),
              "lock": json.loads((HERE / "lock.json").read_text()), "ilp_enabled": args.ilp, "cases": []}
    configs = {name: json.loads((HERE / f"tests/c2_{name}.json").read_text()) for name in ("rescale", "bootstrap", "unpriced")}

    def emit(source, config, level, scale, budget=100, work=100000):
        file = output / "active-config.json"; file.write_text(json.dumps(config, indent=2) + "\n")
        flags = f"model=c2 input-level={level} input-scale={scale} joint-config={file} max-evaluations={budget} max-scheduler-work={work}"
        return run([args.driver, "--verify-each", "--lk-bootstrap-placement=" + flags], input=source)

    def check(name, config, original, yields, tensor=False):
        config = normalized(config)
        nodes = copy.deepcopy(original) + [{"op": "identity", "operands": [i]} for i in yields]
        document = {**config, "schema": "farkfhe.c2.v1", "nodes": nodes}
        source = make_ir(original, yields, tensor)
        first = original[0]; level, scale = first["fresh_level"], first["fresh_scale"]
        emitted = emit(source, config, level, scale)
        native = json.loads(run([args.engine, "optimize", "chain", "100", "8", "100000"], input=transport(document)).stdout)
        row = {"name": name, "native": native, "source_sha256": hashlib.sha256(source.encode()).hexdigest()}
        if native["feasible"]:
            schedule, raw, states, uses = audit(emitted.stdout, document, len(original))
            assert schedule == native["schedule"] and raw == native["node_raw"] and states == native["node_output"] and uses == native["edge_output"], name
            assert native["cost"]["total_cost"] <= native["seed_cost"]["total_cost"]
            canonicalize(args.driver, emitted.stdout)
            assert emit(emitted.stdout, config, level, scale).stdout == emitted.stdout
        else:
            assert native["status"] == "seed_not_found" and "seed_not_found" in emitted.stderr
            assert emitted.stdout == run([args.driver], input=source).stdout
        if args.ilp:
            parsed = reference.Instance.from_dict(document)
            solved = reference.solve(parsed, engine, time_limit=30)
            row.update(reference=solved, instance_sha256=parsed.digest(),
                       gap=common.optimality_gap(native["cost"]["total_cost"] if native["feasible"] else None, solved))
        for suffix, content in (("input.mlir", source), ("mlir", emitted.stdout),
                                ("config.json", json.dumps(config, indent=2)+"\n"),
                                ("instance.json", json.dumps(document, indent=2)+"\n")):
            (output / f"{name}.{suffix}").write_text(content)
        report["cases"].append(row)
        print("PASS", name, native["status"], native["cost"], flush=True)
        return emitted, native

    def source(scale): return {"op": "source", "fresh_level": 3, "fresh_scale": scale}
    def op(kind, operands): return {"op": kind, "operands": operands, "bootstrap_eligible": True}
    rescale, r = check("rescale-after-add", configs["rescale"], [source(8), source(8), op("add", [0, 1])], [2])
    assert r["cost"]["total_cost"] == 2 and r["cost"]["rescale_count"] == 1
    priced, p = check("priced-square", configs["bootstrap"], [source(4), op("mul", [0, 0])], [1])
    _, free = check("unpriced-square", configs["unpriced"], [source(4), op("mul", [0, 0])], [1])
    assert p["cost"]["total_cost"] == 3 and p["cost"]["bootstrap_count"] == 1
    assert free["cost"]["total_cost"] == 0 and free["cost"]["bootstrap_count"] == 0
    shared_config = copy.deepcopy(configs["rescale"])
    shared_config["parameters"].update(sink_scale_min=8, sink_scale_max=8)
    check("shared-source-rescale", shared_config, [source(8), op("mul", [0, 0])], [1], tensor=True)
    adjusted, _ = check("upscale-edge", shared_config, [source(4), op("mul", [0, 0]), op("add", [0, 1])], [2])
    assert "mgmt.adjust_scale" in adjusted.stdout
    multi = copy.deepcopy(configs["rescale"]); multi["bootstrap_targets"] = []
    aligned, _ = check("internal-value-also-yielded", multi, [source(4), op("mul", [0, 0]), op("add", [0, 1])], [1, 2])
    assert "mgmt.level_reduce" in aligned.stdout
    # Synthetic parameter context checks HEIR's scale arithmetic only. These
    # tiny moduli are deliberately not presented as secure FHE parameters.
    toy_attributes = ("module attributes {scheme.ckks, ckks.schemeParam = "
                      "#ckks.scheme_param<logN = 3, Q = [1048583, 13, 17, 19], P = [23], logDefaultScale = 4>} {")
    scale_cases = ["rescale-after-add", "priced-square", "upscale-edge", "internal-value-also-yielded", "shared-source-rescale"]
    for name in scale_cases:
        body = (output / f"{name}.mlir").read_text()
        assert body.startswith("module {")
        with_parameters = body.replace("module {", toy_attributes, 1)
        verified = run([args.driver, "--verify-each",
                        "--pass-pipeline=builtin.module(validate-scale,canonicalize,cse,validate-scale)"], input=with_parameters)
        (output / f"{name}.scale-input.mlir").write_text(with_parameters)
        (output / f"{name}.scale-checked.mlir").write_text(verified.stdout)
    report["heir_scale_validation"] = {"cases": scale_cases, "parameter_context": "synthetic tiny moduli; scale arithmetic only", "status": "passed"}
    print("PASS HEIR validate-scale before and after canonicalize/CSE on five synthetic contexts", flush=True)
    # No scheduler seed is a repair-budget outcome, not an infeasibility claim.
    seedless_source = (output / "priced-square.input.mlir").read_text()
    seedless = emit(seedless_source, configs["bootstrap"], 3, 4, work=0)
    assert "seed_not_found" in seedless.stderr and "proven infeasible" in seedless.stderr
    assert seedless.stdout == run([args.driver], input=seedless_source).stdout
    limited = emit(seedless_source, configs["bootstrap"], 3, 4, budget=0)
    assert 'farkfhe.search_status = "budget_exhausted"' in limited.stdout
    print("PASS zero scheduler work / zero candidate budget semantics", flush=True)

    for name in ("join_plain", "premanaged", "ckks"):
        unsupported = (HERE / f"tests/{name}.mlir").read_text()
        preserved = emit(unsupported, configs["bootstrap"], 3, 4)
        assert "skipped:" in preserved.stderr
        assert preserved.stdout == run([args.driver], input=unsupported).stdout
    dead = make_ir([source(4), op("mul", [0, 0]), op("mul", [1, 1])], [1])
    preserved = emit(dead, configs["bootstrap"], 3, 4)
    assert "dead ciphertext" in preserved.stderr and preserved.stdout == run([args.driver], input=dead).stdout
    integer_source = seedless_source.replace("f32", "i32").replace("arith.mulf", "arith.muli")
    preserved = emit(integer_source, configs["bootstrap"], 3, 4)
    assert "floating ciphertext" in preserved.stderr and preserved.stdout == run([args.driver], input=integer_source).stdout
    print("PASS unsupported public/integer/dead/pre-managed/CKKS inputs preserved", flush=True)

    invalid = []
    for key, value in (("rescale_bits", 0), ("scale_min", 13), ("capacity_margin", -1)):
        bad = copy.deepcopy(configs["bootstrap"]); bad["parameters"][key] = value; invalid.append(bad)
    for price in (-1, 1.5, 2**53):
        bad = copy.deepcopy(configs["bootstrap"]); bad["rescale_cost"] = price; invalid.append(bad)
    bad = copy.deepcopy(configs["bootstrap"]); bad["bootstrap_targets"] = [{"level": 0, "cost": 1}]; invalid.append(bad)
    bad = copy.deepcopy(configs["bootstrap"]); bad["parameters"]["typo"] = 1; invalid.append(bad)
    invalid_file = output / "invalid-config.json"
    for bad in invalid:
        invalid_file.write_text(json.dumps(bad))
        result = subprocess.run([str(args.driver), f"--lk-bootstrap-placement=model=c2 input-level=3 input-scale=4 joint-config={invalid_file}"],
                                input=seedless_source, text=True, capture_output=True)
        assert result.returncode and "invalid configuration" in result.stderr, result.stderr
    for flags in ("model=c2 input-level=3", f"model=c2 input-level=3 joint-config={output / 'active-config.json'}",
                  f"model=c0 input-level=3 joint-config={output / 'active-config.json'}"):
        result = subprocess.run([str(args.driver), "--lk-bootstrap-placement=" + flags], input=seedless_source, text=True, capture_output=True)
        assert result.returncode and "invalid configuration" in result.stderr
    overflow = copy.deepcopy(configs["bootstrap"]); overflow["rescale_cost"] = 2**53 - 1
    preserved = emit(seedless_source, overflow, 3, 4)
    assert "objective exceeds" in preserved.stderr and preserved.stdout == run([args.driver], input=seedless_source).stdout
    print("PASS invalid C2 configs/contracts and objective overflow rejected", flush=True)

    rng = random.Random(20261031)
    for trial in range(12):
        config = copy.deepcopy(configs["bootstrap"])
        config["parameters"] = {"level_max": 3, "scale_min": 2, "scale_max": 6, "rescale_bits": 2,
                                "bootstrap_scale": 2, "sink_scale_min": 2, "sink_scale_max": 2,
                                "capacity_margin": trial % 2}
        config["bootstrap_targets"] = [{"level": 2, "cost": 1}, {"level": 3, "cost": 5}]
        config["rescale_cost"] = trial % 3
        nodes = [{"op": "source", "fresh_level": 3, "fresh_scale": 2 + (trial % 2) * 2}]
        for i in range(1, 4):
            kind = rng.choice(["add", "mul", "identity"])
            operands = [i - 1] if kind == "identity" else [i - 1, rng.randrange(i)]
            nodes.append({"op": kind, "operands": operands, "bootstrap_eligible": bool(rng.randrange(2))})
        check(f"random-{trial}", config, nodes, [3])
    report["status"] = "passed"
    report["feasible_cases"] = sum(row["native"]["feasible"] for row in report["cases"])
    if args.ilp:
        report["matched_optima"] = sum(row["reference"]["certified_optimal"] and row["gap"]["absolute"] == 0 for row in report["cases"])
    (output / "adapter-report.json").write_text(json.dumps(report, indent=2)+"\n")
    print("PASS C2 emitted IR/native/ILP comparison complete", flush=True)


if __name__ == "__main__":
    main()
