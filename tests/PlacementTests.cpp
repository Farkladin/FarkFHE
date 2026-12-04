#include "Placement/PlacementState.h"
#include "Placement/PlacementOptimizer.h"
#include "Placement/C0Instance.h"
#include "Placement/WeightedPlacementOptimizer.h"

#include <algorithm>
#include <bit>
#include <functional>
#include <iostream>
#include <limits>
#include <numeric>
#include <random>
#include <sstream>
#include <stdexcept>
#include <string>

using namespace farkfhe;

namespace {

std::size_t checks = 0;

void require(bool condition, const std::string &message) {
  ++checks;
  if (!condition)
    throw std::runtime_error(message);
}

template <typename Exception, typename Fn> void requireThrows(Fn &&fn, const std::string &message) {
  bool caught = false;
  try {
    fn();
  } catch (const Exception &) {
    caught = true;
  }
  require(caught, message);
}

void verify(const PlacementState &state) {
  const auto full = state.verifyFull();
  require(state.levels() == full.levels, "incremental/full node states differ");
  require(state.evaluation() == full.evaluation, "incremental/full evaluation summaries differ");
  require(state.bootstrapCount() ==
              static_cast<std::size_t>(
                  std::count(state.bootstraps().begin(), state.bootstraps().end(), true)),
          "bootstrap count differs from placement bits");
}

struct Snapshot {
  std::vector<bool> bootstraps;
  std::vector<std::int32_t> targets;
  std::vector<NodeLevels> levels;
  Evaluation evaluation;
  std::size_t count;
};

Snapshot snapshot(const PlacementState &state) {
  return {state.bootstraps(), state.targets(), state.levels(), state.evaluation(),
          state.bootstrapCount()};
}

void requireSnapshot(const PlacementState &state, const Snapshot &saved) {
  require(state.bootstraps() == saved.bootstraps && state.targets() == saved.targets &&
              state.levels() == saved.levels && state.evaluation() == saved.evaluation &&
              state.bootstrapCount() == saved.count,
          "rollback failed to restore exact snapshot");
  verify(state);
}

PlacementGraph chain(std::size_t operations, std::int32_t input, std::int32_t cost = 1,
                     bool eligible = true) {
  std::vector<NodeSpec> specs{{{}, 0, false, input}};
  for (NodeId id = 1; id <= operations; ++id)
    specs.push_back({{id - 1}, cost, eligible, {}});
  return PlacementGraph(std::move(specs));
}

// Independent reference recurrence: deliberately does not call evaluateNode,
// NodeLevels::deficit, or any incremental helper.
bool oracle(const PlacementGraph &graph, LevelParameters parameters, const std::vector<bool> &bits,
            const FullEvaluation &actual, const std::vector<std::int32_t> *targets = nullptr) {
  std::vector<Level> outputs(graph.size());
  std::size_t violations = 0;
  Level worstDeficit = 0;
  for (NodeId id : graph.topologicalOrder()) {
    const auto &node = graph.node(id);
    Level incoming = node.predecessors.empty() ? Level(*node.freshInputLevel)
                                               : std::numeric_limits<Level>::max();
    for (NodeId pred : node.predecessors)
      incoming = std::min(incoming, outputs[pred]);
    const Level raw = incoming - node.consume;
    outputs[id] = bits[id] ? (targets ? (*targets)[id] : parameters.resetLevel) : raw;
    const bool badRaw = raw < 0;
    const bool badSite = bits[id] && !node.bootstrapEligible;
    const bool badInput = bits[id] && raw < parameters.bootstrapInputMin;
    const bool badSink = node.successors.empty() && outputs[id] < parameters.sinkOutputMin;
    violations += badRaw || badSite || badInput || badSink;
    worstDeficit = std::max(worstDeficit, std::max<Level>(0, -raw));
    if (bits[id])
      worstDeficit = std::max(worstDeficit, Level(parameters.bootstrapInputMin) - raw);
    if (badSink)
      worstDeficit = std::max(worstDeficit, Level(parameters.sinkOutputMin) - outputs[id]);
    const auto &level = actual.levels[id];
    require(level.input == incoming && level.raw == raw && level.output == outputs[id] &&
                level.rawUnderflow == badRaw && level.ineligibleBootstrap == badSite &&
                level.bootstrapInputUnderflow == badInput && level.sinkOutputUnderflow == badSink,
            "full evaluator disagrees with independent recurrence");
  }
  require(actual.evaluation.feasible == (violations == 0) &&
              actual.evaluation.violatingNodes == violations &&
              actual.evaluation.worstDeficit == worstDeficit,
          "evaluation disagrees with independent violation accounting");
  return violations == 0;
}

std::optional<std::size_t> exhaustive(const PlacementGraph &graph, LevelParameters parameters) {
  std::vector<NodeId> candidates;
  for (NodeId id = 0; id < graph.size(); ++id)
    if (graph.node(id).bootstrapEligible)
      candidates.push_back(id);
  require(candidates.size() <= 14, "exhaustive graph is too large");
  PlacementState state(graph, parameters);
  std::optional<std::size_t> minimum;
  std::uint32_t previousGray = 0;
  const std::uint32_t limit = std::uint32_t{1} << candidates.size();
  for (std::uint32_t mask = 0; mask < limit; ++mask) {
    const std::uint32_t gray = mask ^ (mask >> 1);
    if (mask != 0) {
      const auto bit = std::countr_zero(gray ^ previousGray);
      state.setBootstrap(candidates[static_cast<std::size_t>(bit)],
                         (gray & (std::uint32_t{1} << bit)) != 0);
    }
    previousGray = gray;
    const auto full = state.verifyFull();
    verify(state);
    if (oracle(graph, parameters, state.bootstraps(), full)) {
      const auto count = state.bootstrapCount();
      if (!minimum || count < *minimum)
        minimum = count;
    }
    state.discardHistory();
  }
  return minimum;
}

void testValidation() {
  requireThrows<std::invalid_argument>([] { PlacementGraph graph({{{}, -1, false, 2}}); },
                                       "negative cost");
  requireThrows<std::invalid_argument>([] { PlacementGraph graph({{{}, 0, false, -1}}); },
                                       "negative input");
  requireThrows<std::invalid_argument>([] { PlacementGraph graph({{{}, 0, false, {}}}); },
                                       "missing input");
  requireThrows<std::invalid_argument>(
      [] { PlacementGraph graph({{{}, 0, false, 2}, {{0}, 1, true, 2}}); },
      "input on a non-source");
  requireThrows<std::invalid_argument>([] { PlacementGraph graph({{{9}, 0, false, {}}}); },
                                       "invalid edge");
  requireThrows<std::invalid_argument>([] { PlacementGraph graph({{{0}, 0, true, {}}}); },
                                       "self cycle");
  requireThrows<std::invalid_argument>(
      [] { PlacementGraph graph({{{1}, 0, true, {}}, {{0}, 0, true, {}}}); }, "two-node cycle");
  const auto graph = chain(1, 2);
  requireThrows<std::invalid_argument>(
      [&] { LevelEvaluator::evaluate(graph, {-1, 0}, {false, false}); }, "negative reset");
  requireThrows<std::invalid_argument>(
      [&] { LevelEvaluator::evaluate(graph, {2, -1}, {false, false}); }, "negative minimum");
  requireThrows<std::invalid_argument>([&] { LevelEvaluator::evaluate(graph, {2, 0}, {false}); },
                                       "placement dimension mismatch");
  PlacementState empty(PlacementGraph({}), {0, 0});
  verify(empty);
  require(empty.evaluation().feasible, "empty graph is feasible");
  requireThrows<std::out_of_range>([&] { empty.setBootstrap(0, true); }, "out-of-range toggle");
  requireThrows<std::invalid_argument>([&] { empty.rollback(1); }, "out-of-range checkpoint");
}

void testChainsAndBootstrapRules() {
  require(exhaustive(chain(3, 3), {3, 0}) == 0, "boundary needs no bootstrap");
  require(exhaustive(chain(4, 3), {3, 0}) == 1, "chain needs one bootstrap");
  require(exhaustive(chain(8, 3), {3, 0}) == 2, "chain needs two bootstraps");
  require(!exhaustive(chain(4, 3, 1, false), {3, 0}), "restricted sites are infeasible");
  require(!exhaustive(chain(2, 1), {3, 1}), "bootstrap minimum prevents late rescue");
  require(exhaustive(chain(4, 3), {3, 1}) == 1, "minimum input allows an earlier reset");

  PlacementState state(chain(4, 3), {3, 0});
  require(state.evaluation().witnessPath == std::vector<NodeId>({0, 1, 2, 3, 4}),
          "witness should trace failing chain to source");
  state.setBootstrap(4, true);
  require(!state.evaluation().feasible && state.levels()[4].rawUnderflow,
          "bootstrap cannot rescue its own negative raw level");
  state.setBootstrap(4, false);
  state.setBootstrap(3, true);
  require(state.evaluation().feasible, "bootstrap at raw=0 is legal at min=0");
  verify(state);

  // An invalid site may have zero numeric deficit and still be infeasible.
  PlacementState source(PlacementGraph({{{}, 0, false, 3}}), {3, 0});
  source.setBootstrap(0, true);
  require(!source.evaluation().feasible && source.evaluation().violatingNodes == 1 &&
              source.evaluation().worstDeficit == 0,
          "ineligible source must be rejected even with sufficient level");
  verify(source);

  PlacementState highMin(PlacementGraph({{{}, 0, true, 4}}), {1, 4});
  highMin.setBootstrap(0, true);
  require(highMin.evaluation().feasible && highMin.levels()[0].output == 1,
          "bootstrap minimum applies to raw input, independently of reset");
  verify(highMin);

  constexpr auto max = std::numeric_limits<std::int32_t>::max();
  PlacementState wide(chain(4, 0, max), {max, max});
  require(wide.levels().back().raw == -Level(max) * 4,
          "negative speculative levels must not overflow int32");
  wide.setBootstrap(3, true);
  verify(wide);
  oracle(wide.graph(), {max, max}, wide.bootstraps(), wide.verifyFull());
}

void testJoinsAndTopology() {
  // IDs deliberately differ from topological order, with duplicate SSA operands
  // and an independent source/sink component.
  PlacementGraph graph({{{2, 3, 3}, 1, true, {}},
                        {{}, 0, false, 4},
                        {{1}, 2, true, {}},
                        {{1}, 1, true, {}},
                        {{0}, 2, false, {}},
                        {{}, 0, true, 7},
                        {{5}, 3, false, {}}});
  require(graph.node(0).predecessors == std::vector<NodeId>({2, 3}),
          "repeated operands should be normalized");
  require(exhaustive(graph, {4, 1}) == 1, "diamond minimum");
  PlacementState state(graph, {4, 1});
  require(state.levels()[0].input == 2 && state.levels()[4].raw == -1,
          "join should align to minimum predecessor output");
  state.setBootstrap(2, true);
  require(state.levels()[0].input == 3 && state.evaluation().feasible,
          "reset on the bottleneck branch should repair the join");
  verify(state);

  // Upstream input changes at an active reset must update that reset's raw
  // state, while propagation stops before its unchanged downstream output.
  PlacementState barrier(chain(12, 3), {3, 0});
  barrier.setBootstrap(5, true);
  const auto checkpoint = barrier.checkpoint();
  const auto saved = snapshot(barrier);
  const auto update = barrier.setBootstrap(2, true);
  require(update.visitedNodes == 4, "propagation should stop at active reset");
  require(!barrier.levels()[5].rawUnderflow, "reset raw state must be refreshed");
  verify(barrier);
  barrier.rollback(checkpoint);
  requireSnapshot(barrier, saved);

  // Changing only eligibility violations can leave the output unchanged.
  PlacementState equal(PlacementGraph({{{}, 0, false, 3}, {{0}, 0, false, {}}}), {3, 0});
  const auto metrics = equal.setBootstrap(0, true);
  require(metrics.visitedNodes == 1 && !equal.evaluation().feasible,
          "unchanged output still requires local violation update");
  verify(equal);

  // A tied join can change witness predecessor without changing its output.
  PlacementState tie(PlacementGraph({{{}, 0, true, 2}, {{}, 0, false, 2}, {{0, 1}, 0, false, {}}}),
                     {3, 0});
  require(tie.levels()[2].witnessPredecessor == 0, "deterministic tied witness");
  tie.setBootstrap(0, true);
  require(tie.levels()[2].output == 2 && tie.levels()[2].witnessPredecessor == 1,
          "unchanged join output still requires witness update");
  verify(tie);

  // Shared producer bootstrap feeds both branches through zero-cost arithmetic;
  // multiple reconvergences must be processed only after all changed inputs.
  PlacementGraph mesh({{{}, 0, false, 3},
                       {{0}, 2, true, {}},
                       {{1}, 0, false, {}},
                       {{1}, 1, false, {}},
                       {{2, 3}, 0, false, {}},
                       {{2, 4}, 0, false, {}},
                       {{4, 5}, 1, false, {}}});
  require(exhaustive(mesh, {3, 1}) == 1,
          "one producer reset should cover all consumers across repeated joins");
  PlacementState shared(mesh, {3, 1});
  require(shared.setBootstrap(1, true).visitedNodes == 6,
          "reconvergent nodes must be processed once per toggle");
  require(shared.evaluation().feasible && shared.bootstrapCount() == 1,
          "zero-cost paths must preserve the producer's shared reset");
  verify(shared);
}

void testFanoutAndTransactions() {
  std::vector<NodeSpec> specs{{{}, 0, false, 2}, {{0}, 1, true, {}}};
  for (NodeId id = 2; id < 102; ++id)
    specs.push_back({{1}, 1, false, {}});
  PlacementState fanout(PlacementGraph(std::move(specs)), {2, 0});
  const auto root = fanout.checkpoint();
  const auto original = snapshot(fanout);
  require(fanout.setBootstrap(1, true).visitedNodes == 101,
          "fanout propagation must not have a fixed local node limit");
  verify(fanout);
  const auto middle = fanout.checkpoint();
  const auto savedMiddle = snapshot(fanout);
  require(fanout.setBootstrap(1, true).visitedNodes == 0 && fanout.checkpoint() == middle,
          "no-op toggle must not append history");
  fanout.setBootstrap(50, true); // Ineligible speculative edit is supported.
  fanout.setBootstrap(1, false);
  verify(fanout);
  fanout.rollback(middle);
  requireSnapshot(fanout, savedMiddle);
  fanout.rollback(root);
  requireSnapshot(fanout, original);
  fanout.setBootstrap(1, true);
  const auto accepted = snapshot(fanout);
  fanout.discardHistory();
  require(fanout.checkpoint() == 0, "discard should release transaction history");
  fanout.setBootstrap(1, false);
  fanout.rollback(0);
  requireSnapshot(fanout, accepted);

  PlacementState deep(chain(100, 2), {2, 0});
  require(deep.setBootstrap(1, true).visitedNodes == 100,
          "propagation must reach beyond any 2*reset depth window");
  verify(deep);
}

PlacementGraph randomGraph(std::mt19937 &rng, std::size_t count) {
  std::vector<NodeSpec> specs(count);
  std::vector<NodeId> permutation(count);
  std::iota(permutation.begin(), permutation.end(), NodeId{0});
  std::shuffle(permutation.begin(), permutation.end(), rng);
  for (NodeId topological = 0; topological < count; ++topological) {
    auto &node = specs[permutation[topological]];
    node.consume = static_cast<std::int32_t>(rng() % 5);
    node.bootstrapEligible = rng() % 4 != 0;
    for (NodeId pred = 0; pred < topological; ++pred)
      if (rng() % 5 == 0)
        node.predecessors.push_back(permutation[pred]);
    if (node.predecessors.empty())
      node.freshInputLevel = static_cast<std::int32_t>(rng() % 9);
  }
  return PlacementGraph(std::move(specs));
}

void testRandomDeltasAndRollback() {
  std::mt19937 rng(2914);
  for (std::size_t trial = 0; trial < 80; ++trial) {
    const auto count = std::size_t{1} + rng() % 60;
    const LevelParameters parameters{static_cast<std::int32_t>(rng() % 9),
                                     static_cast<std::int32_t>(rng() % 4)};
    PlacementState state(randomGraph(rng, count), parameters);
    const auto original = snapshot(state);
    for (std::size_t batch = 0; batch < 30; ++batch) {
      const auto checkpoint = state.checkpoint();
      const auto saved = snapshot(state);
      for (std::size_t change = 0; change < 10; ++change) {
        state.setBootstrap(static_cast<NodeId>(rng() % count), rng() % 2 != 0);
        verify(state);
        oracle(state.graph(), parameters, state.bootstraps(), state.verifyFull());
      }
      if (rng() % 2 == 0) {
        state.rollback(checkpoint);
        requireSnapshot(state, saved);
      }
    }
    state.rollback(0);
    requireSnapshot(state, original);
  }
}

void testExhaustiveRandomDags() {
  require(exhaustive(chain(14, 6), {6, 0}) == 2,
          "all 16,384 placements at fourteen eligible sites");
  std::mt19937 rng(20261028);
  for (std::size_t trial = 0; trial < 80; ++trial) {
    const auto count = std::size_t{1} + rng() % 14;
    const auto graph = randomGraph(rng, count);
    exhaustive(graph, {static_cast<std::int32_t>(rng() % 7), static_cast<std::int32_t>(rng() % 4)});
  }
}

void verifyOptimization(const PlacementGraph &graph, LevelParameters parameters,
                        const OptimizationResult &result, const OptimizerOptions &options) {
  const auto full = LevelEvaluator::evaluate(graph, parameters, result.bootstraps);
  require(full.levels == result.verified.levels && full.evaluation == result.verified.evaluation,
          "optimizer result must carry a fresh matching full evaluation");
  require(result.stats.evaluations <= options.maxEvaluations &&
              result.stats.acceptedShifts <= options.maxNeutralMoves,
          "optimizer must respect candidate and neutral move budgets");
  require(result.stats.evaluations == result.stats.deletionAttempts + result.stats.pairAttempts +
                                          result.stats.shiftAttempts,
          "candidate evaluation accounting");
  const auto count = static_cast<std::size_t>(
      std::count(result.bootstraps.begin(), result.bootstraps.end(), true));
  require(count == result.bootstrapCount && count <= result.seedBootstrapCount,
          "C0 optimizer must never increase seed bootstrap count");
  require(result.seedBootstrapCount - count ==
              result.stats.acceptedDeletions + result.stats.acceptedPairs,
          "only count-reducing moves should change bootstrap count");
  if (result.status != OptimizationStatus::Infeasible) {
    require(full.evaluation.feasible, "all successful/budgeted results feasible");
    require(result.stats.fullVerifications >= 3 + result.stats.acceptedDeletions +
                                                  result.stats.acceptedPairs +
                                                  result.stats.acceptedShifts,
            "seed, accepted moves and final result must be fully verified");
  }
  oracle(graph, parameters, result.bootstraps, full);
}

void testOptimizerFixtures() {
  const LevelParameters parameters{3, 0};
  const auto simple = chain(4, 3);
  OptimizerOptions options;
  options.enableShifts = false;
  const auto result = PlacementOptimizer::optimize(simple, parameters, options);
  verifyOptimization(simple, parameters, result, options);
  require(result.bootstrapCount == 1 && result.stats.acceptedDeletions > 0,
          "cleanup must remove redundant eager resets");

  // Neither selected branch reset can be deleted, but one common producer
  // reset replaces both. Downstream sinks cannot themselves be refreshed.
  PlacementGraph fork({{{}, 0, false, 3},
                       {{0}, 1, true, {}},
                       {{1}, 1, true, {}},
                       {{1}, 1, true, {}},
                       {{2}, 2, false, {}},
                       {{3}, 2, false, {}}});
  const std::vector<bool> forkSeed{false, false, true, true, false, false};
  const auto pair = PlacementOptimizer::optimize(fork, parameters, options, forkSeed);
  verifyOptimization(fork, parameters, pair, options);
  require(pair.bootstrapCount == 1 && pair.bootstraps[1] && pair.stats.acceptedPairs == 1 &&
              pair.stats.acceptedDeletions == 0,
          "(2,1) must improve a deletion-local optimum");

  OptimizerOptions cleanup = options;
  cleanup.enablePairs = false;
  const auto local = PlacementOptimizer::optimize(fork, parameters, cleanup, forkSeed);
  require(local.bootstrapCount == 2, "cleanup-only ablation should retain both");

  options.maxEvaluations = 1;
  const auto exhausted = PlacementOptimizer::optimize(fork, parameters, options, forkSeed);
  verifyOptimization(fork, parameters, exhausted, options);
  require(exhausted.status == OptimizationStatus::BudgetExhausted &&
              exhausted.bootstraps == forkSeed && exhausted.stats.evaluations == 1,
          "budget exhaustion must roll back a failed speculative deletion");
  options.maxEvaluations = 0;
  const auto zero = PlacementOptimizer::optimize(fork, parameters, options, forkSeed);
  verifyOptimization(fork, parameters, zero, options);
  require(zero.status == OptimizationStatus::BudgetExhausted && zero.bootstraps == forkSeed &&
              zero.stats.visitedNodes == 0,
          "zero budget must return verified seed without speculative changes");
  options.maxEvaluations = 1;
  const auto partlyImproved = PlacementOptimizer::optimize(simple, parameters, options);
  verifyOptimization(simple, parameters, partlyImproved, options);
  require(partlyImproved.status == OptimizationStatus::BudgetExhausted &&
              partlyImproved.bootstrapCount + 1 == partlyImproved.seedBootstrapCount,
          "budget exhaustion must preserve an already certified improvement");

  PlacementGraph shiftGraph(
      {{{}, 0, false, 3}, {{0}, 1, true, {}}, {{1}, 1, true, {}}, {{2}, 2, false, {}}});
  const std::vector<bool> shiftSeed{false, true, false, false};
  OptimizerOptions shifts;
  shifts.maxNeutralMoves = 100; // No cycles even with surplus neutral budget.
  const auto shifted = PlacementOptimizer::optimize(shiftGraph, parameters, shifts, shiftSeed);
  verifyOptimization(shiftGraph, parameters, shifted, shifts);
  require(shifted.bootstrapCount == 1 && shifted.bootstraps[2] &&
              shifted.stats.acceptedShifts == 1 && shifted.status == OptimizationStatus::Completed,
          "bounded (1,1) shift must not return to a previously visited state");
  shifts.maxNeutralMoves = 0;
  const auto noShift = PlacementOptimizer::optimize(shiftGraph, parameters, shifts, shiftSeed);
  require(noShift.bootstraps == shiftSeed && noShift.stats.shiftAttempts == 0,
          "zero neutral budget disables shifts");

  PlacementGraph unlock({{{}, 0, false, 3},
                         {{0}, 1, true, {}},
                         {{1}, 1, true, {}},
                         {{1}, 1, true, {}},
                         {{2}, 1, false, {}},
                         {{3}, 2, true, {}},
                         {{1}, 2, true, {}},
                         {{5}, 1, true, {}},
                         {{3, 4, 5, 7}, 1, true, {}}});
  const std::vector<bool> unlockSeed{false, false, true, true, false, false, false, true, false};
  OptimizerOptions neutral;
  neutral.enableShifts = false;
  const auto stuck = PlacementOptimizer::optimize(unlock, parameters, neutral, unlockSeed);
  require(stuck.bootstrapCount == 3, "deletion and pair moves alone get stuck");
  neutral.enableShifts = true;
  neutral.maxNeutralMoves = 1;
  const auto unlocked = PlacementOptimizer::optimize(unlock, parameters, neutral, unlockSeed);
  verifyOptimization(unlock, parameters, unlocked, neutral);
  require(unlocked.bootstrapCount == 2 && unlocked.stats.acceptedShifts == 1 &&
              unlocked.stats.acceptedPairs == 1 && exhaustive(unlock, parameters) == 2,
          "a neutral shift must unlock a count-reducing pair consolidation");

  requireThrows<std::invalid_argument>(
      [&] { PlacementOptimizer::optimize(fork, parameters, {}, std::vector<bool>{}); },
      "malformed caller seed");
  requireThrows<std::invalid_argument>(
      [&] {
        PlacementOptimizer::optimize(fork, parameters, {}, std::vector<bool>(fork.size(), false));
      },
      "infeasible caller seed");
  const auto impossibleGraph = chain(5, 2, 1, false);
  const auto impossible = PlacementOptimizer::optimize(impossibleGraph, {2, 0});
  require(impossible.status == OptimizationStatus::Infeasible &&
              !impossible.verified.evaluation.feasible && impossible.stats.evaluations == 0,
          "A0 should diagnose infeasible restricted sites without search");
  const PlacementGraph empty({});
  const auto emptyResult = PlacementOptimizer::optimize(empty, {0, 0});
  verifyOptimization(empty, {0, 0}, emptyResult, {});
  require(emptyResult.status == OptimizationStatus::Completed && emptyResult.bootstrapCount == 0,
          "empty optimization is a completed feasible placement");

  // Higher fresh levels must not be lowered by an unnecessary reset.
  const auto highFresh = chain(2, 10);
  const auto high = GreedyScheduler::schedule(highFresh, {3, 0});
  require(high.verified.evaluation.feasible &&
              std::count(high.bootstraps.begin(), high.bootstraps.end(), true) == 0,
          "eager seed should only select resets that raise output");
}

void testOptimizerAgainstExhaustive() {
  std::mt19937 rng(29142026);
  for (std::size_t trial = 0; trial < 140; ++trial) {
    const auto count = std::size_t{1} + rng() % 10;
    const auto graph = randomGraph(rng, count);
    const LevelParameters parameters{static_cast<std::int32_t>(rng() % 7),
                                     static_cast<std::int32_t>(rng() % 5),
                                     static_cast<std::int32_t>(rng() % 3)};
    const auto optimum = exhaustive(graph, parameters);
    const auto seed = GreedyScheduler::schedule(graph, parameters);
    require(seed.verified.evaluation.feasible == optimum.has_value(),
            "maximal eager seed feasibility must agree with exhaustive oracle");
    OptimizerOptions options;
    options.maxEvaluations = rng() % 120;
    options.maxNeutralMoves = rng() % 5;
    const auto result = PlacementOptimizer::optimize(graph, parameters, options);
    verifyOptimization(graph, parameters, result, options);
    require((result.status != OptimizationStatus::Infeasible) == optimum.has_value(),
            "optimizer must not confuse search failure with model infeasibility");
    if (optimum)
      require(result.bootstrapCount >= *optimum,
              "heuristic cannot beat exact count under the same constraints");
    // Fixed graph/options must reproduce the placement and work counters.
    const auto repeated = PlacementOptimizer::optimize(graph, parameters, options);
    require(repeated.bootstraps == result.bootstraps && repeated.status == result.status &&
                repeated.stats.evaluations == result.stats.evaluations,
            "optimizer must be deterministic");
  }

  // Ensure substantial feasible search coverage; unconstrained random inputs
  // above deliberately include many instances with no feasible placement.
  for (std::size_t trial = 0; trial < 60; ++trial) {
    const auto count = std::size_t{4} + rng() % 7;
    std::vector<NodeSpec> specs{{{}, 0, false, 4}};
    for (NodeId id = 1; id < count; ++id) {
      std::vector<NodeId> predecessors{static_cast<NodeId>(rng() % id)};
      for (NodeId pred = 0; pred < id; ++pred)
        if (rng() % 5 == 0)
          predecessors.push_back(pred);
      specs.push_back({std::move(predecessors), static_cast<std::int32_t>(rng() % 4), true, {}});
    }
    const PlacementGraph graph(std::move(specs));
    const LevelParameters parameters{4, 0};
    const auto optimum = exhaustive(graph, parameters);
    OptimizerOptions options;
    options.maxEvaluations = 20 + rng() % 300;
    const auto result = PlacementOptimizer::optimize(graph, parameters, options);
    verifyOptimization(graph, parameters, result, options);
    require(optimum && result.status != OptimizationStatus::Infeasible &&
                result.bootstrapCount >= *optimum,
            "feasible random search must remain between exact and seed counts");
  }
}

void testSinkBoundsAndInstanceTransport() {
  require(exhaustive(chain(1, 1), {1, 0, 0}) == 0, "zero sink margin is allowed by default");
  require(exhaustive(chain(1, 1), {1, 0, 1}) == 1, "strict sink margin can require a final reset");
  require(!exhaustive(chain(1, 1, 1, false), {1, 0, 1}), "restricted sink may be infeasible");
  require(!exhaustive(chain(1, 1), {1, 0, 2}), "sink margin can exceed all achievable levels");
  PlacementState state(chain(1, 1), {1, 0, 1});
  const auto before = snapshot(state);
  require(state.levels()[1].sinkOutputUnderflow && !state.levels()[1].rawUnderflow &&
              state.evaluation().worstDeficit == 1,
          "sink margin violation is separate from operation underflow");
  state.setBootstrap(1, true);
  require(state.evaluation().feasible, "reset at the sink restores required margin");
  verify(state);
  state.rollback(0);
  requireSnapshot(state, before);
  requireThrows<std::invalid_argument>([&] { PlacementState bad(chain(1, 1), {1, 0, -1}); },
                                       "negative sink margin");
  const auto optimized = PlacementOptimizer::optimize(chain(1, 1), {1, 0, 1});
  require(optimized.bootstrapCount == 1 && optimized.verified.evaluation.feasible,
          "optimizer must preserve required sink margin");

  C0Instance instance{chain(3, 3), {3, 1, 1}};
  std::ostringstream output;
  output << std::boolalpha;
  writeC0Instance(output, instance);
  std::istringstream input(output.str());
  const auto restored = readC0Instance(input);
  require(restored.graph.size() == 4 && restored.parameters.sinkOutputMin == 1,
          "instance transport should round-trip all parameters");
  const auto first = GreedyScheduler::schedule(instance.graph, instance.parameters);
  const auto second = GreedyScheduler::schedule(restored.graph, restored.parameters);
  require(first.bootstraps == second.bootstraps && first.verified.levels == second.verified.levels,
          "instance transport must preserve exact graph semantics");
  for (const std::string text :
       {"FARKFHE_C0 2", "FARKFHE_C0 1 -1 0 0 0", "FARKFHE_C0 1 3 0 0 1 0 2 3 0",
        "FARKFHE_C0 1 3 0 0 0 trailing", "FARKFHE_C0 1 3 0 0 1 0 0 -1 0"}) {
    requireThrows<std::invalid_argument>(
        [&] {
          std::istringstream bad(text);
          readC0Instance(bad);
        },
        "malformed C0 transport");
  }
}

void testWeightedCostAndSearch() {
  const BootstrapCostModel model({{4, 10}, {2, 1}});
  PlacementGraph graph({{{}, 0, false, 1},
                        {{0}, 1, true, {}},
                        {{1}, 1, true, {}},
                        {{2}, 1, false, {}},
                        {{3}, 1, false, {}}});
  const TargetPlacement seed{{-1, 4, -1, -1, -1}};
  OptimizerOptions options;
  options.maxNeutralMoves = 0;
  options.enableSplits = false;
  const auto stuck = WeightedPlacementOptimizer::optimize(graph, {4, 0}, model, options, seed);
  require(stuck.cost.bootstrapCost == 10 && stuck.cost.bootstrapCount == 1,
          "retarget/deletion/pair alone cannot split the expensive required reset");
  options.enableSplits = true;
  const auto split = WeightedPlacementOptimizer::optimize(graph, {4, 0}, model, options, seed);
  require(split.cost.bootstrapCost == 2 && split.cost.bootstrapCount == 2 &&
              split.stats.acceptedSplits == 1 && split.verified.evaluation.feasible,
          "weighted objective must allow a cheaper placement with more bootstraps");
  require(model.evaluate(split.targets.levels) == split.cost,
          "reported cost must equal exact target prices");
  options.maxEvaluations = 0;
  const auto budgeted = WeightedPlacementOptimizer::optimize(graph, {4, 0}, model, options, seed);
  require(budgeted.status == OptimizationStatus::BudgetExhausted &&
              budgeted.targets.levels == seed.levels && budgeted.cost.bootstrapCost == 10,
          "weighted budget exhaustion must preserve exact seed targets and cost");

  PlacementGraph sink({{{}, 0, false, 0}, {{0}, 0, true, {}}});
  options.maxEvaluations = 1000;
  const BootstrapCostModel nonmonotone({{2, 10}, {4, 1}});
  const auto retargeted = WeightedPlacementOptimizer::optimize(sink, {0, 0, 1}, nonmonotone,
                                                               options, TargetPlacement{{-1, 2}});
  require(retargeted.cost.bootstrapCost == 1 && retargeted.targets.levels[1] == 4 &&
              retargeted.stats.acceptedTargetChanges == 1,
          "prices need not be monotone in target level");
  const BootstrapCostModel zero({{0, 0}, {2, 0}, {4, 0}});
  const auto free = WeightedPlacementOptimizer::optimize(sink, {0, 0, 1}, zero, options);
  require(free.cost.bootstrapCost == 0 && free.cost.bootstrapCount == 1 &&
              free.verified.evaluation.feasible,
          "zero cost does not mean no bootstrap");
  const BootstrapCostModel empty({});
  require(WeightedPlacementOptimizer::optimize(sink, {0, 0, 1}, empty).status ==
              OptimizationStatus::Infeasible,
          "empty target set cannot restore levels");
  require(WeightedPlacementOptimizer::optimize(sink, {0, 0, 0}, empty).cost.bootstrapCost == 0,
          "empty target set permits an already feasible circuit");
  requireThrows<std::invalid_argument>([] { BootstrapCostModel bad({{2, 1}, {2, 3}}); },
                                       "duplicate target levels");
  requireThrows<std::invalid_argument>([] { BootstrapCostModel bad({{-1, 1}}); },
                                       "negative target");
  requireThrows<std::invalid_argument>([] { BootstrapCostModel bad({{2, -1}}); }, "negative price");
  requireThrows<std::invalid_argument>([&] { model.cost(3); }, "unknown target price");
  requireThrows<std::invalid_argument>(
      [&] {
        BootstrapCostModel huge({{2, maxExactCost}});
        huge.validateSize(2);
      },
      "objective overflow/exact double range guard");
  requireThrows<std::invalid_argument>(
      [&] {
        WeightedPlacementOptimizer::optimize(graph, {4, 0}, model, {},
                                             TargetPlacement{{-1, 3, -1, -1, -1}});
      },
      "caller seed must select legal priced targets");
}

void testTargetDeltasAndRollback() {
  std::mt19937 rng(20261029);
  const std::vector<std::int32_t> choices{-1, 0, 2, 5, 9};
  const BootstrapCostModel model({{0, 0}, {2, 7}, {5, 1}, {9, 100}});
  for (std::size_t trial = 0; trial < 40; ++trial) {
    const auto graph = randomGraph(rng, 1 + rng() % 30);
    const LevelParameters parameters{6, static_cast<std::int32_t>(rng() % 4),
                                     static_cast<std::int32_t>(rng() % 3)};
    auto state = PlacementState::withTargets(
        graph, parameters, TargetPlacement{std::vector<std::int32_t>(graph.size(), -1)});
    const auto initial = snapshot(state);
    for (std::size_t batch = 0; batch < 25; ++batch) {
      const auto checkpoint = state.checkpoint();
      const auto saved = snapshot(state);
      for (std::size_t step = 0; step < 10; ++step) {
        state.setTargetLevel(static_cast<NodeId>(rng() % graph.size()),
                             choices[rng() % choices.size()]);
        verify(state);
        const auto full = LevelEvaluator::evaluateTargets(graph, parameters, state.targets());
        require(full.levels == state.levels(), "target delta must equal fresh target evaluation");
        oracle(graph, parameters, state.bootstraps(), full, &state.targets());
        require(model.evaluate(state.targets()).bootstrapCount == state.bootstrapCount(),
                "active count must survive active-to-active target changes");
      }
      if (rng() % 2 == 0) {
        state.rollback(checkpoint);
        requireSnapshot(state, saved);
      }
    }
    state.rollback(0);
    requireSnapshot(state, initial);
  }
  auto state =
      PlacementState::withTargets(PlacementGraph({{{}, 0, true, 2}}), {4, 0}, TargetPlacement{{2}});
  PlacementState legacy(chain(1, 1), {1, 0}, {});
  verify(legacy); // The original empty-brace bitset constructor stays unambiguous.
  require(state.setTargetLevel(0, 2).visitedNodes == 0, "equal target change is a no-op");
  requireThrows<std::invalid_argument>([&] { state.setTargetLevel(0, -2); },
                                       "invalid target sentinel");
  requireThrows<std::invalid_argument>(
      [&] { LevelEvaluator::evaluateTargets(state.graph(), {4, 0}, {-2}); },
      "full evaluator validates target sentinel");
}

} // namespace

int main() {
  try {
    testValidation();
    testChainsAndBootstrapRules();
    testJoinsAndTopology();
    testFanoutAndTransactions();
    testRandomDeltasAndRollback();
    testExhaustiveRandomDags();
    testOptimizerFixtures();
    testOptimizerAgainstExhaustive();
    testSinkBoundsAndInstanceTransport();
    testWeightedCostAndSearch();
    testTargetDeltasAndRollback();
    std::cout << "PASS: " << checks << " checks; 24,000 random toggles and exhaustive small DAGs\n";
    return 0;
  } catch (const std::exception &error) {
    std::cerr << "FAIL after " << checks << " checks: " << error.what() << '\n';
    return 1;
  }
}
