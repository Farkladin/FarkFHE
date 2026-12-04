#include "lib/Dialect/Mgmt/IR/MgmtDialect.h"
#include "lib/Dialect/Secret/IR/SecretDialect.h"
#include "lib/Target/CompilationTarget/RegisterAllBackends.h"
#include "lib/Transforms/AnnotateModule/AnnotateModule.h"
#include "lib/Transforms/LKBootstrapPlacement/LKBootstrapPlacement.h"
#include "mlir/include/mlir/Dialect/Arith/IR/Arith.h"
#include "mlir/include/mlir/Dialect/Func/IR/FuncOps.h"
#include "mlir/include/mlir/IR/DialectRegistry.h"
#include "mlir/include/mlir/Tools/mlir-opt/MlirOptMain.h"
#include "mlir/include/mlir/Transforms/Passes.h"

int main(int argc, char** argv) {
  mlir::heir::registerAllBackends();
  mlir::heir::registerAnnotateModulePasses();
  mlir::heir::registerLKBootstrapPlacementPasses();
  mlir::registerTransformsPasses();
  mlir::DialectRegistry registry;
  registry.insert<mlir::arith::ArithDialect, mlir::func::FuncDialect,
                  mlir::heir::secret::SecretDialect,
                  mlir::heir::mgmt::MgmtDialect>();
  return mlir::asMainReturnCode(
      mlir::MlirOptMain(argc, argv, "FarkFHE focused HEIR driver\n", registry));
}
