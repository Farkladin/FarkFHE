#ifndef FARKFHE_PLACEMENT_EJECTIONSEARCH_H_
#define FARKFHE_PLACEMENT_EJECTIONSEARCH_H_
#include "BootstrapCostModel.h"
#include "PlacementGraph.h"

#include <functional>
#include <limits>
#include <optional>

namespace farkfhe {

struct ChainOptions {
  std::size_t maxDepth = 5; // seed (2,1) is depth 1; repairs eject one old reset
  std::size_t beamWidth = 6;
  std::size_t candidateLimit = 16;
  std::size_t radius = 6;
  std::size_t maxVisitedStates = 4096;
  std::size_t maxViolatingNodes = std::numeric_limits<std::size_t>::max();
  Level maxDeficit = std::numeric_limits<Level>::max();
  Cost maxCostIncrease = maxExactCost;
  void validate() const;
};

struct ChainStats {
  std::size_t evaluations = 0;
  std::size_t seedPairs = 0;
  std::size_t visitedStates = 0;
  std::size_t prunedStates = 0;
  std::size_t infeasibleEvaluations = 0;
  std::size_t unresolvedEvaluations = 0;
  std::size_t maxDepthReached = 0;
  std::size_t acceptedDepth = 0;
  bool evaluationBudgetExhausted = false;
  bool visitedLimitReached = false;
  void accumulate(const ChainStats &other);
};

struct ChainEvaluation {
  bool feasible = false;
  Cost objective = 0; // exact if feasible; may be a lower bound when unresolved
  std::size_t bootstrapCount = 0;
  std::size_t violatingNodes = 0;
  Level worstDeficit = 0;
  std::vector<NodeId> witness;
  // A failed C2 heuristic repair is unresolved, not proven infeasibility.
  bool exactViolationInfo = true;
};

struct ChainResult {
  std::optional<std::vector<std::int32_t>> targets;
  std::optional<ChainEvaluation> evaluation;
  ChainStats stats;
};

// Ranking only: bounded weak-graph distance, witness priority and branch/join
// structure. A few global candidates preserve diversity outside the radius.
class CandidateIndex {
public:
  explicit CandidateIndex(const PlacementGraph &graph) : graph_(graph) {}
  std::vector<NodeId> rank(const std::vector<NodeId> &sites, const std::vector<NodeId> &anchors,
                           const std::vector<NodeId> &witness, std::size_t radius,
                           std::size_t limit) const;

private:
  const PlacementGraph &graph_;
};

// The callback may use an incremental transactional evaluator or a heuristic
// C2 repair. The caller restores speculative state and fully certifies a result.
ChainResult searchEjectionChain(
    const PlacementGraph &graph, const BootstrapCostModel &objective,
    const std::vector<std::int32_t> &initialTargets, const ChainEvaluation &initialEvaluation,
    ChainOptions options, std::size_t maxEvaluations,
    const std::function<ChainEvaluation(const std::vector<std::int32_t> &)> &evaluate);

// Retarget/remove one expensive reset, then add affordable resets while the
// intermediate placement may be infeasible. Unlike ejection, count may grow.
// Shares depth, beam, visited and evaluation bounds with the caller.
ChainResult
searchCostRepair(const PlacementGraph &graph, const BootstrapCostModel &objective,
                 const std::vector<std::int32_t> &initialTargets,
                 const ChainEvaluation &initialEvaluation, ChainOptions options,
                 std::size_t maxEvaluations,
                 const std::function<ChainEvaluation(const std::vector<std::int32_t> &)> &evaluate);

} // namespace farkfhe

#endif // FARKFHE_PLACEMENT_EJECTIONSEARCH_H_
