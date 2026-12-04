load("@heir//lib/Transforms:transforms.bzl", "add_heir_transforms")
load("@rules_cc//cc:cc_library.bzl", "cc_library")

package(default_visibility = ["//visibility:public"])

cc_library(
    name = "Engine",
    srcs = glob(["Engine/*.cpp"]),
    hdrs = glob(["Engine/*.h"]),
    copts = ["-fexceptions"],
)

cc_library(
    name = "LKBootstrapPlacement",
    srcs = ["LKBootstrapPlacement.cpp", "C2Placement.cpp", "ExportArithmeticDag.cpp"],
    hdrs = ["LKBootstrapPlacement.h", "C2Placement.h"],
    copts = ["-fexceptions"],
    deps = [
        ":Engine",
        ":pass_inc_gen",
        "@heir//lib/Dialect/Mgmt/IR:Dialect",
        "@heir//lib/Dialect/Secret/IR:Dialect",
        "@heir//lib/Utils:AttributeUtils",
        "@llvm-project//llvm:Support",
        "@llvm-project//mlir:ArithDialect",
        "@llvm-project//mlir:FuncDialect",
        "@llvm-project//mlir:IR",
        "@llvm-project//mlir:Pass",
        "@llvm-project//mlir:Support",
    ],
)

add_heir_transforms(pass_name = "LKBootstrapPlacement")
