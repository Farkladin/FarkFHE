#ifndef FARKFHE_PLACEMENT_LEVELDOMAINSEARCH_H_
#define FARKFHE_PLACEMENT_LEVELDOMAINSEARCH_H_
#include "BootstrapCostModel.h"
#include "LevelRequirements.h"

namespace farkfhe {

struct LevelDomainOptions {
  std::size_t maxNodes = 24;
  std::size_t maxFreeSites = 8;
  std::size_t maxWork = 4096; // DFS state expansions, not a latency promise
  void validate() const;
};

struct LevelDomainResult {
  std::vector<std::pair<NodeId, std::int32_t>> changes;
  Cost before = 0, after = 0; // domain-only objective; outside cost is constant
  std::size_t beforeCount = 0, afterCount = 0;
  std::size_t work = 0, leaves = 0;
  bool completed = true;
};

// Conditional exact search on a contiguous topological window [begin,end).
// Such a window cannot have a path leave and reenter, so entry arrivals are
// fixed and scalar external suffix requirements suffice for C0/C1. The caller
// supplies its verified incumbent and matching suffix analysis; accepted
// changes must still be certified by the full evaluator before commit.
LevelDomainResult optimizeLevelDomain(const PlacementGraph &graph, LevelParameters parameters,
                                      const BootstrapCostModel &objective,
                                      const std::vector<std::int32_t> &targets,
                                      const std::vector<NodeLevels> &arrivals,
                                      const LevelRequirements &required, std::size_t begin,
                                      std::size_t end, const std::vector<NodeId> &freeSites,
                                      std::size_t maxWork);

} // namespace farkfhe

#endif // FARKFHE_PLACEMENT_LEVELDOMAINSEARCH_H_
