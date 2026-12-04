// Physical CKKS transition measurements. No synthetic timing fallback.
package main

import (
 "crypto/sha256"
 "encoding/hex"
 "encoding/json"
 "flag"
 "fmt"
 "math"
 mrand "math/rand"
 "os"
 "runtime"
 "strconv"
 "strings"
 "time"
 "github.com/tuneinsight/lattigo/v6/core/rlwe"
 "github.com/tuneinsight/lattigo/v6/schemes/ckks"
 "github.com/tuneinsight/lattigo/v6/circuits/ckks/bootstrapping"
 "github.com/tuneinsight/lattigo/v6/utils"
)

type State struct { Level int `json:"level"`; Scale int `json:"scale"`; Degree int `json:"degree"` }
type Cell struct {
 Op string `json:"operation"`; Impl string `json:"implementation"`; Inputs []State `json:"inputs"`; Output State `json:"output"`
 Status string `json:"status"`; Samples []int64 `json:"samples_ns,omitempty"`; Error float64 `json:"max_abs_error"`
 ScaleError float64 `json:"max_scale_bin_error_bits"`; Diagnostic string `json:"diagnostic,omitempty"`
}
type Backend struct {
 P ckks.Parameters; E *ckks.Evaluator; Enc *ckks.Encoder; Encrypt *rlwe.Encryptor; Dec *rlwe.Decryptor; BT *bootstrapping.Evaluator
 Context map[string]any
}
const unit = 45
const errorLimit = 1e-4
const scaleTolerance = 1e-3
var physicalLogN = 14
var includeRotations = false
var canonicalBootstrap = false
var fullSlots = false
var measurementSeed int64 = 1
var validateBootstrap = false
func rotationBasis() []int {out:=[]int{};for k:=1;k<=1<<(physicalLogN-2);k*=2 {out=append(out,k);if k<1<<(physicalLogN-2){out=append(out,-k)}};return out}

func must(err error) { if err != nil { panic(err) } }
func save(path string, value any) { b,err:=json.MarshalIndent(value,"","  ");must(err);must(os.WriteFile(path+".tmp",append(b,'\n'),0644));must(os.Rename(path+".tmp",path)) }
func parameters() ckks.Parameters {
 if physicalLogN==15 {p,err:=ckks.NewParametersFromLiteral(ckks.ParametersLiteral{LogN:15,LogQ:[]int{55,45,45,45},LogP:[]int{60,60},LogDefaultScale:unit});must(err);return p}
 p,err:=ckks.NewParametersFromLiteral(ckks.ParametersLiteral{LogN:physicalLogN,Q:[]uint64{36028797017456641,35184372744193,35184371138561,35184372121601},P:[]uint64{1152921504607338497,1152921504608747521},LogDefaultScale:unit});must(err);return p
}
func backend() *Backend {
 started:=time.Now();p:=parameters();kg:=rlwe.NewKeyGenerator(p);sk,pk:=kg.GenKeyPairNew()
 rk:=kg.GenRelinearizationKeyNew(sk);gks:=[]*rlwe.GaloisKey{};if includeRotations {gals:=[]uint64{};for _,k:=range rotationBasis(){gals=append(gals,p.GaloisElementForRotation(k))};gks=kg.GenGaloisKeysNew(gals,sk)};e:=ckks.NewEvaluator(p,rlwe.NewMemEvaluationKeySet(rk,gks...))
 bp,err:=bootstrapping.NewParametersFromLiteral(p,bootstrapping.ParametersLiteral{LogN:utils.Pointy(physicalLogN)});must(err)
 keys,_,err:=bp.GenEvaluationKeys(sk);must(err);bt,err:=bootstrapping.NewEvaluator(bp,keys);must(err)
 encoded,err:=json.Marshal(bp);must(err);h:=sha256.Sum256(encoded)
 ctx:=map[string]any{"backend":"Lattigo","backend_version":"6.1.0","go_version":runtime.Version(),"os":runtime.GOOS,"architecture":runtime.GOARCH,
 "threads":runtime.GOMAXPROCS(0),"logN":p.LogN(),"Q":p.Q(),"P":p.P(),"scale_unit_bits":unit,"slots_checked":8,"log_slots":p.LogMaxSlots(),
 "bootstrap_parameters":json.RawMessage(encoded),"bootstrap_parameters_sha256":hex.EncodeToString(h[:]),"precision_abs_limit":errorLimit,"scale_bin_tolerance_bits":scaleTolerance,"rotation_basis":rotationBasis(),"rotation_keys_enabled":includeRotations,"rotation_slots_checked":p.MaxSlots(),
 "setup_seconds":time.Since(started).Seconds(),"timing_scope":"kernel call only; input generation/copy, keys, encryption and decryption excluded; result allocation included for New calls; plaintext kernels include full-slot plaintext encoding; bootstrap primitive is full kernel then DropLevel; modswitch uses batches of 16; sequential one-thread"}
 if fullSlots {ctx["slots_checked"]=p.MaxSlots()}
 if canonicalBootstrap {ctx["bootstrap_cost_policy"]="earth_normalized_full_then_drop_v1";ctx["bootstrap_primitive_scope"]="only canonical input L1/S1 to full output L3/S1 is physically selected by the emitted implementation"}
 return &Backend{p,e,ckks.NewEncoder(p),rlwe.NewEncryptor(p,pk),rlwe.NewDecryptor(p,sk),bt,ctx}
}
func values(index int) []float64 { n:=8;if fullSlots {n=1<<(physicalLogN-1)};a:=make([]float64,n);for i:=range a {a[i]=0.125+float64(index)*0.025+float64(i%17)*0.001+float64((i/17)%13)*0.0003};return a }
func (b *Backend) encrypt(s State,v []float64) *rlwe.Ciphertext {
 pt:=ckks.NewPlaintext(b.P,s.Level);pt.Scale=b.P.NewScale(math.Exp2(float64(unit*s.Scale)));must(b.Enc.Encode(v,pt));ct,err:=b.Encrypt.EncryptNew(pt);must(err);return ct
}
func (b *Backend) check(ct *rlwe.Ciphertext, expected []float64, state State) (float64,float64,error) {
 if ct.Level()!=state.Level || ct.Degree()!=state.Degree {return 0,0,fmt.Errorf("unexpected output level/degree: %d/%d wanted %v",ct.Level(),ct.Degree(),state)}
 scaleError:=math.Abs(math.Log2(ct.Scale.Float64())-float64(unit*state.Scale))
 decoded:=make([]float64,len(expected));if err:=b.Enc.Decode(b.Dec.DecryptNew(ct),decoded);err!=nil{return 0,scaleError,err}
 maxErr:=0.0;for i,x:=range decoded {if math.IsNaN(x)||math.IsInf(x,0){return 0,scaleError,fmt.Errorf("nonfinite plaintext")};maxErr=math.Max(maxErr,math.Abs(x-expected[i]))}
 if maxErr>errorLimit || scaleError>scaleTolerance {return maxErr,scaleError,fmt.Errorf("precision/state contract: abs=%g scale_bin_error=%g",maxErr,scaleError)}
 return maxErr,scaleError,nil
}
func valid(s State) bool {return s.Level>=1&&s.Level<=3&&s.Scale>=1&&s.Scale<=3&&s.Scale<=s.Level+1&&s.Degree==1}
func allStates() []State {a:=[]State{};for l:=1;l<=3;l++ {for s:=1;s<=3;s++ {v:=State{l,s,1};if valid(v){a=append(a,v)}}};return a}
func cells() []Cell {
 out:=[]Cell{};add:=func(op,impl string,in []State,s State){out=append(out,Cell{Op:op,Impl:impl,Inputs:in,Output:s,Status:"unmeasured"})}
 for _,s:=range allStates() {
  for target:=1;target<=3;target++ {if !canonicalBootstrap || s==(State{1,1,1})&&target==3 {add("bootstrap","full_then_drop",[]State{s},State{target,1,1})}}
  if t:=(State{s.Level-1,s.Scale-1,1});valid(t) {add("rescale","Rescale",[]State{s},t)}
  for l:=1;l<s.Level;l++ {if t:=(State{l,s.Scale,1});valid(t){add("modswitch","DropLevel",[]State{s},t)}}
  for scale:=s.Scale+1;scale<=3;scale++ {if t:=(State{s.Level,scale,1});valid(t){add("upscale","ScaleUp_chunks45",[]State{s},t)}}
  add("add","AddNew",[]State{s,s},s)
  if includeRotations {add("negate","RingQNeg_inplace",[]State{s},s);add("add_plain","EncodePlainAndAddNew",[]State{s},s);for _,k:=range rotationBasis(){add("rotate_"+strconv.Itoa(k),"RotateNew_direct_basis_key",[]State{s},s)}}
  for _,s2:=range allStates() {t:=State{s.Level,s.Scale+s2.Scale,1};if s.Level==s2.Level&&valid(t){add("mul","MulRelinNew",[]State{s,s2},t)}}
  if t:=(State{s.Level,s.Scale+1,1});valid(t){add("mul_plain","MulPlainNew_scale45",[]State{s},t)}
 }
 return out
}
func bootstrapMacroCells() []Cell {
 out:=[]Cell{};for _,s:=range allStates(){if s.Scale>s.Level {continue};for l:=1;l<=3;l++ {out=append(out,Cell{Op:"bootstrap_macro",Impl:"normalize_rescale_drop_full_drop",Inputs:[]State{s},Output:State{l,1,1},Status:"unmeasured"})}};return out
}
func (b *Backend) kernel(op string, xs []*rlwe.Ciphertext, out State) (*rlwe.Ciphertext,error) {
 if strings.HasPrefix(op,"rotate_"){k,err:=strconv.Atoi(strings.TrimPrefix(op,"rotate_"));if err!=nil{return nil,err};return b.E.RotateNew(xs[0],k)}
 switch op {
 case "bootstrap_macro":
  ct:=xs[0];s:=int(math.Round(math.Log2(ct.Scale.Float64())/unit));if s>ct.Level(){return nil,fmt.Errorf("cannot normalize bootstrap input to L1/S1")}
  for i:=1;i<s;i++ {if err:=b.E.Rescale(ct,ct);err!=nil{return nil,err}}
  b.E.DropLevel(ct,ct.Level()-1)
  result,err:=b.kernel("bootstrap",[]*rlwe.Ciphertext{ct},State{3,1,1});if err!=nil{return nil,err}
  b.E.DropLevel(result,3-out.Level);return result,nil
 case "bootstrap":ct,err:=b.BT.Bootstrap(xs[0]);if err==nil {if ct.Level()<out.Level{return nil,fmt.Errorf("target above physical bootstrap output")};b.E.DropLevel(ct,ct.Level()-out.Level)};return ct,err
 case "rescale":err:=b.E.Rescale(xs[0],xs[0]);return xs[0],err
 case "modswitch":b.E.DropLevel(xs[0],xs[0].Level()-out.Level);return xs[0],nil
 case "upscale":target:=float64(unit*out.Scale);for target-math.Log2(xs[0].Scale.Float64())>1e-3 {bits:=math.Min(unit,target-math.Log2(xs[0].Scale.Float64()));if err:=b.E.ScaleUp(xs[0],b.P.NewScale(math.Exp2(bits)),xs[0]);err!=nil{return nil,err}};return xs[0],nil
 case "add":return b.E.AddNew(xs[0],xs[1])
 case "mul":return b.E.MulRelinNew(xs[0],xs[1])
 case "mul_plain":pt:=ckks.NewPlaintext(b.P,xs[0].Level());pt.Scale=b.P.NewScale(math.Exp2(unit));v:=make([]float64,len(values(0)));for i:=range v {v[i]=0.5};must(b.Enc.Encode(v,pt));return b.E.MulNew(xs[0],pt)
 case "add_plain":pt:=ckks.NewPlaintext(b.P,xs[0].Level());pt.Scale=xs[0].Scale;v:=make([]float64,len(values(0)));for i:=range v {v[i]=0.25};must(b.Enc.Encode(v,pt));return b.E.AddNew(xs[0],pt)
 case "negate":for i:=range xs[0].Value {b.P.RingQ().AtLevel(xs[0].Level()).Neg(xs[0].Value[i],xs[0].Value[i])};return xs[0],nil
 };return nil,fmt.Errorf("unknown kernel %s",op)
}
func (b *Backend) measure(c *Cell,samples,warmup int) {
 defer func(){if r:=recover();r!=nil{c.Status="unsupported";c.Diagnostic=fmt.Sprint(r);c.Samples=nil}}()
 inputs:=[]*rlwe.Ciphertext{};v0,v1:=values(0),values(1);expected:=append([]float64(nil),v0...)
 if strings.HasPrefix(c.Op,"rotate_"){v0=make([]float64,b.P.MaxSlots());for i:=range v0 {v0[i]=0.125+0.001*float64(i%17)+0.003*float64((i/17)%13)};k,err:=strconv.Atoi(strings.TrimPrefix(c.Op,"rotate_"));must(err);expected=make([]float64,len(v0));for i:=range expected {expected[i]=v0[(i+k+len(v0))%len(v0)]}}
 for i,s:=range c.Inputs {v:=values(i);if strings.HasPrefix(c.Op,"rotate_"){v=v0};inputs=append(inputs,b.encrypt(s,v))}
 if c.Op=="add" {for i:=range expected {expected[i]=v0[i]+v1[i]}}
 if c.Op=="mul" {for i:=range expected {expected[i]=v0[i]*v1[i]}}
 if c.Op=="mul_plain" {for i:=range expected {expected[i]*=0.5}}
 if c.Op=="add_plain" {for i:=range expected {expected[i]+=0.25}}
 if c.Op=="negate" {for i:=range expected {expected[i]*=-1}}
 for rep:=0;rep<warmup+samples;rep++ {
  batch:=1;if c.Op=="modswitch" {batch=16}
  xss:=make([][]*rlwe.Ciphertext,batch);for j:=range xss {xss[j]=make([]*rlwe.Ciphertext,len(inputs));for i,ct:=range inputs {xss[j][i]=ct.CopyNew()}}
  var ct *rlwe.Ciphertext;var err error
  start:=time.Now();for _,xs:=range xss {ct,err=b.kernel(c.Op,xs,c.Output);if err!=nil {break}};elapsed:=time.Since(start).Nanoseconds()/int64(batch)
  if err!=nil {c.Status="unsupported";c.Diagnostic=err.Error();c.Samples=nil;return}
  e,se,err:=b.check(ct,expected,c.Output);c.Error=math.Max(c.Error,e);c.ScaleError=math.Max(c.ScaleError,se)
  if err!=nil{c.Status="unsupported";c.Diagnostic=err.Error();c.Samples=nil;return}
  if rep>=warmup {c.Samples=append(c.Samples,elapsed)}
 }
 c.Status="measured"
}

// Execution is deliberately independent of the optimizer and uses physical CKKS.
type Node struct {Op string `json:"op"`; Operands []int `json:"operands"`; FreshLevel int `json:"fresh_level"`; FreshScale int `json:"fresh_scale"`; PlainScale int `json:"plain_scale"`}
type Schedule struct {Vertices [][3]int `json:"vertices"`; Edges [][3]int `json:"edges"`}
type Program struct {Name string `json:"name"`; Nodes []Node `json:"nodes"`; Topo []int `json:"topo"`; Sinks []int `json:"sinks"`; Schedule Schedule `json:"schedule"`}
func (b *Backend) manage(ct *rlwe.Ciphertext,a [3]int,vertex bool) (*rlwe.Ciphertext,error) {
 if a==([3]int{0,0,0})&&!vertex || a==([3]int{-1,0,0})&&vertex {return ct,nil}
 ct=ct.CopyNew();var err error
 if vertex&&a[0]>=0{op:="bootstrap";if canonicalBootstrap {op="bootstrap_macro"};return b.kernel(op,[]*rlwe.Ciphertext{ct},State{a[0],1,1})}
 r,d,up:=a[0],a[1],a[2];if vertex {r,d,up=a[1],0,a[2]}
 for i:=0;i<r;i++ {ct,err=b.kernel("rescale",[]*rlwe.Ciphertext{ct},State{});if err!=nil{return nil,err}}
 if d>0 {ct,err=b.kernel("modswitch",[]*rlwe.Ciphertext{ct},State{Level:ct.Level()-d});if err!=nil{return nil,err}}
 if up>0 {ct,err=b.kernel("upscale",[]*rlwe.Ciphertext{ct},State{Scale:int(math.Round(math.Log2(ct.Scale.Float64())/unit))+up});if err!=nil{return nil,err}}
 return ct,nil
}
func (b *Backend) execute(p Program,repeats int) map[string]any {
 sources:=map[int]*rlwe.Ciphertext{};plain:=make([][]float64,len(p.Nodes));incoming:=make([][]int,len(p.Nodes));edge:=0
 for i,n:=range p.Nodes {for range n.Operands {incoming[i]=append(incoming[i],edge);edge++};if n.Op=="source" {plain[i]=values(i);sources[i]=b.encrypt(State{n.FreshLevel,n.FreshScale,1},plain[i])}}
 expected:=make([][]float64,len(p.Nodes));for _,i:=range p.Topo {n:=p.Nodes[i];if n.Op=="source" {expected[i]=plain[i];continue};expected[i]=append([]float64(nil),expected[n.Operands[0]]...);for k:=range expected[i] {if n.Op=="add" {expected[i][k]+=expected[n.Operands[1]][k]};if n.Op=="mul" {expected[i][k]*=expected[n.Operands[1]][k]};if n.Op=="mul_plain" {expected[i][k]*=0.5}}}
 samples:=[]int64{};maxError:=0.0;states:=[]State{}
 for rep:=0;rep<repeats+1;rep++ {
  runtime.GC();outputs:=make([]*rlwe.Ciphertext,len(p.Nodes));start:=time.Now()
  for _,i:=range p.Topo {
   n:=p.Nodes[i];xs:=[]*rlwe.Ciphertext{};for pos,pred:=range n.Operands {x,err:=b.manage(outputs[pred],p.Schedule.Edges[incoming[i][pos]],false);must(err);xs=append(xs,x)}
   var raw *rlwe.Ciphertext;var err error
   if n.Op=="source" {raw=sources[i]} else if n.Op=="identity" {raw=xs[0]} else {raw,err=b.kernel(n.Op,xs,State{});must(err)}
   outputs[i],err=b.manage(raw,p.Schedule.Vertices[i],true);must(err)
  }
  elapsed:=time.Since(start).Nanoseconds();if rep>0 {samples=append(samples,elapsed)}
  states=[]State{};for _,i:=range p.Sinks {ct:=outputs[i];s:=State{ct.Level(),int(math.Round(math.Log2(ct.Scale.Float64())/unit)),ct.Degree()};e,_,err:=b.check(ct,expected[i],s);must(err);maxError=math.Max(maxError,e);states=append(states,s)}
 }
 return map[string]any{"name":p.Name,"samples_ns":samples,"max_abs_error":maxError,"sink_states":states,"status":"passed","timing_scope":"whole DAG evaluation including management copies/allocation; excludes keys, input encryption and final decryption"}
}
func main() {
 output:=flag.String("output","profile.raw.json","output JSON");samples:=flag.Int("samples",7,"samples per ordinary cell");bootSamples:=flag.Int("bootstrap-samples",3,"samples per bootstrap cell");warmup:=flag.Int("warmup",1,"warmup per cell");programs:=flag.String("execute","","JSON program list to execute instead of profiling");flag.IntVar(&physicalLogN,"log-n",14,"physical ring logN");flag.BoolVar(&includeRotations,"rotations",false,"profile signed-power rotation kernels, negate, and public add");flag.BoolVar(&canonicalBootstrap,"canonical-bootstrap",false,"select the emitted canonical bootstrap implementation");flag.BoolVar(&fullSlots,"full-slots",false,"encrypt and validate all packed slots for every kernel");flag.Int64Var(&measurementSeed,"measurement-seed",1,"deterministic shuffled measurement order");flag.BoolVar(&validateBootstrap,"validate-bootstrap",false,"measure held-out canonical bootstrap macros only");flag.Parse()
 if physicalLogN<14||physicalLogN>15 {panic("first physical profiler supports logN14/15 only")}
 if *samples<1||*bootSamples<1||*warmup<0 {panic("invalid sample counts")};runtime.GOMAXPROCS(1);b:=backend()
 if *programs!="" {data,err:=os.ReadFile(*programs);must(err);var ps []Program;must(json.Unmarshal(data,&ps));results:=[]any{};for _,p:=range ps {results=append(results,b.execute(p,*samples));save(*output,map[string]any{"context":b.Context,"rows":results})};return}
 cs:=cells();if validateBootstrap {cs=bootstrapMacroCells()};mrand.New(mrand.NewSource(measurementSeed)).Shuffle(len(cs),func(i,j int){cs[i],cs[j]=cs[j],cs[i]})
 result:=map[string]any{"schema":"farkfhe.ckks-profile.raw.v1","context":b.Context,"states":allStates(),"cells":cs,"policy":map[string]any{"samples":*samples,"bootstrap_samples":*bootSamples,"warmups":*warmup,"measurement_seed":measurementSeed,"held_out_bootstrap_macros":validateBootstrap,"status":"in_progress"}}
 save(*output,result)
 for i:=range cs {n:=*samples;if cs[i].Op=="bootstrap"||cs[i].Op=="bootstrap_macro"{n=*bootSamples};b.measure(&cs[i],n,*warmup);result["cells"]=cs;save(*output,result);fmt.Printf("cell %d/%d %s %v -> %v %s\n",i+1,len(cs),cs[i].Op,cs[i].Inputs,cs[i].Output,cs[i].Status)}
 result["policy"].(map[string]any)["status"]="complete";save(*output,result)
}
