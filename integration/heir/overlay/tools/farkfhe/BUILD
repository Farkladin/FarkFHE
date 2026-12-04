load("@rules_cc//cc:cc_binary.bzl", "cc_binary")

cc_binary(
    name = "farkfhe-opt",
    srcs = ["farkfhe-opt.cpp"],
    deps = [
        "@heir//lib/Dialect/Mgmt/IR:Dialect",
        "@heir//lib/Dialect/Secret/IR:Dialect",
        "@heir//lib/Target/CompilationTarget:RegisterAllBackends",
        "@heir//lib/Transforms/AnnotateModule",
        "@heir//lib/Transforms/LKBootstrapPlacement",
        "@llvm-project//mlir:ArithDialect",
        "@llvm-project//mlir:FuncDialect",
        "@llvm-project//mlir:MlirOptLib",
        "@llvm-project//mlir:Transforms",
    ],
)
