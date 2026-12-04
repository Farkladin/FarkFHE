#ifndef FARKFHE_PLACEMENT_PLACEMENTGRAPH_H_
#define FARKFHE_PLACEMENT_PLACEMENTGRAPH_H_
#include <cstddef>
#include <cstdint>
#include <limits>
#include <optional>
#include <vector>

namespace farkfhe {

using NodeId = std::uint32_t;
using Level = std::int64_t;
inline constexpr NodeId noNode = std::numeric_limits<NodeId>::max();

// A node represents one ciphertext value, including explicit source values.
// Source nodes must have freshInputLevel; non-source nodes must not have it.
struct NodeSpec {
  std::vector<NodeId> predecessors;
  std::int32_t consume = 0;
  bool bootstrapEligible = false;
  std::optional<std::int32_t> freshInputLevel;
};

struct PlacementNode {
  std::vector<NodeId> predecessors;
  std::vector<NodeId> successors;
  std::int32_t consume;
  bool bootstrapEligible;
  std::optional<std::int32_t> freshInputLevel;
};

// Immutable after construction. IDs follow the input vector; they need not be
// topological. Duplicate operands are collapsed to one dependency edge.
class PlacementGraph {
public:
  explicit PlacementGraph(std::vector<NodeSpec> specs);

  std::size_t size() const { return nodes_.size(); }
  const PlacementNode &node(NodeId id) const { return nodes_.at(id); }
  const std::vector<NodeId> &topologicalOrder() const { return topo_; }
  std::size_t topologicalIndex(NodeId id) const { return rank_.at(id); }

private:
  std::vector<PlacementNode> nodes_;
  std::vector<NodeId> topo_;
  std::vector<std::size_t> rank_;
};

} // namespace farkfhe

#endif // FARKFHE_PLACEMENT_PLACEMENTGRAPH_H_
