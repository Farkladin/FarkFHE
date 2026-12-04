// RUN: heir-opt --lk-bootstrap-placement='input-level=3 reset-level=3' %s | FileCheck %s
// RUN: heir-opt --lk-bootstrap-placement='model=c1 input-level=3 reset-level=4 bootstrap-cost-model=%S/c1_costs.json' %s | FileCheck %s
// RUN: heir-opt --lk-bootstrap-placement='model=c2 input-level=3 input-scale=4 joint-config=%S/c2_bootstrap.json' %s | FileCheck %s
// Function arguments are unannotated; generic-local input/op annotations
// must still prevent placement and must survive byte-for-byte round trips.
// CHECK: @generic_input
// CHECK: secret.generic{{.*}}mgmt.mgmt = #mgmt.mgmt<level = 0, scale = 4>
// CHECK-NEXT: ^body
// CHECK-NEXT: {{.*}}arith.mulf
// CHECK-NEXT: secret.yield
// CHECK-NOT: farkfhe.model
// CHECK: @generic_operation
// CHECK: secret.generic{{.*}}attrs = {mgmt.mgmt = #mgmt.mgmt<level = 1>}
// CHECK-NEXT: ^body
// CHECK-NEXT: {{.*}}arith.mulf
// CHECK-NEXT: secret.yield
// CHECK-NOT: farkfhe.model
func.func @generic_input(%arg: !secret.secret<f32>) -> !secret.secret<f32> {
  %out = secret.generic(%arg: !secret.secret<f32> {mgmt.mgmt = #mgmt.mgmt<level = 0, scale = 4>}) {
  ^body(%x: f32):
    %a = arith.mulf %x, %x : f32
    secret.yield %a : f32
  } -> !secret.secret<f32>
  return %out : !secret.secret<f32>
}

func.func @generic_operation(%arg: !secret.secret<f32>) -> !secret.secret<f32> {
  %out = secret.generic(%arg: !secret.secret<f32>) attrs = {mgmt.mgmt = #mgmt.mgmt<level = 1>} {
  ^body(%x: f32):
    %a = arith.mulf %x, %x : f32
    secret.yield %a : f32
  } -> !secret.secret<f32>
  return %out : !secret.secret<f32>
}
