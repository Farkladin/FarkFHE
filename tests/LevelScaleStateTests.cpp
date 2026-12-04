#include "Placement/LevelScalePlacement.h"

#include <iostream>
#include <random>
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
  require(caught, "malformed delta must be rejected atomically");
}
LevelScaleParameters parameters() {
  LevelScaleParameters p;
  p.scaleMin = p.rescaleBits = p.bootstrapScale = p.sinkScaleMin = 1;
  p.scaleMax = p.sinkScaleMax = 3;
  return p;
}
LevelScaleSchedule blank(const LevelScaleInstance &instance) {
  return {std::vector<VertexManagement>(instance.nodes.size()),
          std::vector<EdgeManagement>(instance.edges.size())};
}
void unchangedResetStopsPropagation() {
  auto p = parameters();
  p.sinkScaleMax = 1;
  std::vector<LevelScaleNode> nodes{{ScaleOperation::Source, {}, false, CiphertextState{2, 1}},
                                    {ScaleOperation::Identity, {0}, true, {}},
                                    {ScaleOperation::Identity, {1}, true, {}}};
  for (NodeId i = 3; i < 10000; ++i)
    nodes.push_back({ScaleOperation::Identity, {i - 1}, false, {}});
  LevelScaleInstance instance(p, BootstrapCostModel({{3, 20}}), 2, std::move(nodes));
  auto seed = blank(instance);
  seed.vertices[1].target = seed.vertices[2].target = 3;
  LevelScaleState state(instance, seed);
  const auto &update = state.apply({{{1, {-1, 0, 0}}}, {}});
  require(update.feasible && update.nodes == std::vector<NodeId>({1, 2}),
          "check fixed reset input, then stop at unchanged output");
  state.commit();
  require(state.evaluation().raw[2] == CiphertextState{2, 1} && state.verifyFull(),
          "raw state at reset must update even though output is unchanged");
}
void nextResetInputAndRollback() {
  auto p = parameters();
  p.bootstrapInputMin = 2;
  p.sinkScaleMin = p.sinkScaleMax = 2;
  LevelScaleInstance instance(p, BootstrapCostModel({{3, 20}}), 2,
                              {{ScaleOperation::Source, {}, false, CiphertextState{2, 1}},
                               {ScaleOperation::Identity, {0}, true, {}},
                               {ScaleOperation::Multiply, {1, 1}, false, {}},
                               {ScaleOperation::Identity, {2}, true, {}},
                               {ScaleOperation::Multiply, {3, 3}, false, {}}});
  auto seed = blank(instance);
  seed.vertices[1].target = seed.vertices[3].target = 3;
  seed.vertices[2].rescales = 1;
  LevelScaleState state(instance, seed);
  const auto &update = state.apply({{{1, {-1, 0, 0}}}, {}});
  require(!update.feasible && update.nodes.back() == 3,
          "fixed reset cannot conceal an invalid input level");
  bool caught = false;
  try {
    state.commit();
  } catch (const std::logic_error &) {
    caught = true;
  }
  require(caught, "invalid trial cannot be committed");
  state.rollback();
  require(state.schedule() == seed && state.verifyFull(),
          "invalid trial rollback restores every cached state");
  invalid([&] { state.apply({{{1, {-1, 0, 0}}, {1, {3, 0, 0}}}, {}}); });
  invalid([&] { state.apply({{{1, {-1, 0, 0}}}, {{instance.edges.size(), {0, 0, 0}}}}); });
  invalid([&] { state.apply({{{1, {99, 0, 0}}}, {}}); });
  require(!state.pending() && state.schedule() == seed && state.verifyFull(),
          "preflight errors must leave no partial transaction");
}
void repeatedUsesAndCost() {
  auto p = parameters();
  p.sinkScaleMax = 1;
  // IDs deliberately do not follow topological order.
  LevelScaleInstance instance(p, BootstrapCostModel({{3, 20}}), 2,
                              {{ScaleOperation::Multiply, {2, 2}, false, {}},
                               {ScaleOperation::Identity, {0}, false, {}},
                               {ScaleOperation::Source, {}, false, CiphertextState{3, 2}}});
  auto seed = blank(instance);
  seed.vertices[2].rescales = seed.vertices[0].rescales = 1;
  LevelScaleState state(instance, seed);
  const auto &update = state.apply({{{2, {-1, 0, 0}}}, {{0, {1, 0, 0}}, {1, {1, 0, 0}}}});
  require(update.feasible && update.nodes == std::vector<NodeId>({2, 0}) &&
              update.edges.size() == 2,
          "repeated use actions remain distinct and unchanged multiply output stops propagation");
  require(state.evaluation().cost.total() == 6,
          "incremental cost counts shared and per-use rescales correctly");
  state.commit();
  require(state.verifyFull(), "committed repeated-use trial matches independent evaluation");
}
void randomizedTransactions() {
  std::mt19937 rng(20261101);
  auto p = parameters();
  std::vector<LevelScaleNode> nodes{{ScaleOperation::Source, {}, true, CiphertextState{3, 1}}};
  for (NodeId i = 1; i < 40; ++i) {
    NodeId a = static_cast<NodeId>(rng() % i), b = static_cast<NodeId>(rng() % i);
    if (i % 3)
      nodes.push_back({ScaleOperation::Add, {a, b}, true, {}});
    else
      nodes.push_back({ScaleOperation::Identity, {a}, true, {}});
  }
  LevelScaleInstance instance(p, BootstrapCostModel({{1, 0}, {2, 5}, {3, 20}}), 2,
                              std::move(nodes));
  LevelScaleState state(instance, blank(instance));
  std::size_t feasible = 0, committed = 0;
  for (std::size_t t = 0; t < 1000; ++t) {
    auto before = state.schedule(), changed = before;
    NodeId id = static_cast<NodeId>(rng() % instance.nodes.size());
    const std::int32_t targets[]{-1, 1, 2, 3};
    VertexManagement action{targets[rng() % 4], static_cast<std::int32_t>(rng() % 2),
                            static_cast<std::int32_t>(rng() % 2)};
    if (action.target >= 0)
      action.rescales = action.upscale = 0;
    LevelScaleDelta delta{{{id, action}}, {}};
    changed.vertices[id] = action;
    if (t % 2) {
      auto e = static_cast<std::size_t>(rng() % instance.edges.size());
      EdgeManagement edge{static_cast<std::int32_t>(rng() % 2),
                          static_cast<std::int32_t>(rng() % 2),
                          static_cast<std::int32_t>(rng() % 2)};
      delta.edges.emplace_back(e, edge);
      changed.edges[e] = edge;
    }
    const auto full = LevelScaleEvaluator::evaluate(instance, changed);
    const auto &update = state.apply(delta);
    require(update.feasible == full.feasible && state.evaluation().cost == full.cost,
            "incremental feasibility and delta cost must match full evaluation");
    if (full.feasible) {
      ++feasible;
      require(state.evaluation().raw == full.raw && state.evaluation().output == full.output &&
                  state.evaluation().edgeOutput == full.edgeOutput,
              "every feasible trial state must match full evaluation");
    }
    if (full.feasible && t % 3 == 0) {
      state.commit();
      ++committed;
    } else {
      state.rollback();
      require(state.schedule() == before, "rejected transaction restores actions");
    }
    require(state.verifyFull(), "committed/rolled-back resident state remains independently valid");
  }
  require(feasible > 100 && committed > 20,
          "random trial must exercise valid commits as well as invalid rollbacks");
}
} // namespace
int main() {
  try {
    unchangedResetStopsPropagation();
    nextResetInputAndRollback();
    repeatedUsesAndCost();
    randomizedTransactions();
    std::cout << "PASS: " << checks << " resident C2 checks\n";
    return 0;
  } catch (const std::exception &e) {
    std::cerr << "FAIL: " << e.what() << '\n';
    return 1;
  }
}
