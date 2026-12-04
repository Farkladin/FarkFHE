// RUN: heir-opt --lk-bootstrap-placement='model=c2 input-level=3 input-scale=2 joint-config=%S/c2_domain.json domain-search=true' %s | FileCheck %s
// CHECK: farkfhe.domain_calls = {{[1-9][0-9]*}} : i64
// CHECK-SAME: farkfhe.domain_work = {{[1-9][0-9]*}} : i64
// CHECK-SAME: farkfhe.model = "c2"
// CHECK-SAME: farkfhe.rescales = 1 : i64
// CHECK-SAME: farkfhe.total_cost = 2 : i64
// CHECK: arith.addf
// CHECK: mgmt.modreduce
// CHECK-NOT: mgmt.modreduce
func.func @joint_domain(%arg0: !secret.secret<f32>, %arg1: !secret.secret<f32>) -> !secret.secret<f32> {
  %out = secret.generic(%arg0: !secret.secret<f32>, %arg1: !secret.secret<f32>) {
  ^body(%x: f32, %y: f32):
    %sum = arith.addf %x, %y : f32
    secret.yield %sum : f32
  } -> !secret.secret<f32>
  return %out : !secret.secret<f32>
}
