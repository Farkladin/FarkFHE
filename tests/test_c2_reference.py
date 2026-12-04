#!/usr/bin/env python3
"""Joint level/log-scale ILP versus independent C++ finite-state enumeration."""

import argparse
import copy
from dataclasses import replace
import json
from pathlib import Path
import random
import sys
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import c0_reference as common
import c2_reference as c2


def document(nodes, targets=((2, 3),), rescale=1, **parameters):
    p = {"level_max": 2, "scale_min": 2, "scale_max": 4, "rescale_bits": 2,
         "bootstrap_scale": 2, "sink_scale_min": 2, "sink_scale_max": 2}
    p.update(parameters)
    return {"schema": c2.SCHEMA, "parameters": p, "nodes": nodes,
            "bootstrap_targets": [{"level": l, "cost": c} for l, c in targets],
            "rescale_cost": rescale,
            "cost_metadata": {"kind": "synthetic", "unit": "tick", "description": "test prices"}}


class JointReferenceTests(unittest.TestCase):
    engine = None

    def check_instance(self, instance):
        reference = c2.solve(instance, self.engine)
        oracle = self.engine.run(instance, "enumerate", 2000000)
        self.assertTrue(oracle["enumeration_completed"], oracle)
        if oracle["feasible"]:
            self.assertTrue(reference["certified_optimal"], reference)
            self.assertEqual(reference["incumbent_objective"], oracle["cost"]["total_cost"])
            self.assertTrue(reference["validation"]["feasible"])
        else:
            self.assertEqual(reference["status"], "infeasible")
        return reference

    def example(self, name):
        path = Path(__file__).resolve().parents[1] / "examples" / "c2" / f"{name}.json"
        return c2.Instance.from_dict(json.loads(path.read_text()))

    def test_rescale_consolidation(self):
        instance = self.example("rescale_after_add")
        report = c2.benchmark(instance, self.engine, max_neutral_moves=0)
        self.assertTrue(report["reference"]["certified_optimal"])
        self.assertEqual(report["reference"]["incumbent_objective"], 2)
        self.assertEqual(report["heuristics"]["greedy"]["cost"]["rescale_count"], 2)
        self.assertEqual(report["heuristics"]["rescale"]["cost"]["rescale_count"], 1)
        self.assertEqual(report["heuristics"]["joint"]["optimality_gap"]["absolute"], 0)
        json.dumps(report, allow_nan=False)
        json.dumps(c2.build_model(instance).as_dict(), allow_nan=False)

    def test_backend_bootstrap_scale_cap(self):
        raw = document([
            {"op": "source", "fresh_level": 2, "fresh_scale": 2},
            {"op": "mul", "operands": [0, 0], "bootstrap_eligible": True}], rescale=10)
        unconstrained = self.check_instance(c2.Instance.from_dict(raw))
        self.assertEqual(unconstrained["incumbent_objective"], 3)
        raw["parameters"]["bootstrap_scale_max"] = 2
        constrained = self.check_instance(c2.Instance.from_dict(raw))
        self.assertEqual(constrained["incumbent_objective"], 10)
        self.assertEqual(constrained["validation"]["cost"]["bootstrap_count"], 0)

    def test_plaintext_multiplier_is_not_a_ciphertext_source(self):
        for plain_scale,expected in [(0,0),(2,1)]:
            raw=document([
                {'op':'source','fresh_level':2,'fresh_scale':2},
                {'op':'mul_plain','operands':[0],'plain_scale':plain_scale,'bootstrap_eligible':True}])
            instance=c2.Instance.from_dict(raw)
            result=self.check_instance(instance)
            self.assertEqual(result['incumbent_objective'],expected)
            self.assertEqual(len(instance.edges),1)
            self.assertEqual(sum(n.operation=='source' for n in instance.nodes),1)
            self.assertTrue(instance.transport().startswith('FARKFHE_C2 3\n'))
            self.assertEqual(c2.Instance.from_dict(instance.as_dict()),instance)
        raw['nodes'][1]['plain_scale']=-1
        with self.assertRaises(ValueError):c2.Instance.from_dict(raw)
        del raw['nodes'][1]['plain_scale']
        with self.assertRaises(ValueError):c2.Instance.from_dict(raw)

    def test_joint_ejection_barrier(self):
        instance = self.example("ejection_barrier")
        report = c2.benchmark(instance, self.engine, chain_depth=2)
        self.assertTrue(report["reference"]["certified_optimal"])
        self.assertEqual(report["reference"]["incumbent_objective"], 4)
        self.assertEqual(report["heuristics"]["joint"]["cost"]["total_cost"], 5)
        result = report["heuristics"]["chain"]
        self.assertEqual(result["cost"]["total_cost"], 4)
        self.assertEqual(result["accepted_chains"], 1)
        self.assertEqual(result["chain_stats"]["accepted_depth"], 2)
        self.assertGreater(result["chain_stats"]["unresolved_evaluations"], 0)
        self.assertEqual(result["chain_stats"]["infeasible_evaluations"], 0)
        shallow = self.engine.run(instance, "optimize", "chain", 1000, 8, 100000, 1, 6, 16)
        self.assertEqual(shallow["cost"]["total_cost"], 5)
        # Versioned schedule transport also supports an external verified seed.
        seeded = c2.benchmark(instance, self.engine, chain_depth=2,
                              initial_schedule=report["heuristics"]["greedy"]["schedule"])
        self.assertEqual(seeded["heuristics"]["chain"]["cost"]["total_cost"], 4)

    def test_same_feasible_set_objective_ablation(self):
        instance = self.example("bootstrap_or_rescale")
        priced = c2.solve(instance, self.engine)
        unpriced = c2.solve(replace(instance, rescale_cost=0), self.engine)
        self.assertEqual(priced["incumbent_objective"], 3)
        self.assertEqual(priced["validation"]["cost"]["bootstrap_count"], 1)
        self.assertEqual(priced["validation"]["cost"]["rescale_count"], 0)
        self.assertEqual(unpriced["incumbent_objective"], 0)
        self.assertEqual(unpriced["validation"]["cost"]["bootstrap_count"], 0)
        self.assertGreater(unpriced["validation"]["cost"]["rescale_count"], 0)
        # Only objective coefficients change; all variables and rows are shared.
        a = c2.build_model(instance).as_dict()
        b = c2.build_model(replace(instance, rescale_cost=0)).as_dict()
        self.assertEqual(a["constraints"], b["constraints"])
        for x, y in zip(a["variables"], b["variables"]):
            x.pop("cost"); y.pop("cost")
            self.assertEqual(x, y)

    def test_joint_moves_remove_an_expensive_bootstrap(self):
        instance = c2.Instance.from_dict(document([
            {"op": "source", "fresh_level": 2, "fresh_scale": 2},
            {"op": "mul", "operands": [0, 0], "bootstrap_eligible": True}], capacity_margin=1))
        reference = self.check_instance(instance)
        report = c2.benchmark(instance, self.engine, max_neutral_moves=0)
        self.assertEqual(reference["incumbent_objective"], 1)
        self.assertEqual(report["heuristics"]["greedy"]["cost"]["bootstrap_count"], 1)
        self.assertEqual(report["heuristics"]["greedy"]["cost"]["total_cost"], 3)
        self.assertEqual(report["heuristics"]["joint"]["cost"]["bootstrap_count"], 0)
        self.assertEqual(report["heuristics"]["joint"]["cost"]["total_cost"], 1)

    def test_fixed_schedule_and_invalid_management(self):
        instance = self.example("bootstrap_or_rescale")
        schedule = {"vertices": [[-1, 0, 0], [-1, 1, 0]], "edges": [[0, 0, 0], [0, 0, 0]]}
        checked = self.engine.evaluate(instance, schedule)
        self.assertTrue(checked["feasible"])
        self.assertEqual(checked["node_raw"], [[3, 4], [3, 8]])
        self.assertEqual(checked["node_output"], [[3, 4], [2, 4]])
        self.assertEqual(checked["cost"]["total_cost"], 10)
        model = c2.build_model(instance)
        for (b, r, up), action, choices in zip(model.vertex_actions, schedule["vertices"], model.target_choices):
            model.lower[b] = model.upper[b] = int(action[0] >= 0)
            model.lower[r] = model.upper[r] = action[1]
            model.lower[up] = model.upper[up] = action[2]
            for z, level in choices.items():
                model.lower[z] = model.upper[z] = int(action[0] == level)
        for columns, action in zip(model.edge_actions, schedule["edges"]):
            for column, value in zip(columns, action):
                model.lower[column] = model.upper[column] = value
        result = common.milp(**model.arrays(), options={"mip_rel_gap": 0.0})
        self.assertEqual(result.status, 0)
        objective, decoded, _ = c2.validate_incumbent(instance, model, result, self.engine, 1e-6)
        self.assertEqual((objective, decoded), (10, schedule))
        invalid = copy.deepcopy(schedule)
        invalid["vertices"][1] = [2, 1, 0]
        self.assertFalse(self.engine.evaluate(instance, invalid)["feasible"])
        invalid["vertices"][1] = [-1, 0, 0]
        self.assertFalse(self.engine.evaluate(instance, invalid)["feasible"])

    def test_empty_and_scale_infeasibility(self):
        empty = self.check_instance(c2.Instance.from_dict(document([], targets=())))
        self.assertEqual(empty["incumbent_objective"], 0)
        # Both multiply operands are already at minimum scale and level 1.
        # The raw product is valid, but cannot rescale and cannot bootstrap.
        nodes = [{"op": "source", "fresh_level": 1, "fresh_scale": 2},
                 {"op": "mul", "operands": [0, 0]}]
        result = self.check_instance(c2.Instance.from_dict(document(nodes, targets=())))
        self.assertEqual(result["status"], "infeasible")
        # Arbitrary IDs and explicit per-use scale/level alignment.
        nodes = [{"op": "add", "operands": [2, 1]},
                 {"op": "source", "fresh_level": 2, "fresh_scale": 2},
                 {"op": "source", "fresh_level": 1, "fresh_scale": 3}]
        self.check_instance(c2.Instance.from_dict(document(nodes, sink_scale_min=3, sink_scale_max=4)))

    def test_random_joint_differential(self):
        rng = random.Random(29142028)
        feasible = infeasible = 0
        for trial in range(40):
            count = rng.randrange(1, 5)
            permutation = list(range(count)); rng.shuffle(permutation)
            nodes = [None] * count
            for position, i in enumerate(permutation):
                if position == 0 or rng.random() < 0.35:
                    nodes[i] = {"op": "source", "fresh_level": rng.randrange(1, 3),
                                "fresh_scale": rng.randrange(2, 5), "bootstrap_eligible": rng.random() < 0.4}
                else:
                    op = rng.choice(["identity", "add", "mul"])
                    arity = 1 if op == "identity" else 2
                    nodes[i] = {"op": op, "operands": [rng.choice(permutation[:position]) for _ in range(arity)],
                                "bootstrap_eligible": rng.random() < 0.6}
            targets = ((1, rng.randrange(4)), (2, rng.randrange(1, 8))) if trial % 3 else ()
            instance = c2.Instance.from_dict(document(nodes, targets, rng.randrange(4)))
            with self.subTest(trial=trial):
                reference = self.check_instance(instance)
                feasible += reference["certified_optimal"]
                infeasible += reference["status"] == "infeasible"
                result = self.engine.run(instance, "optimize", "chain", 50, 2, 100000, 3, 4, 8)
                if result["feasible"]:
                    self.assertTrue(self.engine.evaluate(instance, result["schedule"])["feasible"])
                    self.assertLessEqual(result["cost"]["total_cost"], result["seed_cost"]["total_cost"])
                    self.assertGreaterEqual(result["cost"]["total_cost"], reference["incumbent_objective"])
                else:
                    self.assertEqual(result["status"], "seed_not_found")
                self.assertLessEqual(result["evaluations"], 50)
        self.assertGreater(feasible, 10)
        self.assertGreater(infeasible, 1)

    def test_seed_failure_limits_and_bad_solver_primal(self):
        instance = self.example("rescale_after_add")
        reference = c2.solve(instance, self.engine, max_scheduler_work=0)
        self.assertTrue(reference["certified_optimal"])
        self.assertFalse(reference["baseline_feasible"])
        self.assertFalse(reference["baseline_is_feasibility_oracle"])
        report = c2.benchmark(instance, self.engine, max_scheduler_work=0)
        for result in report["heuristics"].values():
            self.assertEqual(result["status"], "seed_not_found")
            self.assertIsNone(result["optimality_gap"]["absolute"])
        limited = self.engine.run(instance, "enumerate", 0)
        self.assertFalse(limited["enumeration_completed"])
        self.assertEqual(limited["status"], "enumeration_budget_exhausted")
        model = c2.build_model(instance)
        real = common.milp(**model.arrays(), options={"mip_rel_gap": 0.0})
        def limit(**_):
            return SimpleNamespace(status=1, x=real.x, fun=real.fun, message="limit",
                                   mip_dual_bound=0, mip_gap=1)
        result = c2.solve(instance, self.engine, solver=limit)
        self.assertEqual(result["status"], "limit_feasible")
        self.assertFalse(result["certified_optimal"])
        broken = copy.deepcopy(real); broken.fun += 1
        with self.assertRaises(RuntimeError):
            c2.validate_incumbent(instance, model, broken, self.engine, 1e-6)

    def test_invalid_schema_and_cost_bounds(self):
        valid = document([{"op": "source", "fresh_level": 2, "fresh_scale": 2}])
        changes = [lambda d: d["nodes"][0].update(consume=1),
                   lambda d: d["nodes"][0].update(op="unknown"),
                   lambda d: d["nodes"][0].update(fresh_scale=7),
                   lambda d: d["parameters"].update(rescale_bits=0),
                   lambda d: d["parameters"].update(capacity_margin=100),
                   lambda d: d.update(rescale_cost=2**53 - 1),
                   lambda d: d.update(rescale_cost=-1),
                   lambda d: d["bootstrap_targets"][0].update(level=0)]
        for change in changes:
            case = copy.deepcopy(valid); change(case)
            with self.subTest(case=case), self.assertRaises(ValueError):
                c2.Instance.from_dict(case)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", required=True)
    args, unittest_args = parser.parse_known_args()
    JointReferenceTests.engine = c2.Engine(args.engine)
    unittest.main(argv=[sys.argv[0], *unittest_args])
