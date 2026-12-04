#ifndef TOOLS_CHAIN_CLI_H_
#define TOOLS_CHAIN_CLI_H_
#include "Placement/PlacementOptimizer.h"
#include <charconv>
#include <ostream>
#include <stdexcept>
#include <string_view>

namespace chain_cli {
inline std::size_t number(std::string_view token) {
  std::size_t value;
  const auto [end, error] = std::from_chars(token.data(), token.data() + token.size(), value);
  if (error != std::errc{} || end != token.data() + token.size())
    throw std::invalid_argument("invalid chain argument");
  return value;
}
inline farkfhe::ChainOptions limits(const char *depth, const char *beam, const char *candidates) {
  farkfhe::ChainOptions options;
  options.maxDepth = number(depth);
  options.beamWidth = number(beam);
  options.candidateLimit = number(candidates);
  options.validate();
  return options;
}
inline void print(std::ostream &out, const farkfhe::ChainStats &s) {
  out << "{\"evaluations\":" << s.evaluations << ",\"seed_pairs\":" << s.seedPairs
      << ",\"visited_states\":" << s.visitedStates << ",\"pruned_states\":" << s.prunedStates
      << ",\"infeasible_evaluations\":" << s.infeasibleEvaluations
      << ",\"unresolved_evaluations\":" << s.unresolvedEvaluations
      << ",\"max_depth_reached\":" << s.maxDepthReached << ",\"accepted_depth\":" << s.acceptedDepth
      << ",\"evaluation_budget_exhausted\":" << (s.evaluationBudgetExhausted ? "true" : "false")
      << ",\"visited_limit_reached\":" << (s.visitedLimitReached ? "true" : "false") << '}';
}
inline void printDomain(std::ostream &out, const farkfhe::OptimizerStats &s) {
  out << "{\"calls\":" << s.domainCalls << ",\"work\":" << s.domainWork
      << ",\"leaves\":" << s.domainLeaves << ",\"completed\":" << s.domainCompleted
      << ",\"improvements\":" << s.domainImprovements
      << ",\"required_visited_nodes\":" << s.requiredVisitedNodes
      << ",\"nanoseconds\":" << s.domainNanoseconds << '}';
}
} // namespace chain_cli

#endif // TOOLS_CHAIN_CLI_H_
