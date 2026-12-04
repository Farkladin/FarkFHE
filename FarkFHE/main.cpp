#include "Placement/PlacementState.h"
#include "Placement/PlacementOptimizer.h"
#include "Placement/WeightedPlacementOptimizer.h"
#include "Placement/LevelScalePlacement.h"
#include <iostream>

int main() {
  using namespace farkfhe;
  PlacementGraph graph({{{}, 0, false, 3}, {{0}, 2, true, {}}, {{1}, 2, false, {}}});
  PlacementState state(std::move(graph), {3, 1});
  std::cout << "Level-only placement demo (reset=3, bootstrap input min=1)\n";
  std::cout << "Before: feasible=" << std::boolalpha << state.evaluation().feasible << '\n';
  const auto checkpoint = state.checkpoint();
  const auto update = state.setBootstrap(1, true);
  const auto verified = state.verifyFull();
  std::cout << "After bootstrap at value 1: feasible=" << verified.evaluation.feasible
            << ", bootstraps=" << state.bootstrapCount()
            << ", affected nodes=" << update.visitedNodes << '\n';
  for (NodeId id : state.graph().topologicalOrder()) {
    const auto &level = state.levels()[id];
    std::cout << "  value " << id << ": input=" << level.input << ", raw=" << level.raw
              << ", output=" << level.output << '\n';
  }
  state.rollback(checkpoint);
  std::cout << "Rollback: feasible=" << state.evaluation().feasible
            << ", bootstraps=" << state.bootstrapCount() << '\n';

  // Two branch resets cannot be deleted separately. A (2,1) move places one
  // reset on their shared producer instead.
  PlacementGraph fork({{{}, 0, false, 3},
                       {{0}, 1, true, {}},
                       {{1}, 1, true, {}},
                       {{1}, 1, true, {}},
                       {{2}, 2, false, {}},
                       {{3}, 2, false, {}}});
  OptimizerOptions options;
  options.enableShifts = false;
  const auto optimized = PlacementOptimizer::optimize(
      fork, {3, 0}, options, std::vector<bool>{false, false, true, true, false, false});
  std::cout << "C0 optimizer: " << optimized.seedBootstrapCount << " -> "
            << optimized.bootstrapCount
            << " bootstraps, feasible=" << optimized.verified.evaluation.feasible
            << ", (2,1) improvements=" << optimized.stats.acceptedPairs
            << ", candidate evaluations=" << optimized.stats.evaluations << '\n';
  PlacementGraph weightedChain({{{}, 0, false, 1},
                                {{0}, 1, true, {}},
                                {{1}, 1, true, {}},
                                {{2}, 1, false, {}},
                                {{3}, 1, false, {}}});
  const BootstrapCostModel prices({{2, 1}, {4, 10}});
  const auto weighted = WeightedPlacementOptimizer::optimize(weightedChain, {4, 0}, prices, {},
                                                             TargetPlacement{{-1, 4, -1, -1, -1}});
  std::cout << "C1 optimizer: cost " << weighted.seedCost.bootstrapCost << " -> "
            << weighted.cost.bootstrapCost << ", bootstraps " << weighted.seedCost.bootstrapCount
            << " -> " << weighted.cost.bootstrapCount << '\n';
  LevelScaleParameters scaleParameters;
  scaleParameters.sinkScaleMin = scaleParameters.sinkScaleMax = 4;
  LevelScaleInstance jointInstance(scaleParameters, BootstrapCostModel({{3, 20}}), 2,
                                   {{ScaleOperation::Source, {}, false, CiphertextState{3, 8}},
                                    {ScaleOperation::Source, {}, false, CiphertextState{3, 8}},
                                    {ScaleOperation::Add, {0, 1}, false, {}}});
  const auto joint = JointPlacementOptimizer::optimize(jointInstance);
  if (joint.verified) {
    std::cout << "C2 optimizer: cost " << joint.seedCost->total() << " -> "
              << joint.verified->cost.total() << ", rescales " << joint.seedCost->rescaleCount
              << " -> " << joint.verified->cost.rescaleCount << '\n';
  }
  PlacementGraph locked({{{}, 0, false, 2},
                         {{0}, 1, true, {}},
                         {{0}, 1, true, {}},
                         {{0}, 1, true, {}},
                         {{1, 2, 3}, 1, true, {}},
                         {{1, 2, 3}, 1, true, {}},
                         {{4}, 1, false, {}},
                         {{5}, 1, false, {}}});
  OptimizerOptions chains;
  chains.enableEjectionChains = true;
  chains.chain.maxDepth = 2;
  const auto chained = PlacementOptimizer::optimize(
      locked, {2, 0}, chains,
      std::vector<bool>{false, true, true, true, false, false, false, false});
  std::cout << "M3 ejection chain: " << chained.seedBootstrapCount << " -> "
            << chained.bootstrapCount
            << " bootstraps, accepted depth=" << chained.stats.chain.acceptedDepth << '\n';
  return verified.evaluation.feasible && optimized.verified.evaluation.feasible &&
                 weighted.verified.evaluation.feasible && joint.verified &&
                 joint.verified->feasible && chained.verified.evaluation.feasible
             ? 0
             : 1;
}
