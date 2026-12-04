// RUN: farkfhe-opt --lk-bootstrap-placement='input-level=2 reset-level=2' %s | FileCheck %s
// CHECK: func.func @unwrapped_secret
// CHECK-NOT: farkfhe.model
// CHECK-NOT: mgmt.
// CHECK: arith.mulf
// CHECK-NEXT: secret.yield
func.func @unwrapped_secret(%arg: !secret.secret<f32>, %bad: f32 {secret.secret})
    -> !secret.secret<f32> {
  %out = secret.generic(%arg: !secret.secret<f32>, %bad: f32) {
  ^body(%x: f32, %y: f32):
    %a = arith.mulf %x, %y : f32
    secret.yield %a : f32
  } -> !secret.secret<f32>
  return %out : !secret.secret<f32>
}
