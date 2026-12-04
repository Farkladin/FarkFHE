#!/usr/bin/env python3
"""Render source-workload costs, bounds, steps and actual local sizes."""
import argparse
import json
from pathlib import Path


def show(value):return '—' if value is None else f'{value:g}' if isinstance(value,float) else str(value)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--benchmark',type=Path,default=Path('results/nonmatrix-2026-10-31/benchmark/report.json'))
    p.add_argument('--extended',type=Path,default=Path('results/nonmatrix-2026-10-31/extended/summary.json'))
    p.add_argument('--output',type=Path,default=Path('docs/NONMATRIX_WORKLOADS_2026_10_31.md'))
    args=p.parse_args();base=json.loads(args.benchmark.read_text())
    extended=json.loads(args.extended.read_text())['rows'] if args.extended.exists() else []
    more={(r['name'],r['selection']):r for r in extended};rows=[];details=[]
    lines=['# 실제 비행렬곱 코드의 DAG 추출 및 C2 배치 평가','',
        '2026-10-31. 고정 HEIR의 실제 source를 packing 이후 관리 전 arithmetic으로 내리고, 공개 weight를 유지한 ciphertext DAG를 추출했다. CtPt 곱셈을 native/ILP/local solver에 추가했다. 원본 ML 코드 자체를 변경하거나 weight를 ciphertext source로 바꾸지 않았다.','',
        '연구 모델은 remaining level 3, 정수 log-scale 1..3, rescale 단위 1, fresh/bootstrap scale 1, sink scale 1이다. Public multiplier는 scale 1로 encode한다는 명시적 계약이다. Target level 1/2/3의 합성 비용은 1000/1200/1500, rescale은 1이다. 낮은 level 예산에서 재배치를 비교하는 조건이며 backend 지연이나 실제 ML precision/보안 파라미터를 재현한 결과는 아니다. 이전 matrix의 합성 가격 1/3/10, rescale 2와 직접 비용 크기를 비교하지 않는다.','',
        '각 source value는 한 packed ciphertext다. 큰 tensor의 원소마다 node를 만든 것이 아니다. Backend의 opaque linear-transform/Chebyshev kernel을 config override로 끄고 primitive 구현을 선택했다. Source/IR/graph hash와 전체 pass 명령은 imports.json에 있다. 공개 add의 scale은 consumer에 맞춰 encode할 수 있고, rotation의 level/scale은 identity로 취급한다. Rotation/key-switch noise와 실제 수치 오차는 이 비용 모델에 포함하지 않는다.','',
        '첫 실행은 같은 chain seed에서 local ILP 1초/호출, 최대 2 sweep/10초다. ReLU와 MNIST는 같은 원래 seed에서 10 sweep/30초로 추가 실행했으며 아래 두 행에는 추가 실행을 사용했다. Native domain은 seed에서 outer 1000회/local work 100000이다. 이들은 같은 계산량의 제한이 아니다. 일부 초기 실행과 build/tests가 겹쳤으며 단일 시간 관측이다.','',
        '## 비용과 전역 reference','',
        '| Program | Nodes / use-edges | Chain 비용 (seed 초) | Native domain | Candidate ILP | Window ILP | Hybrid ILP | Global ILP | Global solve 초 |',
        '|---|---:|---:|---:|---:|---:|---:|---|---:|']
    for r in base['rows']:
        if r.get('status')!='completed':continue
        choices={mode:more.get((r['name'],mode),r['heuristics'][mode]) for mode in ['candidate','window','hybrid']}
        selected=min(choices,key=lambda mode:(choices[mode]['cost']['total_cost'],choices[mode]['wall_seconds']))
        best=choices[selected];reference=r['reference'];native=r['heuristics']['native_domain']
        optimum=reference['incumbent_objective'] if reference['certified_optimal'] else None
        upper=min([r['seed']['cost']['total_cost'],*(c['cost']['total_cost'] for c in choices.values()),
                   *([native['cost']['total_cost']] if native.get('feasible') else []),
                   *([reference['incumbent_objective']] if reference['incumbent_objective'] is not None else [])])
        reftext=f"정해 {optimum}" if optimum is not None else f"[{show(reference['best_bound'])}, {upper}] ({reference['status']})"
        costs={m:choices[m]['cost']['total_cost'] for m in choices}
        lines.append(f"| {r['name']} | {r['graph']['nodes']} / {r['graph']['use_edges']} | {r['seed']['cost']['total_cost']} ({r['seed_seconds']:.2f}) | {native.get('cost',{}).get('total_cost','—')} | {costs['candidate']} | {costs['window']} | {costs['hybrid']} | {reftext} | {reference.get('runtime_seconds',0):.2f} |")
        row={'name':r['name'],'nodes':r['graph']['nodes'],'use_edges':r['graph']['use_edges'],
             'seed_cost':r['seed']['cost']['total_cost'],'native_cost':native.get('cost',{}).get('total_cost'),
             'seed_seconds':r['seed_seconds'],'import_seconds':r['import_seconds'],
             'local_costs':costs,'selected_method':selected,'best_local_cost':best['cost']['total_cost'],
             'selected_seconds':best['wall_seconds'],'statistics':best['statistics'],
             'reference_status':reference['status'],'certified_global_optimum':optimum,
             'global_ilp_seconds':reference.get('runtime_seconds'),
             'global_ilp_time_limit':reference.get('options',{}).get('time_limit'),
             'global_lower_bound':reference['best_bound'],'best_global_upper_bound':upper}
        rows.append(row)
        for mode,result in choices.items():details.append({'name':r['name'],'selection':mode,**result})
    lines+=['','## Graph 구조','',
        '| Program | Multiplication depth | 최대 use fan-out | 위상 순서 live frontier peak |',
        '|---|---:|---:|---:|']
    for r in base['rows']:
        if r.get('status')=='completed':
            g=r['graph'];lines.append(f"| {r['name']} | {g['multiplication_depth']} | {g['max_use_fanout']} | {g['topological_live_frontier_peak']} |")
    lines+=['','136-node composite ReLU의 multiplication depth는 20이고, 1133-node MNIST MLP는 6이다. Source 수나 전체 node 수만으로 solver 난이도를 판단하지 않는다. 두 프로그램의 activation lowering 정책도 다르며 명령에 기록했다. Candidate/window/hybrid는 같은 축소 ILP를 사용하고 영역 선택 순서가 다르다.','',
        'MNIST 1133-node 전역 ILP는 초기 size policy로 보류한 뒤, 같은 instance/engine hash에서 180초 제한으로 별도 실행했다. 실제 소요 시간과 종료 상태는 표의 기록이다. 정해는 solver의 integer primal을 전체 native evaluator로 대조한 값이다. ReLU의 interval은 전역 lower bound와 가장 좋은 검증 해를 합친 것이며 정해가 아니다.','',
        '## 가장 좋은 local ILP 결과의 step과 크기','',
        '여러 selection이 같은 비용이면 관측 wall time이 작은 결과를 표시한다. 전역 자동 선택 정책을 학습한 결과는 아니다. Local solve 1회를 1 step으로 센다. 실제 local 노드 수는 core + fixed halo + 입력 proxy이며, 자유 core 상한 12와 구분한다.','',
        '| Program | 선택 | Local 초 | Global ILP 초 / 상태 | 호출 / 개선 | 마지막 개선 step | 선택 이웃 무개선 확인 step | 실제 local 노드 최소 / 평균 / 최대 |',
        '|---|---|---:|---|---|---:|---:|---|']
    for r in rows:
        s=r['statistics'];z=s['sizes']['reduced_nodes']
        lines.append(f"| {r['name']} | {r['selected_method']} | {r['selected_seconds']:.2f} | {r['global_ilp_seconds']:.2f} / {r['reference_status']} | {s['local_calls']} / {s['accepted_improvements']} | {show(s['last_improvement_step'])} | {show(s['confirmed_no_improvement_step'])} | {z['min']} / {z['mean']:.2f} / {z['max']} |")
    lines+=['','Global ILP 초는 저장된 SciPy/HiGHS solver 호출 시간이다. Local 초는 모델 구성·전체 native 검증을 포함한 반복 탐색 시간이며 seed 생성은 별도다. 이 두 열의 단순 비율을 동일 범위의 end-to-end speedup이라고 부르지 않는다. ReLU 180.01초는 제한 종료 시간이고 정해를 구한 시간이 아니다.','',
        '선택 이웃에 대한 무개선 확인은 마지막 sweep의 모든 local solve가 최적일 때만 기록한다. 전역 최적성이나 모든 k-opt 이웃의 증명은 아니다. MNIST window/hybrid는 무개선 sweep으로 끝났어도 halo 제한이 있어 이 확인 step은 null이다. 제한을 넘긴 영역을 잘라서 feasible로 처리하지 않았다.','',
        '모든 selection의 상세 통계:', '',
        '| Program | 선택 | Local 초 | 호출 | 최적 확인 local calls | 종료 | Local 노드 평균 / 최대 | ILP 제약 행 평균 / 최대 |',
        '|---|---|---:|---:|---:|---|---|---|']
    for r in details:
        s=r['statistics'];z=s['sizes']['reduced_nodes'];c=s['sizes']['model_constraints']
        lines.append(f"| {r['name']} | {r.get('selection','')} | {r['wall_seconds']:.2f} | {s['local_calls']} | {s['certified_local_calls']} | {s['termination']} | {z['mean']:.2f} / {z['max']} | {c['mean']:.2f} / {c['max']} |")
    lines+=['','## 높은 level 예산의 대조군','',
        '같은 DAG·같은 activation polynomial에 level budget만 30으로 두고, 각 multiplication 뒤 rescale 및 사용 시 modswitch하는 보수적인 스케줄을 전체 native evaluator로 확인했다. 이것은 실행 가능한 upper bound이며 비용 최적화나 실제 암호화 실행 결과가 아니다.','',
        '| Program | Level | Bootstrap 수 | Rescale 수 | 상태 |',
        '|---|---:|---:|---:|---|']
    folder=args.benchmark.parent.parent
    for name in ['relu','mnist']:
        path=folder/f'{name}.level30-control.json'
        if path.exists():
            r=json.loads(path.read_text());cost=r.get('validation',{}).get('cost',{})
            lines.append(f"| {name} | {r['level_budget']} | {cost.get('bootstrap_count','—')} | {cost.get('rescale_count','—')} | {r['status']} |")
    lines+=['','따라서 level 3 비교에서 발견한 bootstrap 수를 해당 ML net의 본질적인 필요량이라고 해석하지 않는다. Graph 크기와 level 예산/scale 계약을 함께 보고한다.','',
        '## 구현·검증과 범위','',
        '- `ExportArithmeticDag.cpp`: MLIR SSA 기반 추출. 공개 weight는 graph source가 아니다. 미지원 암호 연산/control flow, 여러 ciphertext를 담는 value, 기존 관리 연산을 거부한다.',
        '- `LevelScalePlacement` / `c2_reference`: CtPt raw scale 전이를 native와 ILP에 추가. v3 transport와 이전 v1/v2를 지원한다. Local reduction은 plaintext scale 계약을 보존한다. 현재 추가 backend bootstrap scale cap은 0(미설정)이며 특정 45-bit backend의 물리 bootstrap 계약을 대체하지 않는다.',
        '- `import_heir_workloads.py`: 실제 source lowering, dead graph 제거, 실제 output sink 추가, C0/C1/C2 입력 및 provenance 생성.',
        '- CTest 10/10, HEIR lit 18/18. Public weight/repeated-use/미지원 연산·그룹·기존 관리 거부를 포함한 import Python 3개 test method 통과. CtPt ILP는 independent native enumeration과, local ILP는 전체 conditional ILP/native와 대조했다.',
        '- LoLa 전체 CNN lowering은 120초 제한에 걸렸다. Infeasible 판정이 아니다. LeNet/AES/외부 trace import는 이번 실행에 포함하지 않았다.',
        '- 현재 결과는 실제 source의 graph-level 최적화다. 최적화한 CtPt schedule을 원래 ML IR로 emit하여 CKKS 복호화/분류 정확도를 다시 검증한 결과는 아니다. 기존 CtCt backend 회귀와 구분한다.',
        '- Packing 4096 slots와 composite-ReLU 등의 source lowering 정책을 고정했다. Source parameter 수와 ciphertext node 수를 혼용하지 않는다. Native C2는 매 호출/채택에서 전체 평가를 하므로 한 step이 전체 V와 무관한 O(1)이라고 주장하지 않는다.','',
        '## 재현','', '```sh',
        'python3 integration/heir/setup.py',
        'python3 integration/heir/bazel.py build -c opt --jobs=8 //tools:heir-opt',
        'python3 tools/import_heir_workloads.py --cases conv1d conv2d sigmoid relu mnist batchnorm --slots 4096',
        'python3 tools/benchmark_workloads.py --global-seconds 180',
        'python3 tools/benchmark_workloads.py --reference-only --cases mnist --global-max-nodes 2000 --global-seconds 180',
        '# 추가 sweep: 동일 original seed에서 선택한 case/selection을 다시 실행',
        'python3 tools/solve_c2_domains.py results/nonmatrix-2026-10-31/mnist.c2.json --engine build-release/farkfhe-c2 --initial-schedule results/nonmatrix-2026-10-31/benchmark/mnist.seed.json --selection candidate --passes 10 --total-seconds 30 --local-seconds 1 --output extended-mnist.json',
        'python3 tools/summarize_workloads.py', '```','',
        '원본, 명령, seed, 전체 schedule, 호출별 교체와 bound/status는 `results/nonmatrix-2026-10-31/`에 보존한다. `extended/summary.json`에는 추가 실행 6개의 정확한 명령도 있다.', '',
        'DaCapo·Orbit 원본 실행과 공통 가격 재평가는 [별도 비교 보고서](BASELINE_COMPARISON_2026_10_31.md)에 있다. 입력 정규화·가격·bootstrap 입력 정규화 비용이 다르므로 이 표의 target-weighted 비용과 원본 도구 비용을 섞지 않는다.']
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text('\n'.join(lines)+'\n')
    (folder/'summary.json').write_text(json.dumps({'schema':'farkfhe.nonmatrix-summary.v1','rows':rows},indent=2)+'\n')
    print(args.output)


if __name__=='__main__':main()
