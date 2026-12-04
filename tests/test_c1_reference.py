#!/usr/bin/env python3
"""C1 target choice/cost differential tests against the C++ exhaustive oracle."""

import argparse
import copy
import itertools
import json
from pathlib import Path
import random
import sys
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import c0_reference as c0
import c1_reference as c1


def document(nodes, targets=((2, 1), (4, 10)), minimum=0, sink=0):
    return {"schema": c1.SCHEMA, "parameters": {"bootstrap_input_min": minimum,
            "sink_output_min": sink}, "nodes": nodes,
            "bootstrap_targets": [{"level": level, "cost": cost} for level, cost in targets],
            "cost_metadata": {"kind": "synthetic", "unit": "tick", "description": "test prices"}}


class WeightedReferenceTests(unittest.TestCase):
    engine = None
    c0_engine = None

    def check_instance(self, instance):
        reference = c1.solve(instance, self.engine)
        oracle = self.engine.run(instance, "enumerate")
        self.assertEqual(reference["baseline_feasible"], oracle["feasible"])
        if oracle["feasible"]:
            self.assertTrue(reference["certified_optimal"], reference)
            self.assertEqual(reference["incumbent_objective"], oracle["bootstrap_cost"])
            self.assertTrue(reference["validation"]["feasible"])
        else:
            self.assertEqual(reference["status"], "infeasible")
            self.assertIsNone(reference["incumbent_objective"])
        return reference

    def test_split_more_bootstraps_lower_cost(self):
        path = Path(__file__).resolve().parents[1] / "examples/c1/split_saves_cost.json"
        instance = c1.Instance.from_dict(json.loads(path.read_text()))
        report = c1.benchmark(instance, self.engine, max_neutral_moves=0)
        reference = report["reference"]
        self.assertTrue(reference["certified_optimal"])
        self.assertEqual(reference["incumbent_objective"], 2)
        self.assertEqual(reference["validation"]["bootstrap_count"], 2)
        for mode in ["cleanup", "pairs"]:
            result = report["heuristics"][mode]
            self.assertEqual((result["bootstrap_count"], result["bootstrap_cost"]), (1, 10))
            self.assertEqual(result["optimality_gap"]["relative"], 4)
        result = report["heuristics"]["splits"]
        self.assertEqual((result["bootstrap_count"], result["bootstrap_cost"]), (2, 2))
        self.assertEqual(result["optimality_gap"]["absolute"], 0)
        self.assertEqual(result["stats"]["accepted_splits"], 1)
        self.assertEqual(report["cost_unit"], "tick")
        json.dumps(report, allow_nan=False)

    def test_weighted_ejection_barrier(self):
        root = Path(__file__).resolve().parents[1]
        instance = c1.Instance.from_dict(json.loads((root / "examples/c1/ejection_barrier.json").read_text()))
        seed = json.loads((root / "examples/c1/ejection_barrier.seed.json").read_text())
        report = c1.benchmark(instance, self.engine, initial_placement=seed, chain_depth=2)
        self.assertEqual(report["reference"]["incumbent_objective"], 14)
        self.assertEqual(report["heuristics"]["shifts"]["bootstrap_cost"], 21)
        chain = report["heuristics"]["chain"]
        self.assertEqual(chain["bootstrap_cost"], 14)
        self.assertEqual(chain["stats"]["chain"]["accepted_depth"], 2)
        self.assertEqual(chain["optimality_gap"]["absolute"], 0)

    def test_edge_cases_and_target_price_direction(self):
        nodes = [{"predecessors": [], "fresh_input_level": 0},
                 {"predecessors": [0], "bootstrap_eligible": True}]
        for targets, sink, expected in [(((2, 10), (4, 1)), 1, 1),
                                        (((0, 0), (2, 0)), 1, 0),
                                        ((), 0, 0), ((), 1, None),
                                        (((0, 5),), 1, None), (((2, 5),), 3, None)]:
            with self.subTest(targets=targets, sink=sink):
                reference = self.check_instance(c1.Instance.from_dict(document(nodes, targets, sink=sink)))
                self.assertEqual(reference["incumbent_objective"], expected)
        empty = self.check_instance(c1.Instance.from_dict(document([])))
        self.assertEqual(empty["incumbent_objective"], 0)
        self.assertIsNone(c0.optimality_gap(0, empty)["relative"])
        blocked = document([{"predecessors": [], "fresh_input_level": 1},
                            {"predecessors": [0], "consume": 1, "bootstrap_eligible": True},
                            {"predecessors": [1], "consume": 1}], minimum=1)
        self.assertEqual(self.check_instance(c1.Instance.from_dict(blocked))["status"], "infeasible")
        large = document(nodes, ((2**31 - 1, 1),), sink=1)
        self.assertEqual(self.check_instance(c1.Instance.from_dict(large))["incumbent_objective"], 1)

    def test_constant_price_collapses_to_c0(self):
        path = Path(__file__).resolve().parents[1] / "examples/c0/neutral_unlock.json"
        base = c0.Instance.from_dict(json.loads(path.read_text()))
        c0_result = c0.solve(base, self.c0_engine)
        converted = document(base.as_dict()["nodes"], ((base.reset, 7),),
                             minimum=base.minimum, sink=base.sink_minimum)
        weighted = self.check_instance(c1.Instance.from_dict(converted))
        self.assertEqual(weighted["incumbent_objective"], 7 * c0_result["incumbent_objective"])

    def test_fixed_target_assignments_and_joins(self):
        # Arbitrary IDs, duplicate SSA operands, unequal branch inputs.
        instance = c1.Instance.from_dict(document([
            {"predecessors": [2, 3, 3], "consume": 1},
            {"predecessors": [0], "consume": 1},
            {"predecessors": [4], "consume": 2, "bootstrap_eligible": True},
            {"predecessors": [4], "consume": 1, "bootstrap_eligible": True},
            {"predecessors": [], "fresh_input_level": 4}], ((1, 0), (4, 5))))
        for a, b in itertools.product([-1, 1, 4], repeat=2):
            placement = [-1, -1, a, b, -1]
            checked = self.engine.evaluate(instance, placement)
            model = c1.build_model(instance)
            for i, target in enumerate(placement):
                for z, level in model.target_choices[i].items():
                    model.lower[z] = model.upper[z] = int(target == level)
            result = c0.milp(**model.arrays(), options={"mip_rel_gap": 0.0})
            self.assertEqual(result.status, 0 if checked["feasible"] else 2)
            if checked["feasible"]:
                cost, targets, evaluated = c1.validate_incumbent(instance, model, result, self.engine, 1e-6)
                self.assertEqual(targets, placement)
                self.assertEqual(cost, checked["bootstrap_cost"])
                self.assertEqual(evaluated["levels"], checked["levels"])

    def test_random_differential(self):
        rng = random.Random(29142027)
        feasible = infeasible = 0
        for trial in range(80):
            count = rng.randrange(1, 8)
            permutation = list(range(count))
            rng.shuffle(permutation)
            nodes = [None] * count
            for rank, i in enumerate(permutation):
                preds = [permutation[p] for p in range(rank) if rng.random() < 0.35]
                node = {"predecessors": preds, "consume": rng.randrange(3),
                        "bootstrap_eligible": trial % 2 == 0 or rng.random() < 0.75}
                if not preds:
                    node["fresh_input_level"] = 6 if trial % 2 == 0 else rng.randrange(6)
                nodes[i] = node
            levels = [2, 6] if trial % 2 == 0 else rng.sample(range(7), rng.randrange(4))
            targets = [(level, rng.randrange(12)) for level in levels]
            instance = c1.Instance.from_dict(document(nodes, targets,
                minimum=0 if trial % 2 == 0 else rng.randrange(3), sink=trial % 3))
            with self.subTest(trial=trial):
                reference = self.check_instance(instance)
                feasible += reference["certified_optimal"]
                infeasible += reference["status"] == "infeasible"
                result = self.engine.run(instance, "optimize", "chain", 80, 2, 3, 4, 8)
                self.assertEqual(result["feasible"], reference["baseline_feasible"])
                if result["feasible"]:
                    self.assertLessEqual(result["bootstrap_cost"], result["seed_bootstrap_cost"])
                    self.assertGreaterEqual(result["bootstrap_cost"], reference["incumbent_objective"])
                    self.assertLessEqual(result["stats"]["evaluations"], 80)
                    self.assertLessEqual(result["stats"]["accepted_neutral_moves"], 2)
        self.assertGreater(feasible, 30)
        self.assertGreater(infeasible, 5)

    def test_limits_and_bad_primal(self):
        instance = c1.Instance.from_dict(document([
            {"predecessors": [], "fresh_input_level": 0},
            {"predecessors": [0], "bootstrap_eligible": True}], sink=1))
        model = c1.build_model(instance)
        real = c0.milp(**model.arrays(), options={"mip_rel_gap": 0.0})
        def limited(**_):
            return SimpleNamespace(status=1, x=real.x, fun=real.fun, message="limit",
                                   mip_dual_bound=0, mip_gap=1)
        ref = c1.solve(instance, self.engine, solver=limited)
        self.assertFalse(ref["certified_optimal"])
        self.assertEqual(ref["status"], "limit_feasible")
        self.assertIsNone(c0.optimality_gap(10, ref)["absolute"])
        broken = copy.deepcopy(real)
        broken.fun += 1
        with self.assertRaises(RuntimeError):
            c1.validate_incumbent(instance, model, broken, self.engine, 1e-6)
        report = c1.benchmark(instance, self.engine, max_evaluations=0)
        for result in report["heuristics"].values():
            self.assertTrue(result["feasible"])
            self.assertEqual(result["bootstrap_cost"], result["seed_bootstrap_cost"])

    def test_invalid_cost_tables_and_metadata(self):
        valid = document([{"predecessors": [], "fresh_input_level": 2}])
        cases = []
        for table in [[{"level": 2, "cost": 1}, {"level": 2, "cost": 3}],
                      [{"level": -1, "cost": 1}], [{"level": 2, "cost": -1}],
                      [{"level": 2, "cost": 1.5}], [{"level": True, "cost": 1}],
                      [{"level": 2, "cost": 2**53}]]:
            case = copy.deepcopy(valid)
            case["bootstrap_targets"] = table
            cases.append(case)
        case = copy.deepcopy(valid)
        case["nodes"].append({"predecessors": [0]})
        case["bootstrap_targets"] = [{"level": 2, "cost": 2**52}]
        cases.append(case)
        for key in ["kind", "unit", "description"]:
            case = copy.deepcopy(valid)
            del case["cost_metadata"][key]
            cases.append(case)
        case = copy.deepcopy(valid)
        case["cost_metadata"]["kind"] = "profiled"
        cases.append(case)
        for case in cases:
            with self.subTest(case=case), self.assertRaises(ValueError):
                c1.Instance.from_dict(case)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", required=True)
    parser.add_argument("--c0-engine", required=True)
    args, unittest_args = parser.parse_known_args()
    WeightedReferenceTests.engine = c1.Engine(args.engine)
    WeightedReferenceTests.c0_engine = c0.Engine(args.c0_engine)
    unittest.main(argv=[sys.argv[0], *unittest_args])
