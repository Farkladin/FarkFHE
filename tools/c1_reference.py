"""Variable output-target bootstrap prices on the fixed level-only graph."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math

import c0_reference as common

SCHEMA = "farkfhe.c1.v1"
MAX_EXACT_COST = 2**53 - 1


@dataclass(frozen=True)
class Instance:
    base: common.Instance
    targets: tuple[tuple[int, int], ...]
    metadata: dict
    result_schema = "farkfhe.c1.result.v1"

    @classmethod
    def from_dict(cls, document):
        common.fields(document, ["schema", "parameters", "nodes", "bootstrap_targets", "cost_metadata"], "C1 instance")
        if document.get("schema") != SCHEMA:
            raise ValueError(f"expected instance schema {SCHEMA}")
        parameters = document.get("parameters")
        common.fields(parameters, ["bootstrap_input_min", "sink_output_min"], "C1 parameters")
        records = document.get("bootstrap_targets")
        if not isinstance(records, list):
            raise ValueError("bootstrap_targets must be a list")
        targets = []
        for record in records:
            common.fields(record, ["level", "cost"], "target option")
            targets.append((common.integer(record.get("level"), "target level"),
                            common.integer(record.get("cost"), "target cost", upper=MAX_EXACT_COST)))
        targets.sort()
        if len({level for level, _ in targets}) != len(targets):
            raise ValueError("duplicate target levels")
        metadata = document.get("cost_metadata")
        common.fields(metadata, ["kind", "unit", "description", "backend", "backend_version",
                                 "hardware", "parameters", "samples"], "cost metadata")
        if metadata.get("kind") not in ["synthetic", "profiled"]:
            raise ValueError("cost kind must be synthetic or profiled")
        for key in ["unit", "description"]:
            if not isinstance(metadata.get(key), str) or not metadata[key].strip():
                raise ValueError(f"cost metadata requires a nonempty {key}")
        if metadata["kind"] == "profiled":
            for key in ["backend", "backend_version", "hardware"]:
                if not isinstance(metadata.get(key), str) or not metadata[key].strip():
                    raise ValueError(f"profiled costs require {key}")
            if not isinstance(metadata.get("parameters"), dict):
                raise ValueError("profiled costs require cryptographic parameters")
            common.integer(metadata.get("samples"), "profile sample count", lower=1)
        base_document = {"schema": common.SCHEMA, "parameters": dict(parameters),
                         "nodes": document.get("nodes")}
        base_document["parameters"]["reset_level"] = max((level for level, _ in targets), default=0)
        base = common.Instance.from_dict(base_document)
        if any(cost * len(base.nodes) > MAX_EXACT_COST for _, cost in targets):
            raise ValueError("objective can exceed exact double integer range")
        return cls(base, tuple(targets), json.loads(json.dumps(metadata, allow_nan=False)))

    def as_dict(self):
        base = self.base.as_dict()
        del base["parameters"]["reset_level"]
        return {"schema": SCHEMA, "parameters": base["parameters"], "nodes": base["nodes"],
                "bootstrap_targets": [{"level": level, "cost": cost} for level, cost in self.targets],
                "cost_metadata": self.metadata}

    def transport(self):
        header = ["FARKFHE_C1 1", str(len(self.targets))]
        header.extend(f"{level} {cost}" for level, cost in self.targets)
        return "\n".join(header) + "\n" + self.base.transport()

    def digest(self):
        canonical = json.dumps(self.as_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()


class Engine(common.Engine):
    def evaluate(self, instance, targets):
        legal = {-1, *(level for level, _ in instance.targets)}
        if len(targets) != len(instance.base.nodes) or any(type(t) is not int or t not in legal for t in targets):
            raise ValueError("placement must have one legal target or -1 per node")
        return self.run(instance, "evaluate", ",".join(map(str, targets)) or "-")

    def placement_token(self, targets):
        return ",".join(map(str, targets)) or "-"


def build_model(instance):
    model = common.build_model(instance.base)
    # Retain the no-bootstrap O=R branch and replace the fixed reset branch.
    model.rows = [row for row in model.rows if not row[0].startswith(("reset_upper_", "reset_lower_"))]
    model.target_choices = []
    for i, node in enumerate(instance.base.nodes):
        bootstrap = model.bootstraps[i]
        outgoing = model.levels[i][2]
        model.objective[bootstrap] = 0
        choices = {model.variable(f"target_{i}_{level}", int(node.eligible), cost=cost): level
                   for level, cost in instance.targets}
        model.target_choices.append(choices)
        model.row(f"target_choice_{i}", {bootstrap: -1, **{z: 1 for z in choices}}, 0, 0)
        big_m = model.upper[outgoing]
        expression = {outgoing: 1, **{z: -level for z, level in choices.items()}}
        model.row(f"target_output_upper_{i}", {**expression, bootstrap: big_m}, upper=big_m)
        model.row(f"target_output_lower_{i}", {**expression, bootstrap: -big_m}, lower=-big_m)
    return model


def validate_incumbent(instance, model, result, engine, tolerance):
    integers = common.validate_integer_primal(model, result, tolerance)
    targets = []
    for choices in model.target_choices:
        selected = [level for z, level in choices.items() if integers[z]]
        if len(selected) > 1:
            raise RuntimeError("multiple bootstrap targets at one site")
        targets.append(selected[0] if selected else -1)
    checked = engine.evaluate(instance, targets)
    expected_levels = [[integers[c] for c in columns] for columns in model.levels]
    if not checked["feasible"] or checked["levels"] != expected_levels:
        raise RuntimeError("weighted ILP disagrees with C++ target-level evaluation")
    costs = dict(instance.targets)
    objective = sum(costs[t] for t in targets if t >= 0)
    if checked["bootstrap_cost"] != objective or common.validate_primal_objective(model,result,integers,tolerance) != objective:
        raise RuntimeError("solver objective disagrees with exact target-weight sum")
    return objective, targets, checked


def solve(instance, engine, **options):
    return common.solve(instance, engine, model=options.pop("model", None) or build_model(instance),
                        validator=validate_incumbent, placement_field="target_levels", **options)


def benchmark(instance, engine, **options):
    report = common.benchmark(instance, engine,
        model=options.pop("model", None) or build_model(instance), model_name="C1",
        validator=validate_incumbent, placement_field="target_levels", objective_field="bootstrap_cost",
        modes=["greedy", "cleanup", "pairs", "splits", "shifts", "chain"], **options)
    report["cost_unit"] = instance.metadata["unit"]
    for result in [report["reference"].get("validation"), *report["heuristics"].values()]:
        if result is not None and result["feasible"]:
            result["target_histogram"] = {str(level): result["target_levels"].count(level)
                                          for level, _ in instance.targets}
    return report
