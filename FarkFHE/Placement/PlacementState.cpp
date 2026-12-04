#include "PlacementState.h"

#include <algorithm>
#include <functional>
#include <queue>
#include <stdexcept>

namespace farkfhe {

PlacementState::PlacementState(PlacementGraph graph, LevelParameters parameters,
                               std::vector<bool> initialBootstraps)
    : graph_(std::move(graph)), parameters_(parameters), bootstraps_(std::move(initialBootstraps)),
      queuedGeneration_(graph_.size(), 0) {
  if (bootstraps_.empty())
    bootstraps_.resize(graph_.size(), false);
  if (bootstraps_.size() != graph_.size())
    throw std::invalid_argument("bootstrap vector must match graph size");
  targets_.resize(graph_.size(), -1);
  for (NodeId id = 0; id < graph_.size(); ++id)
    if (bootstraps_[id])
      targets_[id] = parameters_.resetLevel;
  initialize();
}

PlacementState::PlacementState(PlacementGraph graph, LevelParameters parameters,
                               TargetPlacement initialTargets, TargetInitialization)
    : graph_(std::move(graph)), parameters_(parameters), targets_(std::move(initialTargets.levels)),
      queuedGeneration_(graph_.size(), 0) {
  for (auto target : targets_)
    bootstraps_.push_back(target >= 0);
  initialize();
}

PlacementState PlacementState::withTargets(PlacementGraph graph, LevelParameters parameters,
                                           TargetPlacement initialTargets) {
  return PlacementState(std::move(graph), parameters, std::move(initialTargets),
                        TargetInitialization{});
}

void PlacementState::initialize() {
  auto full = LevelEvaluator::evaluateTargets(graph_, parameters_, targets_);
  levels_ = std::move(full.levels);
  bootstrapCount_ =
      static_cast<std::size_t>(std::count(bootstraps_.begin(), bootstraps_.end(), true));
  for (NodeId id = 0; id < graph_.size(); ++id)
    if (levels_[id].violating())
      violations_.emplace(-levels_[id].deficit(parameters_), id);
}

Evaluation PlacementState::evaluation() const {
  Evaluation result;
  result.feasible = violations_.empty();
  result.violatingNodes = violations_.size();
  if (!violations_.empty()) {
    const auto [negativeDeficit, worst] = *violations_.begin();
    result.worstDeficit = -negativeDeficit;
    result.witnessPath = detail::witnessPath(levels_, bootstraps_, worst);
  }
  return result;
}

FullEvaluation PlacementState::verifyFull() const {
  return LevelEvaluator::evaluateTargets(graph_, parameters_, targets_);
}

void PlacementState::replaceLevels(NodeId id, const NodeLevels &replacement) {
  const auto &old = levels_[id];
  if (old.violating())
    violations_.erase({-old.deficit(parameters_), id});
  levels_[id] = replacement;
  if (replacement.violating())
    violations_.emplace(-replacement.deficit(parameters_), id);
}

UpdateMetrics PlacementState::setBootstrap(NodeId id, bool enabled) {
  return setTargetLevel(id, enabled ? parameters_.resetLevel : -1);
}

UpdateMetrics PlacementState::setTargetLevel(NodeId id, std::int32_t target) {
  if (id >= graph_.size())
    throw std::out_of_range("bootstrap node is outside the graph");
  if (target < -1)
    throw std::invalid_argument("invalid bootstrap target");
  if (targets_[id] == target)
    return {};
  trail_.push_back(TargetChange{id, targets_[id]});
  if (target >= 0 && !bootstraps_[id])
    ++bootstrapCount_;
  else if (target < 0 && bootstraps_[id])
    --bootstrapCount_;
  targets_[id] = target;
  bootstraps_[id] = target >= 0;

  // Generation stamps deduplicate queued nodes without clearing the array on
  // every update. Clear it only when the counter wraps around.
  if (++generation_ == 0) {
    std::fill(queuedGeneration_.begin(), queuedGeneration_.end(), 0);
    generation_ = 1;
  }
  // Process affected nodes in topological order so predecessors are current.
  using WorkItem = std::pair<std::size_t, NodeId>;
  std::priority_queue<WorkItem, std::vector<WorkItem>, std::greater<WorkItem>> work;
  auto enqueue = [&](NodeId next) {
    if (queuedGeneration_[next] != generation_) {
      queuedGeneration_[next] = generation_;
      work.emplace(graph_.topologicalIndex(next), next);
    }
  };
  enqueue(id);
  UpdateMetrics metrics;
  while (!work.empty()) {
    const NodeId current = work.top().second;
    work.pop();
    ++metrics.visitedNodes;
    metrics.inspectedEdges += graph_.node(current).predecessors.size();
    const NodeLevels next =
        detail::evaluateNodeAtTarget(graph_, parameters_, levels_, current, targets_[current]);
    const bool outputChanged = next.output != levels_[current].output;
    if (next != levels_[current]) {
      trail_.push_back(LevelChange{current, levels_[current]});
      replaceLevels(current, next);
    }
    // An unchanged output blocks propagation, but its local input, witness,
    // raw level and violations above must still be updated and trailed.
    if (outputChanged) {
      metrics.inspectedEdges += graph_.node(current).successors.size();
      for (NodeId succ : graph_.node(current).successors)
        enqueue(succ);
    }
  }
  return metrics;
}

void PlacementState::rollback(Checkpoint checkpoint) {
  if (checkpoint > trail_.size())
    throw std::invalid_argument("checkpoint is beyond the current trail");
  // Undo in reverse order so both cached levels and target counts are restored.
  while (trail_.size() > checkpoint) {
    const auto &change = trail_.back();
    if (const auto *level = std::get_if<LevelChange>(&change)) {
      replaceLevels(level->id, level->oldLevels);
    } else {
      const auto &target = std::get<TargetChange>(change);
      if (target.oldTarget >= 0 && !bootstraps_[target.id])
        ++bootstrapCount_;
      else if (target.oldTarget < 0 && bootstraps_[target.id])
        --bootstrapCount_;
      targets_[target.id] = target.oldTarget;
      bootstraps_[target.id] = target.oldTarget >= 0;
    }
    trail_.pop_back();
  }
}

void PlacementState::discardHistory() { trail_.clear(); }

} // namespace farkfhe
