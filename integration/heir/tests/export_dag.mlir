// RUN: farkfhe-opt %s --farkfhe-export-dag="function=network output=%t.json plain-scale=1" -o /dev/null
// RUN: FileCheck %s < %t.json
// CHECK: "op": "source"
// CHECK: "op": "mul_plain"
// CHECK: "plain_scale": 1
// CHECK: "op": "identity"
// CHECK: "op": "mul"
// CHECK: "outputs": [
// CHECK: 3

func.func @network(%x: !secret.secret<tensor<1x8xf64>>, %w: tensor<1x8xf64>) -> !secret.secret<tensor<1x8xf64>> {
  %result = secret.generic(%x: !secret.secret<tensor<1x8xf64>>) {
  ^body(%in: tensor<1x8xf64>):
    %weighted = arith.mulf %in, %w : tensor<1x8xf64>
    %biased = arith.addf %weighted, %w : tensor<1x8xf64>
    %squared = arith.mulf %biased, %biased : tensor<1x8xf64>
    secret.yield %squared : tensor<1x8xf64>
  } -> !secret.secret<tensor<1x8xf64>>
  return %result : !secret.secret<tensor<1x8xf64>>
}
