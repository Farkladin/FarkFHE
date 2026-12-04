#include "Placement/C0Instance.h"
#include "Placement/PlacementOptimizer.h"
#include "chain_cli.h"

#include <algorithm>
#include <charconv>
#include <iostream>
#include <optional>
#include <stdexcept>
#include <string_view>

using namespace farkfhe;

namespace {
std::size_t number(std::string_view token) {
  std::size_t value = 0;
  const auto [end, error] = std::from_chars(token.data(), token.data() + token.size(), value);
  if (error != std::errc{} || end != token.data() + token.size())
    throw std::invalid_argument("invalid command-line integer");
  return value;
}

void printPlacement(std::string_view status, const std::vector<bool> &bits,
                    const FullEvaluation &full, const OptimizationResult *optimization = nullptr) {
  std::cout << "{\"schema\":\"farkfhe.c0.result.v1\",\"status\":\"" << status
            << "\",\"feasible\":" << std::boolalpha << full.evaluation.feasible
            << ",\"bootstrap_count\":" << std::count(bits.begin(), bits.end(), true)
            << ",\"bootstraps\":[";
  for (std::size_t i = 0; i < bits.size(); ++i)
    std::cout << (i ? "," : "") << bits[i];
  std::cout << "],\"levels\":[";
  for (std::size_t i = 0; i < full.levels.size(); ++i) {
    const auto &level = full.levels[i];
    std::cout << (i ? "," : "") << '[' << level.input << ',' << level.raw << ',' << level.output
              << ']';
  }
  std::cout << "],\"violating_nodes\":" << full.evaluation.violatingNodes
            << ",\"worst_deficit\":" << full.evaluation.worstDeficit << ",\"witness_path\":[";
  for (std::size_t i = 0; i < full.evaluation.witnessPath.size(); ++i)
    std::cout << (i ? "," : "") << full.evaluation.witnessPath[i];
  std::cout << ']';
  if (optimization) {
    const auto &s = optimization->stats;
    std::cout << ",\"seed_bootstrap_count\":" << optimization->seedBootstrapCount
              << ",\"stats\":{\"evaluations\":" << s.evaluations
              << ",\"full_verifications\":" << s.fullVerifications
              << ",\"deletion_attempts\":" << s.deletionAttempts
              << ",\"pair_attempts\":" << s.pairAttempts
              << ",\"shift_attempts\":" << s.shiftAttempts
              << ",\"accepted_deletions\":" << s.acceptedDeletions
              << ",\"accepted_pairs\":" << s.acceptedPairs
              << ",\"accepted_shifts\":" << s.acceptedShifts
              << ",\"visited_nodes\":" << s.visitedNodes
              << ",\"inspected_edges\":" << s.inspectedEdges
              << ",\"accepted_chains\":" << s.acceptedChains << ",\"chain\":";
    chain_cli::print(std::cout, s.chain);
    std::cout << ",\"domain\":";
    chain_cli::printDomain(std::cout, s);
    std::cout << '}';
  }
  std::cout << "}\n";
}
} // namespace

int main(int argc, char **argv) {
  try {
    if (argc < 2)
      throw std::invalid_argument(
          "expected evaluate BITS, enumerate, or optimize MODE BUDGET NEUTRAL");
    const auto instance = readC0Instance(std::cin);
    const std::string_view command(argv[1]);
    if (command == "evaluate" && argc == 3) {
      std::string_view text(argv[2]);
      if (text == "-")
        text = {};
      if (text.size() != instance.graph.size())
        throw std::invalid_argument("placement bit count does not match graph");
      std::vector<bool> bits;
      for (char bit : text) {
        if (bit != '0' && bit != '1')
          throw std::invalid_argument("placement must contain only 0 and 1");
        bits.push_back(bit == '1');
      }
      const auto full = LevelEvaluator::evaluate(instance.graph, instance.parameters, bits);
      printPlacement("evaluated", bits, full);
    } else if (command == "optimize" && (argc == 5 || argc == 8 || argc == 9)) {
      OptimizerOptions options;
      const std::string_view mode(argv[2]);
      if (mode != "greedy" && mode != "cleanup" && mode != "pairs" && mode != "shifts" &&
          mode != "chain" && mode != "domain")
        throw std::invalid_argument("unknown C0 heuristic mode");
      options.enableDeletion = mode != "greedy";
      options.enablePairs =
          mode == "pairs" || mode == "shifts" || (mode == "chain" || mode == "domain");
      options.enableShifts = mode == "shifts" || (mode == "chain" || mode == "domain");
      options.enableEjectionChains = (mode == "chain" || mode == "domain");
      options.enableDomainSearch = mode == "domain";
      options.maxEvaluations = number(argv[3]);
      options.maxNeutralMoves = number(argv[4]);
      if (argc >= 8) {
        if (mode == "domain") {
          options.domain = {number(argv[5]), number(argv[6]), number(argv[7])};
          options.domain.validate();
        } else
          options.chain = chain_cli::limits(argv[5], argv[6], argv[7]);
      }
      std::optional<std::vector<bool>> seed;
      if (argc == 9) {
        seed.emplace();
        const std::string_view token(argv[8]);
        if (token != "-")
          for (char bit : token) {
            if (bit != '0' && bit != '1')
              throw std::invalid_argument("invalid initial C0 bits");
            seed->push_back(bit == '1');
          }
      }
      const auto result = PlacementOptimizer::optimize(instance.graph, instance.parameters, options,
                                                       std::move(seed));
      const auto status = result.status == OptimizationStatus::Infeasible ? "infeasible"
                          : result.status == OptimizationStatus::BudgetExhausted
                              ? "budget_exhausted"
                              : "completed";
      printPlacement(status, result.bootstraps, result.verified, &result);
    } else if (command == "enumerate" && argc == 2) {
      std::vector<NodeId> candidates;
      for (NodeId id = 0; id < instance.graph.size(); ++id)
        if (instance.graph.node(id).bootstrapEligible)
          candidates.push_back(id);
      if (candidates.size() > 14)
        throw std::invalid_argument("enumeration oracle is limited to 14 eligible sites");
      std::optional<std::vector<bool>> best;
      std::size_t minimum = candidates.size() + 1;
      std::vector<bool> bits(instance.graph.size(), false);
      for (std::uint32_t mask = 0; mask < (std::uint32_t{1} << candidates.size()); ++mask) {
        for (std::size_t i = 0; i < candidates.size(); ++i)
          bits[candidates[i]] = (mask & (std::uint32_t{1} << i)) != 0;
        const auto count = static_cast<std::size_t>(std::count(bits.begin(), bits.end(), true));
        if (count < minimum && LevelEvaluator::evaluate(instance.graph, instance.parameters, bits)
                                   .evaluation.feasible) {
          minimum = count;
          best = bits;
        }
      }
      if (best) {
        printPlacement("enumerated_optimum", *best,
                       LevelEvaluator::evaluate(instance.graph, instance.parameters, *best));
      } else {
        std::cout << "{\"schema\":\"farkfhe.c0.result.v1\",\"status\":\"infeasible\",\"feasible\":"
                     "false,\"bootstrap_count\":null}\n";
      }
    } else {
      throw std::invalid_argument("invalid C0 command or argument count");
    }
    return 0;
  } catch (const std::exception &error) {
    std::cerr << "C0 engine: " << error.what() << '\n';
    return 2;
  }
}
