#include "PlacementOptimizer.h"
#include "WeightedPlacementOptimizer.h"

#include <stdexcept>

namespace farkfhe {

SeedPlacement GreedyScheduler::schedule(const PlacementGraph &graph, LevelParameters parameters) {
  const BootstrapCostModel objective({{parameters.resetLevel, 1}});
  auto seed = WeightedGreedyScheduler::schedule(graph, parameters, objective);
  std::vector<bool> bits;
  for (auto target : seed.targets.levels)
    bits.push_back(target >= 0);
  return {std::move(bits), std::move(seed.verified)};
}

OptimizationResult PlacementOptimizer::optimize(const PlacementGraph &graph,
                                                LevelParameters parameters,
                                                OptimizerOptions options,
                                                std::optional<std::vector<bool>> initialPlacement) {
  const BootstrapCostModel objective({{parameters.resetLevel, 1}});
  std::optional<TargetPlacement> seed;
  if (initialPlacement) {
    if (initialPlacement->size() != graph.size())
      throw std::invalid_argument("bootstrap vector must match graph size");
    seed.emplace();
    for (bool selected : *initialPlacement)
      seed->levels.push_back(selected ? parameters.resetLevel : -1);
  }
  options.enableSplits = false;
  auto weighted =
      WeightedPlacementOptimizer::optimize(graph, parameters, objective, options, std::move(seed));
  std::vector<bool> bits;
  for (auto target : weighted.targets.levels)
    bits.push_back(target >= 0);
  return {weighted.status,
          std::move(bits),
          std::move(weighted.verified),
          weighted.seedCost.bootstrapCount,
          weighted.cost.bootstrapCount,
          weighted.stats};
}

} // namespace farkfhe
