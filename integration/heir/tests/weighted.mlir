// RUN: heir-opt --lk-bootstrap-placement='model=c1 input-level=1 reset-level=4 bootstrap-cost-model=%S/c1_costs.json' %s | FileCheck %s
// CHECK: func.func @weighted
// CHECK: farkfhe.bootstrap_cost = 2 : i64
// CHECK-SAME: farkfhe.bootstraps = 2 : i64
// CHECK-SAME: farkfhe.model = "c1"
// CHECK: %[[B1:.*]] = mgmt.bootstrap {{.*}}farkfhe.target_level = 2 : i32
// CHECK-NEXT: %[[D1:.*]] = mgmt.level_reduce %[[B1]] <levelToDrop = 2>
// CHECK-NEXT: {{.*}}arith.mulf %[[D1]], %[[D1]]
// CHECK: %[[B2:.*]] = mgmt.bootstrap {{.*}}farkfhe.target_level = 2 : i32
// CHECK-NEXT: %[[D2:.*]] = mgmt.level_reduce %[[B2]] <levelToDrop = 2>
// CHECK-NEXT: {{.*}}arith.mulf %[[D2]], %[[D2]]
// CHECK-NOT: mgmt.bootstrap

func.func @weighted(%arg: !secret.secret<f32>) -> !secret.secret<f32> {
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
