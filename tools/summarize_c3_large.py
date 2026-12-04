#!/usr/bin/env python3
"""Report complete large-DAG runs without conflating predicted and wall time."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT/'results/c3-large-2026-11-03'
REPORT = ROOT/'docs/C3_LARGE_COMPARISON_2026_11_03.md'


def read(path):
    return json.loads(path.read_text())


def number(x, digits=2):
    return '—' if x is None else f'{x:,.{digits}f}'


def span(value):
    if not value or not value.get('count'):
        return '—'
    return f"{value['min']:,}/{value['mean']:,.1f}/{value['max']:,}"


def main():
    own = read(BASE/'ours-report.json')
    profile_path = BASE/'profile-n15-v2/profile.json'
    profile = read(profile_path)
    rows = own['rows']; cases = own['cases']
    lookup = {(r['case'], r['method']): r for r in rows}
    external = []
    for directory in ['external', 'external-180']:
        for file in ['orbit-report.json', 'dacapo-report.json']:
            path = BASE/directory/file
            if path.exists():
                external.extend([{**r, 'report_file': str(path.relative_to(ROOT))} for r in read(path)['rows']])
    # Call-level cost-factor counts differ from linear constraint rows. Preserve both.
    calls_summary = []
    for r in rows:
        if r['method'] == 'seed':
            continue
        answer = read(BASE/'ours'/f"{r['case']}.{r['method']}.json")
        factors = [c['solver']['cost_factor_count'] for c in answer['calls']
                   if c.get('solver', {}).get('cost_factor_count') is not None]
        modeled_core = set(v for c in answer['calls'] if c.get('solver', {}).get('model_variables') is not None for v in c['domain'])
        calls_summary.append({'case': r['case'], 'method': r['method'],
                              'unique_modeled_core_nodes': len(modeled_core),
                              'modeled_core_fraction': len(modeled_core)/r['nodes'],
                              'cost_factors': {'count': len(factors), 'min': min(factors),
                                               'mean': sum(factors)/len(factors), 'max': max(factors)} if factors else None})
    cf = {(r['case'], r['method']): r['cost_factors'] for r in calls_summary}
    coverage = {(r['case'], r['method']): r['modeled_core_fraction'] for r in calls_summary}
    summary = {'schema': 'farkfhe.c3-large-comparison.v1', 'cases': cases, 'local_rows': rows,
               'external_rows': external, 'call_cost_factor_counts': calls_summary,
               'profile_sha256': own['profile_sha256'],
               'profile_file_sha256': hashlib.sha256(profile_path.read_bytes()).hexdigest(),
               'global_reference': {'status': 'not_run_size_policy', 'optimality_gap': None},
               'cost_unit': 'predicted sequential seconds, sum of measured primitive medians',
               'full_network_ciphertext_execution': False, 'accuracy_evaluation': False}
    (BASE/'summary.json').write_text(json.dumps(summary, indent=2)+'\n')
    lines = ['# 대규모 네트워크·복합 DAG 비교 — 2026-11-03', '',
        '실제 공개 네트워크 전체 DAG 3개와 이들을 합친 복합 DAG에서 C2/C3 부분 ILP 탐색을 실행했다. '
        '40회 최적화 모두 native 전체 상태 검사, C3 lookup 감사, 출력 Earth IR의 별도 상태 검사를 통과했다. '
        '이 실험에서는 C3가 항상 좋지 않았다. 60초 예산에서는 C2 BFS32가 C3 hybrid32보다 네 입력 모두에서 낮은 공통 비용을 냈다. '
        'C3의 더 큰 ILP와 bootstrap 구현/출력 변환 사이의 목적함수 차이가 개선 과제로 드러났다.', '',
        '## 평가 조건과 해석 범위', '',
        '- Apple M3 Pro, macOS arm64, solver 1 thread. 프로파일은 Lattigo 6.1.0, logN=15, 16,384 slots, '
        'level 1–3, scale 단위 45bit. 8개 상태·294개 전이를 모두 실측했다. BS는 full bootstrap 후 DropLevel이다. '
        '원래 아티팩트의 16-level/51-bit 설정을 재현한 결과는 아니다.',
        '- 공개 CtPt 상수 ID와 rms 메타데이터는 보존했지만 literal weight를 복구하지 않았다. '
        '따라서 전체 네트워크의 암호화 추론 시간이나 분류 정확도를 측정한 결과가 아니다. '
        '표의 **예측 실행 초**는 실제 측정한 커널 median을 완전한 스케줄에 합산한 값이다. '
        '연산 간 병렬화·메모리 압박·전체 네트워크 수치 오차는 검증하지 않았다.',
        '- 모든 방법에 동일한 연산 DAG와 16k packing을 제공했다. 기존 관리 연산은 제거하고 '
        'rotation을 공통 signed-NAF power-of-two basis로 분해했다. 중복 operand와 CtPt 연산을 보존했다. '
        'multi-net-service는 세 공개 네트워크를 공유 입력에서 병렬 분기시키고 출력을 합산한 **구성한 stress DAG**다.',
        '- C2와 C3는 같은 deterministic rescale-greedy seed에서 시작한다. 초기 스케줄 hash를 대조했다. '
        'C2 목적은 1000/bootstrap + 1/rescale인 ablation이고, C3는 상태별 실측 lookup 목적이다. '
        '최종 비교는 모두 같은 C3 표로 다시 평가한다. 전역 C2/C3 ILP는 크기 정책상 실행하지 않았으므로 '
        '정해 대비 오차율·전역 최적성은 알 수 없다.',
        '- 비교용 C2/C3는 capacity_margin=1인 보수적 정수 grid(S≤L)를 사용한다. 물리 프로파일의 8상태 중 '
        '이 제약에 맞는 상태만 ILP에 사용한다. Orbit/DaCapo에는 같은 level3/45-bit 물리 조건을 제공하지만 '
        '원래 bit 단위 scale 모델을 유지했다. baseline planner용 비용은 실측표의 level-only projection이고 '
        'C3의 전체 상태별 목적과 같지 않다. complete plan이 off-grid이면 보간하지 않고 no_common_cost로 거절한다.',
        '- Process-start deadline에 Python import·입력 파싱·seed·초기화를 포함했다. '
        '최종 감사/출력 cleanup으로 process는 예산을 조금 넘을 수 있다. 별도 foreign IR 검사 시간도 공개한다. '
        '순차 단일 실행이며 반복 실험의 평균/분산은 아니다. core12는 core32 초기 결과를 보고 추가한 탐색적 ablation이다.',
        '- 외부 고정 action을 포함한 경계 검증 구간과 입력 proxy를 작은 ILP에 명시한다. '
        '여기서 쓰는 internal halo 명칭은 HALO 논문과 관계없다. 겹치는 부분 ILP 반복이며 DP라고 부르지 않는다.', '',
        '## 입력', '',
        '| 입력 | native nodes | use edges | 곱셈 깊이 | 최장 경로 | 최대 fanout |',
        '|---|---:|---:|---:|---:|---:|']
    for c in cases:
        g = c['graph']
        lines.append(f"| {c['name']} | {c['nodes']:,} | {c['use_edges']:,} | {g['multiplication_depth']:,} | {g['path_depth']:,} | {g['max_use_fanout']:,} |")
    lines += ['', '원본 source/instance SHA와 연산 구성은 `shared/manifest.json`에 보존했다. '
        'native nodes에는 출력 제약용 identity가 포함되고 public 상수는 제외된다. Orbit의 raw/compressed node 수는 '
        '상수를 포함하고 묶음 연산을 표현하므로 이 숫자와 직접 같지 않다.', '',
        '## 동일 60초 예산 비교', '',
        '각 칸은 **공통 예측 실행 초 / 실제 optimizer process 초**다. seed는 예측 실행 초만 표시한다. '
        'Orbit은 원래 분할/압축 알고리즘에 검증한 HiGHS backend를 연결했다. DaCapo는 원본 artifact planner를 '
        '1 CPU offline Docker VM에서 실행했으므로 process 초의 플랫폼 범위도 다르다.', '',
        '| 입력 | seed | C2 BFS32 | C3 hybrid32 | Orbit+HiGHS | DaCapo |',
        '|---|---:|---:|---:|---|---|']
    def extcell(case, method, budget):
        r = next((x for x in external if x['case'] == case and x['method'] == method and x['budget_seconds'] == budget), None)
        if not r:
            return '미실행'
        cost = r.get('common_c3_ticks')
        return (number(cost/1e6) if cost is not None else r['status'])+' / '+number(r.get('process_seconds'))
    for c in cases:
        name = c['name']
        def cell(method):
            r = lookup[name, method]
            return number(r.get('predicted_common_seconds'))+' / '+number(r.get('process_seconds'))
        lines.append(f"| {name} | {number(lookup[name, 'seed']['predicted_common_seconds'])} | {cell('c2-bfs32-60')} | {cell('c3-hybrid32-60')} | {extcell(name, 'Orbit-HiGHS', 60)} | {extcell(name, 'dacapo', 60)} |")
    lines += ['', 'Orbit의 ResNet/SqueezeNet/VGG는 deadline 이후 전체 partition 조합을 완성하지 못했다. '
        '일부 partition incumbent를 전체 해로 계산하지 않았다. 복합 DAG는 deadline 이전 upstream '
        '`addition_desquash_bypass`의 KeyError로 종료되었다. 이 결과로 원래 Gurobi backend나 '
        '원래 16-level 설정의 품질을 판단할 수 없다. DaCapo의 60초 결과는 모두 complete IR 없이 시간 제한 종료다.', '',
        '| 입력 | 60초 방법 | local 시도 | ILP 크기 표본 수 | 모델 core 방문 비율 | 최대 RSS MiB | seed 대비 공통 비용 감소 |',
        '|---|---|---:|---:|---:|---:|---:|']
    for c in cases:
        for method in ['c2-bfs32-60', 'c3-hybrid32-60']:
            name = c['name']; r = lookup[name, method]; stats = r['statistics']
            reduction = 100*(1-r['common_c3_ticks']/lookup[name, 'seed']['common_c3_ticks'])
            lines.append(f"| {name} | {method} | {stats['local_calls']} | {stats['sizes']['model_variables']['count']} | {100*coverage[name, method]:.2f}% | {number(r['max_rss_bytes']/2**20, 1)} | {reduction:.2f}% |")
    lines += ['', 'RSS는 `wait4` rusage 최대 resident set이며 동시 process-tree 메모리 합계가 아니다. '
        'local 시도에는 경계 구간 상한으로 거절된 호출도 포함되므로 local 시도 수를 모두 ILP 풀이 수로 읽으면 안 된다. '
        '모델 core 방문 비율은 실제 구성한 부분 모델의 자유 core에 한 번이라도 들어간 서로 다른 노드 비율이다. '
        '단순 방문은 그 노드의 전역 최적화나 neighborhood 소진을 뜻하지 않는다. 큰 그래프 전체를 충분히 탐색했다는 증거도 아니다.', '',
        '## 20초 selector·구간 크기 ablation', '',
        '공통 예측 실행 초다. BFS는 candidate selector, HLD2는 최대 두 정적 chain을 허용하는 BFS, '
        'region은 사전 좌표 매핑 구간, window는 위상 순서 구간, hybrid는 candidate/window 혼합이다. '
        '32/12는 **자유 core 노드 수**이며 외부 경계 검증 노드까지 합한 실제 ILP 크기는 아래에 따로 표시한다.', '',
        '| 방법 | ResNet | SqueezeNet | VGG | multi-net-service |', '|---|---:|---:|---:|---:|']
    for method, _, _, budget, _ in own['methods']:
        if budget != 20:
            continue
        lines.append('| '+method+' | '+' | '.join(number(lookup[c['name'], method].get('predicted_common_seconds')) for c in cases)+' |')
    lines += ['', 'Core12는 BFS C3의 처리량과 품질을 개선했지만 window에서는 항상 개선되지 않았다. '
        '이 결과만으로 selector 우열이나 자동 portfolio 성능을 주장하지 않는다. '
        '최고 결과를 사후 선택한 비용을 하나의 20초 알고리즘 결과로 표시하지 않았다.', '',
        'ResNet BFS32의 경우 C2 평균 변수는 1,665개, C3는 7,965개였다. '
        'C3의 구간 선택 시간 합계는 약 0.0016초인데 ILP solve 합계는 약 17초다. '
        '현재 이 설정의 병목은 BFS 자체보다 lookup finite-relation ILP에 있다. '
        '고정 외부 action의 불가능한 relation을 생성 전에 줄이고 도달 가능한 상태만 남기는 개선이 '
        '우선이다. 외부 경계 검증까지 포함한 크기를 줄이는 일과 자유 core 수를 줄이는 일을 구분해야 한다.', '',
        '## 기존 scale-management pass와 추가 180초 실행', '',
        'EVA-fixed/ELASM-fixed는 같은 seed의 bootstrap 위치를 미리 제공한 **보조 조건의 scale pass 비교**다. '
        '원래 EVA/ELASM의 자동 bootstrap planner라는 뜻이 아니다. ELASM의 입력 타입 추론 실패는 '
        '현재 adapter/아티팩트 조합의 호환성 문제로 기록하며 알고리즘 품질 비교에서 제외한다.', '',
        '| 입력 | 방법 | 예산 초 | 공통 예측 실행 초 | 실제 process 초 | 결과 |',
        '|---|---|---:|---:|---:|---|']
    for r in external:
        if r['method'] in ('eva-fixed', 'elasm-fixed') or r['budget_seconds'] == 180:
            lines.append(f"| {r['case']} | {r['method']} | {r['budget_seconds']} | {number(r.get('common_c3_ticks', None)/1e6 if r.get('common_c3_ticks') is not None else None)} | {number(r.get('process_seconds'))} | {r['status']} |")
    lines += ['', 'Orbit ILP 시간은 다음과 같다. 여러 입출력 상태에 대한 partition별 기록을 합산한 값이며 '
        '전역 최적값/bound가 아니다. deadline 소진 후 기록된 solve 0초 task도 task 수에 포함된다.', '',
        '| 입력 | 예산 초 | 실제 process 초 | ILP solve 합계 초 | partition task 기록 수 |',
        '|---|---:|---:|---:|---:|']
    for r in external:
        if r['method'] != 'Orbit-HiGHS':
            continue
        records = r.get('solver_records', [])
        seconds = sum(s['solve_seconds'] for s in records) if records else None
        lines.append(f"| {r['case']} | {r['budget_seconds']} | {number(r.get('process_seconds'))} | {number(seconds)} | {len(records)} |")
    lines += ['', '## 관련 방법의 비교 범위', '',
        '| 방법 | 주요 관점 | 이번 상태 |',
        '|---|---|---|',
        '| 우리 C2/C3 | 고정 외부 action 경계 아래 작은 DAG의 joint ILP 반복 | 10개 설정 × 4개 전체 DAG 실행 |',
        '| Orbit | level/scale을 함께 고려하는 분할 ILP | 원본 outer algorithm + HiGHS 포트 실행; 전체 해 미완성/전처리 오류 |',
        '| DaCapo | 자동 bootstrap placement | 원본 planner 실행; 제한 내 complete IR 없음 |',
        '| EVA/ELASM | scale management | 동일 bootstrap seed를 제공한 보조 pass만 실행; 원래 자동 placement와 구분 |',
        '| ReSBM | region 내부 min-cut, rescale region 선택과 최소 level bootstrap 관리 | 미실행; ANT-ACE 입력/출력과 현재 Earth 공통 DAG의 검증된 adapter 없음 |',
        '| Orion | PyTorch에서 CKKS 추론까지의 framework, 자동 bootstrap 관리 | 미실행; 같은 Earth DAG를 받는 adapter 없음 |',
        '| HALO | loop-carried 값·타입·level 정합과 loop-aware bootstrap 관리 | 미실행; 현재 입력은 loop를 보존하지 않은 straight-line DAG |', '',
        'ReSBM은 특히 가까운 비교군이다. 저자 설명의 region 내부 min-cut과 region 간 관리 구성이 '
        '우리의 임의 부분 DAG ILP와 어떻게 다른지 비교해야 한다. 공개 ANT-ACE 소스가 있으므로 비공개라서 '
        '못 돌린다는 의미는 아니다. [ReSBM 저자 자료](https://ant-research.github.io/ace-compiler/pubs/2024/12/10/asplos2025/), '
        '[ANT-ACE 입력/출력 설명](https://ant-research.github.io/ace-compiler/). '
        'Orion도 공개 소스가 있다. [공식 Orion](https://github.com/baahl-nyu/orion). '
        'HALO의 loop 최적화와 현재 외부 경계 검증 구간은 서로 다른 개념이다. '
        '[HALO 저자 설명](https://www.corelab.or.kr/Pubs/index.php?abs=1&setselect=asplos25_halo). '
        '이 세 방법의 논문 성능 숫자를 현재 동일 조건 실측 표에 섞지 않았다.', '',
        '## 목적함수와 출력 구현의 차이', '',
        'C3 local solver는 입력 (level,scale)에서 바로 호출하는 실측 BS 전이를 최소화한다. '
        '현재 공통 Earth exporter는 BS 전에 명시적으로 L1/S1로 정규화하며 추가 rescale/drop 비용을 낸다. '
        '따라서 **native direct C3**와 **출력 IR의 common C3**는 같은 목적함수가 아니다. '
        'strict native 개선이어도 common 비용은 악화될 수 있다. ResNet region과 복합 region에서 실제로 관찰했다. '
        '이를 숨기거나 seed보다 나쁜 결과를 seed로 교체하지 않았다. 다음 개선은 local 목적에 실제 출력 구현의 '
        'BS preparation까지 포함하거나, direct BS 상태를 보존하는 emitter를 검증하는 것이다.', '',
        '| 입력 | 방법 | seed native direct 초 | 최종 native direct 초 | 최종 common IR 초 |',
        '|---|---|---:|---:|---:|']
    for c in cases:
        name = c['name']
        for method in ['c2-bfs32-60', 'c3-hybrid32-60', 'c3-region-20']:
            r = lookup[name, method]
            lines.append(f"| {name} | {method} | {number(lookup[name, 'seed']['c3_direct_ticks']/1e6)} | {number(r['c3_direct_ticks']/1e6)} | {number(r['predicted_common_seconds'])} |")
    lines += ['', '## 시간 분해', '',
        '모든 값은 실제 wall 초다. 초기화는 CLI 진입부터 상주 상태/selector 준비까지이며 seed 시간을 포함한다. '
        '따라서 seed 열은 초기화의 부분집합으로 둘을 합산하면 안 된다. local은 반복 탐색이다. '
        'ILP solve는 local 시간의 부분집합이다. audit는 최종 native/C3 감사, IR 검사는 출력 변환과 '
        '별도 compiler 상태 검사를 포함한다. process에는 import/파싱/JSON 출력과 audit가 포함된다. '
        '이 두 검증 구간에서 관리 배치를 바꾸는 ILP 후처리는 실행하지 않았다.', '',
        '| 입력 | 방법 | seed | 초기화 | local | ILP solve | 최종 audit | IR 검사/출력 | process |',
        '|---|---|---:|---:|---:|---:|---:|---:|---:|']
    for r in rows:
        if r['method'] == 'seed':
            continue
        values = [r.get(k) for k in ['seed_seconds', 'initialization_seconds', 'local_seconds', 'ilp_solve_seconds', 'final_audit_seconds', 'verification_seconds', 'process_seconds']]
        lines.append(f"| {r['case']} | {r['method']} | "+' | '.join(number(v, 3) for v in values)+' |')
    lines += ['', 'Orbit solver 세부 실행 시간과 bound/status는 `external*/orbit-report.json`의 '
        '`solver_records`에 보존했다. 이 합계는 partition ILP 시간이며 전체 process와 같지 않다. '
        'DaCapo/EVA/ELASM은 외부 compiler process 시간이고 ILP solver를 호출하는 방식이 아니므로 '
        'ILP solve 시간으로 대체하지 않는다.', '',
        '## 탐색 횟수와 수렴 상태', '',
        '모든 local 실행은 time limit 종료다. **수렴 step은 확인되지 않았다.** '
        '최종 개선 step과 무개선 횟수를 수렴 증명으로 해석하지 않는다. '
        '최적 인증은 각각의 고정 경계 부분 ILP에만 해당한다.', '',
        '| 입력 | 방법 | local 시도 | ILP 크기 표본 | 부분 최적 인증 | 수락 | 마지막 개선 step | 이후 시도 |',
        '|---|---|---:|---:|---:|---:|---:|---:|']
    for r in rows:
        if r['method'] == 'seed':
            continue
        s = r['statistics']
        assert not s['certified_selected_neighborhood_exhaustion'], 'revise convergence text'
        lines.append(f"| {r['case']} | {r['method']} | {s['local_calls']} | {s['sizes']['model_variables']['count']} | {s['certified_local_calls']} | {s['accepted_improvements']} | {s['last_improvement_step']} | {s['calls_after_last_improvement']} |")
    lines += ['', '## 실제 부분 문제 크기', '',
        '각 칸은 min/평균/max다. 경계 확장 상한으로 거절된 호출은 ILP 크기 표본에 포함되지 않는다. '
        '모델은 core만이 아니라 외부 고정 action과 input proxy도 포함한다. '
        'Cost factor는 finite lookup relation 수이고, constraint factor는 ILP 선형 제약 행 수다. '
        'C2에는 별도 lookup cost factor가 없으므로 —로 표시한다.', '',
        '| 입력 | 방법 | core | 전체 축소 nodes | 자유 use edges | 변수 | 제약 행 | lookup cost factors |',
        '|---|---|---|---|---|---|---|---|']
    for r in rows:
        if r['method'] == 'seed':
            continue
        s = r['statistics']['sizes']
        values = [s.get(k) for k in ['core_nodes', 'reduced_nodes', 'free_use_edges', 'model_variables', 'model_constraints']]
        values.append(cf[r['case'], r['method']])
        lines.append(f"| {r['case']} | {r['method']} | "+' | '.join(span(v) for v in values)+' |')
    lines += ['', '외부 고정 nodes/proxy/use-edge 각각의 min/mean/max와 모델 구성·검증 시간도 '
        '`ours-report.json`에 있다. 전역 graph 전체를 매 local 호출마다 다시 평가하는 방식은 사용하지 않는다. '
        '다만 경계 검증 구간이 32개보다 훨씬 클 수 있으므로 스텝당 비용을 무조건 O(32)라고 주장할 수 없다.', '',
        '## 측정·재현 자료와 출처', '',
        f"- Profile canonical JSON SHA256: `{summary['profile_sha256']}`. 파일 bytes SHA는 `summary.json`의 "
        '`profile_file_sha256`에 별도로 기록했다. `profile-n15-v2/profile.raw.json`, source/binary SHA, '
        '`run-provenance.json`에 측정 표본과 빌드 조건을 보존했다. 회전은 16k slots 전체, 다른 커널은 8개 테스트 값을 검사했다. '
        '이는 전체 모델 정확도 검증이 아니다.',
        '- `summary.json`, `ours-report.json`, `ours/*.json`에 전체 결과·호출별 크기·시간·solver status를 보존했다. '
        '`external*`에는 원래 compiler 로그, IR, solver records, image digest가 있다. '
        '실패·timeout에는 비용을 만들지 않았다. 180초 추가 비교는 별도 경로에 보존했다.',
        '- 재현 순서: `tools/prepare_c3_large.py` → `tools/prepare_c3_baseline_profile.py` → '
        '`tools/compare_c3_large.py` → `tools/run_c3_large_orbit.py` → `tools/run_c3_large_dacapo.py` → '
        '`tools/summarize_c3_large.py`. Profiler는 `tools/run_c3_profile.py --log-n 15 --rotations`. '
        '기존 결과 위에서 measurement를 덮어쓰지 말고 새 경로/태그를 사용한다.',
        '- 공개 DAG/Orbit 방법: [USENIX Security 2026 논문 페이지](https://www.usenix.org/conference/usenixsecurity26/presentation/zhou), '
        '[공식 Orbit 소스](https://github.com/cmu-cryptosystems/Orbit). 논문 보고 수치를 본 실험의 측정값으로 옮기지 않았다.',
        '- DaCapo: [USENIX Security 2024 논문](https://www.usenix.org/conference/usenixsecurity24/presentation/cheon), '
        '[공식 artifact](https://github.com/corelab-src/dacapo). '
        '[ELASM 공식 소스](https://github.com/corelab-src/elasm). 현재 비교에서는 DaCapo artifact에 포함된 scale pass를 사용했다.', '',
        '이번 결과가 뒷받침하는 것은 제한된 메모리의 부분 ILP 반복이 수만~14만 노드의 전체 스케줄을 유지하며 '
        '개선할 수 있다는 점이다. C3의 우월성·정해 근접성·원래 논문 조건에서의 baseline 승리는 아직 보이지 않았다. '
        '우선순위는 출력 구현과 목적함수 일치, lookup ILP 축소, 그 다음 반복 실험과 전체 암호화 실행 검증이다.', '']
    verification = BASE/'verification-final.json'
    if verification.exists():
        v = read(verification); audit = read(BASE/'evidence-audit.json')
        assert v['passed'] and audit['status'] == 'passed'
        lines += ['## 구현 및 결과 감사', '',
            f"- CTest {v['ctest']['passed']}/{v['ctest']['total']}, Orbit/backend·bridge·harness 회귀 {v['baseline_regression']['passed']}개, "
            f"실제 HEIR export/import 회귀 {v['heir_import_regression']['passed']}개 통과. Python syntax 검사 통과.",
            '- 새 검사는 unary rotation/negate/public-add 비용의 부분 모델 remapping, 고정 경계 oracle 대조, '
            'off-grid 가격 거절, 모든 signed rotation offset의 순열 보존과 반복 operand import를 포함한다.',
            f"- 저장된 전체 해 {audit['saved_whole_local_plans']}개, 외부 complete plan {audit['validated_external_plans']}개 감사 통과. "
            f"{audit['local_calls']:,} local 시도와 {audit['accepted_improvements']:,} strict 내부 목적 개선을 재집계했다. "
            '44개 해 모두 native direct 비용과 공통 출력 비용 차이를 bootstrap 준비 연산의 실측 비용으로 정확히 대조했다. '
            '이는 두 목적이 같다는 뜻이 아니며 위 region 2건의 common 비용 악화는 그대로 남는다.',
            '- 최초 추가 검사에는 CLI 전용 test를 pytest에 넣은 호출 오류와 stale focused HEIR binary 선택이 있었다. '
            '요구하는 driver/engine 인자를 제공하고 export pass가 있는 기존 full heir-opt로 3개를 다시 실행해 통과했다. '
            '초기 로그는 보존하고 최종 상태는 `verification-final.json`에 기록했다.', '']
    REPORT.write_text('\n'.join(lines))
    print(REPORT)


if __name__ == '__main__':
    main()
