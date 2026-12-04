package runtime
import (
    "github.com/tuneinsight/lattigo/v6/core/rlwe"
    "github.com/tuneinsight/lattigo/v6/schemes/ckks"
)
func Matmul4_base(evaluator *ckks.Evaluator, _ ckks.Parameters, _ *ckks.Encoder, ct *rlwe.Ciphertext, ct1 *rlwe.Ciphertext, ct2 *rlwe.Ciphertext, ct3 *rlwe.Ciphertext, ct4 *rlwe.Ciphertext, ct5 *rlwe.Ciphertext, ct6 *rlwe.Ciphertext, ct7 *rlwe.Ciphertext, ct8 *rlwe.Ciphertext, ct9 *rlwe.Ciphertext, ct10 *rlwe.Ciphertext, ct11 *rlwe.Ciphertext, ct12 *rlwe.Ciphertext, ct13 *rlwe.Ciphertext, ct14 *rlwe.Ciphertext, ct15 *rlwe.Ciphertext, ct16 *rlwe.Ciphertext, ct17 *rlwe.Ciphertext, ct18 *rlwe.Ciphertext, ct19 *rlwe.Ciphertext, ct20 *rlwe.Ciphertext, ct21 *rlwe.Ciphertext, ct22 *rlwe.Ciphertext, ct23 *rlwe.Ciphertext, ct24 *rlwe.Ciphertext, ct25 *rlwe.Ciphertext, ct26 *rlwe.Ciphertext, ct27 *rlwe.Ciphertext, ct28 *rlwe.Ciphertext, ct29 *rlwe.Ciphertext, ct30 *rlwe.Ciphertext, ct31 *rlwe.Ciphertext) (*rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext) {
  ct32, err0 := evaluator.MulNew(ct, ct16)
  if err0 != nil {
    panic(err0)
  }
  err1 := evaluator.Relinearize(ct32, ct32)
  if err1 != nil {
    panic(err1)
  }
  err2 := evaluator.Rescale(ct32, ct32)
  if err2 != nil {
    panic(err2)
  }
  ct35, err3 := evaluator.MulNew(ct1, ct20)
  if err3 != nil {
    panic(err3)
  }
  err4 := evaluator.Relinearize(ct35, ct35)
  if err4 != nil {
    panic(err4)
  }
  err5 := evaluator.Rescale(ct35, ct35)
  if err5 != nil {
    panic(err5)
  }
  ct38, err6 := evaluator.MulNew(ct2, ct24)
  if err6 != nil {
    panic(err6)
  }
  err7 := evaluator.Relinearize(ct38, ct38)
  if err7 != nil {
    panic(err7)
  }
  err8 := evaluator.Rescale(ct38, ct38)
  if err8 != nil {
    panic(err8)
  }
  ct41, err9 := evaluator.MulNew(ct3, ct28)
  if err9 != nil {
    panic(err9)
  }
  err10 := evaluator.Relinearize(ct41, ct41)
  if err10 != nil {
    panic(err10)
  }
  err11 := evaluator.Rescale(ct41, ct41)
  if err11 != nil {
    panic(err11)
  }
  err12 := evaluator.Add(ct32, ct35, ct32)
  if err12 != nil {
    panic(err12)
  }
  err13 := evaluator.Add(ct38, ct41, ct35)
  if err13 != nil {
    panic(err13)
  }
  err14 := evaluator.Add(ct32, ct35, ct32)
  if err14 != nil {
    panic(err14)
  }
  ct47, err15 := evaluator.MulNew(ct, ct17)
  if err15 != nil {
    panic(err15)
  }
  err16 := evaluator.Relinearize(ct47, ct47)
  if err16 != nil {
    panic(err16)
  }
  err17 := evaluator.Rescale(ct47, ct35)
  if err17 != nil {
    panic(err17)
  }
  err18 := evaluator.Mul(ct1, ct21, ct47)
  if err18 != nil {
    panic(err18)
  }
  err19 := evaluator.Relinearize(ct47, ct47)
  if err19 != nil {
    panic(err19)
  }
  err20 := evaluator.Rescale(ct47, ct38)
  if err20 != nil {
    panic(err20)
  }
  err21 := evaluator.Mul(ct2, ct25, ct47)
  if err21 != nil {
    panic(err21)
  }
  err22 := evaluator.Relinearize(ct47, ct47)
  if err22 != nil {
    panic(err22)
  }
  err23 := evaluator.Rescale(ct47, ct41)
  if err23 != nil {
    panic(err23)
  }
  err24 := evaluator.Mul(ct3, ct29, ct47)
  if err24 != nil {
    panic(err24)
  }
  err25 := evaluator.Relinearize(ct47, ct47)
  if err25 != nil {
    panic(err25)
  }
  err26 := evaluator.Rescale(ct47, ct47)
  if err26 != nil {
    panic(err26)
  }
  err27 := evaluator.Add(ct35, ct38, ct35)
  if err27 != nil {
    panic(err27)
  }
  err28 := evaluator.Add(ct41, ct47, ct38)
  if err28 != nil {
    panic(err28)
  }
  err29 := evaluator.Add(ct35, ct38, ct35)
  if err29 != nil {
    panic(err29)
  }
  ct62, err30 := evaluator.MulNew(ct, ct18)
  if err30 != nil {
    panic(err30)
  }
  err31 := evaluator.Relinearize(ct62, ct62)
  if err31 != nil {
    panic(err31)
  }
  err32 := evaluator.Rescale(ct62, ct38)
  if err32 != nil {
    panic(err32)
  }
  err33 := evaluator.Mul(ct1, ct22, ct62)
  if err33 != nil {
    panic(err33)
  }
  err34 := evaluator.Relinearize(ct62, ct62)
  if err34 != nil {
    panic(err34)
  }
  err35 := evaluator.Rescale(ct62, ct41)
  if err35 != nil {
    panic(err35)
  }
  err36 := evaluator.Mul(ct2, ct26, ct62)
  if err36 != nil {
    panic(err36)
  }
  err37 := evaluator.Relinearize(ct62, ct62)
  if err37 != nil {
    panic(err37)
  }
  err38 := evaluator.Rescale(ct62, ct47)
  if err38 != nil {
    panic(err38)
  }
  err39 := evaluator.Mul(ct3, ct30, ct62)
  if err39 != nil {
    panic(err39)
  }
  err40 := evaluator.Relinearize(ct62, ct62)
  if err40 != nil {
    panic(err40)
  }
  err41 := evaluator.Rescale(ct62, ct62)
  if err41 != nil {
    panic(err41)
  }
  err42 := evaluator.Add(ct38, ct41, ct38)
  if err42 != nil {
    panic(err42)
  }
  err43 := evaluator.Add(ct47, ct62, ct41)
  if err43 != nil {
    panic(err43)
  }
  err44 := evaluator.Add(ct38, ct41, ct38)
  if err44 != nil {
    panic(err44)
  }
  ct77, err45 := evaluator.MulNew(ct, ct19)
  if err45 != nil {
    panic(err45)
  }
  err46 := evaluator.Relinearize(ct77, ct77)
  if err46 != nil {
    panic(err46)
  }
  err47 := evaluator.Rescale(ct77, ct41)
  if err47 != nil {
    panic(err47)
  }
  err48 := evaluator.Mul(ct1, ct23, ct77)
  if err48 != nil {
    panic(err48)
  }
  err49 := evaluator.Relinearize(ct77, ct77)
  if err49 != nil {
    panic(err49)
  }
  err50 := evaluator.Rescale(ct77, ct47)
  if err50 != nil {
    panic(err50)
  }
  err51 := evaluator.Mul(ct2, ct27, ct77)
  if err51 != nil {
    panic(err51)
  }
  err52 := evaluator.Relinearize(ct77, ct77)
  if err52 != nil {
    panic(err52)
  }
  err53 := evaluator.Rescale(ct77, ct62)
  if err53 != nil {
    panic(err53)
  }
  err54 := evaluator.Mul(ct3, ct31, ct77)
  if err54 != nil {
    panic(err54)
  }
  err55 := evaluator.Relinearize(ct77, ct77)
  if err55 != nil {
    panic(err55)
  }
  err56 := evaluator.Rescale(ct77, ct77)
  if err56 != nil {
    panic(err56)
  }
  err57 := evaluator.Add(ct41, ct47, ct41)
  if err57 != nil {
    panic(err57)
  }
  err58 := evaluator.Add(ct62, ct77, ct47)
  if err58 != nil {
    panic(err58)
  }
  err59 := evaluator.Add(ct41, ct47, ct41)
  if err59 != nil {
    panic(err59)
  }
  ct92, err60 := evaluator.MulNew(ct4, ct16)
  if err60 != nil {
    panic(err60)
  }
  err61 := evaluator.Relinearize(ct92, ct92)
  if err61 != nil {
    panic(err61)
  }
  err62 := evaluator.Rescale(ct92, ct47)
  if err62 != nil {
    panic(err62)
  }
  err63 := evaluator.Mul(ct5, ct20, ct92)
  if err63 != nil {
    panic(err63)
  }
  err64 := evaluator.Relinearize(ct92, ct92)
  if err64 != nil {
    panic(err64)
  }
  err65 := evaluator.Rescale(ct92, ct62)
  if err65 != nil {
    panic(err65)
  }
  err66 := evaluator.Mul(ct6, ct24, ct92)
  if err66 != nil {
    panic(err66)
  }
  err67 := evaluator.Relinearize(ct92, ct92)
  if err67 != nil {
    panic(err67)
  }
  err68 := evaluator.Rescale(ct92, ct77)
  if err68 != nil {
    panic(err68)
  }
  err69 := evaluator.Mul(ct7, ct28, ct92)
  if err69 != nil {
    panic(err69)
  }
  err70 := evaluator.Relinearize(ct92, ct92)
  if err70 != nil {
    panic(err70)
  }
  err71 := evaluator.Rescale(ct92, ct92)
  if err71 != nil {
    panic(err71)
  }
  err72 := evaluator.Add(ct47, ct62, ct47)
  if err72 != nil {
    panic(err72)
  }
  err73 := evaluator.Add(ct77, ct92, ct62)
  if err73 != nil {
    panic(err73)
  }
  err74 := evaluator.Add(ct47, ct62, ct47)
  if err74 != nil {
    panic(err74)
  }
  ct107, err75 := evaluator.MulNew(ct4, ct17)
  if err75 != nil {
    panic(err75)
  }
  err76 := evaluator.Relinearize(ct107, ct107)
  if err76 != nil {
    panic(err76)
  }
  err77 := evaluator.Rescale(ct107, ct62)
  if err77 != nil {
    panic(err77)
  }
  err78 := evaluator.Mul(ct5, ct21, ct107)
  if err78 != nil {
    panic(err78)
  }
  err79 := evaluator.Relinearize(ct107, ct107)
  if err79 != nil {
    panic(err79)
  }
  err80 := evaluator.Rescale(ct107, ct77)
  if err80 != nil {
    panic(err80)
  }
  err81 := evaluator.Mul(ct6, ct25, ct107)
  if err81 != nil {
    panic(err81)
  }
  err82 := evaluator.Relinearize(ct107, ct107)
  if err82 != nil {
    panic(err82)
  }
  err83 := evaluator.Rescale(ct107, ct92)
  if err83 != nil {
    panic(err83)
  }
  err84 := evaluator.Mul(ct7, ct29, ct107)
  if err84 != nil {
    panic(err84)
  }
  err85 := evaluator.Relinearize(ct107, ct107)
  if err85 != nil {
    panic(err85)
  }
  err86 := evaluator.Rescale(ct107, ct107)
  if err86 != nil {
    panic(err86)
  }
  err87 := evaluator.Add(ct62, ct77, ct62)
  if err87 != nil {
    panic(err87)
  }
  err88 := evaluator.Add(ct92, ct107, ct77)
  if err88 != nil {
    panic(err88)
  }
  err89 := evaluator.Add(ct62, ct77, ct62)
  if err89 != nil {
    panic(err89)
  }
  ct122, err90 := evaluator.MulNew(ct4, ct18)
  if err90 != nil {
    panic(err90)
  }
  err91 := evaluator.Relinearize(ct122, ct122)
  if err91 != nil {
    panic(err91)
  }
  err92 := evaluator.Rescale(ct122, ct77)
  if err92 != nil {
    panic(err92)
  }
  err93 := evaluator.Mul(ct5, ct22, ct122)
  if err93 != nil {
    panic(err93)
  }
  err94 := evaluator.Relinearize(ct122, ct122)
  if err94 != nil {
    panic(err94)
  }
  err95 := evaluator.Rescale(ct122, ct92)
  if err95 != nil {
    panic(err95)
  }
  err96 := evaluator.Mul(ct6, ct26, ct122)
  if err96 != nil {
    panic(err96)
  }
  err97 := evaluator.Relinearize(ct122, ct122)
  if err97 != nil {
    panic(err97)
  }
  err98 := evaluator.Rescale(ct122, ct107)
  if err98 != nil {
    panic(err98)
  }
  err99 := evaluator.Mul(ct7, ct30, ct122)
  if err99 != nil {
    panic(err99)
  }
  err100 := evaluator.Relinearize(ct122, ct122)
  if err100 != nil {
    panic(err100)
  }
  err101 := evaluator.Rescale(ct122, ct122)
  if err101 != nil {
    panic(err101)
  }
  err102 := evaluator.Add(ct77, ct92, ct77)
  if err102 != nil {
    panic(err102)
  }
  err103 := evaluator.Add(ct107, ct122, ct92)
  if err103 != nil {
    panic(err103)
  }
  err104 := evaluator.Add(ct77, ct92, ct77)
  if err104 != nil {
    panic(err104)
  }
  ct137, err105 := evaluator.MulNew(ct4, ct19)
  if err105 != nil {
    panic(err105)
  }
  err106 := evaluator.Relinearize(ct137, ct137)
  if err106 != nil {
    panic(err106)
  }
  err107 := evaluator.Rescale(ct137, ct92)
  if err107 != nil {
    panic(err107)
  }
  err108 := evaluator.Mul(ct5, ct23, ct137)
  if err108 != nil {
    panic(err108)
  }
  err109 := evaluator.Relinearize(ct137, ct137)
  if err109 != nil {
    panic(err109)
  }
  err110 := evaluator.Rescale(ct137, ct107)
  if err110 != nil {
    panic(err110)
  }
  err111 := evaluator.Mul(ct6, ct27, ct137)
  if err111 != nil {
    panic(err111)
  }
  err112 := evaluator.Relinearize(ct137, ct137)
  if err112 != nil {
    panic(err112)
  }
  err113 := evaluator.Rescale(ct137, ct122)
  if err113 != nil {
    panic(err113)
  }
  err114 := evaluator.Mul(ct7, ct31, ct137)
  if err114 != nil {
    panic(err114)
  }
  err115 := evaluator.Relinearize(ct137, ct137)
  if err115 != nil {
    panic(err115)
  }
  err116 := evaluator.Rescale(ct137, ct137)
  if err116 != nil {
    panic(err116)
  }
  err117 := evaluator.Add(ct92, ct107, ct92)
  if err117 != nil {
    panic(err117)
  }
  err118 := evaluator.Add(ct122, ct137, ct107)
  if err118 != nil {
    panic(err118)
  }
  err119 := evaluator.Add(ct92, ct107, ct92)
  if err119 != nil {
    panic(err119)
  }
  ct152, err120 := evaluator.MulNew(ct8, ct16)
  if err120 != nil {
    panic(err120)
  }
  err121 := evaluator.Relinearize(ct152, ct152)
  if err121 != nil {
    panic(err121)
  }
  err122 := evaluator.Rescale(ct152, ct107)
  if err122 != nil {
    panic(err122)
  }
  err123 := evaluator.Mul(ct9, ct20, ct152)
  if err123 != nil {
    panic(err123)
  }
  err124 := evaluator.Relinearize(ct152, ct152)
  if err124 != nil {
    panic(err124)
  }
  err125 := evaluator.Rescale(ct152, ct122)
  if err125 != nil {
    panic(err125)
  }
  err126 := evaluator.Mul(ct10, ct24, ct152)
  if err126 != nil {
    panic(err126)
  }
  err127 := evaluator.Relinearize(ct152, ct152)
  if err127 != nil {
    panic(err127)
  }
  err128 := evaluator.Rescale(ct152, ct137)
  if err128 != nil {
    panic(err128)
  }
  err129 := evaluator.Mul(ct11, ct28, ct152)
  if err129 != nil {
    panic(err129)
  }
  err130 := evaluator.Relinearize(ct152, ct152)
  if err130 != nil {
    panic(err130)
  }
  err131 := evaluator.Rescale(ct152, ct152)
  if err131 != nil {
    panic(err131)
  }
  err132 := evaluator.Add(ct107, ct122, ct107)
  if err132 != nil {
    panic(err132)
  }
  err133 := evaluator.Add(ct137, ct152, ct122)
  if err133 != nil {
    panic(err133)
  }
  err134 := evaluator.Add(ct107, ct122, ct107)
  if err134 != nil {
    panic(err134)
  }
  ct167, err135 := evaluator.MulNew(ct8, ct17)
  if err135 != nil {
    panic(err135)
  }
  err136 := evaluator.Relinearize(ct167, ct167)
  if err136 != nil {
    panic(err136)
  }
  err137 := evaluator.Rescale(ct167, ct122)
  if err137 != nil {
    panic(err137)
  }
  err138 := evaluator.Mul(ct9, ct21, ct167)
  if err138 != nil {
    panic(err138)
  }
  err139 := evaluator.Relinearize(ct167, ct167)
  if err139 != nil {
    panic(err139)
  }
  err140 := evaluator.Rescale(ct167, ct137)
  if err140 != nil {
    panic(err140)
  }
  err141 := evaluator.Mul(ct10, ct25, ct167)
  if err141 != nil {
    panic(err141)
  }
  err142 := evaluator.Relinearize(ct167, ct167)
  if err142 != nil {
    panic(err142)
  }
  err143 := evaluator.Rescale(ct167, ct152)
  if err143 != nil {
    panic(err143)
  }
  err144 := evaluator.Mul(ct11, ct29, ct167)
  if err144 != nil {
    panic(err144)
  }
  err145 := evaluator.Relinearize(ct167, ct167)
  if err145 != nil {
    panic(err145)
  }
  err146 := evaluator.Rescale(ct167, ct167)
  if err146 != nil {
    panic(err146)
  }
  err147 := evaluator.Add(ct122, ct137, ct122)
  if err147 != nil {
    panic(err147)
  }
  err148 := evaluator.Add(ct152, ct167, ct137)
  if err148 != nil {
    panic(err148)
  }
  err149 := evaluator.Add(ct122, ct137, ct122)
  if err149 != nil {
    panic(err149)
  }
  ct182, err150 := evaluator.MulNew(ct8, ct18)
  if err150 != nil {
    panic(err150)
  }
  err151 := evaluator.Relinearize(ct182, ct182)
  if err151 != nil {
    panic(err151)
  }
  err152 := evaluator.Rescale(ct182, ct137)
  if err152 != nil {
    panic(err152)
  }
  err153 := evaluator.Mul(ct9, ct22, ct182)
  if err153 != nil {
    panic(err153)
  }
  err154 := evaluator.Relinearize(ct182, ct182)
  if err154 != nil {
    panic(err154)
  }
  err155 := evaluator.Rescale(ct182, ct152)
  if err155 != nil {
    panic(err155)
  }
  err156 := evaluator.Mul(ct10, ct26, ct182)
  if err156 != nil {
    panic(err156)
  }
  err157 := evaluator.Relinearize(ct182, ct182)
  if err157 != nil {
    panic(err157)
  }
  err158 := evaluator.Rescale(ct182, ct167)
  if err158 != nil {
    panic(err158)
  }
  err159 := evaluator.Mul(ct11, ct30, ct182)
  if err159 != nil {
    panic(err159)
  }
  err160 := evaluator.Relinearize(ct182, ct182)
  if err160 != nil {
    panic(err160)
  }
  err161 := evaluator.Rescale(ct182, ct182)
  if err161 != nil {
    panic(err161)
  }
  err162 := evaluator.Add(ct137, ct152, ct137)
  if err162 != nil {
    panic(err162)
  }
  err163 := evaluator.Add(ct167, ct182, ct152)
  if err163 != nil {
    panic(err163)
  }
  err164 := evaluator.Add(ct137, ct152, ct137)
  if err164 != nil {
    panic(err164)
  }
  ct197, err165 := evaluator.MulNew(ct8, ct19)
  if err165 != nil {
    panic(err165)
  }
  err166 := evaluator.Relinearize(ct197, ct197)
  if err166 != nil {
    panic(err166)
  }
  err167 := evaluator.Rescale(ct197, ct152)
  if err167 != nil {
    panic(err167)
  }
  err168 := evaluator.Mul(ct9, ct23, ct197)
  if err168 != nil {
    panic(err168)
  }
  err169 := evaluator.Relinearize(ct197, ct197)
  if err169 != nil {
    panic(err169)
  }
  err170 := evaluator.Rescale(ct197, ct167)
  if err170 != nil {
    panic(err170)
  }
  err171 := evaluator.Mul(ct10, ct27, ct197)
  if err171 != nil {
    panic(err171)
  }
  err172 := evaluator.Relinearize(ct197, ct197)
  if err172 != nil {
    panic(err172)
  }
  err173 := evaluator.Rescale(ct197, ct182)
  if err173 != nil {
    panic(err173)
  }
  err174 := evaluator.Mul(ct11, ct31, ct197)
  if err174 != nil {
    panic(err174)
  }
  err175 := evaluator.Relinearize(ct197, ct197)
  if err175 != nil {
    panic(err175)
  }
  err176 := evaluator.Rescale(ct197, ct197)
  if err176 != nil {
    panic(err176)
  }
  err177 := evaluator.Add(ct152, ct167, ct152)
  if err177 != nil {
    panic(err177)
  }
  err178 := evaluator.Add(ct182, ct197, ct167)
  if err178 != nil {
    panic(err178)
  }
  err179 := evaluator.Add(ct152, ct167, ct152)
  if err179 != nil {
    panic(err179)
  }
  ct212, err180 := evaluator.MulNew(ct12, ct16)
  if err180 != nil {
    panic(err180)
  }
  err181 := evaluator.Relinearize(ct212, ct212)
  if err181 != nil {
    panic(err181)
  }
  err182 := evaluator.Rescale(ct212, ct167)
  if err182 != nil {
    panic(err182)
  }
  err183 := evaluator.Mul(ct13, ct20, ct212)
  if err183 != nil {
    panic(err183)
  }
  err184 := evaluator.Relinearize(ct212, ct212)
  if err184 != nil {
    panic(err184)
  }
  err185 := evaluator.Rescale(ct212, ct182)
  if err185 != nil {
    panic(err185)
  }
  err186 := evaluator.Mul(ct14, ct24, ct212)
  if err186 != nil {
    panic(err186)
  }
  err187 := evaluator.Relinearize(ct212, ct212)
  if err187 != nil {
    panic(err187)
  }
  err188 := evaluator.Rescale(ct212, ct197)
  if err188 != nil {
    panic(err188)
  }
  err189 := evaluator.Mul(ct15, ct28, ct212)
  if err189 != nil {
    panic(err189)
  }
  err190 := evaluator.Relinearize(ct212, ct212)
  if err190 != nil {
    panic(err190)
  }
  err191 := evaluator.Rescale(ct212, ct212)
  if err191 != nil {
    panic(err191)
  }
  err192 := evaluator.Add(ct167, ct182, ct167)
  if err192 != nil {
    panic(err192)
  }
  err193 := evaluator.Add(ct197, ct212, ct182)
  if err193 != nil {
    panic(err193)
  }
  err194 := evaluator.Add(ct167, ct182, ct167)
  if err194 != nil {
    panic(err194)
  }
  ct227, err195 := evaluator.MulNew(ct12, ct17)
  if err195 != nil {
    panic(err195)
  }
  err196 := evaluator.Relinearize(ct227, ct227)
  if err196 != nil {
    panic(err196)
  }
  err197 := evaluator.Rescale(ct227, ct182)
  if err197 != nil {
    panic(err197)
  }
  err198 := evaluator.Mul(ct13, ct21, ct227)
  if err198 != nil {
    panic(err198)
  }
  err199 := evaluator.Relinearize(ct227, ct227)
  if err199 != nil {
    panic(err199)
  }
  err200 := evaluator.Rescale(ct227, ct197)
  if err200 != nil {
    panic(err200)
  }
  err201 := evaluator.Mul(ct14, ct25, ct227)
  if err201 != nil {
    panic(err201)
  }
  err202 := evaluator.Relinearize(ct227, ct227)
  if err202 != nil {
    panic(err202)
  }
  err203 := evaluator.Rescale(ct227, ct212)
  if err203 != nil {
    panic(err203)
  }
  err204 := evaluator.Mul(ct15, ct29, ct227)
  if err204 != nil {
    panic(err204)
  }
  err205 := evaluator.Relinearize(ct227, ct227)
  if err205 != nil {
    panic(err205)
  }
  err206 := evaluator.Rescale(ct227, ct227)
  if err206 != nil {
    panic(err206)
  }
  err207 := evaluator.Add(ct182, ct197, ct182)
  if err207 != nil {
    panic(err207)
  }
  err208 := evaluator.Add(ct212, ct227, ct197)
  if err208 != nil {
    panic(err208)
  }
  err209 := evaluator.Add(ct182, ct197, ct182)
  if err209 != nil {
    panic(err209)
  }
  ct242, err210 := evaluator.MulNew(ct12, ct18)
  if err210 != nil {
    panic(err210)
  }
  err211 := evaluator.Relinearize(ct242, ct242)
  if err211 != nil {
    panic(err211)
  }
  err212 := evaluator.Rescale(ct242, ct197)
  if err212 != nil {
    panic(err212)
  }
  err213 := evaluator.Mul(ct13, ct22, ct242)
  if err213 != nil {
    panic(err213)
  }
  err214 := evaluator.Relinearize(ct242, ct242)
  if err214 != nil {
    panic(err214)
  }
  err215 := evaluator.Rescale(ct242, ct212)
  if err215 != nil {
    panic(err215)
  }
  err216 := evaluator.Mul(ct14, ct26, ct242)
  if err216 != nil {
    panic(err216)
  }
  err217 := evaluator.Relinearize(ct242, ct242)
  if err217 != nil {
    panic(err217)
  }
  err218 := evaluator.Rescale(ct242, ct227)
  if err218 != nil {
    panic(err218)
  }
  err219 := evaluator.Mul(ct15, ct30, ct242)
  if err219 != nil {
    panic(err219)
  }
  err220 := evaluator.Relinearize(ct242, ct242)
  if err220 != nil {
    panic(err220)
  }
  err221 := evaluator.Rescale(ct242, ct242)
  if err221 != nil {
    panic(err221)
  }
  err222 := evaluator.Add(ct197, ct212, ct197)
  if err222 != nil {
    panic(err222)
  }
  err223 := evaluator.Add(ct227, ct242, ct212)
  if err223 != nil {
    panic(err223)
  }
  err224 := evaluator.Add(ct197, ct212, ct197)
  if err224 != nil {
    panic(err224)
  }
  ct257, err225 := evaluator.MulNew(ct12, ct19)
  if err225 != nil {
    panic(err225)
  }
  err226 := evaluator.Relinearize(ct257, ct257)
  if err226 != nil {
    panic(err226)
  }
  err227 := evaluator.Rescale(ct257, ct212)
  if err227 != nil {
    panic(err227)
  }
  err228 := evaluator.Mul(ct13, ct23, ct257)
  if err228 != nil {
    panic(err228)
  }
  err229 := evaluator.Relinearize(ct257, ct257)
  if err229 != nil {
    panic(err229)
  }
  err230 := evaluator.Rescale(ct257, ct227)
  if err230 != nil {
    panic(err230)
  }
  err231 := evaluator.Mul(ct14, ct27, ct257)
  if err231 != nil {
    panic(err231)
  }
  err232 := evaluator.Relinearize(ct257, ct257)
  if err232 != nil {
    panic(err232)
  }
  err233 := evaluator.Rescale(ct257, ct242)
  if err233 != nil {
    panic(err233)
  }
  err234 := evaluator.Mul(ct15, ct31, ct257)
  if err234 != nil {
    panic(err234)
  }
  err235 := evaluator.Relinearize(ct257, ct257)
  if err235 != nil {
    panic(err235)
  }
  err236 := evaluator.Rescale(ct257, ct257)
  if err236 != nil {
    panic(err236)
  }
  err237 := evaluator.Add(ct212, ct227, ct212)
  if err237 != nil {
    panic(err237)
  }
  err238 := evaluator.Add(ct242, ct257, ct227)
  if err238 != nil {
    panic(err238)
  }
  err239 := evaluator.Add(ct212, ct227, ct212)
  if err239 != nil {
    panic(err239)
  }
  return ct32, ct35, ct38, ct41, ct47, ct62, ct77, ct92, ct107, ct122, ct137, ct152, ct167, ct182, ct197, ct212
}
func Matmul4_base__configure() (*ckks.Evaluator, ckks.Parameters, *ckks.Encoder, *rlwe.Encryptor, *rlwe.Decryptor) {
  param, err240 := ckks.NewParametersFromLiteral(ckks.ParametersLiteral{
    LogN: 14,
    Q: []uint64{36028797017456641, 35184372744193, 35184371138561, 35184372121601},
    P: []uint64{1152921504607338497, 1152921504608747521},
    LogDefaultScale: 45,
  })
  if err240 != nil {
    panic(err240)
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
