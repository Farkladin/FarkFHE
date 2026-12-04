package runtime
import (
    "github.com/tuneinsight/lattigo/v6/circuits/ckks/bootstrapping"
    "github.com/tuneinsight/lattigo/v6/core/rlwe"
    "github.com/tuneinsight/lattigo/v6/schemes/ckks"
    "github.com/tuneinsight/lattigo/v6/utils"
)
func Chain_joint(bootstrapping_evaluator *bootstrapping.Evaluator, evaluator *ckks.Evaluator, _ ckks.Parameters, _ *ckks.Encoder, ct *rlwe.Ciphertext) (*rlwe.Ciphertext) {
  ct1, err0 := evaluator.MulNew(ct, ct)
  if err0 != nil {
    panic(err0)
  }
  err1 := evaluator.Relinearize(ct1, ct1)
  if err1 != nil {
    panic(err1)
  }
  err2 := evaluator.Rescale(ct1, ct1)
  if err2 != nil {
    panic(err2)
  }
  err3 := evaluator.Add(ct1, ct1, ct1)
  if err3 != nil {
    panic(err3)
  }
  err4 := evaluator.Mul(ct1, ct1, ct1)
  if err4 != nil {
    panic(err4)
  }
  err5 := evaluator.Relinearize(ct1, ct1)
  if err5 != nil {
    panic(err5)
  }
  err6 := evaluator.Rescale(ct1, ct1)
  if err6 != nil {
    panic(err6)
  }
  err7 := evaluator.Add(ct1, ct1, ct1)
  if err7 != nil {
    panic(err7)
  }
  ct9, err8 := bootstrapping_evaluator.Bootstrap(ct1.CopyNew())
  if err8 != nil {
    panic(err8)
  }
  err9 := evaluator.Mul(ct9, ct9, ct9)
  if err9 != nil {
    panic(err9)
  }
  err10 := evaluator.Relinearize(ct9, ct9)
  if err10 != nil {
    panic(err10)
  }
  err11 := evaluator.Rescale(ct9, ct9)
  if err11 != nil {
    panic(err11)
  }
  err12 := evaluator.Add(ct9, ct9, ct9)
  if err12 != nil {
    panic(err12)
  }
  err13 := evaluator.Mul(ct9, ct9, ct9)
  if err13 != nil {
    panic(err13)
  }
  err14 := evaluator.Relinearize(ct9, ct9)
  if err14 != nil {
    panic(err14)
  }
  err15 := evaluator.Rescale(ct9, ct1)
  if err15 != nil {
    panic(err15)
  }
  err16 := evaluator.Add(ct1, ct1, ct1)
  if err16 != nil {
    panic(err16)
  }
  return ct1
}
func Chain_joint__configure() (*bootstrapping.Evaluator, *ckks.Evaluator, ckks.Parameters, *ckks.Encoder, *rlwe.Encryptor, *rlwe.Decryptor) {
  param, err17 := ckks.NewParametersFromLiteral(ckks.ParametersLiteral{
    LogN: 14,
    Q: []uint64{36028797017456641, 35184372744193, 35184371138561, 35184372121601},
    P: []uint64{1152921504607338497, 1152921504608747521},
    LogDefaultScale: 45,
  })
  if err17 != nil {
    panic(err17)
  }
  encoder := ckks.NewEncoder(param)
  kgen := rlwe.NewKeyGenerator(param)
  sk, pk := kgen.GenKeyPairNew()
  encryptor := rlwe.NewEncryptor(param, pk)
  decryptor := rlwe.NewDecryptor(param, sk)
  rk := kgen.GenRelinearizationKeyNew(sk)
  ekset := rlwe.NewMemEvaluationKeySet(rk)
  bootstrapping_param, err25 := bootstrapping.NewParametersFromLiteral(param, bootstrapping.ParametersLiteral{
    LogN: utils.Pointy(14),
  })
  if err25 != nil {
    panic(err25)
  }
  bootstrapping_eval_keys, _, err26 := bootstrapping_param.GenEvaluationKeys(sk)
  if err26 != nil {
    panic(err26)
  }
  bootstrapping_evaluator, err28 := bootstrapping.NewEvaluator(bootstrapping_param, bootstrapping_eval_keys)
  if err28 != nil {
    panic(err28)
  }
  evaluator := ckks.NewEvaluator(param, ekset)
  return bootstrapping_evaluator, evaluator, param, encoder, encryptor, decryptor
}
