// RUN: farkfhe-opt --lk-bootstrap-placement='input-level=2 reset-level=2' %s | FileCheck %s
// CHECK: func.func @long_chain
// CHECK: farkfhe.bootstraps = 2 : i64
// CHECK-COUNT-2: mgmt.bootstrap
// CHECK-NOT: mgmt.bootstrap
func.func @long_chain(%arg: !secret.secret<f32>) -> !secret.secret<f32> {
  %out = secret.generic(%arg: !secret.secret<f32>) {
  ^body(%x: f32):
    %a = arith.mulf %x, %x : f32
    %b = arith.mulf %a, %a : f32
    %c = arith.mulf %b, %b : f32
    %d = arith.mulf %c, %c : f32
    %e = arith.mulf %d, %d : f32
    secret.yield %e : f32
  } -> !secret.secret<f32>
  return %out : !secret.secret<f32>
}
