#include "LevelEvaluator.h"

#include <algorithm>
#include <stdexcept>

namespace farkfhe {

void LevelParameters::validate() const {
  if (resetLevel < 0 || bootstrapInputMin < 0 || sinkOutputMin < 0)
    throw std::invalid_argument("level parameters must be nonnegative");
}

bool NodeLevels::violating() const {
  return rawUnderflow || ineligibleBootstrap || bootstrapInputUnderflow || sinkOutputUnderflow;
}

Level NodeLevels::deficit(const LevelParameters &parameters) const {
  return std::max<Level>({0, rawUnderflow ? -raw : 0,
                          bootstrapInputUnderflow ? Level(parameters.bootstrapInputMin) - raw : 0,
                          sinkOutputUnderflow ? Level(parameters.sinkOutputMin) - output : 0});
}

NodeLevels detail::evaluateNode(const PlacementGraph &graph, const LevelParameters &parameters,
                                const std::vector<bool> &bootstraps,
                                const std::vector<NodeLevels> &levels, NodeId id) {
  return evaluateNodeAtTarget(graph, parameters, levels, id,
                              bootstraps[id] ? parameters.resetLevel : -1);
}

NodeLevels detail::evaluateNodeAtTarget(const PlacementGraph &graph,
                                        const LevelParameters &parameters,
                                        const std::vector<NodeLevels> &levels, NodeId id,
                                        std::int32_t target) {
  const auto &node = graph.node(id);
  NodeLevels result;
  if (node.predecessors.empty()) {
    result.input = *node.freshInputLevel;
  } else {
    result.witnessPredecessor = node.predecessors.front();
    result.input = levels[result.witnessPredecessor].output;
    for (NodeId pred : node.predecessors) {
      if (levels[pred].output < result.input) {
        result.input = levels[pred].output;
        result.witnessPredecessor = pred;
      }
    }
  }
  // Inputs/costs are int32 and node count is bounded by uint32, so even an
  // infeasible reset-free path fits in the signed 64-bit level representation.
  result.raw = result.input - node.consume;
  result.output = target >= 0 ? target : result.raw;
  result.rawUnderflow = result.raw < 0;
  result.ineligibleBootstrap = target >= 0 && !node.bootstrapEligible;
  result.bootstrapInputUnderflow = target >= 0 && result.raw < parameters.bootstrapInputMin;
  result.sinkOutputUnderflow = node.successors.empty() && result.output < parameters.sinkOutputMin;
  return result;
}

std::vector<NodeId> detail::witnessPath(const std::vector<NodeLevels> &levels,
                                        const std::vector<bool> &bootstraps, NodeId violation) {
  std::vector<NodeId> path;
  NodeId id = violation;
  while (id != noNode) {
    path.push_back(id);
    // The violating node itself may be an invalid reset. Its incoming path is
    // still needed; only a preceding reset terminates the witness.
    if (id != violation && bootstraps[id])
      break;
    id = levels[id].witnessPredecessor;
  }
  std::reverse(path.begin(), path.end());
  return path;
}

FullEvaluation LevelEvaluator::evaluate(const PlacementGraph &graph,
                                        const LevelParameters &parameters,
                                        const std::vector<bool> &bootstraps) {
  parameters.validate();
  if (bootstraps.size() != graph.size())
    throw std::invalid_argument("bootstrap vector must match graph size");
  std::vector<std::int32_t> targets(graph.size(), -1);
  for (NodeId id = 0; id < graph.size(); ++id)
    if (bootstraps[id])
      targets[id] = parameters.resetLevel;
  return evaluateTargets(graph, parameters, targets);
}

FullEvaluation LevelEvaluator::evaluateTargets(const PlacementGraph &graph,
                                               const LevelParameters &parameters,
                                               const std::vector<std::int32_t> &targets) {
  parameters.validate();
  if (targets.size() != graph.size())
    throw std::invalid_argument("target vector must match graph size");
  std::vector<bool> bootstraps;
  bootstraps.reserve(targets.size());
  for (auto target : targets) {
    if (target < -1)
      throw std::invalid_argument("invalid bootstrap target");
    bootstraps.push_back(target >= 0);
  }
  FullEvaluation result;
  result.levels.resize(graph.size());
  NodeId worst = noNode;
  for (NodeId id : graph.topologicalOrder()) {
    auto &level = result.levels[id];
    level = detail::evaluateNodeAtTarget(graph, parameters, result.levels, id, targets[id]);
    if (!level.violating())
      continue;
    ++result.evaluation.violatingNodes;
    const Level deficit = level.deficit(parameters);
    if (worst == noNode || deficit > result.evaluation.worstDeficit ||
        (deficit == result.evaluation.worstDeficit && id < worst)) {
      worst = id;
      result.evaluation.worstDeficit = deficit;
    }
  }
  result.evaluation.feasible = worst == noNode;
  if (worst != noNode)
    result.evaluation.witnessPath = detail::witnessPath(result.levels, bootstraps, worst);
  return result;
}

} // namespace farkfhe
