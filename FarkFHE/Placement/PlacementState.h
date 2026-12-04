#ifndef FARKFHE_PLACEMENT_PLACEMENTSTATE_H_
#define FARKFHE_PLACEMENT_PLACEMENTSTATE_H_
#include "LevelEvaluator.h"

#include <set>
#include <utility>
#include <variant>

namespace farkfhe {

struct UpdateMetrics {
  std::size_t visitedNodes = 0;
  std::size_t inspectedEdges = 0;
};

struct TargetPlacement {
  std::vector<std::int32_t> levels;
};

class PlacementState {
public:
  using Checkpoint = std::size_t;

  // Owns the graph so later mutation/destruction of the caller's graph cannot
  // invalidate a search. An omitted initial placement means no bootstraps.
  PlacementState(PlacementGraph graph, LevelParameters parameters,
                 std::vector<bool> initialBootstraps = {});
  static PlacementState withTargets(PlacementGraph graph, LevelParameters parameters,
                                    TargetPlacement initialTargets);

  const PlacementGraph &graph() const { return graph_; }
  LevelParameters parameters() const { return parameters_; }
  const std::vector<bool> &bootstraps() const { return bootstraps_; }
  const std::vector<std::int32_t> &targets() const { return targets_; }
  const std::vector<NodeLevels> &levels() const { return levels_; }
  std::size_t bootstrapCount() const { return bootstrapCount_; }
  Evaluation evaluation() const;
  FullEvaluation verifyFull() const;

  // Eager propagation keeps levels, metrics and checkpoints consistent after
  // every call, including temporarily infeasible intermediate placements.
  UpdateMetrics setBootstrap(NodeId id, bool enabled);
  UpdateMetrics setTargetLevel(NodeId id, std::int32_t target);
  Checkpoint checkpoint() const { return trail_.size(); }
  // Checkpoints are LIFO trail positions. A rollback/discard invalidates tokens
  // from the abandoned branch; callers must not reuse those tokens.
  void rollback(Checkpoint checkpoint);
  void discardHistory();

private:
  struct TargetInitialization {};
  PlacementState(PlacementGraph graph, LevelParameters parameters, TargetPlacement initialTargets,
                 TargetInitialization);
  struct TargetChange {
    NodeId id;
    std::int32_t oldTarget;
  };
  struct LevelChange {
    NodeId id;
    NodeLevels oldLevels;
  };
  using Change = std::variant<TargetChange, LevelChange>;
  void replaceLevels(NodeId id, const NodeLevels &replacement);
  void initialize();

  PlacementGraph graph_;
  LevelParameters parameters_;
  std::vector<bool> bootstraps_;
  std::vector<std::int32_t> targets_;
  std::vector<NodeLevels> levels_;
  std::size_t bootstrapCount_ = 0;
  // Negative deficit first, then node ID, for deterministic worst witnesses.
  std::set<std::pair<Level, NodeId>> violations_;
  std::vector<Change> trail_;
  std::vector<std::uint64_t> queuedGeneration_;
  std::uint64_t generation_ = 0;
};

} // namespace farkfhe

#endif // FARKFHE_PLACEMENT_PLACEMENTSTATE_H_
