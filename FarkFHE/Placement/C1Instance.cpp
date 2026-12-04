#include "C1Instance.h"

#include <istream>
#include <limits>
#include <stdexcept>
#include <string>

namespace farkfhe {
C1Instance readC1Instance(std::istream &input) {
  std::string header;
  std::int64_t version, count;
  if (!(input >> header >> version >> count) || header != "FARKFHE_C1" || version != 1 ||
      count < 0 || count > std::numeric_limits<std::int32_t>::max())
    throw std::invalid_argument("invalid C1 transport header");
  std::vector<BootstrapTarget> targets;
  for (std::int64_t i = 0; i < count; ++i) {
    std::int64_t level, cost;
    if (!(input >> level >> cost) || level < 0 || level > std::numeric_limits<std::int32_t>::max())
      throw std::invalid_argument("invalid C1 target");
    targets.push_back({static_cast<std::int32_t>(level), cost});
  }
  BootstrapCostModel objective(std::move(targets));
  auto base = readC0Instance(input);
  objective.validateSize(base.graph.size());
  return {std::move(base), std::move(objective)};
}
} // namespace farkfhe
