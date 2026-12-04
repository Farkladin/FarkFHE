package runtime
import (
    "github.com/tuneinsight/lattigo/v6/core/rlwe"
    "github.com/tuneinsight/lattigo/v6/schemes/ckks"
)
func Matmul2_base(evaluator *ckks.Evaluator, _ ckks.Parameters, _ *ckks.Encoder, ct *rlwe.Ciphertext, ct1 *rlwe.Ciphertext, ct2 *rlwe.Ciphertext, ct3 *rlwe.Ciphertext, ct4 *rlwe.Ciphertext, ct5 *rlwe.Ciphertext, ct6 *rlwe.Ciphertext, ct7 *rlwe.Ciphertext) (*rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext) {
  ct8, err0 := evaluator.MulNew(ct, ct4)
  if err0 != nil {
    panic(err0)
  }
  err1 := evaluator.Relinearize(ct8, ct8)
  if err1 != nil {
    panic(err1)
  }
  err2 := evaluator.Rescale(ct8, ct8)
  if err2 != nil {
    panic(err2)
  }
  ct11, err3 := evaluator.MulNew(ct1, ct6)
  if err3 != nil {
    panic(err3)
  }
  err4 := evaluator.Relinearize(ct11, ct11)
  if err4 != nil {
    panic(err4)
  }
  err5 := evaluator.Rescale(ct11, ct11)
  if err5 != nil {
    panic(err5)
  }
  err6 := evaluator.Add(ct8, ct11, ct8)
  if err6 != nil {
    panic(err6)
  }
  ct15, err7 := evaluator.MulNew(ct, ct5)
  if err7 != nil {
    panic(err7)
  }
  err8 := evaluator.Relinearize(ct15, ct15)
  if err8 != nil {
    panic(err8)
  }
  err9 := evaluator.Rescale(ct15, ct11)
  if err9 != nil {
    panic(err9)
  }
  err10 := evaluator.Mul(ct1, ct7, ct15)
  if err10 != nil {
    panic(err10)
  }
  err11 := evaluator.Relinearize(ct15, ct15)
  if err11 != nil {
    panic(err11)
  }
  err12 := evaluator.Rescale(ct15, ct15)
  if err12 != nil {
    panic(err12)
  }
  err13 := evaluator.Add(ct11, ct15, ct11)
  if err13 != nil {
    panic(err13)
  }
  ct22, err14 := evaluator.MulNew(ct2, ct4)
  if err14 != nil {
    panic(err14)
  }
  err15 := evaluator.Relinearize(ct22, ct22)
  if err15 != nil {
    panic(err15)
  }
  err16 := evaluator.Rescale(ct22, ct15)
  if err16 != nil {
    panic(err16)
  }
  err17 := evaluator.Mul(ct3, ct6, ct22)
  if err17 != nil {
    panic(err17)
  }
  err18 := evaluator.Relinearize(ct22, ct22)
  if err18 != nil {
    panic(err18)
  }
  err19 := evaluator.Rescale(ct22, ct22)
  if err19 != nil {
    panic(err19)
  }
  err20 := evaluator.Add(ct15, ct22, ct15)
  if err20 != nil {
    panic(err20)
  }
  ct29, err21 := evaluator.MulNew(ct2, ct5)
  if err21 != nil {
    panic(err21)
  }
  err22 := evaluator.Relinearize(ct29, ct29)
  if err22 != nil {
    panic(err22)
  }
  err23 := evaluator.Rescale(ct29, ct22)
  if err23 != nil {
    panic(err23)
  }
  err24 := evaluator.Mul(ct3, ct7, ct29)
  if err24 != nil {
    panic(err24)
  }
  err25 := evaluator.Relinearize(ct29, ct29)
  if err25 != nil {
    panic(err25)
  }
  err26 := evaluator.Rescale(ct29, ct29)
  if err26 != nil {
    panic(err26)
  }
  err27 := evaluator.Add(ct22, ct29, ct22)
  if err27 != nil {
    panic(err27)
  }
  return ct8, ct11, ct15, ct22
}
func Matmul2_base__configure() (*ckks.Evaluator, ckks.Parameters, *ckks.Encoder, *rlwe.Encryptor, *rlwe.Decryptor) {
  param, err28 := ckks.NewParametersFromLiteral(ckks.ParametersLiteral{
    LogN: 14,
    Q: []uint64{36028797017456641, 35184372744193, 35184371138561, 35184372121601},
    P: []uint64{1152921504607338497, 1152921504608747521},
    LogDefaultScale: 45,
  })
  if err28 != nil {
    panic(err28)
  }
  encoder := ckks.NewEncoder(param)
  kgen := rlwe.NewKeyGenerator(param)
  sk, pk := kgen.GenKeyPairNew()
  encryptor := rlwe.NewEncryptor(param, pk)
  decryptor := rlwe.NewDecryptor(param, sk)
  rk := kgen.GenRelinearizationKeyNew(sk)
  ekset := rlwe.NewMemEvaluationKeySet(rk)
  evaluator := ckks.NewEvaluator(param, ekset)
  return evaluator, param, encoder, encryptor, decryptor
}
