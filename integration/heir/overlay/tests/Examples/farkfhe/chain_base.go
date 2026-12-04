package runtime
import (
    "github.com/tuneinsight/lattigo/v6/circuits/ckks/bootstrapping"
    "github.com/tuneinsight/lattigo/v6/core/rlwe"
    "github.com/tuneinsight/lattigo/v6/schemes/ckks"
    "github.com/tuneinsight/lattigo/v6/utils"
)
func Chain_base(bootstrapping_evaluator *bootstrapping.Evaluator, evaluator *ckks.Evaluator, _ ckks.Parameters, _ *ckks.Encoder, ct *rlwe.Ciphertext) (*rlwe.Ciphertext) {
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
  ct5, err4 := bootstrapping_evaluator.Bootstrap(ct1.CopyNew())
  if err4 != nil {
    panic(err4)
  }
  err5 := evaluator.Mul(ct5, ct5, ct5)
  if err5 != nil {
    panic(err5)
  }
  err6 := evaluator.Relinearize(ct5, ct5)
  if err6 != nil {
    panic(err6)
  }
  err7 := evaluator.Rescale(ct5, ct1)
  if err7 != nil {
    panic(err7)
  }
  err8 := evaluator.Add(ct1, ct1, ct1)
  if err8 != nil {
    panic(err8)
  }
  ct10, err9 := bootstrapping_evaluator.Bootstrap(ct1.CopyNew())
  if err9 != nil {
    panic(err9)
  }
  err10 := evaluator.Mul(ct10, ct10, ct5)
  if err10 != nil {
    panic(err10)
  }
  err11 := evaluator.Relinearize(ct5, ct5)
  if err11 != nil {
    panic(err11)
  }
  err12 := evaluator.Rescale(ct5, ct1)
  if err12 != nil {
    panic(err12)
  }
  err13 := evaluator.Add(ct1, ct1, ct1)
  if err13 != nil {
    panic(err13)
  }
  ct15, err14 := bootstrapping_evaluator.Bootstrap(ct1.CopyNew())
  if err14 != nil {
    panic(err14)
  }
  err15 := evaluator.Mul(ct15, ct15, ct5)
  if err15 != nil {
    panic(err15)
  }
  err16 := evaluator.Relinearize(ct5, ct5)
  if err16 != nil {
    panic(err16)
  }
  err17 := evaluator.Rescale(ct5, ct1)
  if err17 != nil {
    panic(err17)
  }
  err18 := evaluator.Add(ct1, ct1, ct1)
  if err18 != nil {
    panic(err18)
  }
  ct20, err19 := bootstrapping_evaluator.Bootstrap(ct1.CopyNew())
  if err19 != nil {
    panic(err19)
  }
  return ct20
}
func Chain_base__configure() (*bootstrapping.Evaluator, *ckks.Evaluator, ckks.Parameters, *ckks.Encoder, *rlwe.Encryptor, *rlwe.Decryptor) {
  param, err20 := ckks.NewParametersFromLiteral(ckks.ParametersLiteral{
    LogN: 14,
    Q: []uint64{36028797017456641, 35184372744193, 35184371138561, 35184372121601},
    P: []uint64{1152921504607338497, 1152921504608747521},
    LogDefaultScale: 45,
  })
  if err20 != nil {
    panic(err20)
  }
  encoder := ckks.NewEncoder(param)
  kgen := rlwe.NewKeyGenerator(param)
  sk, pk := kgen.GenKeyPairNew()
  encryptor := rlwe.NewEncryptor(param, pk)
  decryptor := rlwe.NewDecryptor(param, sk)
  rk := kgen.GenRelinearizationKeyNew(sk)
  ekset := rlwe.NewMemEvaluationKeySet(rk)
  bootstrapping_param, err28 := bootstrapping.NewParametersFromLiteral(param, bootstrapping.ParametersLiteral{
    LogN: utils.Pointy(14),
  })
  if err28 != nil {
    panic(err28)
  }
  bootstrapping_eval_keys, _, err29 := bootstrapping_param.GenEvaluationKeys(sk)
  if err29 != nil {
    panic(err29)
  }
  bootstrapping_evaluator, err31 := bootstrapping.NewEvaluator(bootstrapping_param, bootstrapping_eval_keys)
  if err31 != nil {
    panic(err31)
  }
  evaluator := ckks.NewEvaluator(param, ekset)
  return bootstrapping_evaluator, evaluator, param, encoder, encryptor, decryptor
}
