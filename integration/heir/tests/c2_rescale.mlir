// RUN: heir-opt --lk-bootstrap-placement='model=c2 input-level=3 input-scale=8 joint-config=%S/c2_rescale.json max-evaluations=100' %s | FileCheck %s
// CHECK: func.func @c2_rescale
// CHECK: farkfhe.model = "c2"
// CHECK-SAME: farkfhe.rescales = 1 : i64
// CHECK-SAME: farkfhe.total_cost = 2 : i64
// CHECK: arith.addf %input0, %input1
// CHECK: mgmt.modreduce
// CHECK-NOT: mgmt.modreduce
func.func @c2_rescale(%arg0: !secret.secret<f32>, %arg1: !secret.secret<f32>) -> !secret.secret<f32> {
  %out = secret.generic(%arg0: !secret.secret<f32>, %arg1: !secret.secret<f32>) {
  ^body(%x: f32, %y: f32):
    %a = arith.addf %x, %y : f32
    secret.yield %a : f32
  } -> !secret.secret<f32>
  return %out : !secret.secret<f32>
}
