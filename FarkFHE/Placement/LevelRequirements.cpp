#include "LevelRequirements.h"

#include <algorithm>
#include <queue>
#include <stdexcept>

namespace farkfhe {

LevelRequirements::LevelRequirements(const PlacementGraph &graph, LevelParameters parameters,
                                     std::vector<std::int32_t> targets)
    : graph_(graph), parameters_(parameters), targets_(std::move(targets)), input_(graph.size()),
      output_(graph.size()) {
  parameters_.validate();
  if (targets_.size() != graph.size())
    throw std::invalid_argument("required-level target dimensions");
  for (auto target : targets_)
    if (target < -1)
      throw std::invalid_argument("invalid required-level target");
  DemandUpdateMetrics metrics;
  for (auto it = graph.topologicalOrder().rbegin(); it != graph.topologicalOrder().rend(); ++it)
    recompute(*it, metrics);
}

void LevelRequirements::recompute(NodeId id, DemandUpdateMetrics &metrics) {
  ++metrics.visitedNodes;
  const auto &node = graph_.node(id);
  Level required = node.successors.empty() ? parameters_.sinkOutputMin : 0;
  for (auto next : node.successors) {
    ++metrics.inspectedEdges;
    required = std::max(required, input_[next]);
  }
  output_[id] = required;
  // A fixed reset cuts dependency on its output requirement, but its target
  // must separately satisfy output_[id]. Its raw input must still be legal.
  input_[id] = node.consume + (targets_[id] >= 0 ? Level(parameters_.bootstrapInputMin) : required);
}

DemandUpdateMetrics LevelRequirements::setTargetLevel(NodeId id, std::int32_t target) {
  if (id >= graph_.size() || target < -1)
    throw std::invalid_argument("invalid demand update");
  DemandUpdateMetrics metrics;
  if (targets_[id] == target)
    return metrics;
  targets_[id] = target;
  // Max rank first: every affected successor is processed before its parents.
  // Duplicate queue entries are harmless; this avoids an O(V) clear per update.
  std::priority_queue<std::pair<std::size_t, NodeId>> pending;
  pending.emplace(graph_.topologicalIndex(id), id);
  while (!pending.empty()) {
    const auto node = pending.top().second;
    pending.pop();
    const auto before = input_[node];
    recompute(node, metrics);
    if (input_[node] == before)
      continue;
    for (auto pred : graph_.node(node).predecessors)
      pending.emplace(graph_.topologicalIndex(pred), pred);
  }
  return metrics;
}

} // namespace farkfhe
