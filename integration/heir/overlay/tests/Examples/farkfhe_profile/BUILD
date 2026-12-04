load("@rules_go//go:def.bzl", "go_binary")
package(default_applicable_licenses = ["@heir//:license"])
go_binary(
    name = "profile",
    srcs = ["profile.go"],
    deps = [
        "@com_github_tuneinsight_lattigo_v6//core/rlwe",
        "@com_github_tuneinsight_lattigo_v6//utils",
        "@com_github_tuneinsight_lattigo_v6//schemes/ckks",
        "@com_github_tuneinsight_lattigo_v6//circuits/ckks/bootstrapping",
    ],
)
