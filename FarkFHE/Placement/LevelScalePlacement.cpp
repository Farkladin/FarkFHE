#include "LevelScalePlacement.h"

#include <algorithm>
#include <functional>
#include <cstdlib>
#include <istream>
#include <limits>
#include <map>
#include <set>
#include <stdexcept>
#include <tuple>

namespace farkfhe {

void LevelScaleParameters::validate() const {
  if (levelMax < 1 || scaleMin < 1 || scaleMax < scaleMin || rescaleBits < 1 ||
      bootstrapScale < scaleMin || bootstrapScale > scaleMax || bootstrapInputMin < 1 ||
      bootstrapInputMin > levelMax || sinkLevelMin < 1 || sinkLevelMin > levelMax ||
      sinkScaleMin < scaleMin || sinkScaleMax > scaleMax || sinkScaleMax < sinkScaleMin ||
      capacityMargin < 0 || bootstrapScaleMax < 0 ||
      (bootstrapScaleMax > 0 && bootstrapScaleMax < scaleMin))
    throw std::invalid_argument("invalid C2 level/scale parameters");
}

bool LevelScaleParameters::valid(CiphertextState state) const {
  return state.level >= 1 && state.level <= levelMax && state.scale >= scaleMin &&
         state.scale <= scaleMax &&
         state.scale <= Level(rescaleBits) * (state.level + 1) - capacityMargin;
}

namespace {
PlacementGraph topologyFor(const std::vector<LevelScaleNode> &nodes) {
  std::vector<NodeSpec> specs;
  for (const auto &node : nodes) {
    if (node.operation != ScaleOperation::Source && node.operation != ScaleOperation::Identity &&
        node.operation != ScaleOperation::Add && node.operation != ScaleOperation::Multiply &&
        node.operation != ScaleOperation::MultiplyPlain)
      throw std::invalid_argument("unknown C2 operation");
    const std::size_t arity = node.operation == ScaleOperation::Source ? 0
                              : (node.operation == ScaleOperation::Identity ||
                                 node.operation == ScaleOperation::MultiplyPlain)
                                  ? 1
                                  : 2;
    if (node.operands.size() != arity || (arity == 0) != node.fresh.has_value())
      throw std::invalid_argument("C2 operation arity/source mismatch");
    if (node.plainScale < 0 ||
        (node.operation != ScaleOperation::MultiplyPlain && node.plainScale != 0))
      throw std::invalid_argument("invalid C2 plaintext scale");
    if (node.fresh &&
        (node.fresh->level < 1 || node.fresh->level > std::numeric_limits<std::int32_t>::max()))
      throw std::invalid_argument("invalid C2 source level");
    specs.push_back({node.operands, 0, node.bootstrapEligible,
                     node.fresh
                         ? std::optional<std::int32_t>(static_cast<std::int32_t>(node.fresh->level))
                         : std::nullopt});
  }
  return PlacementGraph(std::move(specs));
}

// Apply edge management in execution order: rescale, modulus switch, upscale.
// Every intermediate state must satisfy the capacity constraints.
std::optional<CiphertextState> edgeTransition(CiphertextState before, EdgeManagement action,
                                              const LevelScaleParameters &p) {
  if (!p.valid(before) || action.rescales < 0 || action.rescales >= p.levelMax ||
      action.modswitch < 0 || action.modswitch >= p.levelMax || action.upscale < 0 ||
      action.upscale > p.scaleMax - p.scaleMin)
    return std::nullopt;
  CiphertextState rescaled{before.level - action.rescales,
                           before.scale - Level(p.rescaleBits) * action.rescales};
  if (!p.valid(rescaled))
    return std::nullopt;
  CiphertextState reduced{rescaled.level - action.modswitch, rescaled.scale};
  if (!p.valid(reduced))
    return std::nullopt;
  CiphertextState result{reduced.level, reduced.scale + action.upscale};
  return p.valid(result) ? std::optional(result) : std::nullopt;
}

// Evaluate the operation before applying management at its output vertex.
// Binary operations require aligned levels, and addition also requires equal scales.
std::optional<CiphertextState> rawState(const LevelScaleNode &node,
                                        const std::vector<CiphertextState> &operands,
                                        const LevelScaleParameters &p) {
  if (node.operation == ScaleOperation::Source)
    return p.valid(*node.fresh) ? node.fresh : std::nullopt;
  for (auto state : operands)
    if (!p.valid(state))
      return std::nullopt;
  if (operands.size() == 2 && operands[0].level != operands[1].level)
    return std::nullopt;
  auto result = operands.front();
  if (node.operation == ScaleOperation::Add && operands[0].scale != operands[1].scale)
    return std::nullopt;
  if (node.operation == ScaleOperation::Multiply)
    result.scale += operands[1].scale;
  if (node.operation == ScaleOperation::MultiplyPlain)
    result.scale += node.plainScale;
  return p.valid(result) ? std::optional(result) : std::nullopt;
}

std::optional<CiphertextState> vertexTransition(CiphertextState raw, VertexManagement action,
                                                const LevelScaleNode &node,
                                                const LevelScaleInstance &instance, bool sink) {
  const auto &p = instance.parameters;
  if (!p.valid(raw) || action.rescales < 0 || action.rescales >= p.levelMax || action.upscale < 0 ||
      action.upscale > p.scaleMax - p.scaleMin)
    return std::nullopt;
  CiphertextState result;
  if (action.target >= 0) {
    if (!node.bootstrapEligible || action.rescales != 0 || action.upscale != 0 ||
        raw.level < p.bootstrapInputMin || raw.scale > Level(p.rescaleBits) * raw.level ||
        (p.bootstrapScaleMax > 0 && raw.scale > p.bootstrapScaleMax))
      return std::nullopt;
    result = {action.target, p.bootstrapScale};
  } else {
    auto rescaled = edgeTransition(raw, {action.rescales, 0, action.upscale}, p);
    if (!rescaled)
      return std::nullopt;
    result = *rescaled;
  }
  if (!p.valid(result) ||
      (sink && (result.level < p.sinkLevelMin || result.scale < p.sinkScaleMin ||
                result.scale > p.sinkScaleMax)))
    return std::nullopt;
  return result;
}
} // namespace

LevelScaleInstance::LevelScaleInstance(LevelScaleParameters p, BootstrapCostModel costs, Cost price,
                                       std::vector<LevelScaleNode> specifications)
    : parameters(p), bootstrapCosts(std::move(costs)), rescaleCost(price),
      nodes(std::move(specifications)), topology(topologyFor(nodes)), incoming(nodes.size()),
      outgoing(nodes.size()) {
  parameters.validate();
  bootstrapCosts.validateSize(nodes.size());
  if (price < 0 || price > maxExactCost)
    throw std::invalid_argument("invalid C2 rescale price");
  Cost maximumBootstrap = 0;
  for (auto target : bootstrapCosts.targets()) {
    if (!p.valid({target.level, p.bootstrapScale}))
      throw std::invalid_argument("C2 target violates capacity");
    maximumBootstrap = std::max(maximumBootstrap, target.cost);
  }
  for (NodeId id = 0; id < nodes.size(); ++id) {
    const auto &node = nodes[id];
    if (node.fresh && !p.valid(*node.fresh))
      throw std::invalid_argument("invalid C2 fresh state");
    if (node.plainScale > p.scaleMax)
      throw std::invalid_argument("C2 plaintext scale exceeds scale range");
    for (std::size_t operand = 0; operand < node.operands.size(); ++operand) {
      const auto producer = node.operands[operand];
      incoming[id].push_back(edges.size());
      outgoing[producer].push_back(edges.size());
      edges.push_back({producer, id, operand});
    }
  }
  const auto sites = static_cast<Cost>(nodes.size() + edges.size());
  const Cost bootUpper = maximumBootstrap * static_cast<Cost>(nodes.size());
  if (price != 0 && p.levelMax > 1 &&
      sites > (maxExactCost - bootUpper) / price / (p.levelMax - 1LL))
    throw std::invalid_argument("C2 objective exceeds exact double integer range");
}

LevelScaleEvaluation LevelScaleEvaluator::evaluate(const LevelScaleInstance &instance,
                                                   const LevelScaleSchedule &schedule) {
  const auto &p = instance.parameters;
  if (schedule.vertices.size() != instance.nodes.size() ||
      schedule.edges.size() != instance.edges.size())
    throw std::invalid_argument("C2 schedule dimensions do not match instance");
  LevelScaleEvaluation result;
  result.raw.resize(instance.nodes.size());
  result.output.resize(instance.nodes.size());
  result.edgeOutput.resize(instance.edges.size());
  for (auto action : schedule.vertices) {
    if (action.target < -1 || action.rescales < 0 || action.rescales >= p.levelMax ||
        action.upscale < 0 || action.upscale > p.scaleMax - p.scaleMin)
      throw std::invalid_argument("invalid C2 vertex action range");
    result.cost.bootstrapCost += instance.bootstrapCosts.cost(action.target);
    result.cost.bootstrapCount += action.target >= 0;
    result.cost.rescaleCount += static_cast<std::size_t>(action.rescales);
  }
  for (auto action : schedule.edges) {
    if (action.rescales < 0 || action.rescales >= p.levelMax || action.modswitch < 0 ||
        action.modswitch >= p.levelMax || action.upscale < 0 ||
        action.upscale > p.scaleMax - p.scaleMin)
      throw std::invalid_argument("invalid C2 edge action range");
    result.cost.rescaleCount += static_cast<std::size_t>(action.rescales);
  }
  result.cost.rescaleCost = static_cast<Cost>(result.cost.rescaleCount) * instance.rescaleCost;
  // A node can be evaluated only after all of its incoming uses are evaluated.
  for (NodeId id : instance.topology.topologicalOrder()) {
    std::vector<CiphertextState> operands;
    bool valid = true;
    for (auto edge : instance.incoming[id]) {
      const auto producer = instance.edges[edge].producer;
      if (!result.output[producer]) {
        valid = false;
        continue;
      }
      result.edgeOutput[edge] = edgeTransition(*result.output[producer], schedule.edges[edge], p);
      if (result.edgeOutput[edge])
        operands.push_back(*result.edgeOutput[edge]);
      else
        valid = false;
    }
    if (valid)
      result.raw[id] = rawState(instance.nodes[id], operands, p);
    if (result.raw[id])
      result.output[id] =
          vertexTransition(*result.raw[id], schedule.vertices[id], instance.nodes[id], instance,
                           instance.outgoing[id].empty());
    if (!result.output[id])
      result.violations.push_back("node " + std::to_string(id) +
                                  ": invalid dependency, alignment, capacity or management");
  }
  result.feasible = result.violations.empty();
  return result;
}

LevelScaleState::LevelScaleState(const LevelScaleInstance &instance, LevelScaleSchedule schedule)
    : instance_(instance), schedule_(std::move(schedule)),
      evaluation_(LevelScaleEvaluator::evaluate(instance_, schedule_)) {
  if (!evaluation_.feasible)
    throw std::invalid_argument("resident C2 seed is infeasible");
}

const LevelScaleUpdate &LevelScaleState::apply(const LevelScaleDelta &delta) {
  if (pending_)
    throw std::logic_error("C2 trial already pending");
  const auto &p = instance_.parameters;
  std::set<NodeId> vertices;
  std::set<std::size_t> edges;
  // Validate the complete request before modifying any resident data.
  for (const auto &[id, action] : delta.vertices) {
    if (id >= schedule_.vertices.size() || !vertices.insert(id).second || action.target < -1 ||
        action.rescales < 0 || action.rescales >= p.levelMax || action.upscale < 0 ||
        action.upscale > p.scaleMax - p.scaleMin)
      throw std::invalid_argument("invalid/duplicate C2 vertex delta");
    (void)instance_.bootstrapCosts.cost(action.target);
  }
  for (const auto &[id, action] : delta.edges) {
    if (id >= schedule_.edges.size() || !edges.insert(id).second || action.rescales < 0 ||
        action.rescales >= p.levelMax || action.modswitch < 0 || action.modswitch >= p.levelMax ||
        action.upscale < 0 || action.upscale > p.scaleMax - p.scaleMin)
      throw std::invalid_argument("invalid/duplicate C2 edge delta");
  }
  pending_ = true;
  beforeCost_ = evaluation_.cost;
  update_ = {};
  std::set<std::pair<std::size_t, NodeId>> queue;
  auto enqueue = [&](NodeId id) { queue.emplace(instance_.topology.topologicalIndex(id), id); };
  for (const auto &[id, action] : delta.vertices) {
    const auto old = schedule_.vertices[id];
    if (old == action)
      continue;
    undoActions_.vertices.emplace_back(id, old);
    evaluation_.cost.bootstrapCost -= instance_.bootstrapCosts.cost(old.target);
    evaluation_.cost.bootstrapCost += instance_.bootstrapCosts.cost(action.target);
    evaluation_.cost.bootstrapCount -= old.target >= 0;
    evaluation_.cost.bootstrapCount += action.target >= 0;
    evaluation_.cost.rescaleCount -= static_cast<std::size_t>(old.rescales);
    evaluation_.cost.rescaleCount += static_cast<std::size_t>(action.rescales);
    schedule_.vertices[id] = action;
    enqueue(id);
  }
  for (const auto &[id, action] : delta.edges) {
    const auto old = schedule_.edges[id];
    if (old == action)
      continue;
    undoActions_.edges.emplace_back(id, old);
    evaluation_.cost.rescaleCount -= static_cast<std::size_t>(old.rescales);
    evaluation_.cost.rescaleCount += static_cast<std::size_t>(action.rescales);
    schedule_.edges[id] = action;
    enqueue(instance_.edges[id].consumer);
  }
  evaluation_.cost.rescaleCost =
      static_cast<Cost>(evaluation_.cost.rescaleCount) * instance_.rescaleCost;
  while (!queue.empty()) {
    const auto id = queue.begin()->second;
    queue.erase(queue.begin());
    const auto oldOutput = evaluation_.output[id];
    undoNodes_.push_back({id, evaluation_.raw[id], oldOutput});
    update_.nodes.push_back(id);
    std::vector<CiphertextState> operands;
    bool valid = true;
    for (const auto edge : instance_.incoming[id]) {
      undoEdges_.emplace_back(edge, evaluation_.edgeOutput[edge]);
      update_.edges.push_back(edge);
      const auto producer = instance_.edges[edge].producer;
      evaluation_.edgeOutput[edge] =
          evaluation_.output[producer]
              ? edgeTransition(*evaluation_.output[producer], schedule_.edges[edge], p)
              : std::nullopt;
      if (evaluation_.edgeOutput[edge])
        operands.push_back(*evaluation_.edgeOutput[edge]);
      else
        valid = false;
    }
    evaluation_.raw[id] = valid ? rawState(instance_.nodes[id], operands, p) : std::nullopt;
    evaluation_.output[id] =
        evaluation_.raw[id]
            ? vertexTransition(*evaluation_.raw[id], schedule_.vertices[id], instance_.nodes[id],
                               instance_, instance_.outgoing[id].empty())
            : std::nullopt;
    if (!evaluation_.output[id]) {
      // One witness suffices to reject this transaction; do not walk the rest
      // of a potentially enormous invalid suffix merely to count violations.
      evaluation_.feasible = false;
      evaluation_.violations.push_back("node " + std::to_string(id) + ": invalid C2 trial");
      break;
    }
    if (evaluation_.output[id] != oldOutput)
      for (const auto edge : instance_.outgoing[id])
        enqueue(instance_.edges[edge].consumer);
  }
  update_.feasible = evaluation_.feasible;
  return update_;
}

void LevelScaleState::commit() {
  if (!pending_ || !evaluation_.feasible)
    throw std::logic_error("cannot commit invalid/missing C2 trial");
  undoActions_.vertices.clear();
  undoActions_.edges.clear();
  undoNodes_.clear();
  undoEdges_.clear();
  update_ = {};
  pending_ = false;
}

void LevelScaleState::rollback() {
  if (!pending_)
    throw std::logic_error("no C2 trial to roll back");
  for (const auto &[id, action] : undoActions_.vertices)
    schedule_.vertices[id] = action;
  for (const auto &[id, action] : undoActions_.edges)
    schedule_.edges[id] = action;
  for (const auto &old : undoNodes_) {
    evaluation_.raw[old.id] = old.raw;
    evaluation_.output[old.id] = old.output;
  }
  for (const auto &[id, value] : undoEdges_)
    evaluation_.edgeOutput[id] = value;
  evaluation_.cost = beforeCost_;
  evaluation_.feasible = true;
  evaluation_.violations.clear();
  undoActions_.vertices.clear();
  undoActions_.edges.clear();
  undoNodes_.clear();
  undoEdges_.clear();
  update_ = {};
  pending_ = false;
}

bool LevelScaleState::verifyFull() const {
  if (pending_)
    throw std::logic_error("full audit requires a committed C2 incumbent");
  const auto full = LevelScaleEvaluator::evaluate(instance_, schedule_);
  return full.feasible && full.cost == evaluation_.cost && full.raw == evaluation_.raw &&
         full.output == evaluation_.output && full.edgeOutput == evaluation_.edgeOutput;
}

namespace {
struct Budget {
  std::size_t limit, used = 0;
  bool exhausted = false;
  bool tick() {
    if (used == limit) {
      exhausted = true;
      return false;
    }
    ++used;
    return true;
  }
};
struct EdgeChoice {
  CiphertextState state;
  EdgeManagement action;
};
struct Alternative {
  CiphertextState output;
  VertexManagement vertex;
  std::vector<EdgeManagement> edges;
  Cost cost;
};

std::vector<EdgeChoice> edgeChoices(CiphertextState before, const LevelScaleInstance &instance,
                                    Budget &budget, bool waterline) {
  std::vector<EdgeChoice> choices;
  const auto &p = instance.parameters;
  for (Level level = before.level; level >= 1; --level) {
    if (!budget.tick())
      return choices;
    const Level upper =
        std::min<Level>(p.scaleMax, Level(p.rescaleBits) * (level + 1) - p.capacityMargin);
    for (Level scale = p.scaleMin; scale <= upper; ++scale) {
      if (!budget.tick())
        return choices;
      const auto r = std::max<Level>(0, (before.scale - scale + p.rescaleBits - 1) / p.rescaleBits);
      if (r > before.level - level || before.scale - Level(p.rescaleBits) * r < p.scaleMin)
        continue;
      EdgeManagement action{
          static_cast<std::int32_t>(r), static_cast<std::int32_t>(before.level - r - level),
          static_cast<std::int32_t>(scale - before.scale + Level(p.rescaleBits) * r)};
      choices.push_back({{level, scale}, action});
    }
  }
  std::stable_sort(choices.begin(), choices.end(), [&](const auto &a, const auto &b) {
    auto score = [&](const auto &x) {
      return std::tuple(waterline ? std::abs(x.state.scale - p.bootstrapScale)
                                  : Level(x.action.rescales),
                        -x.state.level, x.action.upscale, x.state.scale);
    };
    return score(a) < score(b);
  });
  return choices;
}

std::vector<Alternative> alternatives(const LevelScaleInstance &instance, NodeId id,
                                      const std::vector<std::optional<CiphertextState>> &outputs,
                                      Budget &budget, bool waterline,
                                      const std::optional<std::vector<std::int32_t>> &fixed,
                                      bool eager) {
  const auto &p = instance.parameters;
  const auto &node = instance.nodes[id];
  std::vector<std::vector<EdgeChoice>> inputs;
  for (auto edge : instance.incoming[id]) {
    const auto producer = instance.edges[edge].producer;
    if (!outputs[producer])
      return {};
    inputs.push_back(edgeChoices(*outputs[producer], instance, budget, waterline));
    if (budget.exhausted)
      return {};
  }
  std::map<CiphertextState, Alternative> best;
  auto process = [&](const std::vector<EdgeChoice> &selected) {
    if (!budget.tick())
      return;
    std::vector<CiphertextState> states;
    Cost edgeCost = 0;
    std::vector<EdgeManagement> edgeActions;
    for (const auto &edge : selected) {
      states.push_back(edge.state);
      edgeActions.push_back(edge.action);
      edgeCost += instance.rescaleCost * edge.action.rescales;
    }
    const auto raw = rawState(node, states, p);
    if (!raw)
      return;
    auto record = [&](VertexManagement action) {
      if (!budget.tick())
        return;
      auto out = vertexTransition(*raw, action, node, instance, instance.outgoing[id].empty());
      if (!out)
        return;
      const Cost cost = edgeCost + instance.bootstrapCosts.cost(action.target) +
                        instance.rescaleCost * action.rescales;
      Alternative next{*out, action, edgeActions, cost};
      const auto previous = best.find(*out);
      if (previous == best.end() || cost < previous->second.cost)
        best.insert_or_assign(*out, std::move(next));
    };
    const auto required = fixed ? (*fixed)[id] : -1;
    if ((!fixed || required >= 0) && node.bootstrapEligible) {
      for (auto target : instance.bootstrapCosts.targets()) {
        if (!fixed || required == target.level)
          record({target.level, 0, 0});
        if (budget.exhausted)
          return;
      }
    }
    if (!fixed || required == -1) {
      for (std::int32_t r = 0; r < raw->level; ++r) {
        const auto scale = raw->scale - Level(p.rescaleBits) * r;
        if (scale < p.scaleMin)
          break;
        const auto upper = std::min<Level>(p.scaleMax, Level(p.rescaleBits) * (raw->level - r + 1) -
                                                           p.capacityMargin);
        for (Level outScale = scale; outScale <= upper; ++outScale) {
          record({-1, r, static_cast<std::int32_t>(outScale - scale)});
          if (budget.exhausted)
            return;
        }
      }
    }
  };
  if (inputs.empty())
    process({});
  else if (inputs.size() == 1) {
    for (const auto &a : inputs[0]) {
      process({a});
      if (budget.exhausted)
        break;
    }
  } else {
    for (const auto &a : inputs[0]) {
      for (const auto &b : inputs[1]) {
        process({a, b});
        if (budget.exhausted)
          break;
      }
      if (budget.exhausted)
        break;
    }
  }
  std::vector<Alternative> result;
  for (auto &[state, choice] : best)
    result.push_back(std::move(choice));
  std::stable_sort(result.begin(), result.end(), [&](const auto &a, const auto &b) {
    auto score = [&](const auto &x) {
      return std::tuple(eager && x.vertex.target >= 0 ? 0
                        : eager                       ? 1
                                                      : 0,
                        waterline ? std::abs(x.output.scale - p.bootstrapScale) : x.cost,
                        -x.output.level, x.cost, x.output.scale);
    };
    return score(a) < score(b);
  });
  return result;
}

std::optional<LevelScaleSchedule>
greedy(const LevelScaleInstance &instance, std::size_t maxWork, bool waterline,
       std::optional<std::vector<std::int32_t>> fixed = std::nullopt) {
  Budget budget{maxWork};
  LevelScaleSchedule schedule{std::vector<VertexManagement>(instance.nodes.size()),
                              std::vector<EdgeManagement>(instance.edges.size())};
  std::vector<std::optional<CiphertextState>> outputs(instance.nodes.size());
  for (NodeId id : instance.topology.topologicalOrder()) {
    auto choices = alternatives(instance, id, outputs, budget, waterline, fixed, !fixed);
    if (budget.exhausted || choices.empty())
      return std::nullopt;
    const auto &chosen = choices.front();
    schedule.vertices[id] = chosen.vertex;
    outputs[id] = chosen.output;
    for (std::size_t i = 0; i < chosen.edges.size(); ++i)
      schedule.edges[instance.incoming[id][i]] = chosen.edges[i];
  }
  if (!LevelScaleEvaluator::evaluate(instance, schedule).feasible)
    throw std::logic_error("C2 builder emitted an invalid schedule");
  return schedule;
}

std::vector<std::int32_t> targetsOf(const LevelScaleSchedule &schedule) {
  std::vector<std::int32_t> result;
  for (auto action : schedule.vertices)
    result.push_back(action.target);
  return result;
}
std::vector<std::int32_t> signature(const LevelScaleSchedule &schedule) {
  std::vector<std::int32_t> key;
  for (auto action : schedule.vertices)
    key.insert(key.end(), {action.target, action.rescales, action.upscale});
  for (auto action : schedule.edges)
    key.insert(key.end(), {action.rescales, action.modswitch, action.upscale});
  return key;
}
} // namespace

void JointDomainOptions::validate() const {
  if (maxNodes < 1 || maxNodes > 128 || maxWork < 1 || maxHaloNodes < maxNodes ||
      maxHaloNodes > 1000000)
    throw std::invalid_argument("invalid joint domain limits");
}

std::optional<JointDomainReduction> reduceJointDomain(const LevelScaleInstance &instance,
                                                      const LevelScaleSchedule &seed,
                                                      const LevelScaleEvaluation &verified,
                                                      const std::vector<NodeId> &domain,
                                                      std::size_t maxHaloNodes) {
  if (!verified.feasible || verified.output.size() != instance.nodes.size() ||
      seed.vertices.size() != instance.nodes.size() || seed.edges.size() != instance.edges.size())
    throw std::invalid_argument("joint domain requires a matching feasible incumbent");
  std::set<NodeId> core;
  for (auto id : domain)
    if (id >= instance.nodes.size() || !core.insert(id).second)
      throw std::invalid_argument("invalid or duplicate joint domain node");
  std::set<NodeId> halo = core;
  std::vector<NodeId> queue(domain);
  for (std::size_t pos = 0; pos < queue.size(); ++pos) {
    if (halo.size() > maxHaloNodes)
      return std::nullopt;
    const auto id = queue[pos];
    if (!core.contains(id) && seed.vertices[id].target >= 0)
      continue;
    for (auto next : instance.topology.node(id).successors)
      if (halo.insert(next).second)
        queue.push_back(next);
  }
  if (halo.size() > maxHaloNodes)
    return std::nullopt;
  std::set<NodeId> proxies;
  for (auto id : halo)
    for (auto pred : instance.nodes[id].operands)
      if (!halo.contains(pred))
        proxies.insert(pred);
  std::vector<NodeId> originals(proxies.begin(), proxies.end());
  for (auto id : instance.topology.topologicalOrder())
    if (halo.contains(id))
      originals.push_back(id);
  std::map<NodeId, NodeId> ids;
  for (NodeId i = 0; i < originals.size(); ++i)
    ids.emplace(originals[i], i);
  std::vector<LevelScaleNode> nodes;
  std::vector<bool> isCore, sinks;
  LevelScaleSchedule localSeed;
  for (auto id : originals) {
    const bool proxy = proxies.contains(id);
    if (proxy)
      nodes.push_back({ScaleOperation::Source, {}, false, *verified.output[id]});
    else {
      auto node = instance.nodes[id];
      for (auto &pred : node.operands)
        pred = ids.at(pred);
      nodes.push_back(std::move(node));
    }
    isCore.push_back(!proxy && core.contains(id));
    sinks.push_back(!proxy && instance.outgoing[id].empty());
    localSeed.vertices.push_back(proxy ? VertexManagement{} : seed.vertices[id]);
  }
  // Cut fixed reset nodes are not actual program sinks. Real sink contracts
  // are carried separately; the local topology must not invent new ones.
  auto parameters = instance.parameters;
  parameters.sinkLevelMin = 1;
  parameters.sinkScaleMin = parameters.scaleMin;
  parameters.sinkScaleMax = parameters.scaleMax;
  LevelScaleInstance local(parameters, instance.bootstrapCosts, instance.rescaleCost,
                           std::move(nodes));
  std::vector<std::size_t> originalEdges;
  for (auto edge : local.edges) {
    auto original = instance.incoming[originals[edge.consumer]][edge.operand];
    originalEdges.push_back(original);
    localSeed.edges.push_back(seed.edges[original]);
  }
  return JointDomainReduction{
      std::move(local),  std::move(localSeed), std::move(originals), std::move(originalEdges),
      std::move(isCore), std::move(sinks),     halo.size()};
}

JointDomainResult optimizeJointDomain(const LevelScaleInstance &instance,
                                      const LevelScaleSchedule &seed,
                                      const LevelScaleEvaluation &verified,
                                      const std::vector<NodeId> &domain, std::size_t maxWork,
                                      std::size_t maxHaloNodes) {
  JointDomainResult result;
  result.before = result.after = verified.cost.total();
  auto reduced = reduceJointDomain(instance, seed, verified, domain, maxHaloNodes);
  if (!reduced) {
    result.haloLimit = true;
    return result;
  }
  auto &local = reduced->instance;
  result.reducedNodes = local.nodes.size();
  result.haloNodes = reduced->haloNodes;
  auto current = reduced->seed, best = current;
  const auto localSeed = LevelScaleEvaluator::evaluate(local, current);
  if (!localSeed.feasible)
    throw std::logic_error("joint reduction excluded its incumbent");
  Cost bestCost = localSeed.cost.total();
  Budget budget{maxWork};
  std::vector<std::optional<CiphertextState>> outputs(local.nodes.size());
  const auto &topo = local.topology.topologicalOrder();
  auto fixedCost = [&](NodeId id) {
    Cost cost = local.bootstrapCosts.cost(current.vertices[id].target) +
                local.rescaleCost * current.vertices[id].rescales;
    for (auto edge : local.incoming[id])
      cost += local.rescaleCost * current.edges[edge].rescales;
    return cost;
  };
  std::vector<Cost> suffix(topo.size() + 1, 0);
  for (std::size_t pos = topo.size(); pos-- > 0;)
    suffix[pos] = suffix[pos + 1] + (reduced->core[topo[pos]] ? 0 : fixedCost(topo[pos]));
  auto sinkValid = [&](NodeId id, CiphertextState state) {
    const auto &p = instance.parameters;
    return !reduced->globalSink[id] ||
           (state.level >= p.sinkLevelMin && state.scale >= p.sinkScaleMin &&
            state.scale <= p.sinkScaleMax);
  };
  auto fixedChoice = [&](NodeId id) -> std::optional<Alternative> {
    std::vector<CiphertextState> inputs;
    std::vector<EdgeManagement> edges;
    for (auto edge : local.incoming[id]) {
      const auto producer = local.edges[edge].producer;
      if (!outputs[producer])
        return std::nullopt;
      auto state = edgeTransition(*outputs[producer], current.edges[edge], local.parameters);
      if (!state)
        return std::nullopt;
      inputs.push_back(*state);
      edges.push_back(current.edges[edge]);
    }
    auto raw = rawState(local.nodes[id], inputs, local.parameters);
    if (!raw)
      return std::nullopt;
    auto out = vertexTransition(*raw, current.vertices[id], local.nodes[id], local, false);
    if (!out || !sinkValid(id, *out))
      return std::nullopt;
    return Alternative{*out, current.vertices[id], std::move(edges), fixedCost(id)};
  };
  std::function<void(std::size_t, Cost)> visit = [&](std::size_t pos, Cost cost) {
    // Nonnegative free costs plus all remaining fixed actions is admissible.
    if (cost + suffix[pos] >= bestCost)
      return;
    if (!budget.tick())
      return;
    if (pos == topo.size()) {
      bestCost = cost;
      best = current;
      return;
    }
    const auto id = topo[pos];
    std::vector<Alternative> choices;
    if (reduced->core[id])
      choices = alternatives(local, id, outputs, budget, false, std::nullopt, false);
    else if (auto choice = fixedChoice(id))
      choices.push_back(std::move(*choice));
    for (const auto &choice : choices) {
      if (budget.exhausted)
        break;
      if (!sinkValid(id, choice.output))
        continue;
      outputs[id] = choice.output;
      current.vertices[id] = choice.vertex;
      for (std::size_t i = 0; i < choice.edges.size(); ++i)
        current.edges[local.incoming[id][i]] = choice.edges[i];
      visit(pos + 1, cost + choice.cost);
    }
    outputs[id] = std::nullopt;
  };
  visit(0, 0);
  result.work = budget.used;
  result.completed = !budget.exhausted;
  if (bestCost < localSeed.cost.total()) {
    auto candidate = seed;
    for (NodeId i = 0; i < reduced->core.size(); ++i)
      if (reduced->core[i]) {
        candidate.vertices[reduced->originalNodes[i]] = best.vertices[i];
        for (auto edge : local.incoming[i])
          candidate.edges[reduced->originalEdges[edge]] = best.edges[edge];
      }
    const auto checked = LevelScaleEvaluator::evaluate(instance, candidate);
    result.after = result.before - localSeed.cost.total() + bestCost;
    if (!checked.feasible || checked.cost.total() != result.after)
      throw std::logic_error("joint domain solution failed full feasibility/objective validation");
    result.schedule = std::move(candidate);
  }
  return result;
}

JointSearchResult JointPlacementOptimizer::optimize(const LevelScaleInstance &instance,
                                                    JointSearchOptions options,
                                                    std::optional<LevelScaleSchedule> seed) {
  if (options.ejectionChains)
    options.chain.validate();
  if (options.domainSearch)
    options.domain.validate();
  const bool suppliedSeed = seed.has_value();
  if (seed && !LevelScaleEvaluator::evaluate(instance, *seed).feasible)
    throw std::invalid_argument("C2 caller seed must be feasible");
  if (!seed)
    seed = greedy(instance, options.maxSchedulerWork, true);
  if (!seed)
    seed = greedy(instance, options.maxSchedulerWork, false);
  if (!seed) {
    JointSearchResult missing;
    missing.status = "seed_not_found";
    return missing;
  }
  if (!suppliedSeed && (options.ejectionChains || options.domainSearch) &&
      options.maxEvaluations > 0) {
    auto best = LevelScaleEvaluator::evaluate(instance, *seed).cost;
    auto keep = [&](std::optional<LevelScaleSchedule> alternative) {
      if (!alternative)
        return;
      const auto checked = LevelScaleEvaluator::evaluate(instance, *alternative);
      if (checked.feasible &&
          std::tuple(checked.cost.total(), checked.cost.bootstrapCount, checked.cost.rescaleCount) <
              std::tuple(best.total(), best.bootstrapCount, best.rescaleCount)) {
        seed = std::move(alternative);
        best = checked.cost;
      }
    };
    for (auto target : instance.bootstrapCosts.targets()) {
      LevelScaleInstance uniform(instance.parameters, BootstrapCostModel({target}),
                                 instance.rescaleCost, instance.nodes);
      keep(greedy(uniform, options.maxSchedulerWork, true));
    }
    keep(greedy(instance, options.maxSchedulerWork, false,
                std::vector<std::int32_t>(instance.nodes.size(), -1)));
  }
  JointSearchResult result;
  result.status = "completed";
  result.schedule = *seed;
  result.verified = LevelScaleEvaluator::evaluate(instance, *seed);
  result.seedCost = result.verified->cost;
  std::set<std::vector<std::int32_t>> seen{signature(*seed)};
  bool exhausted = false;
  auto attempt = [&](const std::optional<LevelScaleSchedule> &candidate, bool charge = true) {
    if (charge) {
      if (result.evaluations == options.maxEvaluations) {
        exhausted = true;
        return false;
      }
      ++result.evaluations;
    }
    if (!candidate)
      return false;
    auto evaluated = LevelScaleEvaluator::evaluate(instance, *candidate);
    if (!evaluated.feasible)
      return false;
    const auto &old = result.verified->cost;
    const auto &next = evaluated.cost;
    const auto a = std::tuple(next.total(), next.bootstrapCount, next.rescaleCount);
    const auto b = std::tuple(old.total(), old.bootstrapCount, old.rescaleCount);
    const bool neutral = a == b && result.neutralMoves < options.maxNeutralMoves &&
                         !seen.contains(signature(*candidate));
    if (a < b || neutral) {
      result.schedule = *candidate;
      result.verified = std::move(evaluated);
      seen.insert(signature(*candidate));
      ++result.acceptedMoves;
      result.neutralMoves += neutral;
      return true;
    }
    return false;
  };
  auto rebuild = [&](const std::vector<std::int32_t> &targets) {
    if (result.evaluations == options.maxEvaluations) {
      exhausted = true;
      return false;
    }
    if (attempt(greedy(instance, options.maxSchedulerWork, false, targets)))
      return true;
    if (exhausted)
      return false;
    return attempt(greedy(instance, options.maxSchedulerWork, true, targets));
  };
  for (;;) {
    bool improved = false;
    const auto current = *result.schedule;
    const auto targets = targetsOf(current);
    if (options.domainSearch) {
      std::vector<NodeId> anchors;
      for (auto id : instance.topology.topologicalOrder()) {
        bool useful = current.vertices[id].target >= 0 || current.vertices[id].rescales > 0;
        for (auto edge : instance.incoming[id])
          useful |= current.edges[edge].rescales > 0;
        if (useful)
          anchors.push_back(id);
      }
      std::stable_sort(anchors.begin(), anchors.end(), [&](NodeId a, NodeId b) {
        auto score = [&](NodeId id) {
          return instance.bootstrapCosts.cost(current.vertices[id].target) +
                 instance.rescaleCost * current.vertices[id].rescales;
        };
        return score(a) > score(b);
      });
      std::set<std::vector<NodeId>> tried;
      for (auto anchor : anchors) {
        if (improved || exhausted)
          break;
        std::vector<NodeId> domain, pending{anchor};
        std::set<NodeId> visited{anchor};
        for (std::size_t pos = 0; pos < pending.size() && domain.size() < options.domain.maxNodes;
             ++pos) {
          auto id = pending[pos];
          domain.push_back(id);
          // Fresh sources are interfaces; do not walk through them to every
          // unrelated consumer. A source can itself be selected for rescaling.
          if (id != anchor && instance.nodes[id].operation == ScaleOperation::Source)
            continue;
          auto next = instance.topology.node(id).predecessors;
          const auto &successors = instance.topology.node(id).successors;
          next.insert(next.end(), successors.begin(), successors.end());
          std::stable_sort(next.begin(), next.end(), [&](NodeId a, NodeId b) {
            return instance.topology.topologicalIndex(a) < instance.topology.topologicalIndex(b);
          });
          for (auto candidate : next) {
            if (instance.nodes[candidate].operation == ScaleOperation::Source &&
                result.verified->output[candidate]->scale == instance.parameters.scaleMin &&
                current.vertices[candidate].rescales == 0)
              continue;
            if (visited.insert(candidate).second)
              pending.push_back(candidate);
          }
        }
        std::sort(domain.begin(), domain.end());
        if (!tried.insert(domain).second)
          continue;
        if (result.evaluations == options.maxEvaluations) {
          exhausted = true;
          break;
        }
        ++result.evaluations;
        ++result.domainCalls;
        auto local = optimizeJointDomain(instance, current, *result.verified, domain,
                                         options.domain.maxWork, options.domain.maxHaloNodes);
        result.domainWork += local.work;
        result.domainCompleted += local.completed;
        result.domainHaloLimits += local.haloLimit;
        result.domainMaxReducedNodes = std::max(result.domainMaxReducedNodes, local.reducedNodes);
        result.domainMaxHaloNodes = std::max(result.domainMaxHaloNodes, local.haloNodes);
        if (local.schedule && attempt(local.schedule, false)) {
          ++result.domainImprovements;
          improved = true;
        }
      }
    }
    if (!improved && options.rescaleMoves) {
      improved = rebuild(targets);
      for (NodeId id : instance.topology.topologicalOrder()) {
        if (improved || exhausted)
          break;
        if (current.vertices[id].target >= 0)
          continue;
        if (current.vertices[id].rescales > 0) {
          auto candidate = current;
          --candidate.vertices[id].rescales;
          improved = attempt(candidate);
          if (!improved && !exhausted &&
              current.vertices[id].upscale >= instance.parameters.rescaleBits) {
            candidate = current;
            --candidate.vertices[id].rescales;
            candidate.vertices[id].upscale -= instance.parameters.rescaleBits;
            improved = attempt(candidate);
            // Preserve each use's level when the downstream join needs it.
            if (!improved && !exhausted && !instance.outgoing[id].empty()) {
              bool possible = true;
              for (auto edge : instance.outgoing[id]) {
                if (candidate.edges[edge].modswitch >= instance.parameters.levelMax - 1) {
                  possible = false;
                  break;
                }
                ++candidate.edges[edge].modswitch;
              }
              if (possible)
                improved = attempt(candidate);
            }
          }
        }
        // Consolidate one rescale from each add/identity input after the op.
        const auto op = instance.nodes[id].operation;
        if (!improved && (op == ScaleOperation::Add || op == ScaleOperation::Identity) &&
            current.vertices[id].rescales < instance.parameters.levelMax - 1) {
          auto candidate = current;
          bool possible = true;
          std::set<NodeId> removedProducers;
          for (auto edge : instance.incoming[id]) {
            if (candidate.edges[edge].rescales > 0)
              --candidate.edges[edge].rescales;
            else {
              const auto pred = instance.edges[edge].producer;
              if (instance.outgoing[pred].size() != 1 || current.vertices[pred].target >= 0 ||
                  current.vertices[pred].rescales == 0 || !removedProducers.insert(pred).second) {
                possible = false;
                break;
              }
              --candidate.vertices[pred].rescales;
            }
          }
          if (possible) {
            ++candidate.vertices[id].rescales;
            improved = attempt(candidate);
          }
        }
        // Hoist matching use-edge rescales to a shared producer.
        if (!improved && !instance.outgoing[id].empty() &&
            current.vertices[id].rescales < instance.parameters.levelMax - 1) {
          auto candidate = current;
          bool possible = true;
          for (auto edge : instance.outgoing[id]) {
            if (candidate.edges[edge].rescales == 0) {
              possible = false;
              break;
            }
            --candidate.edges[edge].rescales;
          }
          if (possible) {
            ++candidate.vertices[id].rescales;
            improved = attempt(candidate);
          }
        }
      }
      for (std::size_t edge = 0; edge < instance.edges.size() && !improved && !exhausted; ++edge) {
        if (current.edges[edge].rescales == 0)
          continue;
        auto candidate = current;
        --candidate.edges[edge].rescales;
        improved = attempt(candidate);
        if (!improved && !exhausted &&
            current.edges[edge].upscale >= instance.parameters.rescaleBits &&
            current.edges[edge].modswitch < instance.parameters.levelMax - 1) {
          candidate = current;
          --candidate.edges[edge].rescales;
          ++candidate.edges[edge].modswitch;
          candidate.edges[edge].upscale -= instance.parameters.rescaleBits;
          improved = attempt(candidate);
        }
      }
    }
    if (!improved && !exhausted && options.bootstrapMoves) {
      std::vector<NodeId> active, sites;
      for (NodeId id : instance.topology.topologicalOrder()) {
        if (instance.nodes[id].bootstrapEligible)
          sites.push_back(id);
        if (targets[id] >= 0)
          active.push_back(id);
      }
      for (auto id : active) {
        if (improved || exhausted)
          break;
        auto changed = targets;
        changed[id] = -1;
        improved = rebuild(changed);
        for (auto target : instance.bootstrapCosts.targets()) {
          if (improved || exhausted)
            break;
          if (target.level == targets[id])
            continue;
          changed = targets;
          changed[id] = target.level;
          improved = rebuild(changed);
        }
      }
      // Single shifts/additions permit an extra cheap reset to save rescales.
      for (auto site : sites) {
        if (improved || exhausted)
          break;
        if (targets[site] >= 0)
          continue;
        for (auto target : instance.bootstrapCosts.targets()) {
          auto changed = targets;
          changed[site] = target.level;
          improved = rebuild(changed);
          if (improved || exhausted)
            break;
          for (auto removed : active) {
            changed = targets;
            changed[removed] = -1;
            changed[site] = target.level;
            improved = rebuild(changed);
            if (improved || exhausted)
              break;
          }
          if (improved || exhausted)
            break;
        }
      }
      for (std::size_t i = 0; i < active.size() && !improved && !exhausted; ++i)
        for (std::size_t j = i + 1; j < active.size() && !improved && !exhausted; ++j)
          for (auto site : sites) {
            if (targets[site] >= 0 && site != active[i] && site != active[j])
              continue;
            for (auto target : instance.bootstrapCosts.targets()) {
              auto changed = targets;
              changed[active[i]] = changed[active[j]] = -1;
              changed[site] = target.level;
              improved = rebuild(changed);
              if (improved || exhausted)
                break;
            }
            if (improved || exhausted)
              break;
          }
      // Weighted (1,2) split, including retargeting the removed site itself.
      for (auto removed : active) {
        if (improved || exhausted)
          break;
        for (std::size_t i = 0; i < sites.size() && !improved && !exhausted; ++i) {
          if (targets[sites[i]] >= 0 && sites[i] != removed)
            continue;
          for (std::size_t j = i + 1; j < sites.size() && !improved && !exhausted; ++j) {
            if (targets[sites[j]] >= 0 && sites[j] != removed)
              continue;
            for (auto a : instance.bootstrapCosts.targets()) {
              for (auto b : instance.bootstrapCosts.targets()) {
                auto changed = targets;
                changed[removed] = -1;
                changed[sites[i]] = a.level;
                changed[sites[j]] = b.level;
                improved = rebuild(changed);
                if (improved || exhausted)
                  break;
              }
              if (improved || exhausted)
                break;
            }
          }
        }
      }
    }
    if (!improved && !exhausted && options.ejectionChains) {
      const auto rootCost = result.verified->cost;
      const ChainEvaluation initial{true, rootCost.total(), rootCost.bootstrapCount, 0, 0, {},
                                    false};
      const auto evaluatePattern = [&](const std::vector<std::int32_t> &proposed) {
        // One deterministic repair per evaluated pattern; failure is unknown.
        const auto repaired = greedy(instance, options.maxSchedulerWork, false, proposed);
        const auto bootstrap = instance.bootstrapCosts.evaluate(proposed);
        if (repaired) {
          const auto checked = LevelScaleEvaluator::evaluate(instance, *repaired);
          return ChainEvaluation{true, checked.cost.total(), checked.cost.bootstrapCount, 0, 0, {},
                                 false};
        }
        auto probe = current;
        for (NodeId id = 0; id < proposed.size(); ++id) {
          probe.vertices[id].target = proposed[id];
          if (proposed[id] >= 0)
            probe.vertices[id].rescales = probe.vertices[id].upscale = 0;
        }
        const auto diagnostic = LevelScaleEvaluator::evaluate(instance, probe);
        std::vector<NodeId> witness;
        for (auto id : instance.topology.topologicalOrder()) {
          if (diagnostic.output[id])
            continue;
          for (;;) {
            witness.push_back(id);
            if (instance.topology.node(id).predecessors.empty() ||
                (witness.size() > 1 && proposed[id] >= 0))
              break;
            id = instance.topology.node(id).predecessors.front();
          }
          std::reverse(witness.begin(), witness.end());
          break;
        }
        return ChainEvaluation{false,
                               bootstrap.bootstrapCost,
                               bootstrap.bootstrapCount,
                               diagnostic.violations.size(),
                               0,
                               std::move(witness),
                               false};
      };
      auto chain = searchEjectionChain(instance.topology, instance.bootstrapCosts, targets, initial,
                                       options.chain, options.maxEvaluations - result.evaluations,
                                       evaluatePattern);
      result.evaluations += chain.stats.evaluations;
      result.chain.accumulate(chain.stats);
      if (!chain.targets && !chain.stats.evaluationBudgetExhausted) {
        chain = searchCostRepair(instance.topology, instance.bootstrapCosts, targets, initial,
                                 options.chain, options.maxEvaluations - result.evaluations,
                                 evaluatePattern);
        result.evaluations += chain.stats.evaluations;
        result.chain.accumulate(chain.stats);
      }

      if (chain.targets) {
        auto repaired = greedy(instance, options.maxSchedulerWork, false, *chain.targets);
        if (!repaired)
          throw std::logic_error("C2 chain repair was not reproducible");
        auto checked = LevelScaleEvaluator::evaluate(instance, *repaired);
        if (!checked.feasible || checked.cost.total() >= rootCost.total() ||
            checked.cost.total() != chain.evaluation->objective)
          throw std::logic_error("C2 chain failed fresh level/scale/cost validation");
        result.schedule = std::move(repaired);
        result.verified = std::move(checked);
        seen.insert(signature(*result.schedule));
        ++result.acceptedMoves;
        ++result.acceptedChains;
        improved = true;
      }
      exhausted |= chain.stats.evaluationBudgetExhausted;
    }
    if (exhausted)
      result.status = "budget_exhausted";
    if (!improved || exhausted)
      break;
  }
  result.verified = LevelScaleEvaluator::evaluate(instance, *result.schedule);
  if (!result.verified->feasible || result.verified->cost.total() > result.seedCost->total())
    throw std::logic_error("C2 search failed final validation");
  return result;
}

JointEnumerationResult enumerateLevelScale(const LevelScaleInstance &instance,
                                           std::size_t maxWork) {
  Budget budget{maxWork};
  std::optional<LevelScaleSchedule> best;
  Cost bestCost = maxExactCost;
  LevelScaleSchedule schedule{std::vector<VertexManagement>(instance.nodes.size()),
                              std::vector<EdgeManagement>(instance.edges.size())};
  std::vector<std::optional<CiphertextState>> outputs(instance.nodes.size());
  const auto &topo = instance.topology.topologicalOrder();
  std::function<void(std::size_t, Cost)> visit = [&](std::size_t position, Cost cost) {
    if (!budget.tick())
      return;
    if (position == topo.size()) {
      best = schedule;
      bestCost = cost;
      return;
    }
    const auto id = topo[position];
    auto choices = alternatives(instance, id, outputs, budget, false, std::nullopt, false);
    for (const auto &choice : choices) {
      if (best && cost + choice.cost >= bestCost)
        continue;
      outputs[id] = choice.output;
      schedule.vertices[id] = choice.vertex;
      for (std::size_t i = 0; i < choice.edges.size(); ++i)
        schedule.edges[instance.incoming[id][i]] = choice.edges[i];
      visit(position + 1, cost + choice.cost);
      if (budget.exhausted)
        break;
    }
    outputs[id] = std::nullopt;
  };
  visit(0, 0);
  if (best && !LevelScaleEvaluator::evaluate(instance, *best).feasible)
    throw std::logic_error("C2 enumeration returned an invalid schedule");
  return {!budget.exhausted, budget.used, std::move(best)};
}

namespace {
std::int64_t readNumber(std::istream &input, std::int64_t lower, std::int64_t upper) {
  std::int64_t value;
  if (!(input >> value) || value < lower || value > upper)
    throw std::invalid_argument("invalid C2 transport integer");
  return value;
}
} // namespace

LevelScaleInstance readLevelScaleInstance(std::istream &input) {
  std::string header;
  if (!(input >> header) || header != "FARKFHE_C2")
    throw std::invalid_argument("expected C2 header");
  const auto version = readNumber(input, 1, 3);
  constexpr auto maximum = std::numeric_limits<std::int32_t>::max();
  auto number = [&] { return static_cast<std::int32_t>(readNumber(input, 0, maximum)); };
  LevelScaleParameters p;
  p.levelMax = number();
  p.scaleMin = number();
  p.scaleMax = number();
  p.rescaleBits = number();
  p.bootstrapScale = number();
  p.bootstrapInputMin = number();
  p.sinkLevelMin = number();
  p.sinkScaleMin = number();
  p.sinkScaleMax = number();
  p.capacityMargin = number();
  if (version >= 2)
    p.bootstrapScaleMax = number();
  const auto targetCount = number();
  std::vector<BootstrapTarget> targets;
  for (std::int32_t i = 0; i < targetCount; ++i) {
    const auto level = number();
    const auto cost = readNumber(input, 0, maxExactCost);
    targets.push_back({level, cost});
  }
  const auto price = readNumber(input, 0, maxExactCost);
  const auto count = readNumber(input, 0, noNode - 1);
  std::vector<LevelScaleNode> nodes;
  for (std::int64_t i = 0; i < count; ++i) {
    const auto op = readNumber(input, 0, version >= 3 ? 4 : 3);
    const bool eligible = readNumber(input, 0, 1) != 0;
    const auto freshLevel = readNumber(input, -1, maximum);
    const auto freshScale = readNumber(input, -1, maximum);
    const auto plainScale = version >= 3 ? number() : 0;
    const auto arity = readNumber(input, 0, 2);
    LevelScaleNode node{static_cast<ScaleOperation>(op), {}, eligible, {}};
    node.plainScale = plainScale;
    if (freshLevel >= 0 && freshScale >= 0)
      node.fresh = CiphertextState{freshLevel, freshScale};
    else if (freshLevel != -1 || freshScale != -1)
      throw std::invalid_argument("partial C2 fresh state");
    for (std::int64_t operand = 0; operand < arity; ++operand)
      node.operands.push_back(static_cast<NodeId>(readNumber(input, 0, count - 1)));
    nodes.push_back(std::move(node));
  }
  return LevelScaleInstance(p, BootstrapCostModel(std::move(targets)), price, std::move(nodes));
}

LevelScaleSchedule readLevelScaleSchedule(std::istream &input, const LevelScaleInstance &instance) {
  std::string header;
  if (!(input >> header) || header != "SCHEDULE_C2")
    throw std::invalid_argument("expected C2 schedule");
  readNumber(input, 1, 1);
  constexpr auto maximum = std::numeric_limits<std::int32_t>::max();
  auto number = [&](std::int64_t lower = 0) {
    return static_cast<std::int32_t>(readNumber(input, lower, maximum));
  };
  LevelScaleSchedule schedule;
  for (std::size_t i = 0; i < instance.nodes.size(); ++i) {
    const auto target = number(-1);
    const auto r = number();
    const auto u = number();
    schedule.vertices.push_back({target, r, u});
  }
  for (std::size_t i = 0; i < instance.edges.size(); ++i) {
    const auto r = number();
    const auto d = number();
    const auto u = number();
    schedule.edges.push_back({r, d, u});
  }
  return schedule;
}

} // namespace farkfhe
