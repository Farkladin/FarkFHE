#include "EjectionSearch.h"

#include <algorithm>
#include <map>
#include <queue>
#include <set>
#include <stdexcept>
#include <tuple>

namespace farkfhe {

void ChainOptions::validate() const {
  if (maxDepth < 1 || maxDepth > 16 || beamWidth < 1 || beamWidth > 64 || candidateLimit < 1 ||
      candidateLimit > 1024 || radius > 128 || maxVisitedStates < 1 || maxDeficit < 0 ||
      maxCostIncrease < 0)
    throw std::invalid_argument("invalid ejection-chain limits");
}

void ChainStats::accumulate(const ChainStats &other) {
  evaluations += other.evaluations;
  seedPairs += other.seedPairs;
  visitedStates += other.visitedStates;
  prunedStates += other.prunedStates;
  infeasibleEvaluations += other.infeasibleEvaluations;
  unresolvedEvaluations += other.unresolvedEvaluations;
  maxDepthReached = std::max(maxDepthReached, other.maxDepthReached);
  acceptedDepth = std::max(acceptedDepth, other.acceptedDepth);
  evaluationBudgetExhausted |= other.evaluationBudgetExhausted;
  visitedLimitReached |= other.visitedLimitReached;
}

std::vector<NodeId> CandidateIndex::rank(const std::vector<NodeId> &sites,
                                         const std::vector<NodeId> &anchors,
                                         const std::vector<NodeId> &witness, std::size_t radius,
                                         std::size_t limit) const {
  if (limit == 0)
    return {};
  const auto unreachable = std::numeric_limits<std::size_t>::max();
  std::vector<std::size_t> distance(graph_.size(), unreachable);
  std::vector<bool> onWitness(graph_.size(), false);
  std::queue<NodeId> queue;
  auto seed = [&](NodeId id) {
    if (id >= graph_.size())
      throw std::invalid_argument("invalid chain frontier ID");
    if (distance[id] == unreachable) {
      distance[id] = 0;
      queue.push(id);
    }
  };
  for (NodeId id : anchors)
    seed(id);
  for (NodeId id : witness) {
    seed(id);
    onWitness[id] = true;
  }
  // Measure undirected graph distance from the anchors and violation witness.
  while (!queue.empty()) {
    const auto id = queue.front();
    queue.pop();
    if (distance[id] == radius)
      continue;
    auto visit = [&](NodeId next) {
      if (distance[next] == unreachable) {
        distance[next] = distance[id] + 1;
        queue.push(next);
      }
    };
    for (auto next : graph_.node(id).predecessors)
      visit(next);
    for (auto next : graph_.node(id).successors)
      visit(next);
  }
  auto ranked = sites;
  for (auto id : sites)
    if (id >= graph_.size())
      throw std::invalid_argument("invalid candidate ID");
  std::stable_sort(ranked.begin(), ranked.end(), [&](NodeId a, NodeId b) {
    auto score = [&](NodeId id) {
      const auto &node = graph_.node(id);
      const bool bottleneck = node.predecessors.size() > 1 || node.successors.size() > 1;
      return std::tuple(!onWitness[id], distance[id], !bottleneck, graph_.topologicalIndex(id), id);
    };
    return score(a) < score(b);
  });
  ranked.erase(std::unique(ranked.begin(), ranked.end()), ranked.end());
  if (ranked.size() <= limit)
    return ranked;
  // Reserve up to two slots for different topological portions of the graph.
  const auto diversity = limit >= 4 ? std::size_t{2} : std::size_t{0};
  std::vector<NodeId> result(ranked.begin(),
                             ranked.begin() + static_cast<std::ptrdiff_t>(limit - diversity));
  auto global = sites;
  std::sort(global.begin(), global.end(), [&](NodeId a, NodeId b) {
    return graph_.topologicalIndex(a) < graph_.topologicalIndex(b);
  });
  for (auto id : {global.front(), global.back()})
    if (result.size() < limit && std::find(result.begin(), result.end(), id) == result.end())
      result.push_back(id);
  for (auto id : ranked)
    if (result.size() < limit && std::find(result.begin(), result.end(), id) == result.end())
      result.push_back(id);
  return result;
}

namespace {
struct Frontier {
  std::vector<std::int32_t> targets;
  std::vector<NodeId> ejected;
  ChainEvaluation evaluation;
};
using SparsePlacement = std::vector<std::pair<NodeId, std::int32_t>>;
using Signature = std::pair<SparsePlacement, std::vector<NodeId>>;

class Search {
public:
  Search(const PlacementGraph &graph, const BootstrapCostModel &objective,
         const std::vector<std::int32_t> &initialTargets, const ChainEvaluation &initial,
         ChainOptions options, std::size_t budget,
         const std::function<ChainEvaluation(const std::vector<std::int32_t> &)> &evaluate,
         bool expansion = false)
      : objective_(objective), root_(initialTargets), initial_(initial), options_(options),
        budget_(budget), evaluate_(evaluate), index_(graph), expansion_(expansion) {
    for (NodeId id : graph.topologicalOrder()) {
      if (graph.node(id).bootstrapEligible)
        sites_.push_back(id);
      if (root_[id] >= 0)
        active_.push_back(id);
    }
  }

  ChainResult run() {
    if (expansion_)
      return expand();
    if (active_.size() < 2 || initial_.objective == 0 || objective_.targets().empty())
      return result_;
    if (budget_ == 0) {
      result_.stats.evaluationBudgetExhausted = true;
      return result_;
    }
    auto explorePair = [&](NodeId u, NodeId v) {
      ++result_.stats.seedPairs;
      Frontier parent{root_, {u, v}, initial_};
      parent.targets[u] = parent.targets[v] = -1;
      std::vector<Frontier> beam;
      const auto replacements =
          index_.rank(sites_, {u, v}, {}, options_.radius, options_.candidateLimit);
      for (auto site : replacements) {
        if (parent.targets[site] >= 0)
          continue;
        for (auto target : objective_.targets()) {
          auto next = parent;
          next.targets[site] = target.level;
          if (consider(std::move(next), 1, beam))
            return true;
          if (stopped())
            break;
        }
        if (stopped())
          break;
      }
      if (options_.maxDepth > 1) {
        sortBeam(beam);
        for (const auto &frontier : beam) {
          if (stopped())
            break;
          if (descend(frontier, 1))
            return true;
        }
      }
      return false;
    };
    // Generate pair neighborhoods lazily so a small budget does not first
    // allocate and rank every possible anchor's pair list.
    std::set<std::pair<NodeId, NodeId>> pairs;
    for (auto u : active_) {
      if (stopped())
        break;
      const auto nearby =
          index_.rank(active_, {u}, {}, options_.radius, options_.candidateLimit + 1);
      for (auto v : nearby) {
        if (stopped())
          break;
        if (u == v)
          continue;
        const auto pair = std::pair(std::min(u, v), std::max(u, v));
        if (pairs.insert(pair).second && explorePair(pair.first, pair.second))
          return result_;
      }
    }
    return result_;
  }

private:
  ChainResult expand() {
    if (initial_.objective == 0 || objective_.targets().empty())
      return result_;
    for (auto removed : active_) {
      std::vector<Frontier> beam;
      // Deletion also permits replacing the old site with several new sites.
      std::vector<std::int32_t> choices{-1};
      for (auto target : objective_.targets())
        if (objective_.cost(target.level) < objective_.cost(root_[removed]))
          choices.push_back(target.level);
      for (auto target : choices) {
        if (stopped())
          break;
        Frontier next{root_, {removed}, initial_};
        next.targets[removed] = target;
        if (consider(std::move(next), 1, beam))
          return result_;
      }
      for (const auto &next : beam) {
        if (stopped())
          break;
        if (descend(next, 1))
          return result_;
      }
      if (stopped())
        break;
    }
    return result_;
  }

  bool stopped() const {
    return result_.stats.evaluationBudgetExhausted || result_.stats.visitedLimitReached;
  }

  void sortBeam(std::vector<Frontier> &beam) const {
    std::stable_sort(beam.begin(), beam.end(), [](const auto &a, const auto &b) {
      auto score = [](const auto &x) {
        return std::tuple(!x.evaluation.feasible, !x.evaluation.exactViolationInfo,
                          x.evaluation.violatingNodes, x.evaluation.worstDeficit,
                          x.evaluation.objective);
      };
      return score(a) != score(b) ? score(a) < score(b) : a.targets < b.targets;
    });
    if (beam.size() > options_.beamWidth)
      beam.resize(options_.beamWidth);
  }

  bool consider(Frontier candidate, std::size_t depth, std::vector<Frontier> &beam) {
    // Future expansion only adds nonnegative prices, so this lower bound
    // cannot exclude any strict improvement, including free targets.
    if (expansion_ && objective_.evaluate(candidate.targets).bootstrapCost >= initial_.objective) {
      ++result_.stats.prunedStates;
      return false;
    }
    std::sort(candidate.ejected.begin(), candidate.ejected.end());
    SparsePlacement placement;
    for (NodeId id = 0; id < candidate.targets.size(); ++id)
      if (candidate.targets[id] >= 0)
        placement.emplace_back(id, candidate.targets[id]);
    Signature key{std::move(placement), candidate.ejected};
    const auto prior = visited_.find(key);
    if (prior != visited_.end() && prior->second <= depth) {
      ++result_.stats.prunedStates;
      return false;
    }
    if (prior == visited_.end() && visited_.size() == options_.maxVisitedStates) {
      result_.stats.visitedLimitReached = true;
      return false;
    }
    if (result_.stats.evaluations == budget_) {
      result_.stats.evaluationBudgetExhausted = true;
      return false;
    }
    visited_.insert_or_assign(std::move(key), depth);
    result_.stats.visitedStates = visited_.size();
    ++result_.stats.evaluations;
    result_.stats.maxDepthReached = std::max(result_.stats.maxDepthReached, depth);
    candidate.evaluation = evaluate_(candidate.targets);
    const auto &evaluation = candidate.evaluation;
    if (evaluation.objective < 0 || evaluation.objective > maxExactCost ||
        evaluation.bootstrapCount != objective_.evaluate(candidate.targets).bootstrapCount ||
        (!expansion_ && evaluation.bootstrapCount != initial_.bootstrapCount - 1))
      throw std::logic_error("invalid ejection-chain callback evaluation");
    if (evaluation.feasible && evaluation.objective < initial_.objective) {
      result_.targets = std::move(candidate.targets);
      result_.evaluation = evaluation;
      result_.stats.acceptedDepth = depth;
      return true;
    }
    if (!evaluation.feasible) {
      if (evaluation.exactViolationInfo)
        ++result_.stats.infeasibleEvaluations;
      else
        ++result_.stats.unresolvedEvaluations;
    }
    if ((evaluation.exactViolationInfo && (evaluation.violatingNodes > options_.maxViolatingNodes ||
                                           evaluation.worstDeficit > options_.maxDeficit)) ||
        (evaluation.objective > initial_.objective &&
         evaluation.objective - initial_.objective > options_.maxCostIncrease)) {
      ++result_.stats.prunedStates;
      return false;
    }
    if (depth < options_.maxDepth) {
      beam.push_back(std::move(candidate));
      sortBeam(beam); // Keep memory bounded by beam width at each depth.
    }
    return false;
  }

  bool descend(const Frontier &parent, std::size_t depth) {
    if (depth >= options_.maxDepth || stopped())
      return false;
    if (expansion_) {
      std::vector<Frontier> beam;
      const auto ranked = index_.rank(sites_, parent.ejected, parent.evaluation.witness,
                                      options_.radius, options_.candidateLimit);
      for (auto site : ranked) {
        if (parent.targets[site] >= 0)
          continue;
        for (auto target : objective_.targets()) {
          auto next = parent;
          next.targets[site] = target.level;
          if (consider(std::move(next), depth + 1, beam))
            return true;
          if (stopped())
            break;
        }
        if (stopped())
          break;
      }
      for (const auto &next : beam) {
        if (stopped())
          break;
        if (descend(next, depth + 1))
          return true;
      }
      return false;
    }
    std::vector<NodeId> movable;
    for (auto id : active_)
      if (parent.targets[id] >= 0 &&
          !std::binary_search(parent.ejected.begin(), parent.ejected.end(), id))
        movable.push_back(id);
    movable = index_.rank(movable, {}, parent.evaluation.witness, options_.radius,
                          options_.candidateLimit);
    std::vector<Frontier> beam;
    for (auto removed : movable) {
      auto replacements = index_.rank(sites_, {removed}, parent.evaluation.witness, options_.radius,
                                      options_.candidateLimit);
      for (auto site : replacements) {
        if (parent.targets[site] >= 0 && site != removed)
          continue;
        for (auto target : objective_.targets()) {
          if (site == removed && target.level == parent.targets[removed])
            continue;
          auto next = parent;
          next.targets[removed] = -1;
          next.targets[site] = target.level;
          next.ejected.push_back(removed);
          if (consider(std::move(next), depth + 1, beam))
            return true;
          if (stopped())
            break;
        }
        if (stopped())
          break;
      }
      if (stopped())
        break;
    }
    sortBeam(beam);
    for (const auto &next : beam) {
      if (stopped())
        break;
      if (descend(next, depth + 1))
        return true;
    }
    return false;
  }

  const BootstrapCostModel &objective_;
  const std::vector<std::int32_t> &root_;
  ChainEvaluation initial_;
  ChainOptions options_;
  std::size_t budget_;
  const std::function<ChainEvaluation(const std::vector<std::int32_t> &)> &evaluate_;
  CandidateIndex index_;
  bool expansion_;
  std::vector<NodeId> sites_, active_;
  std::map<Signature, std::size_t> visited_;
  ChainResult result_;
};
} // namespace

ChainResult searchEjectionChain(
    const PlacementGraph &graph, const BootstrapCostModel &objective,
    const std::vector<std::int32_t> &initialTargets, const ChainEvaluation &initialEvaluation,
    ChainOptions options, std::size_t maxEvaluations,
    const std::function<ChainEvaluation(const std::vector<std::int32_t> &)> &evaluate) {
  options.validate();
  if (initialTargets.size() != graph.size())
    throw std::invalid_argument("ejection-chain seed dimensions do not match");
  const auto lower = objective.evaluate(initialTargets);
  if (!initialEvaluation.feasible || initialEvaluation.bootstrapCount != lower.bootstrapCount ||
      initialEvaluation.objective < lower.bootstrapCost ||
      initialEvaluation.objective > maxExactCost)
    throw std::invalid_argument("ejection chain requires a feasible consistent seed");
  for (NodeId id = 0; id < graph.size(); ++id)
    if (initialTargets[id] >= 0 && !graph.node(id).bootstrapEligible)
      throw std::invalid_argument("ejection-chain seed uses an ineligible site");
  return Search(graph, objective, initialTargets, initialEvaluation, options, maxEvaluations,
                evaluate)
      .run();
}

ChainResult searchCostRepair(
    const PlacementGraph &graph, const BootstrapCostModel &objective,
    const std::vector<std::int32_t> &initialTargets, const ChainEvaluation &initialEvaluation,
    ChainOptions options, std::size_t maxEvaluations,
    const std::function<ChainEvaluation(const std::vector<std::int32_t> &)> &evaluate) {
  options.validate();
  if (initialTargets.size() != graph.size())
    throw std::invalid_argument("cost-repair seed dimensions do not match");
  const auto lower = objective.evaluate(initialTargets);
  if (!initialEvaluation.feasible || initialEvaluation.bootstrapCount != lower.bootstrapCount ||
      initialEvaluation.objective < lower.bootstrapCost ||
      initialEvaluation.objective > maxExactCost)
    throw std::invalid_argument("cost repair requires a feasible consistent seed");
  for (NodeId id = 0; id < graph.size(); ++id)
    if (initialTargets[id] >= 0 && !graph.node(id).bootstrapEligible)
      throw std::invalid_argument("cost-repair seed uses an ineligible site");
  return Search(graph, objective, initialTargets, initialEvaluation, options, maxEvaluations,
                evaluate, true)
      .run();
}

} // namespace farkfhe
