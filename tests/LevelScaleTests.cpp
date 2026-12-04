#include "Placement/LevelScalePlacement.h"

#include <iostream>
#include <sstream>
#include <stdexcept>

using namespace farkfhe;

namespace {
std::size_t checks = 0;
void require(bool condition, const char *message) {
  ++checks;
  if (!condition)
    throw std::runtime_error(message);
}
template <class F> void invalid(F fn) {
  bool caught = false;
  try {
    fn();
  } catch (const std::invalid_argument &) {
    caught = true;
  }
  require(caught, "malformed C2 input must throw invalid_argument");
}
LevelScaleParameters parameters() {
  LevelScaleParameters p;
  p.sinkScaleMin = p.sinkScaleMax = 4;
  return p;
}
LevelScaleSchedule blank(const LevelScaleInstance &instance) {
  return {std::vector<VertexManagement>(instance.nodes.size()),
          std::vector<EdgeManagement>(instance.edges.size())};
}

void testRescaleConsolidation() {
  const LevelScaleInstance instance(parameters(), BootstrapCostModel({{3, 20}}), 2,
                                    {{ScaleOperation::Source, {}, false, CiphertextState{3, 8}},
                                     {ScaleOperation::Source, {}, false, CiphertextState{3, 8}},
                                     {ScaleOperation::Add, {0, 1}, false, {}}});
  auto initial = blank(instance);
  initial.vertices[0].rescales = initial.vertices[1].rescales = 1;
  const auto before = LevelScaleEvaluator::evaluate(instance, initial);
  require(before.feasible && before.cost.rescaleCount == 2 && before.cost.total() == 4,
          "two input rescales should be charged separately");
  auto consolidated = blank(instance);
  consolidated.vertices[2].rescales = 1;
  const auto after = LevelScaleEvaluator::evaluate(instance, consolidated);
  require(after.feasible && after.cost.total() == 2 && after.output[2] == CiphertextState{2, 4},
          "one shared rescale after addition preserves the output");
  JointSearchOptions options;
  options.maxNeutralMoves = 0;
  const auto searched = JointPlacementOptimizer::optimize(instance, options, initial);
  require(searched.verified && searched.verified->feasible && searched.verified->cost.total() == 2,
          "rescale search must improve a caller-provided feasible schedule");
  options.maxEvaluations = 0;
  const auto limited = JointPlacementOptimizer::optimize(instance, options, initial);
  require(limited.status == "budget_exhausted" && limited.schedule == initial &&
              limited.verified->cost.total() == 4,
          "budget exhaustion must retain exact verified seed");
  options.maxSchedulerWork = 0;
  const auto failed = JointPlacementOptimizer::optimize(instance, options);
  require(failed.status == "seed_not_found" && !failed.schedule,
          "scheduler failure must never be called model infeasibility");
}

void testRepeatedUsesAndHoisting() {
  const LevelScaleInstance instance(parameters(), BootstrapCostModel({}), 1,
                                    {{ScaleOperation::Source, {}, false, CiphertextState{3, 8}},
                                     {ScaleOperation::Multiply, {0, 0}, false, {}}});
  require(instance.edges.size() == 2 && instance.topology.node(1).predecessors.size() == 1,
          "repeated operands retain distinct management use edges");
  auto initial = blank(instance);
  initial.edges[0].rescales = initial.edges[1].rescales = 1;
  initial.vertices[1].rescales = 1;
  const auto before = LevelScaleEvaluator::evaluate(instance, initial);
  require(before.feasible && before.raw[1] == CiphertextState{2, 8} && before.cost.total() == 3,
          "multiplication must sum both operand log scales");
  auto hoisted = blank(instance);
  hoisted.vertices[0].rescales = hoisted.vertices[1].rescales = 1;
  const auto after = LevelScaleEvaluator::evaluate(instance, hoisted);
  require(after.feasible && after.output[1] == before.output[1] && after.cost.total() == 2,
          "producer rescale is shared across repeated consumers");
  auto bad = blank(instance);
  require(!LevelScaleEvaluator::evaluate(instance, bad).feasible,
          "management after an illegal raw multiplication cannot rescue it");
}

void testBootstrapAndAlignment() {
  const LevelScaleInstance instance(parameters(), BootstrapCostModel({{2, 3}}), 10,
                                    {{ScaleOperation::Source, {}, false, CiphertextState{3, 4}},
                                     {ScaleOperation::Multiply, {0, 0}, true, {}}});
  auto schedule = blank(instance);
  schedule.vertices[1].target = 2;
  auto result = LevelScaleEvaluator::evaluate(instance, schedule);
  require(result.feasible && result.cost.bootstrapCount == 1 && result.cost.rescaleCount == 0 &&
              result.cost.total() == 3 && result.output[1] == CiphertextState{2, 4},
          "bootstrap resets both target level and scale");
  schedule.vertices[1].rescales = 1;
  require(!LevelScaleEvaluator::evaluate(instance, schedule).feasible,
          "co-located bootstrap/rescale must be rejected, not silently uncharged");
  schedule.vertices[1] = {-1, 1, 0};
  require(LevelScaleEvaluator::evaluate(instance, schedule).cost.total() == 10,
          "same output state may have different management costs");

  const LevelScaleInstance blocked(parameters(), BootstrapCostModel({{2, 3}}), 1,
                                   {{ScaleOperation::Source, {}, true, CiphertextState{1, 8}}});
  auto blockedSchedule = blank(blocked);
  blockedSchedule.vertices[0].target = 2;
  require(!LevelScaleEvaluator::evaluate(blocked, blockedSchedule).feasible,
          "bootstrap has a stricter raw scale/level precondition than general capacity");

  const LevelScaleInstance join(parameters(), BootstrapCostModel({}), 1,
                                {{ScaleOperation::Source, {}, false, CiphertextState{3, 4}},
                                 {ScaleOperation::Source, {}, false, CiphertextState{2, 8}},
                                 {ScaleOperation::Add, {0, 1}, false, {}}});
  auto aligned = blank(join);
  require(!LevelScaleEvaluator::evaluate(join, aligned).feasible,
          "addition requires level and scale equality");
  aligned.edges[0] = {0, 1, 4};
  aligned.vertices[2].rescales = 1;
  require(LevelScaleEvaluator::evaluate(join, aligned).feasible,
          "explicit modswitch and upscale can align addition operands");
}

void testValidationAndOverflow() {
  invalid([] {
    auto p = parameters();
    p.rescaleBits = 0;
    p.validate();
  });
  invalid([] { LevelScaleInstance bad(parameters(), BootstrapCostModel({{0, 1}}), 1, {}); });
  invalid([] { LevelScaleInstance bad(parameters(), BootstrapCostModel({}), -1, {}); });
  invalid([] {
    LevelScaleInstance bad(parameters(), BootstrapCostModel({}), maxExactCost,
                           {{ScaleOperation::Source, {}, false, CiphertextState{3, 4}}});
  });
  invalid([] {
    LevelScaleInstance bad(parameters(), BootstrapCostModel({}), 1,
                           {{ScaleOperation::Source, {}, false, CiphertextState{1, 9}}});
  });
  invalid([] {
    LevelScaleInstance bad(parameters(), BootstrapCostModel({}), 1,
                           {{static_cast<ScaleOperation>(99), {}, false, {}}});
  });
  std::vector<LevelScaleNode> nodes{{ScaleOperation::Source, {}, false, CiphertextState{3, 4}}};
  for (NodeId i = 1; i < 100; ++i)
    nodes.push_back({ScaleOperation::Multiply, {i - 1, i - 1}, false, {}});
  const LevelScaleInstance deep(parameters(), BootstrapCostModel({}), 0, std::move(nodes));
  const auto result = LevelScaleEvaluator::evaluate(deep, blank(deep));
  require(!result.feasible && !result.output.back(),
          "invalid dependencies must stop speculative scale growth before integer overflow");
  invalid([&] {
    auto bad = blank(deep);
    bad.edges.clear();
    LevelScaleEvaluator::evaluate(deep, bad);
  });
  const LevelScaleInstance empty(parameters(), BootstrapCostModel({}), 0, {});
  auto enumerated = enumerateLevelScale(empty, 100);
  require(enumerated.completed && enumerated.schedule &&
              LevelScaleEvaluator::evaluate(empty, *enumerated.schedule).feasible,
          "empty C2 graph is feasible");
  auto exhausted = enumerateLevelScale(empty, 0);
  require(!exhausted.completed && !exhausted.schedule,
          "enumeration exhaustion is not infeasibility");
}

void testPairedRescaleUpscaleRemoval() {
  auto p = parameters();
  p.sinkScaleMin = p.sinkScaleMax = 8;
  const LevelScaleInstance instance(p, BootstrapCostModel({{3, 20}}), 2,
                                    {{ScaleOperation::Source, {}, false, CiphertextState{3, 8}},
                                     {ScaleOperation::Multiply, {0, 0}, true, {}},
                                     {ScaleOperation::Identity, {1}, false, {}}});
  auto seed = blank(instance);
  seed.vertices[0] = {-1, 1, 0};
  seed.vertices[2] = {-1, 1, 4};
  require(LevelScaleEvaluator::evaluate(instance, seed).feasible,
          "paired cancellation seed is feasible");
  JointSearchOptions options;
  options.bootstrapMoves = false;
  options.maxNeutralMoves = 0;
  const auto result = JointPlacementOptimizer::optimize(instance, options, seed);
  require(
      result.verified->feasible && result.verified->cost.total() == 2 &&
          result.verified->output[2]->scale == 8,
      "remove compensating producer rescale/upscale while preserving output precision contract");
  options.maxEvaluations = 0;
  const auto stopped = JointPlacementOptimizer::optimize(instance, options, seed);
  require(stopped.schedule == seed && stopped.verified->cost.total() == 4,
          "zero cancellation budget preserves the original schedule");
}

} // namespace

int main() {
  try {
    testRescaleConsolidation();
    testRepeatedUsesAndHoisting();
    testBootstrapAndAlignment();
    testValidationAndOverflow();
    testPairedRescaleUpscaleRemoval();
    std::cout << "PASS: " << checks << " joint level/scale checks\n";
    return 0;
  } catch (const std::exception &error) {
    std::cerr << "FAIL: " << error.what() << '\n';
    return 1;
  }
}
