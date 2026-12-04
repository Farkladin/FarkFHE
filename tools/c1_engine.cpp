#include "Placement/C1Instance.h"
#include "Placement/WeightedPlacementOptimizer.h"
#include "chain_cli.h"

#include <charconv>
#include <functional>
#include <iostream>
#include <optional>
#include <stdexcept>
#include <string>
#include <string_view>

using namespace farkfhe;

namespace {
template <class Integer> Integer number(std::string_view text) {
  Integer value;
  const auto [end, error] = std::from_chars(text.data(), text.data() + text.size(), value);
  if (error != std::errc{} || end != text.data() + text.size())
    throw std::invalid_argument("invalid C1 command-line integer");
  return value;
}

void printPlacement(std::string_view status, const std::vector<std::int32_t> &targets,
                    const FullEvaluation &full, const CostBreakdown &cost,
                    const WeightedOptimizationResult *optimization = nullptr) {
  std::cout << "{\"schema\":\"farkfhe.c1.result.v1\",\"status\":\"" << status
            << "\",\"feasible\":" << std::boolalpha << full.evaluation.feasible
            << ",\"bootstrap_count\":" << cost.bootstrapCount
            << ",\"bootstrap_cost\":" << cost.bootstrapCost << ",\"target_levels\":[";
  for (std::size_t i = 0; i < targets.size(); ++i)
    std::cout << (i ? "," : "") << targets[i];
  std::cout << "],\"levels\":[";
  for (std::size_t i = 0; i < full.levels.size(); ++i) {
    const auto &level = full.levels[i];
    std::cout << (i ? "," : "") << '[' << level.input << ',' << level.raw << ',' << level.output
              << ']';
  }
  std::cout << "],\"violating_nodes\":" << full.evaluation.violatingNodes
            << ",\"worst_deficit\":" << full.evaluation.worstDeficit;
  if (optimization) {
    const auto &s = optimization->stats;
    std::cout << ",\"seed_bootstrap_count\":" << optimization->seedCost.bootstrapCount
              << ",\"seed_bootstrap_cost\":" << optimization->seedCost.bootstrapCost
              << ",\"stats\":{\"evaluations\":" << s.evaluations
              << ",\"full_verifications\":" << s.fullVerifications
              << ",\"deletion_attempts\":" << s.deletionAttempts
              << ",\"target_attempts\":" << s.targetAttempts
              << ",\"pair_attempts\":" << s.pairAttempts
              << ",\"split_attempts\":" << s.splitAttempts
              << ",\"shift_attempts\":" << s.shiftAttempts
              << ",\"accepted_deletions\":" << s.acceptedDeletions
              << ",\"accepted_pairs\":" << s.acceptedPairs
              << ",\"accepted_shifts\":" << s.acceptedShifts
              << ",\"accepted_target_changes\":" << s.acceptedTargetChanges
              << ",\"accepted_splits\":" << s.acceptedSplits
              << ",\"accepted_neutral_moves\":" << s.acceptedNeutralMoves
              << ",\"visited_nodes\":" << s.visitedNodes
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
      throw std::invalid_argument("expected a C1 command");
    const auto instance = readC1Instance(std::cin);
    const auto &graph = instance.base.graph;
    const auto parameters = instance.base.parameters;
    const auto &model = instance.objective;
    const std::string_view command(argv[1]);
    if (command == "evaluate" && argc == 3) {
      std::string_view text(argv[2]);
      std::vector<std::int32_t> targets;
      if (text != "-") {
        for (;;) {
          const auto comma = text.find(',');
          targets.push_back(number<std::int32_t>(text.substr(0, comma)));
          if (comma == text.npos)
            break;
          text.remove_prefix(comma + 1);
        }
      }
      const auto cost = model.evaluate(targets);
      printPlacement("evaluated", targets,
                     LevelEvaluator::evaluateTargets(graph, parameters, targets), cost);
    } else if (command == "optimize" && (argc == 5 || argc == 8 || argc == 9)) {
      const std::string_view mode(argv[2]);
      if (mode != "greedy" && mode != "cleanup" && mode != "pairs" && mode != "splits" &&
          mode != "shifts" && mode != "chain" && mode != "domain")
        throw std::invalid_argument("unknown C1 heuristic mode");
      OptimizerOptions options;
      options.maxEvaluations = number<std::size_t>(argv[3]);
      options.maxNeutralMoves = (mode == "shifts" || mode == "chain" || mode == "domain")
                                    ? number<std::size_t>(argv[4])
                                    : 0;
      options.enableDeletion = options.enableTargetChanges = mode != "greedy";
      options.enablePairs = mode == "pairs" || mode == "splits" || mode == "shifts" ||
                            (mode == "chain" || mode == "domain");
      options.enableSplits =
          mode == "splits" || mode == "shifts" || (mode == "chain" || mode == "domain");
      options.enableShifts = mode == "shifts" || (mode == "chain" || mode == "domain");
      options.enableEjectionChains = (mode == "chain" || mode == "domain");
      options.enableDomainSearch = mode == "domain";
      if (argc >= 8) {
        if (mode == "domain") {
          options.domain = {number<std::size_t>(argv[5]), number<std::size_t>(argv[6]),
                            number<std::size_t>(argv[7])};
          options.domain.validate();
        } else
          options.chain = chain_cli::limits(argv[5], argv[6], argv[7]);
      }
      std::optional<TargetPlacement> seed;
      if (argc == 9) {
        seed.emplace();
        std::string_view text(argv[8]);
        if (text != "-")
          for (;;) {
            const auto comma = text.find(',');
            seed->levels.push_back(number<std::int32_t>(text.substr(0, comma)));
            if (comma == text.npos)
              break;
            text.remove_prefix(comma + 1);
          }
      }
      const auto result =
          WeightedPlacementOptimizer::optimize(graph, parameters, model, options, std::move(seed));
      const auto status = result.status == OptimizationStatus::Infeasible ? "infeasible"
                          : result.status == OptimizationStatus::BudgetExhausted
                              ? "budget_exhausted"
                              : "completed";
      printPlacement(status, result.targets.levels, result.verified, result.cost, &result);
    } else if (command == "enumerate" && argc == 2) {
      std::vector<NodeId> candidates;
      std::size_t combinations = 1;
      const auto choices = model.targets().size() + 1;
      for (NodeId id = 0; id < graph.size(); ++id) {
        if (!graph.node(id).bootstrapEligible || model.targets().empty())
          continue;
        if (combinations > 1000000 / choices)
          throw std::invalid_argument("C1 oracle is limited to one million placements");
        combinations *= choices;
        candidates.push_back(id);
      }
      TargetPlacement current{std::vector<std::int32_t>(graph.size(), -1)};
      std::optional<TargetPlacement> best;
      CostBreakdown bestCost;
      std::function<void(std::size_t)> visit = [&](std::size_t position) {
        if (position == candidates.size()) {
          const auto cost = model.evaluate(current.levels);
          if (best && (cost.bootstrapCost > bestCost.bootstrapCost ||
                       (cost.bootstrapCost == bestCost.bootstrapCost &&
                        cost.bootstrapCount >= bestCost.bootstrapCount)))
            return;
          if (LevelEvaluator::evaluateTargets(graph, parameters, current.levels)
                  .evaluation.feasible) {
            best = current;
            bestCost = cost;
          }
          return;
        }
        const auto id = candidates[position];
        current.levels[id] = -1;
        visit(position + 1);
        for (auto target : model.targets()) {
          current.levels[id] = target.level;
          visit(position + 1);
        }
        current.levels[id] = -1;
      };
      visit(0);
      if (best) {
        printPlacement("enumerated_optimum", best->levels,
                       LevelEvaluator::evaluateTargets(graph, parameters, best->levels), bestCost);
      } else {
        std::cout << "{\"schema\":\"farkfhe.c1.result.v1\",\"status\":\"infeasible\",\"feasible\":"
                     "false,\"bootstrap_cost\":null,\"bootstrap_count\":null}\n";
      }
    } else
      throw std::invalid_argument("invalid C1 command or argument count");
    return 0;
  } catch (const std::exception &error) {
    std::cerr << "C1 engine: " << error.what() << '\n';
    return 2;
  }
}
