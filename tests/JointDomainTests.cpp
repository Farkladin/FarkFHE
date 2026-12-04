#include "Placement/LevelScalePlacement.h"

#include <iostream>
#include <stdexcept>
using namespace farkfhe;
namespace {
std::size_t checks = 0;
void require(bool ok, const char *message) {
  ++checks;
  if (!ok)
    throw std::runtime_error(message);
}
LevelScaleParameters parameters() {
  LevelScaleParameters p;
  p.scaleMin = p.rescaleBits = p.bootstrapScale = 1;
  p.scaleMax = 3;
  p.sinkScaleMin = p.sinkScaleMax = 2;
  return p;
}
LevelScaleSchedule blank(const LevelScaleInstance &i) {
  return {std::vector<VertexManagement>(i.nodes.size()),
          std::vector<EdgeManagement>(i.edges.size())};
}
void testFlexibleBoundaryAndResetCut() {
  const LevelScaleInstance i(parameters(), BootstrapCostModel({{3, 20}}), 2,
                             {{ScaleOperation::Source, {}, false, CiphertextState{2, 1}},
                              {ScaleOperation::Identity, {0}, true, {}},
                              {ScaleOperation::Identity, {1}, true, {}},
                              {ScaleOperation::Multiply, {2, 2}, false, {}}});
  auto seed = blank(i);
  seed.vertices[1].target = seed.vertices[2].target = 3;
  auto full = LevelScaleEvaluator::evaluate(i, seed);
  require(full.feasible, "boundary seed");
  auto reduced = reduceJointDomain(i, seed, full, {1}, 100);
  require(reduced && reduced->haloNodes == 2 && reduced->instance.nodes.size() == 3,
          "affected suffix stops after fixed reset and adds one input proxy");
  require(reduced->globalSink == std::vector<bool>({false, false, false}),
          "a cut reset is not an artificial global sink");
  auto result = optimizeJointDomain(i, seed, full, {1}, 100000);
  require(result.completed && result.schedule && result.before == 40 && result.after == 20,
          "local optimum can remove a reset while preserving external decisions");
  auto after = LevelScaleEvaluator::evaluate(i, *result.schedule);
  require(after.feasible && after.output[1]->level < full.output[1]->level &&
              after.output[2] == full.output[2] &&
              result.schedule->vertices[2] == seed.vertices[2] &&
              result.schedule->edges == seed.edges,
          "boundary state can fall; fixed reset output and outside use actions stay intact");
  auto limited = optimizeJointDomain(i, seed, full, {1}, 0);
  require(!limited.completed && !limited.schedule && limited.after == 40,
          "zero work preserves incumbent without proof");
  auto halo = optimizeJointDomain(i, seed, full, {1}, 1000, 1);
  require(halo.haloLimit && !halo.completed && !halo.schedule,
          "halo limit is unresolved, not infeasible");
}
void testSharedProducerAndEdgeOwnership() {
  auto p = parameters();
  p.sinkScaleMin = p.sinkScaleMax = 1;
  const LevelScaleInstance i(p, BootstrapCostModel({}), 2,
                             {{ScaleOperation::Source, {}, false, CiphertextState{3, 2}},
                              {ScaleOperation::Identity, {0}, false, {}},
                              {ScaleOperation::Identity, {0}, false, {}}});
  auto seed = blank(i);
  seed.edges[0].rescales = seed.edges[1].rescales = 1;
  auto full = LevelScaleEvaluator::evaluate(i, seed);
  require(full.feasible, "shared seed");
  auto locked = optimizeJointDomain(i, seed, full, {0}, 100000);
  require(locked.completed && !locked.schedule && locked.after == 4,
          "core producer cannot silently change outside consumer-owned use actions");
  auto joint = optimizeJointDomain(i, seed, full, {0, 1, 2}, 100000);
  require(joint.completed && joint.schedule && joint.after == 2,
          "joint core may replace two use rescales with one shared producer rescale");
  require(joint.schedule->vertices[0].rescales == 1 && joint.schedule->edges[0].rescales == 0 &&
              joint.schedule->edges[1].rescales == 0,
          "shared producer management is paid once");
}
void testTrueSinkAndIntegratedBudget() {
  auto p = parameters();
  p.sinkLevelMin = 3;
  const LevelScaleInstance i(p, BootstrapCostModel({{3, 20}}), 2,
                             {{ScaleOperation::Source, {}, false, CiphertextState{2, 1}},
                              {ScaleOperation::Identity, {0}, true, {}},
                              {ScaleOperation::Multiply, {1, 1}, false, {}}});
  auto seed = blank(i);
  seed.vertices[1].target = 3;
  auto full = LevelScaleEvaluator::evaluate(i, seed);
  auto local = optimizeJointDomain(i, seed, full, {1}, 100000);
  require(local.completed && !local.schedule && local.after == 20,
          "real sink level requirement must be retained through the halo");
  JointSearchOptions options;
  options.domainSearch = true;
  options.maxEvaluations = 0;
  auto stopped = JointPlacementOptimizer::optimize(i, options, seed);
  require(stopped.schedule == seed && stopped.domainCalls == 0,
          "outer zero budget preserves original schedule");
}
} // namespace
int main() {
  try {
    testFlexibleBoundaryAndResetCut();
    testSharedProducerAndEdgeOwnership();
    testTrueSinkAndIntegratedBudget();
    std::cout << "PASS " << checks << " joint-domain checks\n";
    return 0;
  } catch (const std::exception &error) {
    std::cerr << error.what() << '\n';
    return 1;
  }
}
