#include "BootstrapCostModel.h"

#include <algorithm>
#include <stdexcept>

namespace farkfhe {

BootstrapCostModel::BootstrapCostModel(std::vector<BootstrapTarget> targets)
    : targets_(std::move(targets)) {
  std::sort(targets_.begin(), targets_.end(), [](auto a, auto b) { return a.level < b.level; });
  std::int32_t previous = -1;
  for (const auto &target : targets_) {
    if (target.level < 0 || target.level == previous || target.cost < 0 ||
        target.cost > maxExactCost)
      throw std::invalid_argument("invalid/duplicate bootstrap target or price");
    previous = target.level;
  }
}

std::int32_t BootstrapCostModel::maximumLevel() const {
  return targets_.empty() ? -1 : targets_.back().level;
}

Cost BootstrapCostModel::cost(std::int32_t target) const {
  if (target == -1)
    return 0;
  const auto found = std::lower_bound(targets_.begin(), targets_.end(), target,
                                      [](auto option, auto level) { return option.level < level; });
  if (found == targets_.end() || found->level != target)
    throw std::invalid_argument("bootstrap target is outside the cost table");
  return found->cost;
}

void BootstrapCostModel::validateSize(std::size_t nodes) const {
  for (const auto &target : targets_)
    if (nodes != 0 && target.cost > maxExactCost / static_cast<Cost>(nodes))
      throw std::invalid_argument("bootstrap objective can exceed exact double integer range");
}

CostBreakdown BootstrapCostModel::evaluate(const std::vector<std::int32_t> &placement) const {
  validateSize(placement.size());
  CostBreakdown result;
  for (auto target : placement) {
    result.bootstrapCost += cost(target);
    result.bootstrapCount += target >= 0;
  }
  return result;
}

} // namespace farkfhe
