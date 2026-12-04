package runtime
import (
    "github.com/tuneinsight/lattigo/v6/core/rlwe"
    "github.com/tuneinsight/lattigo/v6/schemes/ckks"
)
func Matmul4_joint(evaluator *ckks.Evaluator, _ ckks.Parameters, _ *ckks.Encoder, ct *rlwe.Ciphertext, ct1 *rlwe.Ciphertext, ct2 *rlwe.Ciphertext, ct3 *rlwe.Ciphertext, ct4 *rlwe.Ciphertext, ct5 *rlwe.Ciphertext, ct6 *rlwe.Ciphertext, ct7 *rlwe.Ciphertext, ct8 *rlwe.Ciphertext, ct9 *rlwe.Ciphertext, ct10 *rlwe.Ciphertext, ct11 *rlwe.Ciphertext, ct12 *rlwe.Ciphertext, ct13 *rlwe.Ciphertext, ct14 *rlwe.Ciphertext, ct15 *rlwe.Ciphertext, ct16 *rlwe.Ciphertext, ct17 *rlwe.Ciphertext, ct18 *rlwe.Ciphertext, ct19 *rlwe.Ciphertext, ct20 *rlwe.Ciphertext, ct21 *rlwe.Ciphertext, ct22 *rlwe.Ciphertext, ct23 *rlwe.Ciphertext, ct24 *rlwe.Ciphertext, ct25 *rlwe.Ciphertext, ct26 *rlwe.Ciphertext, ct27 *rlwe.Ciphertext, ct28 *rlwe.Ciphertext, ct29 *rlwe.Ciphertext, ct30 *rlwe.Ciphertext, ct31 *rlwe.Ciphertext) (*rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext, *rlwe.Ciphertext) {
  ct32, err0 := evaluator.MulNew(ct, ct16)
  if err0 != nil {
    panic(err0)
  }
  err1 := evaluator.Relinearize(ct32, ct32)
  if err1 != nil {
    panic(err1)
  }
  ct34, err2 := evaluator.MulNew(ct1, ct20)
  if err2 != nil {
    panic(err2)
  }
  err3 := evaluator.Relinearize(ct34, ct34)
  if err3 != nil {
    panic(err3)
  }
  ct36, err4 := evaluator.MulNew(ct2, ct24)
  if err4 != nil {
    panic(err4)
  }
  err5 := evaluator.Relinearize(ct36, ct36)
  if err5 != nil {
    panic(err5)
  }
  ct38, err6 := evaluator.MulNew(ct3, ct28)
  if err6 != nil {
    panic(err6)
  }
  err7 := evaluator.Relinearize(ct38, ct38)
  if err7 != nil {
    panic(err7)
  }
  err8 := evaluator.Add(ct32, ct34, ct32)
  if err8 != nil {
    panic(err8)
  }
  err9 := evaluator.Add(ct36, ct38, ct34)
  if err9 != nil {
    panic(err9)
  }
  err10 := evaluator.Add(ct32, ct34, ct32)
  if err10 != nil {
    panic(err10)
  }
  err11 := evaluator.Mul(ct, ct17, ct34)
  if err11 != nil {
    panic(err11)
  }
  err12 := evaluator.Relinearize(ct34, ct34)
  if err12 != nil {
    panic(err12)
  }
  err13 := evaluator.Mul(ct1, ct21, ct36)
  if err13 != nil {
    panic(err13)
  }
  err14 := evaluator.Relinearize(ct36, ct36)
  if err14 != nil {
    panic(err14)
  }
  err15 := evaluator.Mul(ct2, ct25, ct38)
  if err15 != nil {
    panic(err15)
  }
  err16 := evaluator.Relinearize(ct38, ct38)
  if err16 != nil {
    panic(err16)
  }
  ct49, err17 := evaluator.MulNew(ct3, ct29)
  if err17 != nil {
    panic(err17)
  }
  err18 := evaluator.Relinearize(ct49, ct49)
  if err18 != nil {
    panic(err18)
  }
  err19 := evaluator.Add(ct34, ct36, ct34)
  if err19 != nil {
    panic(err19)
  }
  err20 := evaluator.Add(ct38, ct49, ct36)
  if err20 != nil {
    panic(err20)
  }
  err21 := evaluator.Add(ct34, ct36, ct34)
  if err21 != nil {
    panic(err21)
  }
  err22 := evaluator.Mul(ct, ct18, ct36)
  if err22 != nil {
    panic(err22)
  }
  err23 := evaluator.Relinearize(ct36, ct36)
  if err23 != nil {
    panic(err23)
  }
  err24 := evaluator.Mul(ct1, ct22, ct38)
  if err24 != nil {
    panic(err24)
  }
  err25 := evaluator.Relinearize(ct38, ct38)
  if err25 != nil {
    panic(err25)
  }
  err26 := evaluator.Mul(ct2, ct26, ct49)
  if err26 != nil {
    panic(err26)
  }
  err27 := evaluator.Relinearize(ct49, ct49)
  if err27 != nil {
    panic(err27)
  }
  ct60, err28 := evaluator.MulNew(ct3, ct30)
  if err28 != nil {
    panic(err28)
  }
  err29 := evaluator.Relinearize(ct60, ct60)
  if err29 != nil {
    panic(err29)
  }
  err30 := evaluator.Add(ct36, ct38, ct36)
  if err30 != nil {
    panic(err30)
  }
  err31 := evaluator.Add(ct49, ct60, ct38)
  if err31 != nil {
    panic(err31)
  }
  err32 := evaluator.Add(ct36, ct38, ct36)
  if err32 != nil {
    panic(err32)
  }
  err33 := evaluator.Mul(ct, ct19, ct38)
  if err33 != nil {
    panic(err33)
  }
  err34 := evaluator.Relinearize(ct38, ct38)
  if err34 != nil {
    panic(err34)
  }
  err35 := evaluator.Mul(ct1, ct23, ct49)
  if err35 != nil {
    panic(err35)
  }
  err36 := evaluator.Relinearize(ct49, ct49)
  if err36 != nil {
    panic(err36)
  }
  err37 := evaluator.Mul(ct2, ct27, ct60)
  if err37 != nil {
    panic(err37)
  }
  err38 := evaluator.Relinearize(ct60, ct60)
  if err38 != nil {
    panic(err38)
  }
  ct71, err39 := evaluator.MulNew(ct3, ct31)
  if err39 != nil {
    panic(err39)
  }
  err40 := evaluator.Relinearize(ct71, ct71)
  if err40 != nil {
    panic(err40)
  }
  err41 := evaluator.Add(ct38, ct49, ct38)
  if err41 != nil {
    panic(err41)
  }
  err42 := evaluator.Add(ct60, ct71, ct49)
  if err42 != nil {
    panic(err42)
  }
  err43 := evaluator.Add(ct38, ct49, ct38)
  if err43 != nil {
    panic(err43)
  }
  err44 := evaluator.Mul(ct4, ct16, ct49)
  if err44 != nil {
    panic(err44)
  }
  err45 := evaluator.Relinearize(ct49, ct49)
  if err45 != nil {
    panic(err45)
  }
  err46 := evaluator.Mul(ct5, ct20, ct60)
  if err46 != nil {
    panic(err46)
  }
  err47 := evaluator.Relinearize(ct60, ct60)
  if err47 != nil {
    panic(err47)
  }
  err48 := evaluator.Mul(ct6, ct24, ct71)
  if err48 != nil {
    panic(err48)
  }
  err49 := evaluator.Relinearize(ct71, ct71)
  if err49 != nil {
    panic(err49)
  }
  ct82, err50 := evaluator.MulNew(ct7, ct28)
  if err50 != nil {
    panic(err50)
  }
  err51 := evaluator.Relinearize(ct82, ct82)
  if err51 != nil {
    panic(err51)
  }
  err52 := evaluator.Add(ct49, ct60, ct49)
  if err52 != nil {
    panic(err52)
  }
  err53 := evaluator.Add(ct71, ct82, ct60)
  if err53 != nil {
    panic(err53)
  }
  err54 := evaluator.Add(ct49, ct60, ct49)
  if err54 != nil {
    panic(err54)
  }
  err55 := evaluator.Mul(ct4, ct17, ct60)
  if err55 != nil {
    panic(err55)
  }
  err56 := evaluator.Relinearize(ct60, ct60)
  if err56 != nil {
    panic(err56)
  }
  err57 := evaluator.Mul(ct5, ct21, ct71)
  if err57 != nil {
    panic(err57)
  }
  err58 := evaluator.Relinearize(ct71, ct71)
  if err58 != nil {
    panic(err58)
  }
  err59 := evaluator.Mul(ct6, ct25, ct82)
  if err59 != nil {
    panic(err59)
  }
  err60 := evaluator.Relinearize(ct82, ct82)
  if err60 != nil {
    panic(err60)
  }
  ct93, err61 := evaluator.MulNew(ct7, ct29)
  if err61 != nil {
    panic(err61)
  }
  err62 := evaluator.Relinearize(ct93, ct93)
  if err62 != nil {
    panic(err62)
  }
  err63 := evaluator.Add(ct60, ct71, ct60)
  if err63 != nil {
    panic(err63)
  }
  err64 := evaluator.Add(ct82, ct93, ct71)
  if err64 != nil {
    panic(err64)
  }
  err65 := evaluator.Add(ct60, ct71, ct60)
  if err65 != nil {
    panic(err65)
  }
  err66 := evaluator.Mul(ct4, ct18, ct71)
  if err66 != nil {
    panic(err66)
  }
  err67 := evaluator.Relinearize(ct71, ct71)
  if err67 != nil {
    panic(err67)
  }
  err68 := evaluator.Mul(ct5, ct22, ct82)
  if err68 != nil {
    panic(err68)
  }
  err69 := evaluator.Relinearize(ct82, ct82)
  if err69 != nil {
    panic(err69)
  }
  err70 := evaluator.Mul(ct6, ct26, ct93)
  if err70 != nil {
    panic(err70)
  }
  err71 := evaluator.Relinearize(ct93, ct93)
  if err71 != nil {
    panic(err71)
  }
  ct104, err72 := evaluator.MulNew(ct7, ct30)
  if err72 != nil {
    panic(err72)
  }
  err73 := evaluator.Relinearize(ct104, ct104)
  if err73 != nil {
    panic(err73)
  }
  err74 := evaluator.Add(ct71, ct82, ct71)
  if err74 != nil {
    panic(err74)
  }
  err75 := evaluator.Add(ct93, ct104, ct82)
  if err75 != nil {
    panic(err75)
  }
  err76 := evaluator.Add(ct71, ct82, ct71)
  if err76 != nil {
    panic(err76)
  }
  err77 := evaluator.Mul(ct4, ct19, ct82)
  if err77 != nil {
    panic(err77)
  }
  err78 := evaluator.Relinearize(ct82, ct82)
  if err78 != nil {
    panic(err78)
  }
  err79 := evaluator.Mul(ct5, ct23, ct93)
  if err79 != nil {
    panic(err79)
  }
  err80 := evaluator.Relinearize(ct93, ct93)
  if err80 != nil {
    panic(err80)
  }
  err81 := evaluator.Mul(ct6, ct27, ct104)
  if err81 != nil {
    panic(err81)
  }
  err82 := evaluator.Relinearize(ct104, ct104)
  if err82 != nil {
    panic(err82)
  }
  ct115, err83 := evaluator.MulNew(ct7, ct31)
  if err83 != nil {
    panic(err83)
  }
  err84 := evaluator.Relinearize(ct115, ct115)
  if err84 != nil {
    panic(err84)
  }
  err85 := evaluator.Add(ct82, ct93, ct82)
  if err85 != nil {
    panic(err85)
  }
  err86 := evaluator.Add(ct104, ct115, ct93)
  if err86 != nil {
    panic(err86)
  }
  err87 := evaluator.Add(ct82, ct93, ct82)
  if err87 != nil {
    panic(err87)
  }
  err88 := evaluator.Mul(ct8, ct16, ct93)
  if err88 != nil {
    panic(err88)
  }
  err89 := evaluator.Relinearize(ct93, ct93)
  if err89 != nil {
    panic(err89)
  }
  err90 := evaluator.Mul(ct9, ct20, ct104)
  if err90 != nil {
    panic(err90)
  }
  err91 := evaluator.Relinearize(ct104, ct104)
  if err91 != nil {
    panic(err91)
  }
  err92 := evaluator.Mul(ct10, ct24, ct115)
  if err92 != nil {
    panic(err92)
  }
  err93 := evaluator.Relinearize(ct115, ct115)
  if err93 != nil {
    panic(err93)
  }
  ct126, err94 := evaluator.MulNew(ct11, ct28)
  if err94 != nil {
    panic(err94)
  }
  err95 := evaluator.Relinearize(ct126, ct126)
  if err95 != nil {
    panic(err95)
  }
  err96 := evaluator.Add(ct93, ct104, ct93)
  if err96 != nil {
    panic(err96)
  }
  err97 := evaluator.Add(ct115, ct126, ct104)
  if err97 != nil {
    panic(err97)
  }
  err98 := evaluator.Add(ct93, ct104, ct93)
  if err98 != nil {
    panic(err98)
  }
  err99 := evaluator.Mul(ct8, ct17, ct104)
  if err99 != nil {
    panic(err99)
  }
  err100 := evaluator.Relinearize(ct104, ct104)
  if err100 != nil {
    panic(err100)
  }
  err101 := evaluator.Mul(ct9, ct21, ct115)
  if err101 != nil {
    panic(err101)
  }
  err102 := evaluator.Relinearize(ct115, ct115)
  if err102 != nil {
    panic(err102)
  }
  err103 := evaluator.Mul(ct10, ct25, ct126)
  if err103 != nil {
    panic(err103)
  }
  err104 := evaluator.Relinearize(ct126, ct126)
  if err104 != nil {
    panic(err104)
  }
  ct137, err105 := evaluator.MulNew(ct11, ct29)
  if err105 != nil {
    panic(err105)
  }
  err106 := evaluator.Relinearize(ct137, ct137)
  if err106 != nil {
    panic(err106)
  }
  err107 := evaluator.Add(ct104, ct115, ct104)
  if err107 != nil {
    panic(err107)
  }
  err108 := evaluator.Add(ct126, ct137, ct115)
  if err108 != nil {
    panic(err108)
  }
  err109 := evaluator.Add(ct104, ct115, ct104)
  if err109 != nil {
    panic(err109)
  }
  err110 := evaluator.Mul(ct8, ct18, ct115)
  if err110 != nil {
    panic(err110)
  }
  err111 := evaluator.Relinearize(ct115, ct115)
  if err111 != nil {
    panic(err111)
  }
  err112 := evaluator.Mul(ct9, ct22, ct126)
  if err112 != nil {
    panic(err112)
  }
  err113 := evaluator.Relinearize(ct126, ct126)
  if err113 != nil {
    panic(err113)
  }
  err114 := evaluator.Mul(ct10, ct26, ct137)
  if err114 != nil {
    panic(err114)
  }
  err115 := evaluator.Relinearize(ct137, ct137)
  if err115 != nil {
    panic(err115)
  }
  ct148, err116 := evaluator.MulNew(ct11, ct30)
  if err116 != nil {
    panic(err116)
  }
  err117 := evaluator.Relinearize(ct148, ct148)
  if err117 != nil {
    panic(err117)
  }
  err118 := evaluator.Add(ct115, ct126, ct115)
  if err118 != nil {
    panic(err118)
  }
  err119 := evaluator.Add(ct137, ct148, ct126)
  if err119 != nil {
    panic(err119)
  }
  err120 := evaluator.Add(ct115, ct126, ct115)
  if err120 != nil {
    panic(err120)
  }
  err121 := evaluator.Mul(ct8, ct19, ct126)
  if err121 != nil {
    panic(err121)
  }
  err122 := evaluator.Relinearize(ct126, ct126)
  if err122 != nil {
    panic(err122)
  }
  err123 := evaluator.Mul(ct9, ct23, ct137)
  if err123 != nil {
    panic(err123)
  }
  err124 := evaluator.Relinearize(ct137, ct137)
  if err124 != nil {
    panic(err124)
  }
  err125 := evaluator.Mul(ct10, ct27, ct148)
  if err125 != nil {
    panic(err125)
  }
  err126 := evaluator.Relinearize(ct148, ct148)
  if err126 != nil {
    panic(err126)
  }
  ct159, err127 := evaluator.MulNew(ct11, ct31)
  if err127 != nil {
    panic(err127)
  }
  err128 := evaluator.Relinearize(ct159, ct159)
  if err128 != nil {
    panic(err128)
  }
  err129 := evaluator.Add(ct126, ct137, ct126)
  if err129 != nil {
    panic(err129)
  }
  err130 := evaluator.Add(ct148, ct159, ct137)
  if err130 != nil {
    panic(err130)
  }
  err131 := evaluator.Add(ct126, ct137, ct126)
  if err131 != nil {
    panic(err131)
  }
  err132 := evaluator.Mul(ct12, ct16, ct137)
  if err132 != nil {
    panic(err132)
  }
  err133 := evaluator.Relinearize(ct137, ct137)
  if err133 != nil {
    panic(err133)
  }
  err134 := evaluator.Mul(ct13, ct20, ct148)
  if err134 != nil {
    panic(err134)
  }
  err135 := evaluator.Relinearize(ct148, ct148)
  if err135 != nil {
    panic(err135)
  }
  err136 := evaluator.Mul(ct14, ct24, ct159)
  if err136 != nil {
    panic(err136)
  }
  err137 := evaluator.Relinearize(ct159, ct159)
  if err137 != nil {
    panic(err137)
  }
  ct170, err138 := evaluator.MulNew(ct15, ct28)
  if err138 != nil {
    panic(err138)
  }
  err139 := evaluator.Relinearize(ct170, ct170)
  if err139 != nil {
    panic(err139)
  }
  err140 := evaluator.Add(ct137, ct148, ct137)
  if err140 != nil {
    panic(err140)
  }
  err141 := evaluator.Add(ct159, ct170, ct148)
  if err141 != nil {
    panic(err141)
  }
  err142 := evaluator.Add(ct137, ct148, ct137)
  if err142 != nil {
    panic(err142)
  }
  err143 := evaluator.Mul(ct12, ct17, ct148)
  if err143 != nil {
    panic(err143)
  }
  err144 := evaluator.Relinearize(ct148, ct148)
  if err144 != nil {
    panic(err144)
  }
  err145 := evaluator.Mul(ct13, ct21, ct159)
  if err145 != nil {
    panic(err145)
  }
  err146 := evaluator.Relinearize(ct159, ct159)
  if err146 != nil {
    panic(err146)
  }
  err147 := evaluator.Mul(ct14, ct25, ct170)
  if err147 != nil {
    panic(err147)
  }
  err148 := evaluator.Relinearize(ct170, ct170)
  if err148 != nil {
    panic(err148)
  }
  ct181, err149 := evaluator.MulNew(ct15, ct29)
  if err149 != nil {
    panic(err149)
  }
  err150 := evaluator.Relinearize(ct181, ct181)
  if err150 != nil {
    panic(err150)
  }
  err151 := evaluator.Add(ct148, ct159, ct148)
  if err151 != nil {
    panic(err151)
  }
  err152 := evaluator.Add(ct170, ct181, ct159)
  if err152 != nil {
    panic(err152)
  }
  err153 := evaluator.Add(ct148, ct159, ct148)
  if err153 != nil {
    panic(err153)
  }
  err154 := evaluator.Mul(ct12, ct18, ct159)
  if err154 != nil {
    panic(err154)
  }
  err155 := evaluator.Relinearize(ct159, ct159)
  if err155 != nil {
    panic(err155)
  }
  err156 := evaluator.Mul(ct13, ct22, ct170)
  if err156 != nil {
    panic(err156)
  }
  err157 := evaluator.Relinearize(ct170, ct170)
  if err157 != nil {
    panic(err157)
  }
  err158 := evaluator.Mul(ct14, ct26, ct181)
  if err158 != nil {
    panic(err158)
  }
  err159 := evaluator.Relinearize(ct181, ct181)
  if err159 != nil {
    panic(err159)
  }
  ct192, err160 := evaluator.MulNew(ct15, ct30)
  if err160 != nil {
    panic(err160)
  }
  err161 := evaluator.Relinearize(ct192, ct192)
  if err161 != nil {
    panic(err161)
  }
  err162 := evaluator.Add(ct159, ct170, ct159)
  if err162 != nil {
    panic(err162)
  }
  err163 := evaluator.Add(ct181, ct192, ct170)
  if err163 != nil {
    panic(err163)
  }
  err164 := evaluator.Add(ct159, ct170, ct159)
  if err164 != nil {
    panic(err164)
  }
  err165 := evaluator.Mul(ct12, ct19, ct170)
  if err165 != nil {
    panic(err165)
  }
  err166 := evaluator.Relinearize(ct170, ct170)
  if err166 != nil {
    panic(err166)
  }
  err167 := evaluator.Mul(ct13, ct23, ct181)
  if err167 != nil {
    panic(err167)
  }
  err168 := evaluator.Relinearize(ct181, ct181)
  if err168 != nil {
    panic(err168)
  }
  err169 := evaluator.Mul(ct14, ct27, ct192)
  if err169 != nil {
    panic(err169)
  }
  err170 := evaluator.Relinearize(ct192, ct192)
  if err170 != nil {
    panic(err170)
  }
  ct203, err171 := evaluator.MulNew(ct15, ct31)
  if err171 != nil {
    panic(err171)
  }
  err172 := evaluator.Relinearize(ct203, ct203)
  if err172 != nil {
    panic(err172)
  }
  err173 := evaluator.Add(ct170, ct181, ct170)
  if err173 != nil {
    panic(err173)
  }
  err174 := evaluator.Add(ct192, ct203, ct181)
  if err174 != nil {
    panic(err174)
  }
  err175 := evaluator.Add(ct170, ct181, ct170)
  if err175 != nil {
    panic(err175)
  }
  err176 := evaluator.Rescale(ct32, ct32)
  if err176 != nil {
    panic(err176)
  }
  err177 := evaluator.Rescale(ct34, ct34)
  if err177 != nil {
    panic(err177)
  }
  err178 := evaluator.Rescale(ct36, ct36)
  if err178 != nil {
    panic(err178)
  }
  err179 := evaluator.Rescale(ct38, ct38)
  if err179 != nil {
    panic(err179)
  }
  err180 := evaluator.Rescale(ct49, ct49)
  if err180 != nil {
    panic(err180)
  }
  err181 := evaluator.Rescale(ct60, ct60)
  if err181 != nil {
    panic(err181)
  }
  err182 := evaluator.Rescale(ct71, ct71)
  if err182 != nil {
    panic(err182)
  }
  err183 := evaluator.Rescale(ct82, ct82)
  if err183 != nil {
    panic(err183)
  }
  err184 := evaluator.Rescale(ct93, ct93)
  if err184 != nil {
    panic(err184)
  }
  err185 := evaluator.Rescale(ct104, ct104)
  if err185 != nil {
    panic(err185)
  }
  err186 := evaluator.Rescale(ct115, ct115)
  if err186 != nil {
    panic(err186)
  }
  err187 := evaluator.Rescale(ct126, ct126)
  if err187 != nil {
    panic(err187)
  }
  err188 := evaluator.Rescale(ct137, ct137)
  if err188 != nil {
    panic(err188)
  }
  err189 := evaluator.Rescale(ct148, ct148)
  if err189 != nil {
    panic(err189)
  }
  err190 := evaluator.Rescale(ct159, ct159)
  if err190 != nil {
    panic(err190)
  }
  err191 := evaluator.Rescale(ct170, ct170)
  if err191 != nil {
    panic(err191)
  }
  return ct32, ct34, ct36, ct38, ct49, ct60, ct71, ct82, ct93, ct104, ct115, ct126, ct137, ct148, ct159, ct170
}
func Matmul4_joint__configure() (*ckks.Evaluator, ckks.Parameters, *ckks.Encoder, *rlwe.Encryptor, *rlwe.Decryptor) {
  param, err192 := ckks.NewParametersFromLiteral(ckks.ParametersLiteral{
    LogN: 14,
    Q: []uint64{36028797017456641, 35184372744193, 35184371138561, 35184372121601},
    P: []uint64{1152921504607338497, 1152921504608747521},
    LogDefaultScale: 45,
  })
  if err192 != nil {
    panic(err192)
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
