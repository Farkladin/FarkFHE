package runtime
import (
    "github.com/tuneinsight/lattigo/v6/core/rlwe"
    "github.com/tuneinsight/lattigo/v6/schemes/ckks"
)
func Negate(evaluator *ckks.Evaluator, _ ckks.Parameters, _ *ckks.Encoder, ct *rlwe.Ciphertext) (*rlwe.Ciphertext) {
  ct1 := ct.CopyNew()

    for ct1_index := 0; ct1_index < len(ct1.Value); ct1_index++ {
      evaluator.GetRLWEParameters().RingQ().AtLevel(ct1.LevelQ()).Neg(ct1.Value[ct1_index], ct1.Value[ct1_index])
    }
  return ct1
}
func Negate__configure() (*ckks.Evaluator, ckks.Parameters, *ckks.Encoder, *rlwe.Encryptor, *rlwe.Decryptor) {
  param, err0 := ckks.NewParametersFromLiteral(ckks.ParametersLiteral{
    LogN: 14,
    Q: []uint64{36028797017456641, 35184372744193, 35184371138561, 35184372121601},
    P: []uint64{1152921504607338497, 1152921504608747521},
    LogDefaultScale: 45,
  })
  if err0 != nil {
    panic(err0)
  }
  encoder := ckks.NewEncoder(param)
  kgen := rlwe.NewKeyGenerator(param)
  sk, pk := kgen.GenKeyPairNew()
  encryptor := rlwe.NewEncryptor(param, pk)
  decryptor := rlwe.NewDecryptor(param, sk)
  evaluator := ckks.NewEvaluator(param, nil)
  return evaluator, param, encoder, encryptor, decryptor
}
