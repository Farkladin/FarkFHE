#include "PlacementGraph.h"

#include <algorithm>
#include <functional>
#include <queue>
#include <stdexcept>
#include <utility>

namespace farkfhe {

PlacementGraph::PlacementGraph(std::vector<NodeSpec> specs) {
  if (specs.size() >= noNode)
    throw std::invalid_argument("too many placement nodes");
  nodes_.reserve(specs.size());
  for (auto &spec : specs) {
    if (spec.consume < 0)
      throw std::invalid_argument("level consumption must be nonnegative");
    auto &preds = spec.predecessors;
    std::sort(preds.begin(), preds.end());
    preds.erase(std::unique(preds.begin(), preds.end()), preds.end());
    for (NodeId pred : preds)
      if (pred >= specs.size())
        throw std::invalid_argument("predecessor ID is outside the graph");
    if (preds.empty() != spec.freshInputLevel.has_value())
      throw std::invalid_argument("only sources must specify fresh input levels");
    if (spec.freshInputLevel && *spec.freshInputLevel < 0)
      throw std::invalid_argument("fresh input level must be nonnegative");
    nodes_.push_back(
        {std::move(preds), {}, spec.consume, spec.bootstrapEligible, spec.freshInputLevel});
  }

  std::vector<std::size_t> indegree(size());
  std::priority_queue<NodeId, std::vector<NodeId>, std::greater<NodeId>> ready;
  for (NodeId id = 0; id < size(); ++id) {
    indegree[id] = nodes_[id].predecessors.size();
    for (NodeId pred : nodes_[id].predecessors)
      nodes_[pred].successors.push_back(id);
    if (indegree[id] == 0)
      ready.push(id);
  }
  rank_.resize(size());
  topo_.reserve(size());
  while (!ready.empty()) {
    const NodeId id = ready.top();
    ready.pop();
    rank_[id] = topo_.size();
    topo_.push_back(id);
    for (NodeId succ : nodes_[id].successors)
      if (--indegree[succ] == 0)
        ready.push(succ);
  }
  if (topo_.size() != size())
    throw std::invalid_argument("placement graph contains a cycle");
}

} // namespace farkfhe
