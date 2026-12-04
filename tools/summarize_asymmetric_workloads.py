#!/usr/bin/env python3
"""Report structure, prices, times and conditional-search sizes separately."""
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / 'results/asymmetric-2026-10-31'


def read(relative):
    return json.loads((FOLDER / relative).read_text())


def size(s):
    return f"{s['min']} / {s['mean']:.2f} / {s['max']}"


def main():
    imports = read('shared/imports.json')['rows']
    orbit = {r['name']: r for r in read('orbit-comparison.json')['rows']}
    dacapo = {r['name']: r for r in read('dacapo-comparison.json')['rows']}
    base = {r['name']: r for r in read('farkfhe/report.json')['rows']}
    results = {(r['name'], r['kind']): r for r in read('c2-comparison.json')['rows']}
    upstream = read('upstream-structure/report.json')['rows']
    lines = ['# 비대칭·교차 공유 DAG: Orbit / DaCapo / 조건부 local ILP', '',
        '2026-10-31. 차수가 다른 네 분기를 가진 수치 커널을 만들고, 연산 수를 유지하면서 round 사이 의존성만 바꿨다. 6개는 **합성 구조 대조 실험**이며 실제 비ML 애플리케이션을 import한 결과가 아니다. 추가로 배포 Orbit의 CompPart·ResNet·SqueezeNet 입력은 구조만 분석했다.', '',
        '## 생성한 계산과 공통 계약', '',
        '각 round는 이전 값의 rotation 뒤 제곱을 1/2/3/4회 수행한 네 결과를 더한다. 즉 네 항의 차수는 2/4/8/16이다. `closed`는 네 항 모두 직전 round를 사용하고, `braided`는 각각 1/2/4/8 round 전 값을 사용한다. 초기 구간은 최초 입력으로 채운다. 회전 offset은 1/3/5/7로 동일하다. 네 경로 길이는 두 종류 모두 불균일하므로, 이 대조는 길이 불균형 자체보다 **교차 공유와 긴 값 생존 구간**의 영향을 분리한다.', '',
        'round 수는 3/8/24다. 같은 round의 두 그래프는 연산 종류·개수·rotation offset·모든 node의 live 여부가 같다. Source와 관측용 identity를 포함한 C2 노드 수는 53/138/410이고, Orbit arithmetic 그래프는 관측용 identity가 없어 하나 작다. C2 use-edge는 반복 operand를 따로 세고 Orbit DiGraph는 제곱의 동일 predecessor를 합친다. 따라서 두 edge 수를 그대로 비교하지 않는다.', '',
        '공통 가격은 bootstrap 1000, rescale 1, 나머지 0이다. C2 level 최대 3, scale 1..3, rescale 1 단위는 native scale 40..120 / rescale 40-bit와 대응시켰다. C2는 target 3만 사용하고 sink scale 1을 요구한다. Orbit의 bit 단위 상태·가변 target·압축/분할 목적함수와 C2 정수 격자/per-use 상태 공간은 같지 않다. C2 최적성 인증은 C2 모델에만 해당한다.', '',
        'C2 해를 Earth로 emit할 때 bootstrap 입력을 level 1 / scale 40으로 맞추는 rescale/modswitch를 추가해 그 rescale도 공통 비용에 포함했다. Orbit도 최종 scale 40으로 정규화하는 추가 rescale을 공통 비용에 포함했다. 이 정규화는 새 bootstrap 없이 가능했다. C2 raw 목적함수와 재평가한 공통 비용을 혼용하지 않는다.', '',
        '각 성공 해는 native 관리 평가, upstream Orbit state checker 및 독립 ideal arithmetic spot check를 거쳤다. Spot check는 두 소수체에서 8개씩의 무작위 8-slot 벡터를 사용하고 management를 값 보존으로 취급한다. 이는 배선·rotation·중복 operand 오류 검사이며, 다항식 동등성 증명이나 CKKS 반올림·정확도 검증은 아니다. 긴 고차 recurrence의 실제 CKKS 수치 안정성을 검증했다고 주장하지 않는다.', '',
        '## 구조와 Orbit 분할', '',
        '| 사례 | C2 nodes / use-edges | live frontier peak | Orbit 압축 전→후 | SISO 분할 수 | 최대 SISO nodes / 명시 변수 |',
        '|---|---|---:|---|---:|---|']
    structures = {}
    for row in imports:
        name = row['name']
        structure = read(f'orbit-{name}-structure.json')['structure']
        structures[name] = structure
        partitions = structure['siso_partitions']
        lines.append(f"| {name} | {row['graph']['nodes']} / {row['graph']['use_edges']} | {row['graph']['topological_live_frontier_peak']} | {structure['raw_nodes']}→{structure['compressed_nodes']} | {len(partitions)} | {structure['largest_siso_partition_nodes']} / {max(p['base_integer_variables'] for p in partitions)} |")
    lines += ['',
        'SISO는 압축 후 live 값 하나인 깊이에서 나누며 upstream delta=100을 그대로 사용했다. 변수는 upstream VarPool이 명시적으로 생성하는 integer/binary state/action 변수 수이고 solver presolve의 내부 변수를 뜻하지 않는다. 이 합성 사례에서는 추가 bypass split이 발생하지 않았다.', '',
        '같은 410-node 계산에서도 closed24는 113-node 이하의 네 부분으로 나뉘고 braided24는 385-node 전체가 한 부분으로 남았다. 압축률은 둘 다 약 94%가 남아 비슷하다. 따라서 이 쌍에서는 압축보다 분할 가능성의 차이가 드러났다. Braided24 원본 Orbit solve는 Gurobi size-limited license에서 중단됐다. 이것은 solver 시간 초과나 Orbit 알고리즘의 실행 불가능 판정이 아니며, 무제한 라이선스에서의 시간·해 품질은 미측정이다.', '',
        '## 공통 관리 가격으로 재평가한 해', '',
        '| 사례 | core12 local | core32 candidate | 전역 C2 ILP 해 재평가 | Orbit | DaCapo |',
        '|---|---:|---:|---:|---:|---:|']

    def cost(r):
        return '—' if r is None else f"{r['management_cost']:g}"

    for row in imports:
        name = row['name']
        o = orbit[name]
        ocost = (f"{o['sink_scale40_normalization']['normalized_management_cost']:g}" if o['status'] == 'completed' else '라이선스 크기 제한')
        lines.append(f"| {name} | {cost(results.get((name, 'core12')))} | {cost(results.get((name, 'core32')))} | {cost(results.get((name, 'global')))} | {ocost} | {cost(dacapo[name])} |")
    lines += ['',
        'core12는 두 가격 정책으로 생성한 seed 중 실제 가격이 낮은 해에서 candidate/window/hybrid를 각각 독립 실행한 뒤 비용, 동률이면 관측 시간으로 선택했다. 이번에는 보조 가격이 seed 비용을 개선하지 않았다. core32는 같은 실제 가격 chain seed에서 candidate만 실행한 별도 ablation이다. Core12는 local 1초·전체 20초, core32는 local 3초·전체 30초로 계산 예산이 다르다. 세 selection 실행 전체 시간을 한 selection 시간으로 표시하지 않는다.', '',
        '## C2 모델의 전역 기준과 solve 시간', '',
        '| 사례 | core12 raw C2 비용 | core32 raw C2 비용 | ILP incumbent / lower bound | Global ILP 초 | 상태 |',
        '|---|---:|---:|---|---:|---|']
    for row in imports:
        name = row['name']
        ref = base.get(name, {}).get('reference', {})
        incumbent, bound = ref.get('incumbent_objective'), ref.get('best_bound')
        lower = incumbent if ref.get('certified_optimal') else math.floor(bound) if bound is not None else None
        interval = f"{incumbent} / {lower}" if incumbent is not None and lower is not None else '미완료'
        a, b = results.get((name, 'core12')), results.get((name, 'core32'))
        lines.append(f"| {name} | {a['c2_objective'] if a else '—'} | {b['c2_objective'] if b else '—'} | {interval} | {ref.get('runtime_seconds', 0):.3f} | {ref.get('status', 'running')} |")
    lines += ['',
        'Global ILP 제한은 각 180초다. Solve 시간은 SciPy/HiGHS 호출이며 model 구성·native 검증을 제외한다. Limit 종료의 incumbent를 정해라고 부르거나 point gap을 산출하지 않는다. Limit 행의 lower bound는 보수적으로 정수 내림했고 optimal 행은 검증한 정수 최적값을 표시했다. 공통 가격 재평가의 bootstrap 입력 정규화 비용을 이 C2 bound에 섞어 공통 최적값 bound라고 주장하지 않는다.', '',
        '## Local 시간·step·실제 크기', '',
        '| 사례 | 방식 | seed 초 | local 초 | 호출 / 개선 | 마지막 개선 | 무개선 확인 | 실제 local nodes 최소/평균/최대 | 제약 factor 최소/평균/최대 | 종료 |',
        '|---|---|---:|---:|---|---:|---:|---|---|---|']
    for source in imports:
        for kind in ['core12', 'core32']:
            row = results.get((source['name'], kind))
            if row is None:
                continue
            metadata = row['metadata']
            s = metadata['statistics']
            last = s['last_improvement_step']
            confirmed = s['confirmed_no_improvement_step']
            lines.append(f"| {source['name']} | {kind} {metadata.get('selection', 'candidate')} | {metadata['seed_seconds']:.3f} | {metadata['wall_seconds']:.3f} | {s['local_calls']} / {s['accepted_improvements']} | {last if last is not None else '—'} | {confirmed if confirmed is not None else '—'} | {size(s['sizes']['reduced_nodes'])} | {size(s['sizes']['model_constraints'])} | {s['termination']} |")
    lines += ['',
        '실제 local 노드는 core + fixed halo + 입력 proxy다. Factor는 ILP 제약 행 수다. Time/pass/halo/solver 제한을 무개선 확인이나 수렴으로 표시하지 않는다. 무개선 확인도 그 sweep에서 선택한 conditional domain 이웃에만 해당한다. 매 local solve와 채택에서 전체 native 검증을 하므로 한 step이 V와 무관한 O(1)이라고 주장하지 않는다.', '',
        '## 동일 예산의 core 크기 재검사', '']
    matched = read('core12-matched/braided8.candidate.json')
    wide = read('core32/braided8.candidate.json')
    lines += [f"Braided8에서 동일한 chain seed를 사용하고, 두 실행 모두 local 3초·전체 30초·최대 10 sweep을 부여했다. Core12 raw C2 비용은 {matched['final']['cost']['total_cost']}, core32는 {wide['final']['cost']['total_cost']}였다. 전역 C2 정해는 23033이다.", '',
        f"Core12는 {len(matched['calls'])}회 local 탐색 후 선택 이웃 무개선을 확인했고, core32는 {len(wide['calls'])}회 탐색으로 종료했다. 따라서 이 사례에서는 같은 작은 domain을 더 오래 푸는 것보다 더 큰 결합 domain을 허용하는 것이 효과적이었다. Core32가 큰 두 사례에서 항상 이득을 준 것은 아니며, 시간 제한과 나쁜 incumbent도 그대로 보고했다.", '',
        '## Orbit 배포 benchmark의 실제 구조', '',
        '아래는 원본에 포함된 MLIR의 구조 분석만 수행한 결과다. 이 행에서 ILP solve·배치 해·암호화 실행시간을 측정한 것은 아니다. Source별 올바른 slot 수를 위해 profile의 polynomialDegree를 Params가 읽는 poly_deg 키에도 명시했다.', '',
        '| 원본 입력 | Raw nodes | 압축 후 nodes | 남은 비율 | 최상위 SISO 분할 | 최대 SISO nodes |',
        '|---|---:|---:|---:|---:|---:|']
    for row in upstream:
        s = row['structure']
        lines.append(f"| {row['name']} | {s['raw_nodes']} | {s['compressed_nodes']} | {s['compressed_fraction']:.1%} | {len(s['siso_partitions'])} | {s['largest_siso_partition_nodes']} |")
    lines += ['',
        'ResNet·SqueezeNet에도 비대칭 분기와 bypass가 있지만, 배포 입력에서는 압축과 SISO 분할이 크게 작동한다. 표의 최대 SISO는 추가 recursive bypass 처리 전 크기이며, 실제 최종 ILP leaf 크기와 혼동하지 않는다. 새 교차 공유 커널처럼 값이 여러 round에 걸쳐 교차 소비되면 단일 live 값 절단점을 얻기 어려워진다는 구조적 차이를 관측했다.', '',
        '## 실행 시간 범위와 검증', '',
        '| 사례 | Orbit optimizer / process 초 | DaCapo process 초 | Orbit 상태 |',
        '|---|---|---:|---|']
    for source in imports:
        name = source['name']
        o, d = orbit[name], dacapo[name]
        times = f"{o['optimizer_seconds']:.3f} / {o['process_seconds']:.3f}" if o['status'] == 'completed' else f"실패 / {o['process_seconds']:.3f}"
        lines.append(f"| {name} | {times} | {d['process_seconds']:.3f} | {o['status']} |")
    lines += ['',
        'Orbit optimizer는 import 후 최적화/출력 시간이며 별도 구조 감사 시간은 뺐다. Process는 interpreter 시작·구조 감사·검증·보고서 작성을 포함한다. DaCapo는 컨테이너 안 process wall time으로 Docker 시작·빌드를 제외했다. 단일 장비의 단일 관측이고 일부 ILP/실험을 동시에 실행했으므로 이를 통계적 speedup으로 해석하지 않는다.', '',
        '원본 Orbit/DaCapo 알고리즘 source는 수정하지 않았다. Python wrapper의 구조 관측·출력 보존·검증 기능만 확장했다. Native CTest 10/10, 기존 bridge 회귀 4개와 새 구조/직접 수식/오류 검출 회귀 5개를 통과했다. Native/ILP 해의 명시적 관리 전이는 외부 state checker로 교차 확인했다.', '',
        '## 재현', '', '```sh',
        'python3 tools/generate_asymmetric_workloads.py',
        'python3 tools/benchmark_asymmetric_orbit.py',
        'python3 tools/audit_orbit_benchmarks.py',
        'python3 tools/benchmark_workloads.py --imports results/asymmetric-2026-10-31/shared/imports.json --output results/asymmetric-2026-10-31/farkfhe --global-seconds 180 --global-max-nodes 1000 --passes 10 --total-local-seconds 20',
        'python3 tools/benchmark_external_seed_portfolio.py --folder results/asymmetric-2026-10-31 --fresh-seeds --total-seconds 20',
        'python3 tools/benchmark_asymmetric_core_size.py',
        'python3 tools/solve_c2_domains.py results/asymmetric-2026-10-31/shared/braided8.c2.json --engine build-release/farkfhe-c2 --initial-schedule results/asymmetric-2026-10-31/core32/braided8.seed.json --selection candidate --domain-nodes 12 --local-seconds 3 --total-seconds 30 --passes 10 --output results/asymmetric-2026-10-31/core12-matched/braided8.candidate.json',
        '# DaCapo: integration/baselines/run_dacapo.sh를 같은 results 폴더에 mount하고 6개 입력을 지정',
        'python3 tools/summarize_dacapo_comparison.py --folder results/asymmetric-2026-10-31 --check-arithmetic --cases closed3 braided3 closed8 braided8 closed24 braided24',
        'python3 tools/export_asymmetric_results.py',
        'python3 tools/summarize_asymmetric_workloads.py', '```', '',
        '입력·실제 명령·전체 schedule·각 local의 bound/status/크기·실패 로그는 `results/asymmetric-2026-10-31/`에 보존했다.']
    output = ROOT / 'docs/ASYMMETRIC_WORKLOADS_2026_10_31.md'
    output.write_text('\n'.join(lines) + '\n')
    (FOLDER / 'summary.json').write_text(json.dumps({'scope': 'Controlled synthetic kernels; upstream ML cases structure-only.',
        'rows': [{'name': r['name'], 'graph': r['graph'], 'structure': structures[r['name']],
                  'core12': results.get((r['name'], 'core12')), 'core32': results.get((r['name'], 'core32')),
                  'reference': results.get((r['name'], 'global')), 'orbit': orbit[r['name']], 'dacapo': dacapo[r['name']]} for r in imports]}, indent=2) + '\n')
    print(output)


if __name__ == '__main__':
    main()
