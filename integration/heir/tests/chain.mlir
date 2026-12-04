// RUN: farkfhe-opt --lk-bootstrap-placement='input-level=2 reset-level=2' %s | FileCheck %s
// CHECK: func.func @chain
// CHECK: farkfhe.bootstraps = 1 : i64
// CHECK-SAME: farkfhe.model = "c0"
// CHECK: arith.mulf
// CHECK-NEXT: {{.*}}mgmt.relinearize
// CHECK-NEXT: {{.*}}mgmt.level_reduce
// CHECK: mgmt.bootstrap
// CHECK: secret.yield

func.func @chain(%arg: !secret.secret<f32>) -> !secret.secret<f32> {
  %out = secret.generic(%arg: !secret.secret<f32>) {
  ^body(%x: f32):
    %a = arith.mulf %x, %x : f32
    %b = arith.mulf %a, %a : f32
    %c = arith.mulf %b, %b : f32
    %d = arith.mulf %c, %c : f32
    secret.yield %d : f32
  } -> !secret.secret<f32>
  return %out : !secret.secret<f32>
}
