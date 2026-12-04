#include <functional>
#include <system_error>

#include "lib/Dialect/Secret/IR/SecretOps.h"
#include "lib/Dialect/Secret/IR/SecretTypes.h"
#include "lib/Transforms/LKBootstrapPlacement/LKBootstrapPlacement.h"
#include "llvm/include/llvm/ADT/DenseMap.h"
#include "llvm/include/llvm/ADT/STLExtras.h"
#include "llvm/include/llvm/Support/FileSystem.h"
#include "llvm/include/llvm/Support/FormatVariadic.h"
#include "llvm/include/llvm/Support/JSON.h"
#include "llvm/include/llvm/Support/raw_ostream.h"
#include "mlir/include/mlir/Dialect/Arith/IR/Arith.h"
#include "mlir/include/mlir/Dialect/Func/IR/FuncOps.h"
#include "mlir/include/mlir/IR/BuiltinTypes.h"

namespace mlir::heir {
#define GEN_PASS_DEF_EXPORTARITHMETICDAG
#include "lib/Transforms/LKBootstrapPlacement/LKBootstrapPlacement.h.inc"

namespace {
// A value is exactly one packed ciphertext, not one node per tensor element.
bool singleCiphertext(Type type) {
  if (auto secret = dyn_cast<secret::SecretType>(type))
    type = secret.getValueType();
  if (auto tensor = dyn_cast<RankedTensorType>(type)) {
    if (!tensor.hasStaticShape() || !isa<FloatType>(tensor.getElementType()))
      return false;
    for (int64_t i = 0; i + 1 < tensor.getRank(); ++i)
      if (tensor.getDimSize(i) != 1) return false;
    return true;
  }
  return isa<FloatType>(type);
}

struct ExportArithmeticDag
    : impl::ExportArithmeticDagBase<ExportArithmeticDag> {
  using ExportArithmeticDagBase::ExportArithmeticDagBase;
  void runOnOperation() override {
    auto module = getOperation();
    auto function = module.lookupSymbol<func::FuncOp>(functionName);
    if (outputFile.empty() || functionName.empty() || plainScale < 0 ||
        !function || function.isExternal() ||
        !llvm::hasSingleElement(function.getBody())) {
      module.emitError(
          "DAG export requires output, a straight-line function and "
          "nonnegative plain-scale");
      return signalPassFailure();
    }
    llvm::DenseMap<Value, int64_t> ids;
    llvm::json::Array nodes, outputs;
    auto add = [&](Value result, StringRef kind, ArrayRef<int64_t> operands,
                   StringRef origin) -> LogicalResult {
      if (!singleCiphertext(result.getType()))
        return function.emitError(
            "DAG export requires one packed ciphertext per value; split tensor "
            "ciphertext groups first");
      llvm::json::Array uses;
      for (auto id : operands) uses.push_back(id);
      llvm::json::Object node{{"op", kind.str()},
                              {"operands", std::move(uses)},
                              {"origin_op", origin.str()}};
      if (kind == "mul_plain")
        node["plain_scale"] = static_cast<int64_t>(plainScale);
      ids[result] = static_cast<int64_t>(nodes.size());
      nodes.push_back(std::move(node));
      return success();
    };
    for (auto arg : function.getArguments())
      if (isa<secret::SecretType>(arg.getType()) &&
          failed(add(arg, "source", {}, "function_argument")))
        return signalPassFailure();
    if (ids.empty()) {
      function.emitError(
          "DAG export requires ciphertext-semantic secret arguments");
      return signalPassFailure();
    }
    std::function<LogicalResult(Block&)> process =
        [&](Block& block) -> LogicalResult {
      for (auto& operation : block) {
        auto* op = &operation;
        StringRef name = op->getName().getStringRef();
        if (name.starts_with("mgmt."))
          return op->emitError(
              "export pre-management IR; management operations are not "
              "discarded");
        if (auto generic = dyn_cast<secret::GenericOp>(op)) {
          if (!llvm::hasSingleElement(generic.getRegion()))
            return op->emitError("requires a single generic block");
          auto& body = generic.getRegion().front();
          for (auto [arg, operand] :
               llvm::zip(body.getArguments(), generic.getOperands())) {
            if (auto it = ids.find(operand); it != ids.end())
              ids[arg] = it->second;
            else if (isa<secret::SecretType>(operand.getType()))
              return op->emitError("unmapped encrypted generic input");
          }
          if (failed(process(body))) return failure();
          auto* terminator = body.getTerminator();
          if (terminator->getNumOperands() != generic.getNumResults())
            return op->emitError("generic yield mismatch");
          for (auto [result, value] :
               llvm::zip(generic.getResults(), terminator->getOperands())) {
            auto it = ids.find(value);
            if (it == ids.end())
              return op->emitError("unmapped encrypted generic result");
            ids[result] = it->second;
          }
          continue;
        }
        if (name == "secret.yield") continue;
        if (auto ret = dyn_cast<func::ReturnOp>(op)) {
          for (auto value : ret.getOperands()) {
            auto it = ids.find(value);
            if (it == ids.end())
              return op->emitError("DAG export requires ciphertext returns");
            outputs.push_back(it->second);
          }
          continue;
        }
        SmallVector<int64_t> encrypted;
        for (auto value : op->getOperands()) {
          if (auto it = ids.find(value); it != ids.end())
            encrypted.push_back(it->second);
          else if (isa<secret::SecretType>(value.getType()))
            return op->emitError("unmapped ciphertext operand");
        }
        if (encrypted.empty()) {
          // Public preprocessing can contain regions, but cannot capture a
          // ciphertext from the surrounding scope and be silently omitted.
          bool capture = false;
          op->walk([&](Operation* nested) {
            for (auto value : nested->getOperands())
              capture |= ids.contains(value);
          });
          if (capture)
            return op->emitError(
                "unsupported encrypted capture in public region");
          continue;
        }
        if (op->getNumResults() != 1 || op->getNumRegions())
          return op->emitError(
              "unsupported encrypted control flow or result arity");
        StringRef kind;
        if (isa<arith::MulFOp>(op))
          kind = encrypted.size() == 2 ? "mul" : "mul_plain";
        else if (isa<arith::AddFOp, arith::SubFOp>(op))
          kind = encrypted.size() == 2 ? "add" : "identity";
        else if (isa<arith::NegFOp>(op) || name == "tensor_ext.rotate")
          kind = "identity";
        else
          return op->emitError("unsupported encrypted operation in DAG export");
        if (failed(add(op->getResult(0), kind, encrypted, name)))
          return failure();
      }
      return success();
    };
    if (failed(process(function.getBody().front()))) return signalPassFailure();
    if (outputs.empty()) {
      function.emitError("no ciphertext outputs");
      return signalPassFailure();
    }
    llvm::json::Object document{
        {"schema", "farkfhe.arithmetic-dag.v1"},
        {"function", functionName.getValue()},
        {"nodes", std::move(nodes)},
        {"outputs", std::move(outputs)},
        {"public_multiplier_scale", static_cast<int64_t>(plainScale)},
        {"contract",
         "One packed ciphertext per node. Public additions may be encoded at "
         "the consuming ciphertext scale. Public multiplication scale is "
         "caller-declared; no public value is encrypted. Rotation/key-switch "
         "noise and numerical precision are outside this management-cost "
         "graph."}};
    std::error_code error;
    llvm::raw_fd_ostream file(outputFile, error, llvm::sys::fs::OF_Text);
    if (error) {
      module.emitError("cannot write DAG JSON: ") << error.message();
      return signalPassFailure();
    }
    file << llvm::formatv("{0:2}\n", llvm::json::Value(std::move(document)));
    file.close();
    if (file.has_error()) {
      module.emitError("DAG JSON write failed");
      return signalPassFailure();
    }
  }
};
}  // namespace
}  // namespace mlir::heir
