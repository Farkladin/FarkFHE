#ifndef LIB_TRANSFORMS_LKBOOTSTRAPPLACEMENT_C2PLACEMENT_H_
#define LIB_TRANSFORMS_LKBOOTSTRAPPLACEMENT_C2PLACEMENT_H_

#include <optional>
#include <string>
#include <vector>

#include "lib/Dialect/Secret/IR/SecretOps.h"
#include "lib/Transforms/LKBootstrapPlacement/Engine/LevelScalePlacement.h"

namespace mlir::heir::lk {
struct JointConfiguration {
  farkfhe::LevelScaleParameters parameters;
  farkfhe::BootstrapCostModel costs;
  farkfhe::Cost rescaleCost;
  std::string kind, unit, json;
  int scaleUnitBits = 1;  // physical log2 bits per integer model scale unit
};

struct JointPlan {
  secret::GenericOp generic;
  std::vector<Value> values;
  farkfhe::LevelScaleInstance instance;
  farkfhe::JointSearchResult result;
};

std::optional<JointPlan> planJointPlacement(
    secret::GenericOp generic, const std::vector<Value>& values,
    const std::vector<farkfhe::NodeSpec>& specs,
    const JointConfiguration& config, int inputScale,
    std::size_t maxEvaluations, std::size_t maxSchedulerWork, bool chains,
    bool domains = false, farkfhe::JointDomainOptions domainOptions = {});

void emitJointPlacement(JointPlan& plan, const JointConfiguration& config,
                        int64_t& adjustScaleId);
}  // namespace mlir::heir::lk
#endif
