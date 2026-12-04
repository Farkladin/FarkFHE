// RUN: heir-opt --lk-bootstrap-placement='model=c1 input-level=1 reset-level=4 bootstrap-cost-model=%S/c1_costs.json domain-search=true' %s | FileCheck %s --check-prefix=WEIGHTED
// RUN: heir-opt --lk-bootstrap-placement='input-level=1 reset-level=4 domain-search=true' %s | FileCheck %s --check-prefix=COUNT
// RUN: not heir-opt --lk-bootstrap-placement='model=c2 input-level=3 input-scale=1 joint-config=%S/c2_physical_scale.json domain-search=true domain-halo=1' %s 2>&1 | FileCheck %s --check-prefix=JOINT
// WEIGHTED: farkfhe.bootstrap_cost = 2 : i64
// WEIGHTED-SAME: farkfhe.domain_calls = {{[1-9][0-9]*}} : i64
// WEIGHTED-SAME: farkfhe.domain_work = {{[1-9][0-9]*}} : i64
// COUNT: farkfhe.bootstrap_cost = 1 : i64
// COUNT-SAME: farkfhe.domain_calls = {{[1-9][0-9]*}} : i64
// JOINT: invalid joint domain limits
func.func @domain(%arg: !secret.secret<f32>) -> !secret.secret<f32> {
  %out = secret.generic(%arg: !secret.secret<f32>) {
  ^body(%x: f32):
    %a = arith.mulf %x, %x : f32
    %b = arith.mulf %a, %a : f32
    %c = arith.mulf %b, %b {farkfhe.bootstrap_eligible = false} : f32
    %d = arith.mulf %c, %c {farkfhe.bootstrap_eligible = false} : f32
    secret.yield %d : f32
  } -> !secret.secret<f32>
  return %out : !secret.secret<f32>
}
