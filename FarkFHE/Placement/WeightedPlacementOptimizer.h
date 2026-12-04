#ifndef FARKFHE_PLACEMENT_WEIGHTEDPLACEMENTOPTIMIZER_H_
#define FARKFHE_PLACEMENT_WEIGHTEDPLACEMENTOPTIMIZER_H_
#include "BootstrapCostModel.h"
#include "PlacementOptimizer.h"

namespace farkfhe {

struct WeightedSeedPlacement {
  TargetPlacement targets;
  FullEvaluation verified;
};

struct WeightedOptimizationResult {
  OptimizationStatus status;
  TargetPlacement targets;
  FullEvaluation verified;
  CostBreakdown seedCost;
  CostBreakdown cost;
  OptimizerStats stats;
};

class WeightedGreedyScheduler {
public:
  // Maximum legal target at each useful site gives a feasibility oracle for
  // this level-only model, even with nonmonotone/zero prices.
  static WeightedSeedPlacement schedule(const PlacementGraph &graph, LevelParameters parameters,
                                        const BootstrapCostModel &costModel);
};

class WeightedPlacementOptimizer {
public:
  static WeightedOptimizationResult
  optimize(const PlacementGraph &graph, LevelParameters parameters,
           const BootstrapCostModel &costModel, OptimizerOptions options = {},
           std::optional<TargetPlacement> initialPlacement = std::nullopt);
};

} // namespace farkfhe

#endif // FARKFHE_PLACEMENT_WEIGHTEDPLACEMENTOPTIMIZER_H_
