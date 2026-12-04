// RUN: farkfhe-opt --lk-bootstrap-placement='input-level=2 reset-level=2' %s | FileCheck %s
// CHECK: scheme.ckks
// CHECK-NOT: mgmt.
// CHECK: arith.mulf
// CHECK-NEXT: secret.yield
// CHECK-NOT: farkfhe.model
module attributes {scheme.ckks} {
  func.func @ckks(%arg: !secret.secret<f32>) -> !secret.secret<f32> {
    %out = secret.generic(%arg: !secret.secret<f32>) {
    ^body(%x: f32):
      %a = arith.mulf %x, %x : f32
      secret.yield %a : f32
    } -> !secret.secret<f32>
    return %out : !secret.secret<f32>
  }
}
