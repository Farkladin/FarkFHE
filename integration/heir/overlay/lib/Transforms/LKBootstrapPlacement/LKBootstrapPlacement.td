include "mlir/Pass/PassBase.td"

def ExportArithmeticDag : Pass<"farkfhe-export-dag", "mlir::ModuleOp"> {
  let summary = "Export a packed pre-management ciphertext arithmetic DAG";
  let options = [
    Option<"outputFile", "output", "std::string", "\"\"", "Required JSON output path">,
    Option<"functionName", "function", "std::string", "\"\"", "Required server function name">,
    Option<"plainScale", "plain-scale", "int", "1", "Fixed integer log-scale contract of public multipliers">
  ];
}

def LKBootstrapPlacement : Pass<"lk-bootstrap-placement", "mlir::ModuleOp"> {
  let summary = "C0/C1 level-only or C2 joint level/scale bootstrap placement";
  let description = [{
    Optimize straight-line ciphertext-semantic secret.generic arithmetic.
    input-level is a required caller contract for fresh function arguments.
    C0/C1 multiplication consumes one level. C2 composes integer log-scales
    and jointly schedules rescale, modswitch, upscale and bootstrap actions.
    Emit relinearization, level reduction and shared producer bootstraps.
    Configured CKKS backend and pre-managed IR remain outside this adapter.
    Unsupported generics are left intact with a warning.
  }];
  let dependentDialects = ["mlir::heir::mgmt::MgmtDialect"];
  let options = [
    Option<"model", "model", "std::string", "\"c0\"", "Objective: c0 count or c1 target-dependent cost">,
    Option<"bootstrapCostModel", "bootstrap-cost-model", "std::string", "\"\"",
           "Required C1 JSON target costs and provenance metadata">,
    Option<"jointConfig", "joint-config", "std::string", "\"\"",
           "Required C2 JSON parameters, target/rescale costs and provenance">,
    Option<"inputScale", "input-scale", "int", "-1", "Required C2 fresh integer log-scale">,
    Option<"maxSchedulerWork", "max-scheduler-work", "unsigned", "100000",
           "C2 scheduler work budget per repair; failure is unresolved">,
    Option<"inputLevel", "input-level", "int", "-1",
           "Required remaining level for all fresh ciphertext function inputs">,
    Option<"resetLevel", "reset-level", "int", "3", "C0/C1 remaining level after bootstrap; C2 uses config level_max">,
    Option<"bootstrapInputMin", "bootstrap-input-min", "int", "0",
           "C0/C1 bootstrap input minimum; C2 uses its config">,
    Option<"maxEvaluations", "max-evaluations", "unsigned", "100000",
           "Maximum candidate evaluations per generic">,
    Option<"ejectionChains", "ejection-chains", "bool", "true", "Enable bounded ejection chains">,
    Option<"domainSearch", "domain-search", "bool", "false", "Enable conditional joint candidate optimization">,
    Option<"domainNodes", "domain-nodes", "unsigned", "0", "Core nodes; 0 uses C0/C1=24 or C2=12">,
    Option<"domainFreeSites", "domain-free-sites", "unsigned", "8", "Maximum free bootstrap/target sites">,
    Option<"domainWork", "domain-work", "unsigned", "0", "Local work; 0 uses C0/C1=4096 or C2=100000">,
    Option<"domainHalo", "domain-halo", "unsigned", "512", "C2 maximum affected fixed-action halo nodes">
  ];
}
