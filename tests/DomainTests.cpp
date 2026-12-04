#include "Placement/WeightedPlacementOptimizer.h"

#include <algorithm>
#include <functional>
#include <iostream>
#include <numeric>
#include <random>
#include <stdexcept>

using namespace farkfhe;
namespace {
std::size_t checks = 0;
void require(bool condition, const char *message) {
  ++checks;
  if (!condition)
    throw std::runtime_error(message);
}
void testSlackBoundary() {
  PlacementGraph graph({{{}, 0, false, 1}, {{0}, 1, true, {}}, {{1}, 1, false, {}}});
  LevelParameters p{4, 0, 0};
  BootstrapCostModel costs({{2, 1}, {4, 10}});
  std::vector<std::int32_t> targets{-1, 4, -1};
  const auto full = LevelEvaluator::evaluateTargets(graph, p, targets);
  LevelRequirements required(graph, p, targets);
  require(required.output()[1] == 1 && full.levels[1].output == 4,
          "required suffix level must expose excess arrival slack");
  const auto local =
      optimizeLevelDomain(graph, p, costs, targets, full.levels, required, 1, 2, {1}, 100);
  require(local.completed && local.before == 10 && local.after == 1 &&
              local.changes == std::vector<std::pair<NodeId, std::int32_t>>{{1, 2}},
          "exit may fall below old arrival if external required level is met");
  targets[1] = 2;
  require(LevelEvaluator::evaluateTargets(graph, p, targets).evaluation.feasible,
          "slack-consuming local optimum must preserve the full suffix");
  const auto stopped = optimizeLevelDomain(
      graph, p, costs, targets, LevelEvaluator::evaluateTargets(graph, p, targets).levels,
      LevelRequirements(graph, p, targets), 1, 2, {1}, 0);
  require(!stopped.completed && stopped.changes.empty() && stopped.after == stopped.before,
          "interrupted micro solver preserves its known incumbent");
}
void testJoinAndIncrementalRequirements() {
  PlacementGraph join(
      {{{}, 0, false, 4}, {{0}, 1, false, {}}, {{0}, 1, false, {}}, {{1, 2}, 2, false, {}}});
  LevelRequirements req(join, {4, 0, 1}, {-1, -1, -1, -1});
  require(req.output()[1] == 3 && req.output()[2] == 3 && req.input()[3] == 3,
          "min join requires every incoming path, including tied critical parents");
  PlacementGraph chain(
      {{{}, 0, false, 5}, {{0}, 1, true, {}}, {{1}, 1, true, {}}, {{2}, 1, false, {}}});
  LevelRequirements cut(chain, {3, 0, 0}, {-1, 3, -1, -1});
  auto before = cut.input()[0];
  auto metrics = cut.setTargetLevel(2, 3);
  require(cut.input()[0] == before && metrics.visitedNodes == 2,
          "backward propagation stops when a fixed reset's input demand is unchanged");
  std::mt19937 rng(20261030);
  for (int trial = 0; trial < 80; ++trial) {
    std::vector<NodeSpec> nodes{{{}, 0, false, 4}};
    for (NodeId id = 1; id < 25; ++id) {
      std::vector<NodeId> preds{static_cast<NodeId>(rng() % id)};
      if (rng() % 2)
        preds.push_back(static_cast<NodeId>(rng() % id));
      nodes.push_back({preds, static_cast<std::int32_t>(rng() % 3), true, {}});
    }
    PlacementGraph graph(std::move(nodes));
    LevelParameters p{4, 1, 1};
    std::vector<std::int32_t> targets(graph.size(), -1);
    LevelRequirements incremental(graph, p, targets);
    for (int step = 0; step < 100; ++step) {
      const auto id = static_cast<NodeId>(1 + rng() % (graph.size() - 1));
      targets[id] = rng() % 3 ? 4 : -1;
      incremental.setTargetLevel(id, targets[id]);
      LevelRequirements fresh(graph, p, targets);
      require(
          incremental.input() == fresh.input() && incremental.output() == fresh.output(),
          "incremental demands must match a fresh reverse pass, even during invalid placements");
    }
  }
}
void testInternalDemandCanChangeAndCountCanIncrease() {
  PlacementGraph graph({{{}, 0, false, 1},
                        {{0}, 1, true, {}},
                        {{1}, 1, true, {}},
                        {{2}, 1, false, {}},
                        {{3}, 1, false, {}}});
  LevelParameters p{4, 0, 0};
  BootstrapCostModel costs({{2, 1}, {4, 10}});
  std::vector<std::int32_t> targets{-1, 4, -1, -1, -1};
  const auto full = LevelEvaluator::evaluateTargets(graph, p, targets);
  LevelRequirements required(graph, p, targets);
  require(required.output()[1] == 3, "old internal suffix requires level three");
  const auto local =
      optimizeLevelDomain(graph, p, costs, targets, full.levels, required, 1, 3, {1, 2}, 1000);
  require(local.completed && local.before == 10 && local.after == 2 && local.beforeCount == 1 &&
              local.afterCount == 2,
          "joint local solve may increase count to reduce weighted cost");
  for (auto [id, target] : local.changes)
    targets[id] = target;
  const auto after = LevelEvaluator::evaluateTargets(graph, p, targets);
  require(after.evaluation.feasible && after.levels[1].output < required.output()[1],
          "only external demands are fixed; the old demand inside the domain must be relaxed");
}
void testConditionalOptima() {
  std::mt19937 rng(771030);
  for (int trial = 0; trial < 100; ++trial) {
    const std::size_t n = 5 + rng() % 4;
    std::vector<NodeSpec> original{{{}, 0, false, 4}};
    for (NodeId id = 1; id < n; ++id) {
      std::vector<NodeId> preds{static_cast<NodeId>(rng() % id)};
      if (rng() % 2)
        preds.push_back(static_cast<NodeId>(rng() % id));
      original.push_back({preds, static_cast<std::int32_t>(rng() % 2), true, {}});
    }
    std::vector<NodeId> permutation(n);
    std::iota(permutation.begin(), permutation.end(), NodeId{0});
    std::shuffle(permutation.begin(), permutation.end(), rng);
    std::vector<NodeSpec> specs(n);
    for (NodeId id = 0; id < n; ++id) {
      auto node = original[id];
      for (auto &pred : node.predecessors)
        pred = permutation[pred];
      specs[permutation[id]] = std::move(node);
    }
    PlacementGraph graph(std::move(specs));
    LevelParameters p{3, static_cast<std::int32_t>(rng() % 2),
                      static_cast<std::int32_t>(rng() % 2)};
    BootstrapCostModel costs(
        {{1, static_cast<Cost>(rng() % 3)}, {3, static_cast<Cost>(rng() % 6)}});
    auto seed = WeightedGreedyScheduler::schedule(graph, p, costs);
    require(seed.verified.evaluation.feasible, "maximum seed for local oracle is feasible");
    const auto begin = rng() % n;
    const auto end = begin + 1 + rng() % (n - begin);
    std::vector<NodeId> free;
    for (auto pos = begin; pos < end; ++pos) {
      auto id = graph.topologicalOrder()[pos];
      if (graph.node(id).bootstrapEligible)
        free.push_back(id);
    }
    LevelRequirements req(graph, p, seed.targets.levels);
    const auto local = optimizeLevelDomain(graph, p, costs, seed.targets.levels,
                                           seed.verified.levels, req, begin, end, free, 100000);
    require(local.completed, "tiny conditional exact search completes");
    auto candidate = seed.targets.levels;
    auto best = costs.evaluate(candidate);
    std::function<void(std::size_t)> enumerate = [&](std::size_t pos) {
      if (pos == free.size()) {
        if (!LevelEvaluator::evaluateTargets(graph, p, candidate).evaluation.feasible)
          return;
        const auto cost = costs.evaluate(candidate);
        if (std::pair(cost.bootstrapCost, cost.bootstrapCount) <
            std::pair(best.bootstrapCost, best.bootstrapCount))
          best = cost;
        return;
      }
      for (auto target : {-1, 1, 3}) {
        candidate[free[pos]] = target;
        enumerate(pos + 1);
      }
    };
    enumerate(0);
    candidate = seed.targets.levels;
    for (auto [id, target] : local.changes)
      candidate[id] = target;
    const auto checked = LevelEvaluator::evaluateTargets(graph, p, candidate);
    require(checked.evaluation.feasible && costs.evaluate(candidate) == best,
            "A-in/R-out micro solver equals full-graph conditional enumeration under relabeling");
    if (trial < 20) {
      OptimizerOptions options;
      options.enableDomainSearch = true;
      options.maxEvaluations = 500;
      const auto integrated = WeightedPlacementOptimizer::optimize(graph, p, costs, options);
      require(integrated.verified.evaluation.feasible &&
                  integrated.cost.bootstrapCost <= integrated.seedCost.bootstrapCost,
              "integrated domain candidate loop remains feasible and nonworsening");
    }
  }
}
} // namespace
int main() {
  try {
    testSlackBoundary();
    testJoinAndIncrementalRequirements();
    testInternalDemandCanChangeAndCountCanIncrease();
    testConditionalOptima();
    std::cout << "PASS: " << checks << " domain/required-level checks\n";
    return 0;
  } catch (const std::exception &error) {
    std::cerr << error.what() << '\n';
    return 1;
  }
}
