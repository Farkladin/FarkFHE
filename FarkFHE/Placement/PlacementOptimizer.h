#ifndef FARKFHE_PLACEMENT_PLACEMENTOPTIMIZER_H_
#define FARKFHE_PLACEMENT_PLACEMENTOPTIMIZER_H_
#include "PlacementState.h"
#include "EjectionSearch.h"
#include "LevelDomainSearch.h"

#include <optional>

namespace farkfhe {

struct SeedPlacement {
  std::vector<bool> bootstraps;
  FullEvaluation verified;
};

class GreedyScheduler {
public:
  // C0 only: fixed reset and monotone minimum-input recurrence. Refresh every
  // legal site where it raises output. This maximizes every reachable level;
  // if this seed is infeasible, no placement in this model is feasible.
  static SeedPlacement schedule(const PlacementGraph &graph, LevelParameters parameters);
};

enum class OptimizationStatus { Completed, BudgetExhausted, Infeasible };

struct OptimizerOptions {
  // One evaluation = one complete candidate placement, including failed moves.
  // A domain solve counts as one outer candidate. Its DFS work/time are bounded
  // and reported separately. Seed generation/full verification are not charged.
  std::size_t maxEvaluations = 100000;
  std::size_t maxNeutralMoves = 8;
  bool enableDeletion = true;
  bool enablePairs = true;
  bool enableShifts = true;
  bool enableTargetChanges = true;
  bool enableSplits = true; // C1 only; the C0 wrapper disables this neighborhood.
  bool enableEjectionChains = false;
  bool enableDomainSearch = false;
  LevelDomainOptions domain;
  ChainOptions chain;
};

struct OptimizerStats {
  std::size_t evaluations = 0;
  std::size_t fullVerifications = 0;
  std::size_t deletionAttempts = 0;
  std::size_t pairAttempts = 0;
  std::size_t shiftAttempts = 0;
  std::size_t acceptedDeletions = 0;
  std::size_t acceptedPairs = 0;
  std::size_t acceptedShifts = 0;
  std::size_t visitedNodes = 0;
  std::size_t inspectedEdges = 0;
  std::size_t targetAttempts = 0;
  std::size_t splitAttempts = 0;
  std::size_t acceptedTargetChanges = 0;
  std::size_t acceptedSplits = 0;
  std::size_t acceptedNeutralMoves = 0;
  std::size_t acceptedChains = 0;
  ChainStats chain;
  std::size_t domainCalls = 0, domainWork = 0, domainLeaves = 0;
  std::size_t domainCompleted = 0, domainImprovements = 0;
  std::size_t requiredVisitedNodes = 0;
  std::uint64_t domainNanoseconds = 0;
};

struct OptimizationResult {
  OptimizationStatus status = OptimizationStatus::Completed;
  std::vector<bool> bootstraps;
  FullEvaluation verified;
  std::size_t seedBootstrapCount = 0;
  std::size_t bootstrapCount = 0;
  OptimizerStats stats;
};

class PlacementOptimizer {
public:
  // Deterministic C0 search: deletion, (2,1), then bounded unseen feasible
  // (1,1) shifts, restarting after each accepted move. Candidates are all
  // eligible vertices; structural locality/ranking comes in M3.
  // A caller-supplied seed must be feasible (otherwise invalid_argument).
  // Infeasible is returned only when A0 establishes it for the fixed model;
  // its placement and verified evaluation then carry diagnostic state.
  static OptimizationResult
  optimize(const PlacementGraph &graph, LevelParameters parameters, OptimizerOptions options = {},
           std::optional<std::vector<bool>> initialPlacement = std::nullopt);
};

} // namespace farkfhe

#endif // FARKFHE_PLACEMENT_PLACEMENTOPTIMIZER_H_
