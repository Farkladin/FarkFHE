// RUN: farkfhe-opt --lk-bootstrap-placement='input-level=2 reset-level=2' %s | FileCheck %s
// CHECK: func.func @premanaged
// CHECK: mgmt.level_reduce
// CHECK-NEXT: {{.*}}arith.mulf
// CHECK-NEXT: secret.yield
// CHECK-NOT: farkfhe.model
func.func @premanaged(%arg: !secret.secret<f32>) -> !secret.secret<f32> {
  %out = secret.generic(%arg: !secret.secret<f32>) {
  ^body(%x: f32):
    %a = mgmt.level_reduce %x : f32
    %b = arith.mulf %a, %a : f32
    secret.yield %b : f32
  } -> !secret.secret<f32>
  return %out : !secret.secret<f32>
}
