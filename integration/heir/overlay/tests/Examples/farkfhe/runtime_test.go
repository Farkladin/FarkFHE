package runtime

import (
 "encoding/json"
 "fmt"
 "math"
 "sort"
 "testing"
 "time"
 "github.com/tuneinsight/lattigo/v6/core/rlwe"
 "github.com/tuneinsight/lattigo/v6/schemes/ckks"
)

func median(xs []float64) float64 { ys:=append([]float64(nil),xs...);sort.Float64s(ys);return ys[len(ys)/2] }
func emit(v any) { b,err:=json.Marshal(v);if err!=nil { panic(err) };fmt.Printf("FARKFHE_RESULT %s\n",b) }
func encrypt(p ckks.Parameters,e *ckks.Encoder,enc *rlwe.Encryptor,values []float64) *rlwe.Ciphertext {
 pt:=ckks.NewPlaintext(p,p.MaxLevel()); pt.Scale=p.NewScale(math.Exp2(45))
 if err:=e.Encode(values,pt);err!=nil { panic(err) };ct,err:=enc.EncryptNew(pt);if err!=nil { panic(err) };return ct
}
func errorOf(e *ckks.Encoder,dec *rlwe.Decryptor,ct *rlwe.Ciphertext,expected []float64) float64 {
 values:=make([]float64,len(expected));if err:=e.Decode(dec.DecryptNew(ct),values);err!=nil { panic(err) }
 maxError:=0.0;for i,v:=range values { maxError=math.Max(maxError,math.Abs(v-expected[i])) };return maxError
}
func copies(xs []*rlwe.Ciphertext) []*rlwe.Ciphertext { out:=make([]*rlwe.Ciphertext,len(xs));for i,x:=range xs { out[i]=x.CopyNew() };return out }
func call2base(e *ckks.Evaluator,p ckks.Parameters,ecd *ckks.Encoder,xs []*rlwe.Ciphertext) []*rlwe.Ciphertext {
 r0,r1,r2,r3:=Matmul2_base(e,p,ecd,xs[0],xs[1],xs[2],xs[3],xs[4],xs[5],xs[6],xs[7]); return []*rlwe.Ciphertext{r0,r1,r2,r3}
}
func call2joint(e *ckks.Evaluator,p ckks.Parameters,ecd *ckks.Encoder,xs []*rlwe.Ciphertext) []*rlwe.Ciphertext {
 r0,r1,r2,r3:=Matmul2_joint(e,p,ecd,xs[0],xs[1],xs[2],xs[3],xs[4],xs[5],xs[6],xs[7]); return []*rlwe.Ciphertext{r0,r1,r2,r3}
}
func TestMatrix2(t *testing.T) {
 start:=time.Now();e,p,ecd,enc,dec:=Matmul2_base__configure();setup:=time.Since(start).Seconds()*1000
 n:=2;xs:=make([]*rlwe.Ciphertext,2*n*n);plain:=make([][]float64,len(xs))
 start=time.Now()
 for i:=range xs { plain[i]=make([]float64,8);for k:=range plain[i] {
  if i<n*n { plain[i][k]=0.1*float64(1+i)+0.001*float64(k) } else { plain[i][k]=0.05*float64(1+i-n*n)-0.0005*float64(k) }
 };xs[i]=encrypt(p,ecd,enc,plain[i]) }
 encryptMs:=time.Since(start).Seconds()*1000
 expected:=make([][]float64,n*n);for i:=range n {for j:=range n { expected[i*n+j]=make([]float64,8);for lane:=range 8 {for k:=range n {expected[i*n+j][lane]+=plain[i*n+k][lane]*plain[n*n+k*n+j][lane]}} } }
 for _,mode:=range []string{"base","joint"} {
  samples:=[]float64{};maxError:=0.0;decryptMs:=0.0
  for rep:=0;rep<6;rep++ {
   input:=copies(xs);start=time.Now();var result []*rlwe.Ciphertext
   if mode=="base" { result=call2base(e,p,ecd,input) } else {result=call2joint(e,p,ecd,input)}
   elapsed:=time.Since(start).Seconds()*1000
   if rep>0 { samples=append(samples,elapsed) }
   start=time.Now();for i,ct:=range result { maxError=math.Max(maxError,errorOf(ecd,dec,ct,expected[i]));if ct.Level()!=2 {t.Fatalf("unexpected output level %d",ct.Level())} };decryptMs=time.Since(start).Seconds()*1000
  }
  if maxError>1e-4 {t.Fatalf("matrix numerical error %g",maxError)}
  emit(map[string]any{"workload":"matmul2","mode":mode,"eval_median_ms":median(samples),"eval_samples_ms":samples,"max_abs_error":maxError,"setup_ms":setup,"encrypt_ms":encryptMs,"decrypt_ms":decryptMs,"logN":p.LogN(),"scale_bits":45,"slots_checked":8,"output_count":n*n})
 }
}
func call4base(e *ckks.Evaluator,p ckks.Parameters,ecd *ckks.Encoder,xs []*rlwe.Ciphertext) []*rlwe.Ciphertext {
 r0,r1,r2,r3,r4,r5,r6,r7,r8,r9,r10,r11,r12,r13,r14,r15:=Matmul4_base(e,p,ecd,xs[0],xs[1],xs[2],xs[3],xs[4],xs[5],xs[6],xs[7],xs[8],xs[9],xs[10],xs[11],xs[12],xs[13],xs[14],xs[15],xs[16],xs[17],xs[18],xs[19],xs[20],xs[21],xs[22],xs[23],xs[24],xs[25],xs[26],xs[27],xs[28],xs[29],xs[30],xs[31]); return []*rlwe.Ciphertext{r0,r1,r2,r3,r4,r5,r6,r7,r8,r9,r10,r11,r12,r13,r14,r15}
}
func call4joint(e *ckks.Evaluator,p ckks.Parameters,ecd *ckks.Encoder,xs []*rlwe.Ciphertext) []*rlwe.Ciphertext {
 r0,r1,r2,r3,r4,r5,r6,r7,r8,r9,r10,r11,r12,r13,r14,r15:=Matmul4_joint(e,p,ecd,xs[0],xs[1],xs[2],xs[3],xs[4],xs[5],xs[6],xs[7],xs[8],xs[9],xs[10],xs[11],xs[12],xs[13],xs[14],xs[15],xs[16],xs[17],xs[18],xs[19],xs[20],xs[21],xs[22],xs[23],xs[24],xs[25],xs[26],xs[27],xs[28],xs[29],xs[30],xs[31]); return []*rlwe.Ciphertext{r0,r1,r2,r3,r4,r5,r6,r7,r8,r9,r10,r11,r12,r13,r14,r15}
}
func TestMatrix4(t *testing.T) {
 start:=time.Now();e,p,ecd,enc,dec:=Matmul4_base__configure();setup:=time.Since(start).Seconds()*1000
 n:=4;xs:=make([]*rlwe.Ciphertext,2*n*n);plain:=make([][]float64,len(xs))
 start=time.Now()
 for i:=range xs { plain[i]=make([]float64,8);for k:=range plain[i] {
  if i<n*n { plain[i][k]=0.1*float64(1+i)+0.001*float64(k) } else { plain[i][k]=0.05*float64(1+i-n*n)-0.0005*float64(k) }
 };xs[i]=encrypt(p,ecd,enc,plain[i]) }
 encryptMs:=time.Since(start).Seconds()*1000
 expected:=make([][]float64,n*n);for i:=range n {for j:=range n { expected[i*n+j]=make([]float64,8);for lane:=range 8 {for k:=range n {expected[i*n+j][lane]+=plain[i*n+k][lane]*plain[n*n+k*n+j][lane]}} } }
 for _,mode:=range []string{"base","joint"} {
  samples:=[]float64{};maxError:=0.0;decryptMs:=0.0
  for rep:=0;rep<6;rep++ {
   input:=copies(xs);start=time.Now();var result []*rlwe.Ciphertext
   if mode=="base" { result=call4base(e,p,ecd,input) } else {result=call4joint(e,p,ecd,input)}
   elapsed:=time.Since(start).Seconds()*1000
   if rep>0 { samples=append(samples,elapsed) }
   start=time.Now();for i,ct:=range result { maxError=math.Max(maxError,errorOf(ecd,dec,ct,expected[i]));if ct.Level()!=2 {t.Fatalf("unexpected output level %d",ct.Level())} };decryptMs=time.Since(start).Seconds()*1000
  }
  if maxError>1e-4 {t.Fatalf("matrix numerical error %g",maxError)}
  emit(map[string]any{"workload":"matmul4","mode":mode,"eval_median_ms":median(samples),"eval_samples_ms":samples,"max_abs_error":maxError,"setup_ms":setup,"encrypt_ms":encryptMs,"decrypt_ms":decryptMs,"logN":p.LogN(),"scale_bits":45,"slots_checked":8,"output_count":n*n})
 }
}
func TestBootstrapChainAndProfile(t *testing.T) {
 start:=time.Now();bt,e,p,ecd,enc,dec:=Chain_base__configure();setup:=time.Since(start).Seconds()*1000
 values:=make([]float64,8);expected:=make([]float64,8);for i:=range values {values[i]=0.4+0.01*float64(i);expected[i]=math.Exp2(15)*math.Pow(values[i],16)}
 start=time.Now();ct:=encrypt(p,ecd,enc,values);encryptMs:=time.Since(start).Seconds()*1000
 for _,mode:=range []string{"base","joint"} {
  samples:=[]float64{};maxError:=0.0;decryptMs:=0.0
  for rep:=0;rep<4;rep++ {
   input:=ct.CopyNew();start=time.Now();var result *rlwe.Ciphertext
   if mode=="base" { result=Chain_base(bt,e,p,ecd,input) } else {result=Chain_joint(bt,e,p,ecd,input)}
   if rep>0 {samples=append(samples,time.Since(start).Seconds()*1000)}
   start=time.Now();maxError=math.Max(maxError,errorOf(ecd,dec,result,expected));decryptMs=time.Since(start).Seconds()*1000
  }
  if maxError>1e-4 {t.Fatalf("bootstrap chain error %g",maxError)}
  emit(map[string]any{"workload":"bootstrap-chain4","mode":mode,"eval_median_ms":median(samples),"eval_samples_ms":samples,"max_abs_error":maxError,"setup_ms":setup,"encrypt_ms":encryptMs,"decrypt_ms":decryptMs,"logN":p.LogN(),"scale_bits":45,"slots_checked":8})
 }
 // Current lowering executes a full bootstrap then drops levels. Profiling
 // this path cannot establish latency of a true partial bootstrap.
 for target:=1;target<=3;target++ {
  samples:=[]float64{};maxError:=0.0
  for rep:=0;rep<3;rep++ {start=time.Now();result,err:=bt.Bootstrap(ct.CopyNew());if err!=nil {t.Fatal(err)};e.DropLevel(result,result.Level()-target);samples=append(samples,time.Since(start).Seconds()*1000);maxError=math.Max(maxError,errorOf(ecd,dec,result,values))}
  if maxError>1e-4 {t.Fatalf("bootstrap profile error %g",maxError)}
  emit(map[string]any{"workload":"full-bootstrap-then-drop","target":target,"eval_median_ms":median(samples),"eval_samples_ms":samples,"max_abs_error":maxError,"logN":p.LogN(),"scale_bits":45})
 }
 squared,err:=e.MulRelinNew(ct,ct);if err!=nil {t.Fatal(err)};samples:=[]float64{}
 for rep:=0;rep<7;rep++ {result:=squared.CopyNew();start=time.Now();if err:=e.Rescale(result,result);err!=nil {t.Fatal(err)};samples=append(samples,time.Since(start).Seconds()*1000)}
 emit(map[string]any{"workload":"rescale","eval_median_ms":median(samples),"eval_samples_ms":samples,"logN":p.LogN(),"scale_bits":45})
}

func TestNegate(t *testing.T) {
 e,p,ecd,enc,dec:=Negate__configure()
 values:=[]float64{-0.4,0.2,0.3,-0.1,0.01,0.09,-0.2,0.0};expected:=make([]float64,len(values))
 for i,v:=range values {expected[i]=-v}
 result:=Negate(e,p,ecd,encrypt(p,ecd,enc,values));err:=errorOf(ecd,dec,result,expected)
 if err>1e-4 {t.Fatalf("negate error %g",err)}
 emit(map[string]any{"workload":"negate","max_abs_error":err})
}
