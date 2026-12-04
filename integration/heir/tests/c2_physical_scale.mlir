// RUN: heir-opt --lk-bootstrap-placement='model=c2 input-level=3 input-scale=1 joint-config=%S/c2_physical_scale.json max-evaluations=100' %s | FileCheck %s
// CHECK: func.func @square
// CHECK-SAME: #mgmt.mgmt<level = 3, scale = 45>
// CHECK-SAME: #mgmt.mgmt<level = 2, scale = 45>
// CHECK: farkfhe.bootstraps = 0 : i64
// CHECK-SAME: farkfhe.rescales = 1 : i64
// CHECK: arith.mulf
// CHECK-SAME: scale = 90
// CHECK: mgmt.relinearize
// CHECK: mgmt.modreduce
// CHECK-SAME: scale = 45
func.func @square(%arg0: !secret.secret<tensor<8xf32>>) -> !secret.secret<tensor<8xf32>> {
  %out = secret.generic(%arg0: !secret.secret<tensor<8xf32>>) {
  ^body(%x: tensor<8xf32>):
    %a = arith.mulf %x, %x : tensor<8xf32>
    secret.yield %a : tensor<8xf32>
  } -> !secret.secret<tensor<8xf32>>
  return %out : !secret.secret<tensor<8xf32>>
}
