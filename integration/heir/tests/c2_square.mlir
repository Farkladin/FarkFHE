// RUN: heir-opt --lk-bootstrap-placement='model=c2 input-level=3 input-scale=4 joint-config=%S/c2_bootstrap.json max-evaluations=100' %s | FileCheck %s --check-prefix=PRICED
// RUN: heir-opt --lk-bootstrap-placement='model=c2 input-level=3 input-scale=4 joint-config=%S/c2_unpriced.json max-evaluations=100' %s | FileCheck %s --check-prefix=FREE
// PRICED: farkfhe.bootstraps = 1 : i64
// PRICED-SAME: farkfhe.rescales = 0 : i64
// PRICED-SAME: farkfhe.total_cost = 3 : i64
// PRICED: arith.mulf
// PRICED-NEXT: {{.*}}mgmt.relinearize
// PRICED-NEXT: {{.*}}mgmt.bootstrap
// PRICED-NOT: mgmt.modreduce
// FREE: farkfhe.bootstraps = 0 : i64
// FREE-SAME: farkfhe.rescales = 1 : i64
// FREE-SAME: farkfhe.total_cost = 0 : i64
// FREE: mgmt.modreduce
// FREE-NOT: mgmt.bootstrap
func.func @c2_square(%arg: !secret.secret<f32>) -> !secret.secret<f32> {
  %out = secret.generic(%arg: !secret.secret<f32>) {
  ^body(%x: f32):
    %a = arith.mulf %x, %x : f32
    secret.yield %a : f32
  } -> !secret.secret<f32>
  return %out : !secret.secret<f32>
}
