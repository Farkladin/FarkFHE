#ifndef FARKFHE_PLACEMENT_BOOTSTRAPCOSTMODEL_H_
#define FARKFHE_PLACEMENT_BOOTSTRAPCOSTMODEL_H_
#include <cstddef>
#include <cstdint>
#include <vector>

namespace farkfhe {

using Cost = std::int64_t;
inline constexpr Cost maxExactCost = (Cost{1} << 53) - 1;

struct BootstrapTarget {
  std::int32_t level;
  Cost cost;
};

struct CostBreakdown {
  std::size_t bootstrapCount = 0;
  Cost bootstrapCost = 0;
  bool operator==(const CostBreakdown &) const = default;
};

// Nonnegative scaled integer prices, independent of bootstrap input/raw level.
// Empty tables mean no refresh is permitted. All eligible sites share the table.
class BootstrapCostModel {
public:
  explicit BootstrapCostModel(std::vector<BootstrapTarget> targets);
  const std::vector<BootstrapTarget> &targets() const { return targets_; }
  std::int32_t maximumLevel() const;
  Cost cost(std::int32_t target) const; // -1 has zero cost; unknown target throws
  void validateSize(std::size_t nodes) const;
  CostBreakdown evaluate(const std::vector<std::int32_t> &placement) const;

private:
  std::vector<BootstrapTarget> targets_;
};

} // namespace farkfhe

#endif // FARKFHE_PLACEMENT_BOOTSTRAPCOSTMODEL_H_
