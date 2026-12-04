#include "lib/Transforms/LKBootstrapPlacement/C2Placement.h"

#include <stdexcept>
#include <utility>

#include "lib/Dialect/Mgmt/IR/MgmtAttributes.h"
#include "lib/Dialect/Mgmt/IR/MgmtOps.h"
#include "lib/Dialect/Secret/IR/SecretTypes.h"
#include "lib/Utils/AttributeUtils.h"
#include "llvm/include/llvm/ADT/DenseMap.h"
#include "llvm/include/llvm/ADT/STLExtras.h"
#include "mlir/include/mlir/Dialect/Arith/IR/Arith.h"
#include "mlir/include/mlir/Dialect/Func/IR/FuncOps.h"
#include "mlir/include/mlir/IR/Builders.h"
#include "mlir/include/mlir/IR/BuiltinTypes.h"

namespace mlir::heir::lk {
namespace {
void annotate(Value value, farkfhe::CiphertextState state, int dimension = 2,
              int scaleUnitBits = 1) {
  setAttributeAssociatedWith(
      value, "mgmt.mgmt",
      mgmt::MgmtAttr::get(value.getContext(), static_cast<int>(state.level),
                          dimension, state.scale * scaleUnitBits));
}

class Emitter {
 public:
  Emitter(OpBuilder& builder, const JointConfiguration& config,
          Location location, int64_t& nextId)
      : b(builder), config(config), loc(location), nextId(nextId) {}

  Value transition(Value value, farkfhe::CiphertextState& state, int rescales,
                   int modswitch, int upscale, bool edge, std::size_t id) {
    for (int i = 0; i < rescales; ++i) {
      auto op = mgmt::ModReduceOp::create(b, loc, value);
      --state.level;
      state.scale -= config.parameters.rescaleBits;
      value = finish(op, state, edge, id);
    }
    if (modswitch) {
      auto op = mgmt::LevelReduceOp::create(b, loc, value,
                                            b.getI64IntegerAttr(modswitch));
      state.level -= modswitch;
      value = finish(op, state, edge, id);
    }
    if (upscale) {
      auto op = mgmt::AdjustScaleOp::create(b, loc, value,
                                            b.getI64IntegerAttr(nextId++));
      op->setAttr("farkfhe.scale_delta",
                  b.getI32IntegerAttr(upscale * config.scaleUnitBits));
      state.scale += upscale;
      value = finish(op, state, edge, id);
    }
    return value;
  }

  Value vertex(Value value, farkfhe::CiphertextState& state,
               farkfhe::VertexManagement action, std::size_t id) {
    if (action.target < 0)
      return transition(value, state, action.rescales, 0, action.upscale, false,
                        id);
    auto op = mgmt::BootstrapOp::create(b, loc, value);
    op->setAttr("farkfhe.target_level", b.getI32IntegerAttr(action.target));
    op->setAttr("farkfhe.target_cost",
                b.getI64IntegerAttr(config.costs.cost(action.target)));
    state = {config.parameters.levelMax, config.parameters.bootstrapScale};
    value = finish(op, state, false, id);
    if (action.target < state.level) {
      auto drop = mgmt::LevelReduceOp::create(
          b, loc, value, b.getI64IntegerAttr(state.level - action.target));
      drop->setAttr("farkfhe.target_drop", b.getUnitAttr());
      state.level = action.target;
      value = finish(drop, state, false, id);
    }
    return value;
  }

 private:
  Value finish(Operation* op, farkfhe::CiphertextState state, bool edge,
               std::size_t id) {
    op->setAttr(edge ? "farkfhe.c2_edge" : "farkfhe.c2_node",
                b.getI64IntegerAttr(id));
    Value value = op->getResult(0);
    annotate(value, state, 2, config.scaleUnitBits);
    // Insertion before a consumer and after a producer are both advanced to
    // the newly emitted op, preserving rescale -> modswitch -> upscale order.
    b.setInsertionPointAfter(op);
    return value;
  }
  OpBuilder& b;
  const JointConfiguration& config;
  Location loc;
  int64_t& nextId;
};
}  // namespace

std::optional<JointPlan> planJointPlacement(
    secret::GenericOp generic, const std::vector<Value>& values,
    const std::vector<farkfhe::NodeSpec>& specs,
    const JointConfiguration& config, int inputScale,
    std::size_t maxEvaluations, std::size_t maxSchedulerWork, bool chains,
    bool domains, farkfhe::JointDomainOptions domainOptions) {
  auto skip = [&](StringRef reason) -> std::optional<JointPlan> {
    generic.emitWarning("lk-bootstrap-placement C2 skipped: ") << reason;
    return std::nullopt;
  };
  if (llvm::any_of(generic->getOperandTypes(),
                   [](Type type) { return !isa<secret::SecretType>(type); }))
    return skip("only ciphertext inputs are supported");
  llvm::DenseMap<Value, farkfhe::NodeId> ids;
  for (auto [id, value] : llvm::enumerate(values)) ids[value] = id;
  std::vector<farkfhe::LevelScaleNode> nodes;
  for (auto [id, value] : llvm::enumerate(values)) {
    Type element = value.getType();
    if (auto tensor = dyn_cast<RankedTensorType>(element))
      element = tensor.getElementType();
    if (!isa<FloatType>(element))
      return skip("requires floating ciphertext arithmetic");
    if (specs[id].freshInputLevel) {
      nodes.push_back(
          {farkfhe::ScaleOperation::Source,
           {},
           false,
           farkfhe::CiphertextState{*specs[id].freshInputLevel, inputScale}});
      continue;
    }
    Operation* op = value.getDefiningOp();
    farkfhe::ScaleOperation kind;
    if (isa<arith::MulFOp>(op))
      kind = farkfhe::ScaleOperation::Multiply;
    else if (isa<arith::AddFOp, arith::SubFOp>(op))
      kind = farkfhe::ScaleOperation::Add;
    else if (isa<arith::NegFOp>(op))
      kind = farkfhe::ScaleOperation::Identity;
    else
      return skip("unsupported C2 arithmetic");
    std::vector<farkfhe::NodeId> operands;
    for (Value operand : op->getOperands()) {
      auto found = ids.find(operand);
      if (found == ids.end())
        return skip("ciphertext-plaintext arithmetic is not supported");
      operands.push_back(found->second);
    }
    nodes.push_back(
        {kind, std::move(operands), specs[id].bootstrapEligible, std::nullopt});
  }
  // Each observable output gets its own non-bootstrappable identity sink.
  // This also constrains a yielded value that has other internal consumers.
  std::vector<bool> live(nodes.size(), false);
  std::vector<farkfhe::NodeId> frontier;
  for (Value yielded : generic.getYieldOp()->getOperands()) {
    auto found = ids.find(yielded);
    if (found == ids.end()) return skip("requires ciphertext yields");
    frontier.push_back(found->second);
    nodes.push_back({farkfhe::ScaleOperation::Identity,
                     {found->second},
                     false,
                     std::nullopt});
  }
  while (!frontier.empty()) {
    auto id = frontier.back();
    frontier.pop_back();
    if (live[id]) continue;
    live[id] = true;
    for (auto pred : nodes[id].operands) frontier.push_back(pred);
  }
  if (llvm::is_contained(live, false))
    return skip("dead ciphertext values require DCE before C2 placement");
  farkfhe::LevelScaleInstance instance(config.parameters, config.costs,
                                       config.rescaleCost, std::move(nodes));
  farkfhe::JointSearchOptions options;
  options.maxEvaluations = maxEvaluations;
  options.maxSchedulerWork = maxSchedulerWork;
  options.ejectionChains = chains;
  options.domainSearch = domains;
  options.domain = domainOptions;
  auto result = farkfhe::JointPlacementOptimizer::optimize(instance, options);
  if (!result.schedule || !result.verified)
    return skip("seed_not_found (unresolved, not proven infeasible)");
  auto verified =
      farkfhe::LevelScaleEvaluator::evaluate(instance, *result.schedule);
  if (!verified.feasible || verified.cost != result.verified->cost ||
      verified.raw != result.verified->raw ||
      verified.output != result.verified->output ||
      verified.edgeOutput != result.verified->edgeOutput)
    throw std::logic_error(
        "C2 fresh whole-schedule verification disagrees with optimizer");
  result.verified = std::move(verified);
  return JointPlan{generic, values, std::move(instance), std::move(result)};
}

void emitJointPlacement(JointPlan& plan, const JointConfiguration& config,
                        int64_t& adjustScaleId) {
  auto generic = plan.generic;
  const auto& instance = plan.instance;
  const auto& schedule = *plan.result.schedule;
  const auto& verified = *plan.result.verified;
  OpBuilder b(generic.getContext());
  std::vector<Value> managed(instance.nodes.size());
  std::vector<int64_t> vertexActions, edgeActions, yieldNodes;
  for (auto action : schedule.vertices) {
    vertexActions.insert(vertexActions.end(),
                         {action.target, action.rescales, action.upscale});
  }
  for (auto action : schedule.edges) {
    edgeActions.insert(edgeActions.end(),
                       {action.rescales, action.modswitch, action.upscale});
  }
  for (auto id : instance.topology.topologicalOrder()) {
    const auto& node = instance.nodes[id];
    bool yield = id >= plan.values.size();
    bool source = node.operation == farkfhe::ScaleOperation::Source;
    Operation* consumer = yield    ? generic.getYieldOp()
                          : source ? nullptr
                                   : plan.values[id].getDefiningOp();
    Emitter emitter(b, config, generic.getLoc(), adjustScaleId);
    std::vector<Value> operands;
    for (auto edge : instance.incoming[id]) {
      auto producer = instance.edges[edge].producer;
      Value value = managed[producer];
      auto state = *verified.output[producer];
      auto action = schedule.edges[edge];
      b.setInsertionPoint(consumer);
      operands.push_back(emitter.transition(value, state, action.rescales,
                                            action.modswitch, action.upscale,
                                            true, edge));
    }
    Value value;
    auto raw = *verified.raw[id];
    if (source) {
      value = plan.values[id];
      annotate(value, raw, 2, config.scaleUnitBits);
      // External fresh function arguments are an explicit caller contract.
      auto arg = cast<BlockArgument>(value);
      annotate(generic.getOperand(arg.getArgNumber()), raw, 2,
               config.scaleUnitBits);
      b.setInsertionPointToStart(&generic.getRegion().front());
    } else if (yield) {
      value = operands.front();
      b.setInsertionPoint(consumer);
    } else {
      for (auto [index, operand] : llvm::enumerate(operands))
        consumer->setOperand(index, operand);
      value = plan.values[id];
      int dimension =
          node.operation == farkfhe::ScaleOperation::Multiply ? 3 : 2;
      annotate(value, raw, dimension, config.scaleUnitBits);
      consumer->setAttr("farkfhe.c2_node", b.getI64IntegerAttr(id));
      b.setInsertionPointAfter(consumer);
      if (dimension == 3) {
        auto relin = mgmt::RelinearizeOp::create(b, consumer->getLoc(), value);
        relin->setAttr("farkfhe.c2_node", b.getI64IntegerAttr(id));
        value = relin;
        annotate(value, raw, 2, config.scaleUnitBits);
        b.setInsertionPointAfter(relin);
      }
    }
    auto state = raw;
    managed[id] = emitter.vertex(value, state, schedule.vertices[id], id);
    if (yield) {
      unsigned result = id - plan.values.size();
      generic.getYieldOp()->setOperand(result, managed[id]);
      annotate(generic.getResult(result), *verified.output[id], 2,
               config.scaleUnitBits);
      yieldNodes.push_back(id);
    }
  }
  generic->setAttr("farkfhe.model", b.getStringAttr("c2"));
  generic->setAttr("farkfhe.cost_kind", b.getStringAttr(config.kind));
  generic->setAttr("farkfhe.cost_unit", b.getStringAttr(config.unit));
  generic->setAttr("farkfhe.joint_config_json", b.getStringAttr(config.json));
  generic->setAttr("farkfhe.search_status",
                   b.getStringAttr(plan.result.status));
  generic->setAttr("farkfhe.evaluations",
                   b.getI64IntegerAttr(plan.result.evaluations));
  generic->setAttr("farkfhe.c2_vertices",
                   b.getDenseI64ArrayAttr(vertexActions));
  generic->setAttr("farkfhe.c2_edges", b.getDenseI64ArrayAttr(edgeActions));
  generic->setAttr("farkfhe.c2_yield_nodes",
                   b.getDenseI64ArrayAttr(yieldNodes));
  auto costAttr = [&](StringRef name, int64_t value) {
    generic->setAttr(name, b.getI64IntegerAttr(value));
  };
  costAttr("farkfhe.bootstraps", verified.cost.bootstrapCount);
  costAttr("farkfhe.bootstrap_cost", verified.cost.bootstrapCost);
  costAttr("farkfhe.rescales", verified.cost.rescaleCount);
  costAttr("farkfhe.rescale_cost", verified.cost.rescaleCost);
  costAttr("farkfhe.total_cost", verified.cost.total());
  costAttr("farkfhe.seed_total_cost", plan.result.seedCost->total());
  if (plan.result.domainCalls) {
    costAttr("farkfhe.domain_calls", plan.result.domainCalls);
    costAttr("farkfhe.domain_work", plan.result.domainWork);
    costAttr("farkfhe.domain_completed", plan.result.domainCompleted);
    costAttr("farkfhe.domain_halo_limits", plan.result.domainHaloLimits);
  }
  // Context-aware SecretToCKKS conversion also needs the public function's
  // result contract, not just the inner generic yield annotation.
  copyReturnOperandAttrsToFuncResultAttrs(
      generic->getParentOfType<func::FuncOp>(), "mgmt.mgmt");
}
}  // namespace mlir::heir::lk
