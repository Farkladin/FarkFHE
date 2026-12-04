#ifndef FARKFHE_PLACEMENT_LEVELREQUIREMENTS_H_
#define FARKFHE_PLACEMENT_LEVELREQUIREMENTS_H_
#include "LevelEvaluator.h"

namespace farkfhe {

struct DemandUpdateMetrics {
  std::size_t visitedNodes = 0;
  std::size_t inspectedEdges = 0;
};

// Fixed level-only management decisions. The referenced immutable graph must
// outlive this object. Requirements describe a suffix, not actual arrivals.
class LevelRequirements {
public:
  LevelRequirements(const PlacementGraph &graph, LevelParameters parameters,
                    std::vector<std::int32_t> targets);
  const std::vector<Level> &input() const { return input_; }
  const std::vector<Level> &output() const { return output_; }
  const std::vector<std::int32_t> &targets() const { return targets_; }
  DemandUpdateMetrics setTargetLevel(NodeId id, std::int32_t target);

private:
  const PlacementGraph &graph_;
  LevelParameters parameters_;
  std::vector<std::int32_t> targets_;
  std::vector<Level> input_, output_;
  void recompute(NodeId id, DemandUpdateMetrics &metrics);
};

} // namespace farkfhe

#endif // FARKFHE_PLACEMENT_LEVELREQUIREMENTS_H_
