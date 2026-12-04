#ifndef FARKFHE_PLACEMENT_LEVELSCALEPLACEMENT_H_
#define FARKFHE_PLACEMENT_LEVELSCALEPLACEMENT_H_
#include "BootstrapCostModel.h"
#include "PlacementGraph.h"
#include "EjectionSearch.h"

#include <optional>
#include <iosfwd>
#include <string>
#include <utility>

namespace farkfhe {

struct CiphertextState {
  Level level = 0;
  Level scale = 0; // integer log-scale units
  bool operator==(const CiphertextState &) const = default;
  bool operator<(const CiphertextState &other) const {
    return level < other.level || (level == other.level && scale < other.scale);
  }
};

struct LevelScaleParameters {
  std::int32_t levelMax = 3;
  std::int32_t scaleMin = 4;
  std::int32_t scaleMax = 12;
  std::int32_t rescaleBits = 4;
  std::int32_t bootstrapScale = 4;
  std::int32_t bootstrapInputMin = 1;
  std::int32_t sinkLevelMin = 1;
  std::int32_t sinkScaleMin = 4;
  std::int32_t sinkScaleMax = 12;
  std::int32_t capacityMargin = 0;
  std::int32_t bootstrapScaleMax = 0; // 0: no additional backend scale cap
  void validate() const;
  bool valid(CiphertextState state) const;
};

enum class ScaleOperation { Source, Identity, Add, Multiply, MultiplyPlain };

struct LevelScaleNode {
  ScaleOperation operation;
  std::vector<NodeId> operands; // per-use order, including repeated operands
  bool bootstrapEligible = false;
  std::optional<CiphertextState> fresh;
  // Public multiplier is encoded at the encrypted operand's level. Its fixed
  // log-scale is added to that operand's scale; it is not a ciphertext source.
  std::int32_t plainScale = 0;
};

struct ScaleUseEdge {
  NodeId producer;
  NodeId consumer;
  std::size_t operand;
};

struct LevelScaleInstance {
  LevelScaleParameters parameters;
  BootstrapCostModel bootstrapCosts;
  Cost rescaleCost;
  std::vector<LevelScaleNode> nodes;
  PlacementGraph topology;
  std::vector<ScaleUseEdge> edges;
  std::vector<std::vector<std::size_t>> incoming, outgoing;

  LevelScaleInstance(LevelScaleParameters parameters, BootstrapCostModel costs, Cost rescaleCost,
                     std::vector<LevelScaleNode> nodes);
};

struct VertexManagement {
  std::int32_t target = -1;
  std::int32_t rescales = 0;
  std::int32_t upscale = 0;
  bool operator==(const VertexManagement &) const = default;
};

struct EdgeManagement {
  std::int32_t rescales = 0;
  std::int32_t modswitch = 0;
  std::int32_t upscale = 0;
  bool operator==(const EdgeManagement &) const = default;
};

struct LevelScaleSchedule {
  std::vector<VertexManagement> vertices;
  std::vector<EdgeManagement> edges;
  bool operator==(const LevelScaleSchedule &) const = default;
};

struct ManagementCost {
  std::size_t bootstrapCount = 0;
  Cost bootstrapCost = 0;
  std::size_t rescaleCount = 0;
  Cost rescaleCost = 0;
  Cost total() const { return bootstrapCost + rescaleCost; }
  bool operator==(const ManagementCost &) const = default;
};

struct LevelScaleEvaluation {
  bool feasible = false;
  ManagementCost cost;
  std::vector<std::optional<CiphertextState>> raw, output, edgeOutput;
  std::vector<std::string> violations;
};

class LevelScaleEvaluator {
public:
  static LevelScaleEvaluation evaluate(const LevelScaleInstance &instance,
                                       const LevelScaleSchedule &schedule);
};

// Resident feasible incumbent. Each trial journals only changed actions and
// affected states; rollback/commit never copy or scan the whole graph.
struct LevelScaleDelta {
  std::vector<std::pair<NodeId, VertexManagement>> vertices;
  std::vector<std::pair<std::size_t, EdgeManagement>> edges;
};

struct LevelScaleUpdate {
  bool feasible = false;
  std::vector<NodeId> nodes;
  std::vector<std::size_t> edges;
};

class LevelScaleState {
public:
  LevelScaleState(const LevelScaleInstance &instance, LevelScaleSchedule schedule);
  const LevelScaleSchedule &schedule() const { return schedule_; }
  const LevelScaleEvaluation &evaluation() const { return evaluation_; }
  const LevelScaleUpdate &apply(const LevelScaleDelta &delta);
  void commit();
  void rollback();
  bool pending() const { return pending_; }
  bool verifyFull() const;

private:
  const LevelScaleInstance &instance_;
  LevelScaleSchedule schedule_;
  LevelScaleEvaluation evaluation_;
  LevelScaleDelta undoActions_;
  struct NodeUndo {
    NodeId id;
    std::optional<CiphertextState> raw, output;
  };
  std::vector<NodeUndo> undoNodes_;
  std::vector<std::pair<std::size_t, std::optional<CiphertextState>>> undoEdges_;
  ManagementCost beforeCost_;
  LevelScaleUpdate update_;
  bool pending_ = false;
};

struct JointDomainOptions {
  std::size_t maxNodes = 12;
  std::size_t maxWork = 100000;
  std::size_t maxHaloNodes = 512;
  void validate() const;
};

struct JointDomainReduction {
  LevelScaleInstance instance;
  LevelScaleSchedule seed;
  std::vector<NodeId> originalNodes;
  std::vector<std::size_t> originalEdges;
  std::vector<bool> core, globalSink;
  std::size_t haloNodes = 0;
};

// Only core vertices and their incoming use actions are free. Outside actions
// stay fixed. The affected suffix ends at fixed reset outputs, not hard old
// exit states. Unaffected incoming values become immutable source proxies.
std::optional<JointDomainReduction> reduceJointDomain(const LevelScaleInstance &instance,
                                                      const LevelScaleSchedule &seed,
                                                      const LevelScaleEvaluation &verified,
                                                      const std::vector<NodeId> &domain,
                                                      std::size_t maxHaloNodes);

struct JointDomainResult {
  std::optional<LevelScaleSchedule> schedule; // strict improvement only
  Cost before = 0, after = 0;
  std::size_t work = 0, reducedNodes = 0, haloNodes = 0;
  bool completed = false, haloLimit = false;
};

JointDomainResult optimizeJointDomain(const LevelScaleInstance &instance,
                                      const LevelScaleSchedule &seed,
                                      const LevelScaleEvaluation &verified,
                                      const std::vector<NodeId> &domain, std::size_t maxWork,
                                      std::size_t maxHaloNodes = 512);

struct JointSearchOptions {
  std::size_t maxEvaluations = 1000;
  std::size_t maxSchedulerWork = 100000;
  std::size_t maxNeutralMoves = 8;
  bool bootstrapMoves = true;
  bool rescaleMoves = true;
  bool ejectionChains = false;
  bool domainSearch = false;
  JointDomainOptions domain;
  ChainOptions chain;
};

struct JointSearchResult {
  std::string status; // completed, budget_exhausted, seed_not_found
  std::optional<LevelScaleSchedule> schedule;
  std::optional<LevelScaleEvaluation> verified;
  std::optional<ManagementCost> seedCost;
  std::size_t evaluations = 0;
  std::size_t acceptedMoves = 0;
  std::size_t neutralMoves = 0;
  std::size_t acceptedChains = 0;
  ChainStats chain;
  std::size_t domainCalls = 0, domainWork = 0, domainCompleted = 0;
  std::size_t domainImprovements = 0, domainHaloLimits = 0;
  std::size_t domainMaxReducedNodes = 0, domainMaxHaloNodes = 0;
};

class JointPlacementOptimizer {
public:
  static JointSearchResult optimize(const LevelScaleInstance &instance,
                                    JointSearchOptions options = {},
                                    std::optional<LevelScaleSchedule> seed = std::nullopt);
};

struct JointEnumerationResult {
  bool completed;
  std::size_t work;
  std::optional<LevelScaleSchedule> schedule;
};
JointEnumerationResult enumerateLevelScale(const LevelScaleInstance &instance, std::size_t maxWork);

// Versioned C2 transport; instance reader stops before an optional schedule.
LevelScaleInstance readLevelScaleInstance(std::istream &input);
LevelScaleSchedule readLevelScaleSchedule(std::istream &input, const LevelScaleInstance &instance);

} // namespace farkfhe

#endif // FARKFHE_PLACEMENT_LEVELSCALEPLACEMENT_H_
