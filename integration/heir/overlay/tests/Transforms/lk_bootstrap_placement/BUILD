load("//bazel:lit.bzl", "glob_lit_tests")

package(default_applicable_licenses = ["@heir//:license"])

filegroup(
    name = "cost_models",
    srcs = glob(["*.json"]),
)

glob_lit_tests(
    name = "all_tests",
    data = [":cost_models", "@heir//tests:test_utilities"],
    driver = "@heir//tests:run_lit.sh",
    test_file_exts = ["mlir"],
)
