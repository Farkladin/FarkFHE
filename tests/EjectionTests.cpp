#include "Placement/WeightedPlacementOptimizer.h"
#include "Placement/LevelScalePlacement.h"

#include <algorithm>
#include <iostream>
#include <numeric>
#include <random>
#include <set>
#include <stdexcept>

using namespace farkfhe;

namespace {
std::size_t checks = 0;
void require(bool condition, const char *message) {
  ++checks;
  if (!condition)
    throw std::runtime_error(message);
}
template <class F> void invalid(F f) {
  bool caught = false;
  try {
    f();
  } catch (const std::invalid_argument &) {
    caught = true;
  }
  require(caught, "invalid chain options must be rejected");
}

PlacementGraph barrier(std::size_t oldSites) {
  std::vector<NodeSpec> nodes{{{}, 0, false, 2}};
  std::vector<NodeId> predecessors;
  for (NodeId id = 1; id <= oldSites; ++id) {
    nodes.push_back({{0}, 1, true, {}});
    predecessors.push_back(id);
  }
  for (std::size_t i = 0; i < oldSites - 1; ++i)
    nodes.push_back({predecessors, 1, true, {}});
  for (std::size_t i = 0; i < oldSites - 1; ++i)
    nodes.push_back({{static_cast<NodeId>(oldSites + 1 + i)}, 1, false, {}});
  return PlacementGraph(std::move(nodes));
}
TargetPlacement oldPlacement(const PlacementGraph &graph, std::size_t oldSites) {
  TargetPlacement seed{std::vector<std::int32_t>(graph.size(), -1)};
  for (NodeId id = 1; id <= oldSites; ++id)
    seed.levels[id] = 2;
  return seed;
}
OptimizerOptions chainOnly(std::size_t depth) {
  OptimizerOptions options;
  options.enableDeletion = options.enablePairs = options.enableShifts = false;
  options.enableSplits = options.enableTargetChanges = false;
  options.enableEjectionChains = true;
  options.chain.maxDepth = depth;
  options.maxNeutralMoves = 0;
  options.maxEvaluations = 10000;
  return options;
}

void testLockedTwoStageChain() {
  const auto graph = barrier(3);
  const auto seed = oldPlacement(graph, 3);
  const BootstrapCostModel objective({{2, 1}});
  OptimizerOptions basic;
  basic.maxNeutralMoves = 100;
  const auto stuck = WeightedPlacementOptimizer::optimize(graph, {2, 0}, objective, basic, seed);
  require(stuck.cost.bootstrapCount == 3 && stuck.stats.acceptedShifts == 0,
          "delete, retarget, pair, split and all neutral single shifts must get stuck");
  auto options = chainOnly(1);
  const auto shallow =
      WeightedPlacementOptimizer::optimize(graph, {2, 0}, objective, options, seed);
  require(shallow.targets.levels == seed.levels && shallow.stats.chain.maxDepthReached == 1,
          "depth one cannot cross the infeasible barrier");
  options.chain.maxDepth = 2;
  const auto result = WeightedPlacementOptimizer::optimize(graph, {2, 0}, objective, options, seed);
  require(result.cost.bootstrapCount == 2 && result.cost.bootstrapCost == 2 &&
              result.stats.acceptedChains == 1 && result.stats.chain.acceptedDepth == 2,
          "depth two must commit the complete count-reducing chain");
  require(result.stats.chain.infeasibleEvaluations > 0 && result.verified.evaluation.feasible,
          "infeasible intermediate states may be explored but never emitted");
  require(result.verified.levels ==
              LevelEvaluator::evaluateTargets(graph, {2, 0}, result.targets.levels).levels,
          "chain commit must match fresh full recomputation");
  const auto repeated =
      WeightedPlacementOptimizer::optimize(graph, {2, 0}, objective, options, seed);
  require(result.targets.levels == repeated.targets.levels &&
              result.stats.evaluations == repeated.stats.evaluations,
          "chain ranking and work counters must be deterministic");
}

void testVariableDepthAndLimits() {
  const auto graph = barrier(4);
  const auto seed = oldPlacement(graph, 4);
  const BootstrapCostModel objective({{2, 1}});
  auto options = chainOnly(2);
  const auto shallow =
      WeightedPlacementOptimizer::optimize(graph, {2, 0}, objective, options, seed);
  require(shallow.cost.bootstrapCount == 4 && shallow.stats.chain.maxDepthReached == 2,
          "three replacements require more than a two-stage chain");
  options.chain.maxDepth = 3;
  const auto deeper = WeightedPlacementOptimizer::optimize(graph, {2, 0}, objective, options, seed);
  require(deeper.cost.bootstrapCount == 3 && deeper.stats.chain.acceptedDepth == 3,
          "variable-depth repair must support a (4,3) chain");
  for (std::size_t budget : {std::size_t{0}, std::size_t{1}}) {
    options.maxEvaluations = budget;
    const auto exhausted =
        WeightedPlacementOptimizer::optimize(graph, {2, 0}, objective, options, seed);
    const auto full = LevelEvaluator::evaluateTargets(graph, {2, 0}, seed.levels);
    require(exhausted.status == OptimizationStatus::BudgetExhausted &&
                exhausted.targets.levels == seed.levels &&
                exhausted.verified.levels == full.levels && exhausted.cost.bootstrapCost == 4,
            "partial-chain exhaustion must restore targets, cached cost and all levels");
    require(exhausted.stats.evaluations <= budget &&
                exhausted.stats.chain.evaluationBudgetExhausted,
            "chain must share the function's candidate budget");
  }
  options.maxEvaluations = 10000;
  options.chain.maxVisitedStates = 1;
  const auto visited =
      WeightedPlacementOptimizer::optimize(graph, {2, 0}, objective, options, seed);
  require(visited.targets.levels == seed.levels && visited.stats.chain.visitedLimitReached &&
              visited.stats.chain.visitedStates == 1,
          "visited cap must stop speculation without committing it");
  options.chain.maxVisitedStates = 4096;
  options.chain.maxViolatingNodes = 0;
  const auto pruned = WeightedPlacementOptimizer::optimize(graph, {2, 0}, objective, options, seed);
  require(pruned.targets.levels == seed.levels && pruned.stats.chain.prunedStates > 0,
          "temporary violation bounds are pruning controls, not feasibility certificates");
}

void testWeightedAcceptanceAndZeroObjective() {
  PlacementGraph graph({{{}, 0, false, 3},
                        {{0}, 1, true, {}},
                        {{1}, 1, true, {}},
                        {{1}, 1, true, {}},
                        {{2}, 2, false, {}},
                        {{3}, 2, false, {}}});
  const TargetPlacement seed{{-1, -1, 2, 2, -1, -1}};
  const BootstrapCostModel objective({{2, 1}, {4, 10}});
  auto options = chainOnly(3);
  options.chain.maxCostIncrease = 0;
  const auto result = WeightedPlacementOptimizer::optimize(graph, {4, 0}, objective, options, seed);
  require(result.targets.levels == seed.levels && result.cost.bootstrapCost == 2 &&
              result.stats.chain.prunedStates > 0,
          "a feasible single high-price reset is not a weighted improvement over two cheap resets");
  const auto locked = barrier(3);
  const BootstrapCostModel free({{2, 0}});
  const auto zero = WeightedPlacementOptimizer::optimize(locked, {2, 0}, free, chainOnly(3),
                                                         oldPlacement(locked, 3));
  require(zero.cost.bootstrapCost == 0 && zero.stats.chain.evaluations == 0,
          "strict primary gain cannot improve an already zero weighted objective");
}

void testRelabeledVariableDepthBarriers() {
  std::mt19937 rng(20261030);
  const BootstrapCostModel objective({{2, 1}});
  for (std::size_t trial = 0; trial < 18; ++trial) {
    const std::size_t k = 3 + trial % 3;
    const auto original = barrier(k);
    std::vector<NodeId> permutation(original.size());
    std::iota(permutation.begin(), permutation.end(), NodeId{0});
    std::shuffle(permutation.begin(), permutation.end(), rng);
    std::vector<NodeSpec> specs(original.size());
    TargetPlacement seed{std::vector<std::int32_t>(original.size(), -1)};
    for (NodeId id = 0; id < original.size(); ++id) {
      const auto &node = original.node(id);
      std::vector<NodeId> predecessors;
      for (auto pred : node.predecessors)
        predecessors.push_back(permutation[pred]);
      specs[permutation[id]] = {std::move(predecessors), node.consume, node.bootstrapEligible,
                                node.freshInputLevel};
      if (id >= 1 && id <= k)
        seed.levels[permutation[id]] = 2;
    }
    const PlacementGraph graph(std::move(specs));
    auto options = chainOnly(k - 1);
    options.chain.beamWidth = 1 + trial % 6;
    options.chain.radius = trial % 3;
    const auto result =
        WeightedPlacementOptimizer::optimize(graph, {2, 0}, objective, options, seed);
    require(result.verified.evaluation.feasible && result.cost.bootstrapCount == k - 1 &&
                result.stats.chain.acceptedDepth == k - 1,
            "relabeled locked barriers must support depth two, three and four deterministically");
    std::vector<NodeId> candidates;
    for (NodeId id = 0; id < graph.size(); ++id)
      if (graph.node(id).bootstrapEligible)
        candidates.push_back(id);
    std::size_t exact = candidates.size();
    for (std::uint32_t mask = 0; mask < (std::uint32_t{1} << candidates.size()); ++mask) {
      std::vector<bool> bits(graph.size(), false);
      std::size_t count = 0;
      for (std::size_t i = 0; i < candidates.size(); ++i) {
        bits[candidates[i]] = (mask & (std::uint32_t{1} << i)) != 0;
        count += bits[candidates[i]];
      }
      if (count < exact && LevelEvaluator::evaluate(graph, {2, 0}, bits).evaluation.feasible)
        exact = count;
    }
    require(result.cost.bootstrapCount == exact,
            "deep-chain result must match independent exhaustive optimum");
    require(result.stats.evaluations <= options.maxEvaluations,
            "deep search must keep its shared evaluation budget");
  }
}

LevelScaleInstance scaleBarrier() {
  LevelScaleParameters p;
  p.levelMax = 2;
  p.scaleMin = 1;
  p.scaleMax = 2;
  p.rescaleBits = 1;
  p.bootstrapScale = 1;
  p.sinkScaleMin = p.sinkScaleMax = 1;
  return LevelScaleInstance(p, BootstrapCostModel({{2, 1}}), 1,
                            {{ScaleOperation::Source, {}, false, CiphertextState{2, 1}},
                             {ScaleOperation::Multiply, {0, 0}, true, {}},
                             {ScaleOperation::Multiply, {0, 0}, true, {}},
                             {ScaleOperation::Multiply, {0, 0}, true, {}},
                             {ScaleOperation::Add, {1, 2}, false, {}},
                             {ScaleOperation::Add, {4, 3}, true, {}},
                             {ScaleOperation::Add, {4, 3}, true, {}},
                             {ScaleOperation::Multiply, {5, 0}, false, {}},
                             {ScaleOperation::Multiply, {6, 0}, false, {}}});
}

void testC2ChainRepair() {
  const auto instance = scaleBarrier();
  JointSearchOptions options;
  options.maxNeutralMoves = 0;
  const auto stuck = JointPlacementOptimizer::optimize(instance, options);
  require(stuck.verified && stuck.verified->cost.total() == 5,
          "C2 ordinary neighborhoods must get stuck");
  options.ejectionChains = true;
  options.chain.maxDepth = 1;
  const auto shallow = JointPlacementOptimizer::optimize(instance, options);
  require(shallow.verified->cost.total() == 5, "C2 single pair repair is insufficient");
  options.chain.maxDepth = 2;
  options.chain.maxViolatingNodes = 0;
  options.chain.maxDeficit = 0;
  const auto result = JointPlacementOptimizer::optimize(instance, options);
  require(result.verified->feasible && result.verified->cost.total() == 4 &&
              result.acceptedChains == 1 && result.chain.acceptedDepth == 2,
          "C2 must certify the repaired level/scale schedule and combined objective");
  require(result.chain.unresolvedEvaluations > 0 && result.chain.infeasibleEvaluations == 0,
          "failed heuristic repairs must remain unresolved rather than proven infeasible");
  options.bootstrapMoves = options.rescaleMoves = false;
  options.maxEvaluations = 1;
  const auto exhausted = JointPlacementOptimizer::optimize(instance, options, stuck.schedule);
  require(exhausted.status == "budget_exhausted" && exhausted.schedule == stuck.schedule &&
              exhausted.verified->cost.total() == 5,
          "C2 speculative repairs must retain the verified incumbent");
}

void testRankingAndValidation() {
  std::vector<NodeSpec> specs{{{}, 0, true, 2}};
  for (NodeId id = 1; id < 10; ++id)
    specs.push_back({{id - 1}, 0, true, {}});
  const PlacementGraph graph(std::move(specs));
  const CandidateIndex index(graph);
  std::vector<NodeId> sites(10);
  std::iota(sites.begin(), sites.end(), NodeId{0});
  const auto ranked = index.rank(sites, {2}, {3}, 1, 4);
  require(ranked.size() == 4 && ranked.front() == 3 &&
              std::find(ranked.begin(), ranked.end(), 9) != ranked.end(),
          "witness ranking must retain a diverse candidate outside its radius");
  require(std::set<NodeId>(ranked.begin(), ranked.end()).size() == ranked.size(),
          "ranked candidates must be unique");
  invalid([&] { index.rank({noNode}, {}, {}, 1, 1); });
  for (std::size_t depth : {std::size_t{0}, std::size_t{17}})
    invalid([&] {
      ChainOptions o;
      o.maxDepth = depth;
      o.validate();
    });
  invalid([] {
    ChainOptions o;
    o.beamWidth = 0;
    o.validate();
  });
  invalid([] {
    ChainOptions o;
    o.candidateLimit = 0;
    o.validate();
  });
  invalid([] {
    ChainOptions o;
    o.maxVisitedStates = 0;
    o.validate();
  });
  invalid([] {
    ChainOptions o;
    o.radius = 129;
    o.validate();
  });
}

void testCountIncreasingRepair() {
  const std::vector<NodeSpec> original{
      {{}, 0, false, 2},     {{0}, 1, true, {}},    {{0, 1}, 1, true, {}},
      {{2}, 1, true, {}},    {{2, 3}, 1, true, {}}, {{1}, 0, true, {}},
      {{1, 2}, 1, true, {}}, {{4}, 1, true, {}},    {{7, 1}, 1, true, {}}};
  const BootstrapCostModel costs({{1, 1}, {3, 10}});
  std::mt19937 rng(20261030);
  std::vector<NodeId> permutation(original.size());
  std::iota(permutation.begin(), permutation.end(), NodeId{0});
  for (int trial = 0; trial < 12; ++trial) {
    std::shuffle(permutation.begin(), permutation.end(), rng);
    std::vector<NodeSpec> nodes(original.size());
    for (NodeId id = 0; id < original.size(); ++id) {
      auto node = original[id];
      for (auto &pred : node.predecessors)
        pred = permutation[pred];
      nodes[permutation[id]] = std::move(node);
    }
    const PlacementGraph graph(std::move(nodes));
    TargetPlacement seed{std::vector<std::int32_t>(graph.size(), -1)};
    seed.levels[permutation[2]] = 3;
    seed.levels[permutation[7]] = 1;
    auto options = chainOnly(3);
    const auto repaired = WeightedPlacementOptimizer::optimize(graph, {3, 0}, costs, options, seed);
    require(repaired.verified.evaluation.feasible && repaired.cost.bootstrapCost == 4 &&
                repaired.cost.bootstrapCount == 4 && repaired.stats.chain.acceptedDepth == 3,
            "cost repair must cross temporary infeasibility and increase count under relabeling");
    for (auto budget : {std::size_t{0}, std::size_t{1}, std::size_t{15}}) {
      options.maxEvaluations = budget;
      const auto limited =
          WeightedPlacementOptimizer::optimize(graph, {3, 0}, costs, options, seed);
      require(limited.verified.evaluation.feasible && limited.cost.bootstrapCost <= 11 &&
                  limited.stats.evaluations <= budget,
              "interrupted expansion must restore a feasible incumbent within global budget");
    }
  }
}
} // namespace

int main() {
  try {
    testLockedTwoStageChain();
    testVariableDepthAndLimits();
    testWeightedAcceptanceAndZeroObjective();
    testRelabeledVariableDepthBarriers();
    testC2ChainRepair();
    testRankingAndValidation();
    testCountIncreasingRepair();
    std::cout << "PASS: " << checks << " ejection-chain checks\n";
    return 0;
  } catch (const std::exception &error) {
    std::cerr << "FAIL: " << error.what() << '\n';
    return 1;
  }
}
