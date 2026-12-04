// RUN: farkfhe-opt --lk-bootstrap-placement='input-level=2 reset-level=2' %s | FileCheck %s
// CHECK: func.func @unsupported
// CHECK-NOT: mgmt.
// CHECK: arith.mulf
// CHECK-NEXT: {{.*}}arith.divf
// CHECK-NEXT: secret.yield
// CHECK-NOT: farkfhe.model
func.func @unsupported(%arg: !secret.secret<f32>) -> !secret.secret<f32> {
  %out = secret.generic(%arg: !secret.secret<f32>) {
  ^body(%x: f32):
    %a = arith.mulf %x, %x : f32
    %b = arith.divf %a, %x : f32
    secret.yield %b : f32
  } -> !secret.secret<f32>
  return %out : !secret.secret<f32>
}
