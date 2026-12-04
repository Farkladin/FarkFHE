// RUN: farkfhe-opt --lk-bootstrap-placement='input-level=2 reset-level=2' %s | FileCheck %s
// CHECK: func.func @join_plain
// CHECK: farkfhe.bootstraps = 0 : i64
// CHECK: %[[M:.*]] = arith.mulf %input0, %input1
// CHECK-NEXT: %[[L:.*]] = mgmt.level_reduce %[[M]]
// CHECK-NEXT: %[[X:.*]] = mgmt.level_reduce %input0
// CHECK-NEXT: %[[A:.*]] = arith.addf %[[X]], %[[L]]
// CHECK-NEXT: secret.yield %[[A]], %[[L]]

func.func @join_plain(%arg: !secret.secret<tensor<8xf32>>, %pt: tensor<8xf32>)
    -> (!secret.secret<tensor<8xf32>>, !secret.secret<tensor<8xf32>>) {
  %out:2 = secret.generic(%arg: !secret.secret<tensor<8xf32>>, %pt: tensor<8xf32>) {
  ^body(%x: tensor<8xf32>, %p: tensor<8xf32>):
    %m = arith.mulf %x, %p : tensor<8xf32>
    %a = arith.addf %x, %m : tensor<8xf32>
    secret.yield %a, %m : tensor<8xf32>, tensor<8xf32>
  } -> (!secret.secret<tensor<8xf32>>, !secret.secret<tensor<8xf32>>)
  return %out#0, %out#1 : !secret.secret<tensor<8xf32>>, !secret.secret<tensor<8xf32>>
}
