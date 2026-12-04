#ifndef FARKFHE_PLACEMENT_LEVELEVALUATOR_H_
#define FARKFHE_PLACEMENT_LEVELEVALUATOR_H_
#include "PlacementGraph.h"

#include <cstddef>
#include <vector>

namespace farkfhe {

struct LevelParameters {
  std::int32_t resetLevel = 6;
  std::int32_t bootstrapInputMin = 0;
  std::int32_t sinkOutputMin = 0;
  void validate() const;
};

struct NodeLevels {
  Level input = 0;
  Level raw = 0;
  Level output = 0;
  NodeId witnessPredecessor = noNode;
  bool rawUnderflow = false;
  bool ineligibleBootstrap = false;
  bool bootstrapInputUnderflow = false;
  bool sinkOutputUnderflow = false;

  bool violating() const;
  Level deficit(const LevelParameters &parameters) const;
  bool operator==(const NodeLevels &) const = default;
};

struct Evaluation {
  bool feasible = true;
  std::size_t violatingNodes = 0;
  Level worstDeficit = 0;
  // Ordered from source/previous reset to the worst violating node, inclusive.
  // An eligibility-only violation may have a zero deficit.
  std::vector<NodeId> witnessPath;
  bool operator==(const Evaluation &) const = default;
};

struct FullEvaluation {
  std::vector<NodeLevels> levels;
  Evaluation evaluation;
};

class LevelEvaluator {
public:
  // A fresh O(V+E) traversal. Invalid placements are evaluated, not rejected;
  // malformed dimensions/parameters throw std::invalid_argument.
  static FullEvaluation evaluate(const PlacementGraph &graph, const LevelParameters &parameters,
                                 const std::vector<bool> &bootstraps);
  // -1 means no bootstrap; nonnegative entries are selected output targets.
  // The caller's objective policy validates membership in its legal target set.
  static FullEvaluation evaluateTargets(const PlacementGraph &graph,
                                        const LevelParameters &parameters,
                                        const std::vector<std::int32_t> &targets);
};

namespace detail {
NodeLevels evaluateNodeAtTarget(const PlacementGraph &graph, const LevelParameters &parameters,
                                const std::vector<NodeLevels> &levels, NodeId id,
                                std::int32_t target);
NodeLevels evaluateNode(const PlacementGraph &graph, const LevelParameters &parameters,
                        const std::vector<bool> &bootstraps, const std::vector<NodeLevels> &levels,
                        NodeId id);
std::vector<NodeId> witnessPath(const std::vector<NodeLevels> &levels,
                                const std::vector<bool> &bootstraps, NodeId violation);
} // namespace detail

} // namespace farkfhe

#endif // FARKFHE_PLACEMENT_LEVELEVALUATOR_H_
