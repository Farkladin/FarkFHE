#!/usr/bin/env python3
"""Actual HiGHS/C++/enumeration differential checks, plus status/gap tests."""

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
from c0_reference import (Engine, Instance, benchmark, build_model, milp,
                          optimality_gap, solve, validate_incumbent)


def document(nodes, reset=3, minimum=0, sink_minimum=0):
    return {"schema": "farkfhe.c0.v1", "parameters": {"reset_level": reset,
            "bootstrap_input_min": minimum, "sink_output_min": sink_minimum}, "nodes": nodes}


class ReferenceTests(unittest.TestCase):
    engine = None

    def check_instance(self, instance):
        reference = solve(instance, self.engine)
        enumeration = self.engine.run(instance, "enumerate")
        if enumeration["feasible"]:
            self.assertTrue(reference["certified_optimal"], reference)
            self.assertEqual(reference["incumbent_objective"], enumeration["bootstrap_count"])
            self.assertTrue(reference["validation"]["feasible"])
        else:
            self.assertEqual(reference["status"], "infeasible")
            self.assertIsNone(reference["incumbent_objective"])
        return reference

    def test_examples_and_gap_matrix(self):
        path = Path(__file__).resolve().parents[1] / "examples" / "c0" / "fork.json"
        instance = Instance.from_dict(json.loads(path.read_text()))
        report = benchmark(instance, self.engine)
        self.assertTrue(report["reference"]["certified_optimal"])
        self.assertEqual(report["reference"]["incumbent_objective"], 1)
        for mode, count in [("greedy", 3), ("cleanup", 2), ("pairs", 1), ("shifts", 1)]:
            result = report["heuristics"][mode]
            self.assertEqual(result["bootstrap_count"], count)
            self.assertEqual(result["optimality_gap"]["absolute"], count - 1)
            self.assertEqual(result["optimality_gap"]["relative"], count - 1)
        json.dumps(report, allow_nan=False)
        json.dumps(build_model(instance).as_dict(), allow_nan=False)

    def test_locked_ejection_barrier(self):
        root = Path(__file__).resolve().parents[1]
        instance = Instance.from_dict(json.loads((root / "examples/c0/ejection_barrier.json").read_text()))
        seed = json.loads((root / "examples/c0/ejection_barrier.seed.json").read_text())
        report = benchmark(instance, self.engine, initial_placement=seed, chain_depth=2)
        self.assertEqual(report["reference"]["incumbent_objective"], 2)
        for mode in ["greedy", "cleanup", "pairs", "shifts"]:
            self.assertEqual(report["heuristics"][mode]["bootstrap_count"], 3)
        chain = report["heuristics"]["chain"]
        self.assertEqual(chain["bootstrap_count"], 2)
        self.assertEqual(chain["stats"]["accepted_chains"], 1)
        self.assertEqual(chain["stats"]["chain"]["accepted_depth"], 2)
        self.assertGreater(chain["stats"]["chain"]["infeasible_evaluations"], 0)
        shallow = self.engine.run(instance, "optimize", "chain", 10000, 8, 1, 6, 16,
                                  self.engine.placement_token(seed))
        self.assertEqual(shallow["bootstrap_count"], 3)

    def test_boundaries_empty_and_non_topological_ids(self):
        cases = [document([], reset=0),
                 document([{"predecessors": [], "fresh_input_level": 0}], reset=0),
                 document([{"predecessors": [], "fresh_input_level": 0,
                            "bootstrap_eligible": True}], sink_minimum=1),
                 document([{"predecessors": [], "fresh_input_level": 3}], sink_minimum=4),
                 document([{"predecessors": [2, 1, 2], "consume": 2},
                           {"predecessors": [], "fresh_input_level": 3},
                           {"predecessors": [], "fresh_input_level": 1,
                            "bootstrap_eligible": True}]),
                 document([{"predecessors": [], "fresh_input_level": 9},
                           {"predecessors": [0], "consume": 2, "bootstrap_eligible": True}], reset=2),
                 document([{"predecessors": [], "fresh_input_level": 1},
                           {"predecessors": [0], "consume": 1, "bootstrap_eligible": True},
                           {"predecessors": [1], "consume": 1}], minimum=1)]
        for case in cases:
            with self.subTest(case=case):
                self.check_instance(Instance.from_dict(case))
        # A strict final-output margin changes the optimum from zero to one.
        nodes = [{"predecessors": [], "fresh_input_level": 1},
                 {"predecessors": [0], "consume": 1, "bootstrap_eligible": True}]
        self.assertEqual(self.check_instance(Instance.from_dict(document(nodes, reset=1)))
                         ["incumbent_objective"], 0)
        self.assertEqual(self.check_instance(Instance.from_dict(document(nodes, reset=1, sink_minimum=1)))
                         ["incumbent_objective"], 1)

    def test_fixed_placements_match_exact_minimum_joins(self):
        instance = Instance.from_dict(document([
            {"predecessors": [], "fresh_input_level": 4, "bootstrap_eligible": True},
            {"predecessors": [0], "consume": 2, "bootstrap_eligible": True},
            {"predecessors": [0], "consume": 1, "bootstrap_eligible": True},
            {"predecessors": [1, 2], "consume": 1, "bootstrap_eligible": True},
            {"predecessors": [3], "consume": 1}], reset=3, minimum=1))
        for choices in itertools.product([False, True], repeat=4):
            bits = [*choices, False]
            evaluated = self.engine.evaluate(instance, bits)
            model = build_model(instance)
            for i, bit in zip(model.bootstraps, bits):
                model.lower[i] = model.upper[i] = int(bit)
            result = milp(**model.arrays(), options={"mip_rel_gap": 0.0})
            self.assertEqual(result.status, 0 if evaluated["feasible"] else 2)
            if evaluated["feasible"]:
                count, _, checked = validate_incumbent(instance, model, result, self.engine, 1e-6)
                self.assertEqual(count, sum(bits))
                self.assertEqual(checked["levels"], evaluated["levels"])

    def test_random_differential(self):
        rng = random.Random(29142026)
        feasible = infeasible = 0
        for trial in range(100):
            count = rng.randrange(1, 10)
            permutation = list(range(count))
            rng.shuffle(permutation)
            nodes = [None] * count
            for position, i in enumerate(permutation):
                preds = [permutation[p] for p in range(position) if rng.random() < 0.3]
                node = {"predecessors": preds, "consume": rng.randrange(4),
                        "bootstrap_eligible": rng.random() < 0.8}
                if not preds:
                    node["fresh_input_level"] = rng.randrange(8)
                # Half the instances deliberately have a feasible maximal seed.
                if trial % 2 == 0:
                    node["bootstrap_eligible"] = True
                    if not preds:
                        node["fresh_input_level"] = 4
                nodes[i] = node
            case = document(nodes, reset=4 if trial % 2 == 0 else rng.randrange(6),
                            minimum=0 if trial % 2 == 0 else rng.randrange(4),
                            sink_minimum=trial % 3)
            with self.subTest(trial=trial):
                instance = Instance.from_dict(case)
                result = self.check_instance(instance)
                feasible += result["certified_optimal"]
                infeasible += result["status"] == "infeasible"
                if result["certified_optimal"] and trial % 3 == 0:
                    baseline = self.engine.run(instance, "optimize", "shifts", 1000, 2)
                    chained = self.engine.run(instance, "optimize", "chain", 80, 2, 3, 4, 8,
                        self.engine.placement_token(baseline["bootstraps"]))
                    self.assertTrue(chained["feasible"])
                    self.assertLessEqual(chained["bootstrap_count"], baseline["bootstrap_count"])
                    self.assertGreaterEqual(chained["bootstrap_count"], result["incumbent_objective"])
                    self.assertLessEqual(chained["stats"]["evaluations"], 80)
        self.assertGreater(feasible, 30)
        self.assertGreater(infeasible, 10)

    def test_time_limit_and_bad_incumbents(self):
        instance = Instance.from_dict(document([{"predecessors": [], "fresh_input_level": 2}]))
        model = build_model(instance)
        real = milp(**model.arrays(), options={"mip_rel_gap": 0.0})

        def fake(**_):
            return SimpleNamespace(status=1, x=None, fun=None, message="limit",
                                   mip_dual_bound=None, mip_gap=None)

        limited = solve(instance, self.engine, solver=fake)
        self.assertFalse(limited["certified_optimal"])
        self.assertEqual(limited["status"], "limit_no_incumbent")

        def with_incumbent(**_):
            return SimpleNamespace(status=1, x=real.x, fun=real.fun, message="limit",
                                   mip_dual_bound=0, mip_gap=0)

        limited = solve(instance, self.engine, solver=with_incumbent)
        self.assertFalse(limited["certified_optimal"])
        self.assertEqual(limited["status"], "limit_feasible")

        def missing_certificate(**_):
            return SimpleNamespace(status=0, x=real.x, fun=real.fun, message="optimal",
                                   mip_dual_bound=None, mip_gap=None)

        uncertified = solve(instance, self.engine, solver=missing_certificate)
        self.assertFalse(uncertified["certified_optimal"])
        self.assertEqual(uncertified["status"], "solver_optimal_uncertified")

        for mutation in ["fractional", "wrong_objective", "wrong_level"]:
            broken = copy.deepcopy(real)
            if mutation == "fractional":
                broken.x[0] += 0.2
            elif mutation == "wrong_objective":
                broken.fun += 1
            else:
                broken.x[model.levels[0][1]] -= 1
            with self.subTest(mutation=mutation), self.assertRaises(RuntimeError):
                validate_incumbent(instance, model, broken, self.engine, 1e-6)

        # Integer constants remain representable, and the model must not
        # invent a reset that rescues an already negative raw operation.
        large = Instance.from_dict(document([
            {"predecessors": [], "fresh_input_level": 2**31 - 1},
            {"predecessors": [0], "consume": 2**31 - 1}]))
        self.check_instance(large)

    def test_gap_conventions(self):
        ref = {"certified_optimal": True, "incumbent_objective": 4, "best_bound": 4}
        self.assertEqual(optimality_gap(6, ref),
                         {"absolute": 2, "relative": 0.5, "absolute_interval": [2, 2]})
        ref = {"certified_optimal": True, "incumbent_objective": 0, "best_bound": 0}
        self.assertIsNone(optimality_gap(0, ref)["relative"])
        ref = {"certified_optimal": False, "incumbent_objective": 4, "best_bound": 2}
        self.assertEqual(optimality_gap(6, ref)["absolute_interval"], [2, 4])
        self.assertEqual(optimality_gap(6, ref, 3)["absolute_interval"], [3, 4])
        self.assertIsNone(optimality_gap(6, ref)["absolute"])
        with self.assertRaises(RuntimeError):
            optimality_gap(1, ref)

    def test_invalid_instances(self):
        valid = document([{"predecessors": [], "fresh_input_level": 2}])
        for mutate in [lambda d: d.update(schema="unknown"),
                       lambda d: d["parameters"].update(reset_level=True),
                       lambda d: d["parameters"].update(sink_output_min=-1),
                       lambda d: d["nodes"][0].update(bootstrap_eligible=1),
                       lambda d: d["nodes"][0].update(predecessors=[9]),
                       lambda d: d["nodes"][0].update(predecessors=[0]),
                       lambda d: d["nodes"][0].pop("fresh_input_level")]:
            case = copy.deepcopy(valid)
            mutate(case)
            with self.assertRaises(ValueError):
                Instance.from_dict(case)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", required=True)
    args, unittest_args = parser.parse_known_args()
    ReferenceTests.engine = Engine(args.engine)
    unittest.main(argv=[sys.argv[0], *unittest_args])
