#include "LevelDomainSearch.h"

#include <algorithm>
#include <functional>
#include <limits>
#include <stdexcept>
#include <tuple>

namespace farkfhe {

void LevelDomainOptions::validate() const {
  if (maxNodes < 1 || maxNodes > 128 || maxFreeSites < 1 || maxFreeSites > 16 || maxWork < 1)
    throw std::invalid_argument("invalid level domain limits");
}

LevelDomainResult optimizeLevelDomain(const PlacementGraph &graph, LevelParameters parameters,
                                      const BootstrapCostModel &objective,
                                      const std::vector<std::int32_t> &targets,
                                      const std::vector<NodeLevels> &arrivals,
                                      const LevelRequirements &required, std::size_t begin,
                                      std::size_t end, const std::vector<NodeId> &freeSites,
                                      std::size_t maxWork) {
  parameters.validate();
  objective.validateSize(graph.size());
  if (begin > end || end > graph.size() || targets.size() != graph.size() ||
      arrivals.size() != graph.size() || required.input().size() != graph.size())
    throw std::invalid_argument("invalid level domain dimensions");
  const auto size = end - begin;
  const auto &topo = graph.topologicalOrder();
  std::vector<bool> free(size, false);
  for (auto id : freeSites) {
    if (id >= graph.size())
      throw std::invalid_argument("invalid free domain site");
    const auto rank = graph.topologicalIndex(id);
    if (rank < begin || rank >= end || !graph.node(id).bootstrapEligible || free[rank - begin])
      throw std::invalid_argument("free site must be distinct and eligible in domain");
    free[rank - begin] = true;
  }
  LevelDomainResult result;
  std::vector<Level> exits(size, 0), outputs(size);
  std::vector<std::int32_t> current(size), best(size);
  std::vector<Cost> suffix(size + 1, 0);
  std::vector<BootstrapTarget> choices = objective.targets();
  std::stable_sort(choices.begin(), choices.end(), [](auto a, auto b) {
    return std::pair(a.cost, -Level(a.level)) < std::pair(b.cost, -Level(b.level));
  });
  for (std::size_t pos = 0; pos < size; ++pos) {
    const auto id = topo[begin + pos];
    const auto &node = graph.node(id);
    current[pos] = best[pos] = targets[id];
    result.before += objective.cost(targets[id]);
    result.beforeCount += targets[id] >= 0;
    exits[pos] = node.successors.empty() ? parameters.sinkOutputMin : 0;
    for (auto next : node.successors)
      if (graph.topologicalIndex(next) >= end)
        exits[pos] = std::max(exits[pos], required.input()[next]);
  }
  result.after = result.before;
  result.afterCount = result.beforeCount;
  for (std::size_t pos = size; pos-- > 0;)
    suffix[pos] = suffix[pos + 1] + (free[pos] ? 0 : objective.cost(current[pos]));

  std::function<void(std::size_t, Cost, std::size_t)> visit = [&](std::size_t pos, Cost cost,
                                                                  std::size_t count) {
    // A valid completion lower bound. Negative prefix gain is not a reason
    // to prune: cheap future replacements can still yield a positive total.
    if (cost + suffix[pos] > result.after ||
        (cost + suffix[pos] == result.after && count > result.afterCount))
      return;
    if (pos == size) {
      ++result.leaves;
      if (std::pair(cost, count) < std::pair(result.after, result.afterCount)) {
        result.after = cost;
        result.afterCount = count;
        best = current;
      }
      return;
    }
    const auto id = topo[begin + pos];
    const auto &node = graph.node(id);
    Level input = node.freshInputLevel.value_or(0);
    if (!node.predecessors.empty()) {
      input = std::numeric_limits<Level>::max();
      for (auto pred : node.predecessors) {
        const auto rank = graph.topologicalIndex(pred);
        input = std::min(input, rank >= begin ? outputs[rank - begin] : arrivals[pred].output);
      }
    }
    const auto raw = input - node.consume;
    if (raw < 0)
      return;
    auto branch = [&](std::int32_t target) {
      if (result.work == maxWork) {
        result.completed = false;
        return;
      }
      ++result.work;
      if (target >= 0 && (!node.bootstrapEligible || raw < parameters.bootstrapInputMin))
        return;
      const auto output = target >= 0 ? target : raw;
      if (output < exits[pos])
        return;
      outputs[pos] = output;
      current[pos] = target;
      visit(pos + 1, cost + objective.cost(target), count + (target >= 0));
    };
    if (free[pos]) {
      branch(-1);
      for (auto target : choices) {
        if (!result.completed)
          break;
        branch(target.level);
      }
    } else
      branch(targets[id]);
  };
  visit(0, 0, 0);
  for (std::size_t pos = 0; pos < size; ++pos)
    if (best[pos] != targets[topo[begin + pos]])
      result.changes.emplace_back(topo[begin + pos], best[pos]);
  return result;
}

} // namespace farkfhe
