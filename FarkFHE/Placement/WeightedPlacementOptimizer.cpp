#include "WeightedPlacementOptimizer.h"

#include <algorithm>
#include <chrono>
#include <initializer_list>
#include <set>
#include <stdexcept>

namespace farkfhe {

WeightedSeedPlacement WeightedGreedyScheduler::schedule(const PlacementGraph &graph,
                                                        LevelParameters parameters,
                                                        const BootstrapCostModel &costModel) {
  parameters.validate();
  costModel.validateSize(graph.size());
  TargetPlacement placement{std::vector<std::int32_t>(graph.size(), -1)};
  std::vector<NodeLevels> levels(graph.size());
  const auto maximum = costModel.maximumLevel();
  for (NodeId id : graph.topologicalOrder()) {
    auto &level = levels[id];
    level = detail::evaluateNodeAtTarget(graph, parameters, levels, id, -1);
    if (maximum >= 0 && graph.node(id).bootstrapEligible &&
        level.raw >= parameters.bootstrapInputMin && level.raw < maximum) {
      placement.levels[id] = maximum;
      level.output = maximum;
    }
  }
  auto verified = LevelEvaluator::evaluateTargets(graph, parameters, placement.levels);
  return {std::move(placement), std::move(verified)};
}

namespace {
enum class Outcome { Rejected, Accepted, Exhausted };
enum class Move { Deletion, Target, Pair, Split, Shift };
using Insertion = std::pair<NodeId, std::int32_t>;

class Search {
public:
  Search(const PlacementGraph &graph, LevelParameters parameters,
         const BootstrapCostModel &costModel, OptimizerOptions options, TargetPlacement seed)
      : state_(PlacementState::withTargets(graph, parameters, std::move(seed))), model_(costModel),
        options_(options), seedCost_(model_.evaluate(state_.targets())),
        currentCost_(seedCost_.bootstrapCost) {
    for (NodeId id : graph.topologicalOrder())
      if (graph.node(id).bootstrapEligible)
        candidates_.push_back(id);
    if (options_.enableDomainSearch)
      required_.emplace(state_.graph(), parameters, state_.targets());
    seen_.insert(state_.targets());
    stats_.fullVerifications = 1;
  }

  WeightedOptimizationResult run() {
    auto status = OptimizationStatus::Completed;
    for (;;) {
      // Restart from the cheapest move family after every accepted change.
      auto outcome = options_.enableDeletion ? tryDeletion() : Outcome::Rejected;
      if (outcome == Outcome::Rejected && options_.enableTargetChanges)
        outcome = tryTargets(false);
      if (outcome == Outcome::Rejected && options_.enableDomainSearch)
        outcome = tryDomains();
      if (outcome == Outcome::Rejected && options_.enablePairs)
        outcome = tryPairs();
      // Give bounded multi-step repair a chance before quadratic M2 scans
      // consume the entire global budget on large fan-in matrix circuits.
      if (outcome == Outcome::Rejected && options_.enableEjectionChains)
        outcome = tryChain();
      if (outcome == Outcome::Rejected && options_.enableEjectionChains &&
          model_.targets().size() > 1)
        outcome = tryChain(true);
      if (outcome == Outcome::Rejected && options_.enableSplits)
        outcome = trySplits();
      if (outcome == Outcome::Rejected && options_.enableShifts &&
          (neutralAvailable() || model_.targets().size() > 1))
        outcome = tryShift();
      if (outcome == Outcome::Rejected && options_.enableTargetChanges && neutralAvailable())
        outcome = tryTargets(true);
      if (outcome == Outcome::Accepted)
        continue;
      if (outcome == Outcome::Exhausted)
        status = OptimizationStatus::BudgetExhausted;
      break;
    }
    auto verified = certify();
    const auto finalCost = model_.evaluate(state_.targets());
    if (finalCost.bootstrapCost > seedCost_.bootstrapCost ||
        (finalCost.bootstrapCost == seedCost_.bootstrapCost &&
         finalCost.bootstrapCount > seedCost_.bootstrapCount))
      throw std::logic_error("weighted search worsened its seed objective");
    return {status, {state_.targets()}, std::move(verified), seedCost_, finalCost, stats_};
  }

private:
  bool neutralAvailable() const { return stats_.acceptedNeutralMoves < options_.maxNeutralMoves; }

  std::vector<NodeId> active() const {
    std::vector<NodeId> sites;
    for (NodeId id : candidates_)
      if (state_.bootstraps()[id])
        sites.push_back(id);
    return sites;
  }

  FullEvaluation certify() {
    // Incremental state is used during search; certify it against a full pass.
    auto full = state_.verifyFull();
    ++stats_.fullVerifications;
    if (!full.evaluation.feasible || full.levels != state_.levels() ||
        full.evaluation != state_.evaluation() ||
        model_.evaluate(state_.targets()).bootstrapCost != currentCost_)
      throw std::logic_error("weighted candidate failed full verification");
    return full;
  }

  void setTarget(NodeId id, std::int32_t target) {
    currentCost_ += model_.cost(target) - model_.cost(state_.targets()[id]);
    const auto update = state_.setTargetLevel(id, target);
    stats_.visitedNodes += update.visitedNodes;
    stats_.inspectedEdges += update.inspectedEdges;
  }

  void refreshRequired() {
    if (!required_)
      return;
    for (NodeId id = 0; id < state_.targets().size(); ++id)
      if (required_->targets()[id] != state_.targets()[id])
        stats_.requiredVisitedNodes +=
            required_->setTargetLevel(id, state_.targets()[id]).visitedNodes;
  }

  Outcome tryDomains() {
    const auto &graph = state_.graph();
    const auto width = std::min(options_.domain.maxNodes, graph.size());
    if (width == 0)
      return Outcome::Rejected;
    auto anchors = active();
    std::stable_sort(anchors.begin(), anchors.end(), [&](NodeId a, NodeId b) {
      const auto score = [&](NodeId id) {
        return std::pair(model_.cost(state_.targets()[id]),
                         state_.levels()[id].output - required_->output()[id]);
      };
      return score(a) > score(b);
    });
    std::set<std::pair<std::size_t, std::vector<NodeId>>> tried;
    for (auto anchor : anchors) {
      const auto rank = graph.topologicalIndex(anchor);
      for (auto offset : {std::size_t{0}, width / 2, width - 1}) {
        const auto begin = std::min(rank > offset ? rank - offset : 0, graph.size() - width);
        const auto end = begin + width;
        std::vector<NodeId> on, off;
        for (auto pos = begin; pos < end; ++pos) {
          auto id = graph.topologicalOrder()[pos];
          if (!graph.node(id).bootstrapEligible)
            continue;
          (state_.targets()[id] >= 0 ? on : off).push_back(id);
        }
        auto nearby = [&](NodeId a, NodeId b) {
          const auto distance = [&](NodeId id) {
            const auto pos = graph.topologicalIndex(id);
            return pos > rank ? pos - rank : rank - pos;
          };
          return distance(a) < distance(b);
        };
        std::stable_sort(on.begin(), on.end(), nearby);
        std::stable_sort(off.begin(), off.end(), [&](NodeId a, NodeId b) {
          const auto joinA = graph.node(a).predecessors.size() > 1;
          const auto joinB = graph.node(b).predecessors.size() > 1;
          return joinA != joinB ? joinA : nearby(a, b);
        });
        std::vector<NodeId> free;
        const auto half = std::max<std::size_t>(1, options_.domain.maxFreeSites / 2);
        for (auto id : on)
          if (free.size() < half)
            free.push_back(id);
        for (auto id : off)
          if (free.size() < options_.domain.maxFreeSites)
            free.push_back(id);
        for (auto id : on)
          if (free.size() < options_.domain.maxFreeSites &&
              std::find(free.begin(), free.end(), id) == free.end())
            free.push_back(id);
        std::sort(free.begin(), free.end());
        if (free.empty() || !tried.emplace(begin, free).second)
          continue;
        if (stats_.evaluations == options_.maxEvaluations)
          return Outcome::Exhausted;
        ++stats_.evaluations;
        ++stats_.domainCalls;
        const auto started = std::chrono::steady_clock::now();
        auto local = optimizeLevelDomain(graph, state_.parameters(), model_, state_.targets(),
                                         state_.levels(), *required_, begin, end, free,
                                         options_.domain.maxWork);
        stats_.domainNanoseconds +=
            static_cast<std::uint64_t>(std::chrono::duration_cast<std::chrono::nanoseconds>(
                                           std::chrono::steady_clock::now() - started)
                                           .count());
        stats_.domainWork += local.work;
        stats_.domainLeaves += local.leaves;
        stats_.domainCompleted += local.completed;
        if (local.changes.empty())
          continue;
        const auto before = currentCost_;
        for (auto [id, target] : local.changes)
          setTarget(id, target);
        if (currentCost_ != before + local.after - local.before)
          throw std::logic_error("domain objective disagrees with exact full cost");
        certify();
        refreshRequired();
        ++stats_.domainImprovements;
        seen_.insert(state_.targets());
        state_.discardHistory();
        return Outcome::Accepted;
      }
    }
    return Outcome::Rejected;
  }

  Outcome attempt(Move move, std::initializer_list<NodeId> remove,
                  std::initializer_list<Insertion> insert, bool allowNeutral = false) {
    if (stats_.evaluations == options_.maxEvaluations)
      return Outcome::Exhausted;
    ++stats_.evaluations;
    switch (move) {
    case Move::Deletion:
      ++stats_.deletionAttempts;
      break;
    case Move::Target:
      ++stats_.targetAttempts;
      break;
    case Move::Pair:
      ++stats_.pairAttempts;
      break;
    case Move::Split:
      ++stats_.splitAttempts;
      break;
    case Move::Shift:
      ++stats_.shiftAttempts;
      break;
    }
    const auto checkpoint = state_.checkpoint();
    const Cost before = currentCost_;
    const auto beforeCount = state_.bootstrapCount();
    for (NodeId id : remove)
      setTarget(id, -1);
    for (auto [id, target] : insert)
      setTarget(id, target);
    const bool improves =
        currentCost_ < before || (currentCost_ == before && state_.bootstrapCount() < beforeCount);
    const bool neutral = !improves && currentCost_ == before &&
                         state_.bootstrapCount() == beforeCount && allowNeutral &&
                         neutralAvailable() && !seen_.contains(state_.targets());
    if ((improves || neutral) && state_.evaluation().feasible) {
      certify();
      refreshRequired();
      switch (move) {
      case Move::Deletion:
        ++stats_.acceptedDeletions;
        break;
      case Move::Target:
        ++stats_.acceptedTargetChanges;
        break;
      case Move::Pair:
        ++stats_.acceptedPairs;
        break;
      case Move::Split:
        ++stats_.acceptedSplits;
        break;
      case Move::Shift:
        ++stats_.acceptedShifts;
        break;
      }
      stats_.acceptedNeutralMoves += neutral;
      seen_.insert(state_.targets());
      state_.discardHistory();
      return Outcome::Accepted;
    }
    state_.rollback(checkpoint);
    currentCost_ = before;
    return Outcome::Rejected;
  }

  Outcome tryDeletion() {
    for (NodeId id : active()) {
      const auto outcome = attempt(Move::Deletion, {id}, {});
      if (outcome != Outcome::Rejected)
        return outcome;
    }
    return Outcome::Rejected;
  }

  Outcome tryTargets(bool allowNeutral) {
    for (NodeId id : active()) {
      for (auto target : model_.targets()) {
        if (state_.targets()[id] == target.level)
          continue;
        const auto outcome = attempt(Move::Target, {}, {{id, target.level}}, allowNeutral);
        if (outcome != Outcome::Rejected)
          return outcome;
      }
    }
    return Outcome::Rejected;
  }

  Outcome tryPairs() {
    const auto sites = active();
    const CandidateIndex index(state_.graph());
    std::set<std::pair<NodeId, NodeId>> visitedPairs;
    for (std::size_t i = 0; i < sites.size(); ++i) {
      const auto partners =
          options_.enableEjectionChains
              ? index.rank(sites, {sites[i]}, {}, options_.chain.radius,
                           options_.chain.candidateLimit + 1)
              : std::vector<NodeId>(sites.begin() + static_cast<std::ptrdiff_t>(i + 1),
                                    sites.end());
      for (auto partner : partners) {
        if (partner == sites[i])
          continue;
        const auto pair = std::minmax(sites[i], partner);
        if (!visitedPairs.emplace(pair.first, pair.second).second)
          continue;
        const auto replacements =
            options_.enableEjectionChains
                ? index.rank(candidates_, {sites[i], partner}, {}, options_.chain.radius,
                             options_.chain.candidateLimit)
                : candidates_;
        for (NodeId replacement : replacements) {
          if (state_.bootstraps()[replacement] &&
              (model_.targets().size() == 1 || (replacement != sites[i] && replacement != partner)))
            continue;
          for (auto target : model_.targets()) {
            const auto outcome =
                attempt(Move::Pair, {sites[i], partner}, {{replacement, target.level}});
            if (outcome != Outcome::Rejected)
              return outcome;
          }
        }
      }
    }
    return Outcome::Rejected;
  }

  Outcome trySplits() {
    const CandidateIndex index(state_.graph());
    for (NodeId removed : active()) {
      const auto sites = options_.enableEjectionChains
                             ? index.rank(candidates_, {removed}, {}, options_.chain.radius,
                                          options_.chain.candidateLimit)
                             : candidates_;
      for (std::size_t i = 0; i < sites.size(); ++i) {
        const auto first = sites[i];
        if (state_.bootstraps()[first] && first != removed)
          continue;
        for (std::size_t j = i + 1; j < sites.size(); ++j) {
          const auto second = sites[j];
          if (state_.bootstraps()[second] && second != removed)
            continue;
          for (auto a : model_.targets()) {
            for (auto b : model_.targets()) {
              const auto outcome =
                  attempt(Move::Split, {removed}, {{first, a.level}, {second, b.level}});
              if (outcome != Outcome::Rejected)
                return outcome;
            }
          }
        }
      }
    }
    return Outcome::Rejected;
  }

  Outcome tryShift() {
    for (NodeId removed : active()) {
      for (NodeId replacement : candidates_) {
        if (state_.bootstraps()[replacement])
          continue;
        for (auto target : model_.targets()) {
          const auto outcome = attempt(Move::Shift, {removed}, {{replacement, target.level}}, true);
          if (outcome != Outcome::Rejected)
            return outcome;
        }
      }
    }
    return Outcome::Rejected;
  }

  Outcome tryChain(bool expansion = false) {
    const auto checkpoint = state_.checkpoint();
    const auto rootTargets = state_.targets();
    const auto rootCost = currentCost_;
    ChainEvaluation initial{true, currentCost_, state_.bootstrapCount(), 0, 0, {}, true};
    auto search = expansion ? searchCostRepair : searchEjectionChain;
    auto result = search(state_.graph(), model_, rootTargets, initial, options_.chain,
                         options_.maxEvaluations - stats_.evaluations,
                         [&](const std::vector<std::int32_t> &targets) {
                           for (NodeId id = 0; id < targets.size(); ++id)
                             if (targets[id] != state_.targets()[id])
                               setTarget(id, targets[id]);
                           const auto evaluation = state_.evaluation();
                           ChainEvaluation checked{evaluation.feasible,
                                                   currentCost_,
                                                   state_.bootstrapCount(),
                                                   evaluation.violatingNodes,
                                                   evaluation.worstDeficit,
                                                   evaluation.witnessPath,
                                                   true};
                           // Bound speculative history by one candidate, rather than retaining
                           // all beam transitions until the entire chain search finishes.
                           state_.rollback(checkpoint);
                           currentCost_ = rootCost;
                           return checked;
                         });
    state_.rollback(checkpoint);
    currentCost_ = rootCost;
    stats_.evaluations += result.stats.evaluations;
    stats_.chain.accumulate(result.stats);
    if (result.targets) {
      for (NodeId id = 0; id < result.targets->size(); ++id)
        if ((*result.targets)[id] != state_.targets()[id])
          setTarget(id, (*result.targets)[id]);
      certify();
      refreshRequired();
      if (currentCost_ >= rootCost || currentCost_ != result.evaluation->objective)
        throw std::logic_error("chain result did not strictly improve the objective");
      ++stats_.acceptedChains;
      seen_.insert(state_.targets());
      state_.discardHistory();
      return Outcome::Accepted;
    }
    return result.stats.evaluationBudgetExhausted ? Outcome::Exhausted : Outcome::Rejected;
  }

  PlacementState state_;
  const BootstrapCostModel &model_;
  OptimizerOptions options_;
  std::optional<LevelRequirements> required_;
  CostBreakdown seedCost_;
  Cost currentCost_;
  OptimizerStats stats_;
  std::vector<NodeId> candidates_;
  std::set<std::vector<std::int32_t>> seen_;
};
} // namespace

WeightedOptimizationResult
WeightedPlacementOptimizer::optimize(const PlacementGraph &graph, LevelParameters parameters,
                                     const BootstrapCostModel &costModel, OptimizerOptions options,
                                     std::optional<TargetPlacement> initialPlacement) {
  costModel.validateSize(graph.size());
  if (options.enableEjectionChains)
    options.chain.validate();
  if (options.enableDomainSearch)
    options.domain.validate();
  TargetPlacement seed;
  if (initialPlacement) {
    seed = std::move(*initialPlacement);
    costModel.evaluate(seed.levels);
    if (!LevelEvaluator::evaluateTargets(graph, parameters, seed.levels).evaluation.feasible)
      throw std::invalid_argument("weighted optimizer requires a feasible legal seed");
  } else {
    auto scheduled = WeightedGreedyScheduler::schedule(graph, parameters, costModel);
    if (!scheduled.verified.evaluation.feasible) {
      const auto cost = costModel.evaluate(scheduled.targets.levels);
      OptimizerStats stats;
      stats.fullVerifications = 1;
      return {OptimizationStatus::Infeasible,
              std::move(scheduled.targets),
              std::move(scheduled.verified),
              cost,
              cost,
              stats};
    }
    seed = std::move(scheduled.targets);
    // A maximum-level seed decides feasibility, but can be a poor weighted
    // incumbent. Try uniform target seeds before spending the bounded search
    // budget. Keep the full objective and certify every seed; a cheap target
    // failing here does not imply infeasibility of the original model.
    if ((options.enableEjectionChains || options.enableDomainSearch) &&
        options.maxEvaluations > 0) {
      auto best = costModel.evaluate(seed.levels);
      for (auto target : costModel.targets()) {
        auto alternative =
            WeightedGreedyScheduler::schedule(graph, parameters, BootstrapCostModel({target}));
        if (!alternative.verified.evaluation.feasible)
          continue;
        const auto cost = costModel.evaluate(alternative.targets.levels);
        if (std::pair(cost.bootstrapCost, cost.bootstrapCount) <
            std::pair(best.bootstrapCost, best.bootstrapCount)) {
          seed = std::move(alternative.targets);
          best = cost;
        }
      }
    }
  }
  auto result = Search(graph, parameters, costModel, options, std::move(seed)).run();
  ++result.stats.fullVerifications;
  return result;
}

} // namespace farkfhe
