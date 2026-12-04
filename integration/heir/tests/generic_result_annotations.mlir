// RUN: heir-opt --lk-bootstrap-placement='input-level=3 reset-level=3' %s | FileCheck %s
// RUN: heir-opt --lk-bootstrap-placement='model=c1 input-level=3 reset-level=4 bootstrap-cost-model=%S/c1_costs.json' %s | FileCheck %s
// RUN: heir-opt --lk-bootstrap-placement='model=c2 input-level=3 input-scale=4 joint-config=%S/c2_bootstrap.json' %s | FileCheck %s
// Only the generic result declares a boundary. Never replace it with config's
// sink/reset state or insert management around the originally untouched op.
// CHECK: @generic_result
// CHECK-NOT: farkfhe.model
// CHECK: arith.mulf
// CHECK-NEXT: secret.yield
// CHECK-NEXT: } -> (!secret.secret<f32> {mgmt.mgmt = #mgmt.mgmt<level = 1, scale = 8>})
// CHECK-NOT: farkfhe.model
func.func @generic_result(%arg: !secret.secret<f32>) -> !secret.secret<f32> {
  %out = secret.generic(%arg: !secret.secret<f32>) {
  ^body(%x: f32):
    %a = arith.mulf %x, %x : f32
    secret.yield %a : f32
  } -> (!secret.secret<f32> {mgmt.mgmt = #mgmt.mgmt<level = 1, scale = 8>})
  return %out : !secret.secret<f32>
}
