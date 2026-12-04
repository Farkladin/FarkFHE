#include "lib/Transforms/LKBootstrapPlacement/LKBootstrapPlacement.h"

#include <exception>
#include <initializer_list>
#include <limits>
#include <optional>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

#include "lib/Dialect/Mgmt/IR/MgmtDialect.h"
#include "lib/Dialect/Mgmt/IR/MgmtOps.h"
#include "lib/Dialect/Secret/IR/SecretOps.h"
#include "lib/Dialect/Secret/IR/SecretTypes.h"
#include "lib/Transforms/LKBootstrapPlacement/C2Placement.h"
#include "lib/Transforms/LKBootstrapPlacement/Engine/WeightedPlacementOptimizer.h"
#include "llvm/include/llvm/ADT/DenseMap.h"
#include "llvm/include/llvm/ADT/DenseSet.h"
#include "llvm/include/llvm/ADT/STLExtras.h"
#include "llvm/include/llvm/Support/Error.h"
#include "llvm/include/llvm/Support/JSON.h"
#include "llvm/include/llvm/Support/MemoryBuffer.h"
#include "mlir/include/mlir/Dialect/Arith/IR/Arith.h"
#include "mlir/include/mlir/Dialect/Func/IR/FuncOps.h"
#include "mlir/include/mlir/IR/Builders.h"
#include "mlir/include/mlir/IR/BuiltinOps.h"
#include "mlir/include/mlir/IR/BuiltinTypes.h"

namespace mlir::heir {
#define GEN_PASS_DEF_LKBOOTSTRAPPLACEMENT
#include "lib/Transforms/LKBootstrapPlacement/LKBootstrapPlacement.h.inc"

namespace {
struct CostConfiguration {
  farkfhe::BootstrapCostModel objective;
  std::string kind;
  std::string unit;
  std::string json;
};

void checkFields(const llvm::json::Object& object,
                 std::initializer_list<llvm::StringRef> allowed) {
  for (const auto& entry : object)
    if (!llvm::is_contained(allowed, entry.first.str()))
      throw std::invalid_argument("unknown cost-model field: " +
                                  entry.first.str());
}

std::string requiredString(const llvm::json::Object& object,
                           llvm::StringRef key) {
  auto value = object.getString(key);
  if (!value || value->trim().empty())
    throw std::invalid_argument("missing/nonempty cost-model string: " +
                                key.str());
  return value->str();
}

CostConfiguration readCosts(llvm::StringRef path, int resetLevel,
                            bool joint = false) {
  auto buffer = llvm::MemoryBuffer::getFile(path);
  if (!buffer)
    throw std::invalid_argument("cannot read bootstrap cost model: " +
                                buffer.getError().message());
  auto parsed = llvm::json::parse((*buffer)->getBuffer());
  if (!parsed)
    throw std::invalid_argument("invalid cost-model JSON: " +
                                llvm::toString(parsed.takeError()));
  auto* root = parsed->getAsObject();
  if (!root) throw std::invalid_argument("cost model must be an object");
  if (joint) {
    checkFields(*root,
                {"schema", "parameters", "rescale_cost", "bootstrap_targets",
                 "cost_metadata", "scale_unit_bits"});
    auto* parameters = root->getObject("parameters");
    auto maximum =
        parameters ? parameters->getInteger("level_max") : std::nullopt;
    if (!maximum || *maximum < 1 || *maximum > std::numeric_limits<int>::max())
      throw std::invalid_argument("invalid C2 level_max");
    resetLevel = static_cast<int>(*maximum);
  } else {
    checkFields(*root, {"schema", "bootstrap_targets", "cost_metadata"});
  }
  if (requiredString(*root, "schema") !=
      (joint ? "farkfhe.c2.config.v1" : "farkfhe.c1.costs.v1"))
    throw std::invalid_argument("unexpected cost/config schema");
  auto* metadata = root->getObject("cost_metadata");
  if (!metadata) throw std::invalid_argument("missing cost_metadata");
  checkFields(*metadata,
              {"kind", "unit", "description", "backend", "backend_version",
               "hardware", "parameters", "samples"});
  std::string kind = requiredString(*metadata, "kind");
  std::string unit = requiredString(*metadata, "unit");
  requiredString(*metadata, "description");
  if (kind == "profiled") {
    for (auto key : {"backend", "backend_version", "hardware"})
      requiredString(*metadata, key);
    auto samples = metadata->getInteger("samples");
    if (!metadata->getObject("parameters") || !samples || *samples < 1)
      throw std::invalid_argument(
          "profiled costs require parameters and positive samples");
  } else if (kind != "synthetic") {
    throw std::invalid_argument("cost kind must be synthetic or profiled");
  }
  auto* records = root->getArray("bootstrap_targets");
  if (!records) throw std::invalid_argument("missing bootstrap_targets array");
  std::vector<farkfhe::BootstrapTarget> targets;
  for (const auto& record : *records) {
    auto* object = record.getAsObject();
    if (!object) throw std::invalid_argument("target must be an object");
    checkFields(*object, {"level", "cost"});
    auto level = object->getInteger("level");
    auto cost = object->getInteger("cost");
    if (!level || !cost || *level < 0 || *level > resetLevel ||
        *level > std::numeric_limits<std::int32_t>::max() || *cost < 0 ||
        *cost > farkfhe::maxExactCost)
      throw std::invalid_argument(
          "target level must be in [0, reset-level] and cost a nonnegative "
          "exact integer");
    targets.push_back({static_cast<std::int32_t>(*level), *cost});
  }
  return {farkfhe::BootstrapCostModel(std::move(targets)), std::move(kind),
          std::move(unit), (*buffer)->getBuffer().str()};
}

lk::JointConfiguration readJointConfiguration(llvm::StringRef path) {
  auto costs = readCosts(path, 0, true);
  auto parsed = llvm::json::parse(costs.json);
  auto& root = *parsed->getAsObject();
  auto& parameters = *root.getObject("parameters");
  checkFields(
      parameters,
      {"level_max", "scale_min", "scale_max", "rescale_bits", "bootstrap_scale",
       "bootstrap_input_min", "sink_level_min", "sink_scale_min",
       "sink_scale_max", "capacity_margin", "bootstrap_scale_max"});
  auto integer = [&](llvm::StringRef key,
                     std::optional<int> fallback = std::nullopt) {
    if (!parameters.get(key) && fallback) return *fallback;
    auto value = parameters.getInteger(key);
    if (!value || *value < 0 || *value > std::numeric_limits<int>::max())
      throw std::invalid_argument("invalid C2 parameter: " + key.str());
    return static_cast<int>(*value);
  };
  farkfhe::LevelScaleParameters p;
  p.levelMax = integer("level_max");
  p.scaleMin = integer("scale_min");
  p.scaleMax = integer("scale_max");
  p.rescaleBits = integer("rescale_bits");
  p.bootstrapScale = integer("bootstrap_scale");
  p.bootstrapInputMin = integer("bootstrap_input_min", 1);
  p.sinkLevelMin = integer("sink_level_min", 1);
  p.sinkScaleMin = integer("sink_scale_min", p.scaleMin);
  p.sinkScaleMax = integer("sink_scale_max", p.scaleMax);
  p.capacityMargin = integer("capacity_margin", 0);
  p.bootstrapScaleMax = integer("bootstrap_scale_max", 0);
  p.validate();
  auto scaleUnitBits = root.getInteger("scale_unit_bits");
  if (root.get("scale_unit_bits") &&
      (!scaleUnitBits || *scaleUnitBits < 1 ||
       *scaleUnitBits > std::numeric_limits<int>::max() / p.scaleMax))
    throw std::invalid_argument("invalid or overflowing C2 scale_unit_bits");
  auto price = root.getInteger("rescale_cost");
  if (!price || *price < 0 || *price > farkfhe::maxExactCost)
    throw std::invalid_argument("invalid C2 rescale_cost");
  // Validate target reset states even if every generic will be unsupported.
  for (auto target : costs.objective.targets())
    if (!p.valid({target.level, p.bootstrapScale}))
      throw std::invalid_argument("C2 target violates capacity");
  return {p,
          std::move(costs.objective),
          *price,
          std::move(costs.kind),
          std::move(costs.unit),
          std::move(costs.json),
          static_cast<int>(scaleUnitBits.value_or(1))};
}

// Recursion includes argument dictionaries on functions and secret.generic.
bool hasMgmtAttributes(Attribute attr) {
  if (auto dict = dyn_cast<DictionaryAttr>(attr)) {
    for (NamedAttribute entry : dict) {
      if (entry.getName().getValue().starts_with("mgmt.") ||
          hasMgmtAttributes(entry.getValue()))
        return true;
    }
  } else if (auto array = dyn_cast<ArrayAttr>(attr)) {
    return llvm::any_of(array, hasMgmtAttributes);
  }
  return false;
}

bool supportedType(Type type) {
  if (auto tensor = dyn_cast<RankedTensorType>(type)) {
    // One ciphertext's pre-packed slots. Multidimensional data-semantic IR
    // must be lowered to ciphertext semantics by the caller first.
    return tensor.getRank() == 1 && tensor.hasStaticShape() &&
           tensor.getElementType().isIntOrFloat();
  }
  return type.isIntOrFloat();
}

bool isMultiply(Operation& op) { return isa<arith::MulIOp, arith::MulFOp>(op); }

struct ExtractedGraph {
  std::vector<farkfhe::NodeSpec> specs;
  std::vector<Value> values;
  llvm::DenseMap<Value, farkfhe::NodeId> ids;
  llvm::DenseSet<Value> publicValues;

  void append(Value value, farkfhe::NodeSpec spec) {
    ids[value] = static_cast<farkfhe::NodeId>(specs.size());
    values.push_back(value);
    specs.push_back(std::move(spec));
  }
};

// No mutation until extraction, optimization, and independent verification
// have all succeeded. Secretness is exact on this restricted arithmetic DAG.
std::string extract(secret::GenericOp generic, int inputLevel,
                    ExtractedGraph& graph) {
  if (!llvm::hasSingleElement(generic.getRegion())) return "requires one block";
  auto function = generic->getParentOfType<func::FuncOp>();
  if (!function || &function.getBody().front() != generic->getBlock())
    return "requires a function entry block";
  // A generic can declare its own input/output management boundaries even
  // when the enclosing function arguments have no annotations. These live in
  // the generic's operand/result dictionaries, not on its body operations.
  if (hasMgmtAttributes(function->getAttrDictionary()) ||
      hasMgmtAttributes(generic->getAttrDictionary()))
    return "existing management annotations require explicit import support";
  Block& body = generic.getRegion().front();
  for (auto [outer, inner] :
       llvm::zip(generic->getOperands(), body.getArguments())) {
    if (!supportedType(inner.getType())) return "unsupported input type";
    if (isa<secret::SecretType>(outer.getType())) {
      auto arg = dyn_cast<BlockArgument>(outer);
      if (!arg || arg.getOwner() != &function.getBody().front())
        return "ciphertext inputs must be fresh function arguments";
      graph.append(inner, {{}, 0, false, inputLevel});
    } else {
      auto arg = dyn_cast<BlockArgument>(outer);
      if (arg && arg.getOwner() == &function.getBody().front()) {
        if (function.getArgAttr(arg.getArgNumber(), "secret.secret"))
          return "annotated secret inputs must be wrapped in !secret.secret";
      } else if (!outer.getDefiningOp<arith::ConstantOp>()) {
        return "public inputs must be function arguments or constants";
      }
      graph.publicValues.insert(inner);
    }
  }
  if (!isa<secret::YieldOp>(body.getTerminator()))
    return "requires secret.yield";
  for (Operation& op : body.without_terminator()) {
    if (op.getNumRegions() || op.getNumResults() != 1 ||
        !supportedType(op.getResult(0).getType()) ||
        hasMgmtAttributes(op.getAttrDictionary()))
      return "nested regions, multiple results, or management attributes";
    if (isa<arith::ConstantOp>(op)) {
      graph.publicValues.insert(op.getResult(0));
      continue;
    }
    if (!isa<arith::AddIOp, arith::AddFOp, arith::SubIOp, arith::SubFOp,
             arith::MulIOp, arith::MulFOp, arith::NegFOp>(op))
      return "unsupported operation: " + op.getName().getStringRef().str();
    std::vector<farkfhe::NodeId> predecessors;
    Attribute eligibility = op.getAttr("farkfhe.bootstrap_eligible");
    if (eligibility && !isa<BoolAttr>(eligibility))
      return "farkfhe.bootstrap_eligible must be a bool";
    for (Value operand : op.getOperands()) {
      auto it = graph.ids.find(operand);
      if (it != graph.ids.end())
        predecessors.push_back(it->second);
      else if (!graph.publicValues.contains(operand))
        return "untracked operand or implicit capture";
    }
    if (predecessors.empty())
      graph.publicValues.insert(op.getResult(0));
    else
      graph.append(op.getResult(0),
                   {std::move(predecessors), isMultiply(op) ? 1 : 0,
                    !eligibility || cast<BoolAttr>(eligibility).getValue(),
                    std::nullopt});
  }
  for (Value yielded : body.getTerminator()->getOperands()) {
    if (!graph.ids.contains(yielded) && !graph.publicValues.contains(yielded))
      return "untracked yield";
  }
  return {};
}

void emitPlacement(secret::GenericOp generic, const ExtractedGraph& extracted,
                   const farkfhe::PlacementGraph& graph,
                   const farkfhe::WeightedOptimizationResult& result,
                   int resetLevel, llvm::StringRef model,
                   const CostConfiguration& costs) {
  OpBuilder builder(generic.getContext());
  std::vector<Value> managed = extracted.values;
  for (auto id : graph.topologicalOrder()) {
    const auto& spec = graph.node(id);
    if (spec.freshInputLevel) continue;
    Value original = extracted.values[id];
    Operation* op = original.getDefiningOp();
    const auto& levels = result.verified.levels[id];
    llvm::DenseMap<Value, Value> aligned;
    unsigned secretOperands = 0;
    for (OpOperand& operand : op->getOpOperands()) {
      Value old = operand.get();
      auto it = extracted.ids.find(old);
      if (it == extracted.ids.end()) continue;
      ++secretOperands;
      auto cached = aligned.find(old);
      if (cached != aligned.end()) {
        operand.set(cached->second);
        continue;
      }
      Value value = managed[it->second];
      auto drop = result.verified.levels[it->second].output - levels.input;
      if (drop > 0) {
        builder.setInsertionPoint(op);
        value = mgmt::LevelReduceOp::create(builder, op->getLoc(), value,
                                            builder.getI64IntegerAttr(drop));
      }
      aligned[old] = value;
      operand.set(value);
    }
    builder.setInsertionPointAfter(op);
    Value value = original;
    if (isMultiply(*op) && secretOperands == 2) {
      value = mgmt::RelinearizeOp::create(builder, op->getLoc(), value);
      builder.setInsertionPointAfter(value.getDefiningOp());
    }
    if (spec.consume) {
      value =
          mgmt::LevelReduceOp::create(builder, op->getLoc(), value,
                                      builder.getI64IntegerAttr(spec.consume));
      builder.setInsertionPointAfter(value.getDefiningOp());
    }
    int target = result.targets.levels[id];
    if (target >= 0) {
      auto bootstrap = mgmt::BootstrapOp::create(builder, op->getLoc(), value);
      bootstrap->setAttr("farkfhe.target_level",
                         builder.getI32IntegerAttr(target));
      bootstrap->setAttr(
          "farkfhe.target_cost",
          builder.getI64IntegerAttr(costs.objective.cost(target)));
      value = bootstrap;
      if (target < resetLevel) {
        builder.setInsertionPointAfter(bootstrap);
        value = mgmt::LevelReduceOp::create(
            builder, op->getLoc(), value,
            builder.getI64IntegerAttr(resetLevel - target));
      }
    }
    managed[id] = value;
  }
  for (OpOperand& operand :
       generic.getRegion().front().getTerminator()->getOpOperands()) {
    auto it = extracted.ids.find(operand.get());
    if (it != extracted.ids.end()) operand.set(managed[it->second]);
  }
  generic->setAttr("farkfhe.model", builder.getStringAttr(model));
  generic->setAttr("farkfhe.seed_bootstraps",
                   builder.getI64IntegerAttr(result.seedCost.bootstrapCount));
  generic->setAttr("farkfhe.bootstraps",
                   builder.getI64IntegerAttr(result.cost.bootstrapCount));
  generic->setAttr("farkfhe.bootstrap_cost",
                   builder.getI64IntegerAttr(result.cost.bootstrapCost));
  generic->setAttr("farkfhe.seed_bootstrap_cost",
                   builder.getI64IntegerAttr(result.seedCost.bootstrapCost));
  generic->setAttr("farkfhe.cost_kind", builder.getStringAttr(costs.kind));
  generic->setAttr("farkfhe.cost_unit", builder.getStringAttr(costs.unit));
  if (!costs.json.empty())
    generic->setAttr("farkfhe.cost_model_json",
                     builder.getStringAttr(costs.json));
  generic->setAttr("farkfhe.evaluations",
                   builder.getI64IntegerAttr(result.stats.evaluations));
}
}  // namespace

struct LKBootstrapPlacement
    : impl::LKBootstrapPlacementBase<LKBootstrapPlacement> {
  using LKBootstrapPlacementBase::LKBootstrapPlacementBase;

  void runOnOperation() override {
    const std::size_t resolvedDomainNodes =
        domainNodes ? static_cast<std::size_t>(domainNodes)
                    : (model == "c2" ? 12 : 24);
    const std::size_t resolvedDomainWork =
        domainWork ? static_cast<std::size_t>(domainWork)
                   : (model == "c2" ? 100000 : 4096);
    if (domainSearch) {
      try {
        if (model == "c2")
          farkfhe::JointDomainOptions{resolvedDomainNodes, resolvedDomainWork,
                                      domainHalo}
              .validate();
        else
          farkfhe::LevelDomainOptions{resolvedDomainNodes, domainFreeSites,
                                      resolvedDomainWork}
              .validate();
      } catch (const std::exception& error) {
        getOperation().emitError(error.what());
        signalPassFailure();
        return;
      }
    }
    if (inputLevel < 0 ||
        (model != "c2" && (resetLevel < 0 || bootstrapInputMin < 0 ||
                           bootstrapInputMin > resetLevel))) {
      getOperation().emitError(
          "lk-bootstrap-placement requires input-level >= 0 "
          "and 0 <= bootstrap-input-min <= reset-level");
      signalPassFailure();
      return;
    }
    std::optional<CostConfiguration> costs;
    std::optional<lk::JointConfiguration> joint;
    try {
      if (model != "c2" && !jointConfig.empty())
        throw std::invalid_argument("joint-config requires model=c2");
      if (model == "c0") {
        if (!bootstrapCostModel.empty())
          throw std::invalid_argument("bootstrap-cost-model requires model=c1");
        costs.emplace(
            CostConfiguration{farkfhe::BootstrapCostModel({{resetLevel, 1}}),
                              "count", "bootstrap", ""});
      } else if (model == "c1") {
        if (bootstrapCostModel.empty())
          throw std::invalid_argument("model=c1 requires bootstrap-cost-model");
        costs.emplace(readCosts(bootstrapCostModel, resetLevel));
      } else if (model == "c2") {
        if (jointConfig.empty() || !bootstrapCostModel.empty())
          throw std::invalid_argument(
              "model=c2 requires joint-config and no bootstrap-cost-model");
        joint.emplace(readJointConfiguration(jointConfig));
        if (!joint->parameters.valid({inputLevel, inputScale}))
          throw std::invalid_argument(
              "C2 requires valid fresh input-level/input-scale");
      } else {
        throw std::invalid_argument("model must be c0, c1 or c2");
      }
    } catch (const std::exception& error) {
      getOperation().emitError("lk-bootstrap-placement invalid configuration: ")
          << error.what();
      signalPassFailure();
      return;
    }
    bool ckks = false;
    getOperation()->walk([&](Operation* op) {
      ckks |= op->hasAttr("scheme.ckks") || op->hasAttr("ckks.schemeParam");
    });
    if (ckks) {
      getOperation().emitWarning(
          "lk-bootstrap-placement skipped: configured CKKS backend emission is "
          "not supported");
      return;
    }
    std::vector<lk::JointPlan> jointPlans;
    getOperation()->walk([&](secret::GenericOp generic) {
      ExtractedGraph extracted;
      std::string reason = extract(generic, inputLevel, extracted);
      if (!reason.empty()) {
        generic.emitWarning("lk-bootstrap-placement skipped: ") << reason;
        return;
      }
      if (extracted.specs.empty()) return;
      try {
        if (joint) {
          auto plan = lk::planJointPlacement(
              generic, extracted.values, extracted.specs, *joint, inputScale,
              maxEvaluations, maxSchedulerWork, ejectionChains, domainSearch,
              {resolvedDomainNodes, resolvedDomainWork, domainHalo});
          if (plan) jointPlans.push_back(std::move(*plan));
          return;
        }
        farkfhe::PlacementGraph graph(std::move(extracted.specs));
        farkfhe::LevelParameters parameters{resetLevel, bootstrapInputMin, 0};
        farkfhe::OptimizerOptions options;
        options.maxEvaluations = maxEvaluations;
        options.enableEjectionChains = ejectionChains;
        options.enableDomainSearch = domainSearch;
        options.domain = {resolvedDomainNodes, domainFreeSites,
                          resolvedDomainWork};
        options.enableSplits = model == "c1";
        auto result = farkfhe::WeightedPlacementOptimizer::optimize(
            graph, parameters, costs->objective, options);
        // Always perform a fresh, whole-graph check before editing IR.
        auto checked = farkfhe::LevelEvaluator::evaluateTargets(
            graph, parameters, result.targets.levels);
        if (!checked.evaluation.feasible) {
          generic.emitWarning(
              "lk-bootstrap-placement skipped: no feasible placement");
          return;
        }
        result.verified = std::move(checked);
        if (costs->objective.evaluate(result.targets.levels) != result.cost)
          throw std::logic_error(
              "verified target costs disagree with optimizer");
        emitPlacement(generic, extracted, graph, result, resetLevel, model,
                      *costs);
        OpBuilder builder(generic.getContext());
        if (domainSearch) {
          generic->setAttr("farkfhe.domain_calls",
                           builder.getI64IntegerAttr(result.stats.domainCalls));
          generic->setAttr("farkfhe.domain_work",
                           builder.getI64IntegerAttr(result.stats.domainWork));
          generic->setAttr(
              "farkfhe.domain_completed",
              builder.getI64IntegerAttr(result.stats.domainCompleted));
        }
        generic->setAttr("farkfhe.input_level",
                         builder.getI32IntegerAttr(inputLevel));
        generic->setAttr("farkfhe.reset_level",
                         builder.getI32IntegerAttr(resetLevel));
        generic->setAttr("farkfhe.bootstrap_input_min",
                         builder.getI32IntegerAttr(bootstrapInputMin));
        generic->setAttr(
            "farkfhe.search_status",
            builder.getStringAttr(
                result.status == farkfhe::OptimizationStatus::BudgetExhausted
                    ? "budget_exhausted"
                    : "completed"));
      } catch (const std::exception& error) {
        generic.emitWarning("lk-bootstrap-placement skipped: ") << error.what();
      }
    });
    // Plan every generic before attaching source management annotations.
    int64_t adjustScaleId = 0;
    for (auto& plan : jointPlans)
      lk::emitJointPlacement(plan, *joint, adjustScaleId);
  }
};
}  // namespace mlir::heir
