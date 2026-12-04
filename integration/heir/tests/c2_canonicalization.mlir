// RUN: heir-opt --canonicalize --cse --validate-scale %s | FileCheck %s
// Synthetic scale-arithmetic parameters; no encryption/security claim.
// C2's explicit rescale/modswitch/upscale order and per-site trace must survive.
module attributes {scheme.ckks, ckks.schemeParam = #ckks.scheme_param<logN = 3, Q = [1048583, 13, 17, 19], P = [23], logDefaultScale = 4>} {
  // CHECK: @rescale_then_upscale
  // CHECK: mgmt.modreduce
  // CHECK-NEXT: {{.*}}mgmt.adjust_scale
  func.func @rescale_then_upscale(%arg: !secret.secret<f32> {mgmt.mgmt = #mgmt.mgmt<level = 2, scale = 8>}) -> !secret.secret<f32> {
    %out = secret.generic(%arg: !secret.secret<f32> {mgmt.mgmt = #mgmt.mgmt<level = 2, scale = 8>}) attrs = {farkfhe.model = "c2"} {
    ^body(%x: f32):
      %r = mgmt.modreduce %x {mgmt.mgmt = #mgmt.mgmt<level = 1, scale = 4>} : f32
      %u = mgmt.adjust_scale %r <id = 0> {mgmt.mgmt = #mgmt.mgmt<level = 1, scale = 8>} : f32
      secret.yield %u : f32
    } -> (!secret.secret<f32> {mgmt.mgmt = #mgmt.mgmt<level = 1, scale = 8>})
    return %out : !secret.secret<f32>
  }

  // CHECK: @two_rescales
  // CHECK-COUNT-2: mgmt.modreduce
  // CHECK-NOT: mgmt.level_reduce
  func.func @two_rescales(%arg: !secret.secret<f32> {mgmt.mgmt = #mgmt.mgmt<level = 3, scale = 12>}) -> !secret.secret<f32> {
    %out = secret.generic(%arg: !secret.secret<f32> {mgmt.mgmt = #mgmt.mgmt<level = 3, scale = 12>}) attrs = {farkfhe.model = "c2"} {
    ^body(%x: f32):
      %r1 = mgmt.modreduce %x {mgmt.mgmt = #mgmt.mgmt<level = 2, scale = 8>} : f32
      %r2 = mgmt.modreduce %r1 {mgmt.mgmt = #mgmt.mgmt<level = 1, scale = 4>} : f32
      secret.yield %r2 : f32
    } -> (!secret.secret<f32> {mgmt.mgmt = #mgmt.mgmt<level = 1, scale = 4>})
    return %out : !secret.secret<f32>
  }
}
