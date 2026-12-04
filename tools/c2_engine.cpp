#include "Placement/LevelScalePlacement.h"
#include "chain_cli.h"

#include <charconv>
#include <iostream>
#include <stdexcept>
#include <string_view>

using namespace farkfhe;

namespace {
std::size_t number(std::string_view text) {
  std::size_t value;
  const auto [end, error] = std::from_chars(text.data(), text.data() + text.size(), value);
  if (error != std::errc{} || end != text.data() + text.size())
    throw std::invalid_argument("invalid C2 argument");
  return value;
}
void endOfInput() {
  std::string text;
  if (std::cin >> text)
    throw std::invalid_argument("trailing C2 transport tokens");
}
void states(const std::vector<std::optional<CiphertextState>> &values) {
  std::cout << '[';
  for (std::size_t i = 0; i < values.size(); ++i) {
    if (i)
      std::cout << ',';
    if (values[i])
      std::cout << '[' << values[i]->level << ',' << values[i]->scale << ']';
    else
      std::cout << "null";
  }
  std::cout << ']';
}
void cost(const ManagementCost &value) {
  std::cout << "{\"bootstrap_count\":" << value.bootstrapCount
            << ",\"bootstrap_cost\":" << value.bootstrapCost
            << ",\"rescale_count\":" << value.rescaleCount
            << ",\"rescale_cost\":" << value.rescaleCost << ",\"total_cost\":" << value.total()
            << '}';
}
void state(const std::optional<CiphertextState> &value) {
  if (value)
    std::cout << '[' << value->level << ',' << value->scale << ']';
  else
    std::cout << "null";
}
void session(const LevelScaleInstance &instance, LevelScaleSchedule seed) {
  LevelScaleState resident(instance, std::move(seed));
  std::size_t revision = 0;
  auto reply = [&](std::string_view status) {
    std::cout << "{\"status\":\"" << status << "\",\"revision\":" << revision
              << ",\"feasible\":" << std::boolalpha << resident.evaluation().feasible
              << ",\"cost\":";
    cost(resident.evaluation().cost);
  };
  reply("ready");
  std::cout << "}\n" << std::flush;
  std::string command;
  while (std::cin >> command) {
    if (command == "quit") {
      if (resident.pending())
        resident.rollback();
      reply("closed");
      std::cout << "}\n" << std::flush;
      return;
    }
    std::size_t expected = 0;
    if (!(std::cin >> expected) || expected != revision)
      throw std::invalid_argument("stale/missing C2 session revision");
    if (command == "apply") {
      std::size_t nv = 0, ne = 0;
      if (!(std::cin >> nv >> ne) || nv > instance.nodes.size() || ne > instance.edges.size())
        throw std::invalid_argument("invalid C2 delta size");
      LevelScaleDelta delta;
      for (std::size_t i = 0; i < nv; ++i) {
        std::size_t id = 0;
        VertexManagement action;
        if (!(std::cin >> id >> action.target >> action.rescales >> action.upscale) ||
            id >= instance.nodes.size())
          throw std::invalid_argument("invalid C2 vertex delta transport");
        delta.vertices.emplace_back(static_cast<NodeId>(id), action);
      }
      for (std::size_t i = 0; i < ne; ++i) {
        std::size_t id = 0;
        EdgeManagement action;
        if (!(std::cin >> id >> action.rescales >> action.modswitch >> action.upscale) ||
            id >= instance.edges.size())
          throw std::invalid_argument("invalid C2 edge delta transport");
        delta.edges.emplace_back(id, action);
      }
      const auto &update = resident.apply(delta);
      reply("trial");
      std::cout << ",\"nodes\":[";
      for (std::size_t i = 0; i < update.nodes.size(); ++i) {
        const auto id = update.nodes[i];
        std::cout << (i ? "," : "") << '[' << id << ',';
        state(resident.evaluation().raw[id]);
        std::cout << ',';
        state(resident.evaluation().output[id]);
        std::cout << ']';
      }
      std::cout << "],\"edges\":[";
      for (std::size_t i = 0; i < update.edges.size(); ++i) {
        const auto id = update.edges[i];
        std::cout << (i ? "," : "") << '[' << id << ',';
        state(resident.evaluation().edgeOutput[id]);
        std::cout << ']';
      }
      std::cout << "]}\n" << std::flush;
    } else if (command == "commit") {
      resident.commit();
      ++revision;
      reply("committed");
      std::cout << "}\n" << std::flush;
    } else if (command == "rollback") {
      resident.rollback();
      reply("rolled_back");
      std::cout << "}\n" << std::flush;
    } else if (command == "verify") {
      const auto identical = resident.verifyFull();
      reply("audited");
      std::cout << ",\"identical\":" << identical << "}\n" << std::flush;
      if (!identical)
        throw std::runtime_error("C2 resident state differs from independent full evaluation");
    } else
      throw std::invalid_argument("unknown C2 session command");
  }
}
void print(std::string_view status, const std::optional<LevelScaleSchedule> &schedule,
           const std::optional<LevelScaleEvaluation> &evaluation,
           const JointSearchResult *search = nullptr,
           const JointEnumerationResult *enumeration = nullptr,
           const JointDomainResult *domain = nullptr) {
  std::cout << "{\"schema\":\"farkfhe.c2.result.v1\",\"status\":\"" << status
            << "\",\"feasible\":" << std::boolalpha << bool(evaluation && evaluation->feasible)
            << ",\"schedule\":";
  if (schedule) {
    std::cout << "{\"vertices\":[";
    for (std::size_t i = 0; i < schedule->vertices.size(); ++i) {
      const auto &a = schedule->vertices[i];
      std::cout << (i ? "," : "") << '[' << a.target << ',' << a.rescales << ',' << a.upscale
                << ']';
    }
    std::cout << "],\"edges\":[";
    for (std::size_t i = 0; i < schedule->edges.size(); ++i) {
      const auto &a = schedule->edges[i];
      std::cout << (i ? "," : "") << '[' << a.rescales << ',' << a.modswitch << ',' << a.upscale
                << ']';
    }
    std::cout << "]}";
  } else
    std::cout << "null";
  std::cout << ",\"cost\":";
  if (evaluation) {
    cost(evaluation->cost);
    std::cout << ",\"node_raw\":";
    states(evaluation->raw);
    std::cout << ",\"node_output\":";
    states(evaluation->output);
    std::cout << ",\"edge_output\":";
    states(evaluation->edgeOutput);
    std::cout << ",\"violating_nodes\":" << evaluation->violations.size();
  } else
    std::cout << "null";
  if (search) {
    std::cout << ",\"evaluations\":" << search->evaluations
              << ",\"accepted_moves\":" << search->acceptedMoves
              << ",\"neutral_moves\":" << search->neutralMoves << ",\"seed_cost\":";
    if (search->seedCost)
      cost(*search->seedCost);
    else
      std::cout << "null";
    std::cout << ",\"accepted_chains\":" << search->acceptedChains << ",\"chain_stats\":";
    chain_cli::print(std::cout, search->chain);
    std::cout << ",\"domain\":{\"calls\":" << search->domainCalls
              << ",\"work\":" << search->domainWork << ",\"completed\":" << search->domainCompleted
              << ",\"improvements\":" << search->domainImprovements
              << ",\"halo_limits\":" << search->domainHaloLimits
              << ",\"max_reduced_nodes\":" << search->domainMaxReducedNodes
              << ",\"max_halo_nodes\":" << search->domainMaxHaloNodes << '}';
  }
  if (domain)
    std::cout << ",\"domain\":{\"completed\":" << domain->completed
              << ",\"halo_limit\":" << domain->haloLimit << ",\"work\":" << domain->work
              << ",\"reduced_nodes\":" << domain->reducedNodes
              << ",\"halo_nodes\":" << domain->haloNodes << ",\"before\":" << domain->before
              << ",\"after\":" << domain->after << '}';
  if (enumeration)
    std::cout << ",\"enumeration_completed\":" << enumeration->completed
              << ",\"enumeration_work\":" << enumeration->work;
  std::cout << "}\n";
}
} // namespace

int main(int argc, char **argv) {
  try {
    if (argc < 2)
      throw std::invalid_argument("expected C2 command");
    auto instance = readLevelScaleInstance(std::cin);
    const std::string_view command(argv[1]);
    if (command == "session" && argc == 2) {
      auto seed = readLevelScaleSchedule(std::cin, instance);
      session(instance, std::move(seed));
    } else if (command == "evaluate" && argc == 2) {
      auto schedule = readLevelScaleSchedule(std::cin, instance);
      endOfInput();
      auto evaluated = LevelScaleEvaluator::evaluate(instance, schedule);
      print("evaluated", schedule, evaluated);
    } else if (command == "domain-solve" && (argc == 4 || argc == 5)) {
      std::vector<NodeId> domain;
      std::string_view text(argv[2]);
      if (text != "-")
        for (;;) {
          const auto comma = text.find(',');
          auto id = number(text.substr(0, comma));
          if (id >= instance.nodes.size())
            throw std::invalid_argument("invalid joint domain ID");
          domain.push_back(static_cast<NodeId>(id));
          if (comma == text.npos)
            break;
          text.remove_prefix(comma + 1);
        }
      auto seed = readLevelScaleSchedule(std::cin, instance);
      endOfInput();
      auto verified = LevelScaleEvaluator::evaluate(instance, seed);
      auto local = optimizeJointDomain(instance, seed, verified, domain, number(argv[3]),
                                       argc == 5 ? number(argv[4]) : 512);
      auto schedule = local.schedule.value_or(seed);
      auto checked = LevelScaleEvaluator::evaluate(instance, schedule);
      print(local.completed   ? "local_optimal"
            : local.haloLimit ? "halo_limit"
                              : "local_limit",
            schedule, checked, nullptr, nullptr, &local);
    } else if (command == "optimize" && (argc == 5 || argc == 6 || argc == 9 || argc == 10)) {
      const std::string_view mode(argv[2]);
      if (mode != "greedy" && mode != "rescale" && mode != "joint" && mode != "chain" &&
          mode != "domain")
        throw std::invalid_argument("unknown C2 mode");
      JointSearchOptions options;
      options.maxEvaluations = number(argv[3]);
      options.maxNeutralMoves = number(argv[4]);
      if (argc >= 6)
        options.maxSchedulerWork = number(argv[5]);
      if (argc >= 9) {
        if (mode == "domain")
          options.domain = {number(argv[6]), number(argv[7]), number(argv[8])};
        else
          options.chain = chain_cli::limits(argv[6], argv[7], argv[8]);
      }
      options.rescaleMoves = mode != "greedy";
      options.bootstrapMoves = mode == "joint" || mode == "chain" || mode == "domain";
      options.ejectionChains = mode == "chain" || mode == "domain";
      options.domainSearch = mode == "domain";
      std::optional<LevelScaleSchedule> seed;
      if (argc == 10) {
        if (std::string_view(argv[9]) != "seed")
          throw std::invalid_argument("expected C2 seed flag");
        seed = readLevelScaleSchedule(std::cin, instance);
      }
      endOfInput();
      auto result = JointPlacementOptimizer::optimize(instance, options, std::move(seed));
      print(result.status, result.schedule, result.verified, &result);
    } else if (command == "enumerate" && argc == 3) {
      endOfInput();
      auto result = enumerateLevelScale(instance, number(argv[2]));
      std::optional<LevelScaleEvaluation> evaluated;
      if (result.schedule)
        evaluated = LevelScaleEvaluator::evaluate(instance, *result.schedule);
      const auto status = !result.completed ? "enumeration_budget_exhausted"
                          : result.schedule ? "enumerated_optimum"
                                            : "infeasible";
      print(status, result.schedule, evaluated, nullptr, &result);
    } else
      throw std::invalid_argument("invalid C2 command or argument count");
    return 0;
  } catch (const std::exception &error) {
    std::cerr << "C2 engine: " << error.what() << '\n';
    return 2;
  }
}
