#ifndef LIB_TRANSFORMS_LKBOOTSTRAPPLACEMENT_H_
#define LIB_TRANSFORMS_LKBOOTSTRAPPLACEMENT_H_

#include "mlir/include/mlir/IR/BuiltinOps.h"
#include "mlir/include/mlir/Pass/Pass.h"
#include "mlir/include/mlir/Pass/PassRegistry.h"

namespace mlir::heir {
#define GEN_PASS_DECL
#include "lib/Transforms/LKBootstrapPlacement/LKBootstrapPlacement.h.inc"
#define GEN_PASS_REGISTRATION
#include "lib/Transforms/LKBootstrapPlacement/LKBootstrapPlacement.h.inc"
}  // namespace mlir::heir

#endif
