#!/usr/bin/env python3
"""Combine matched C2 runs and explicitly separated historical experiments."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'results/all-methods-2026-11-02'
DOC = ROOT / 'docs/ALL_METHODS_COMPARISON_2026_11_02.md'


def read(path):
    return json.loads((ROOT / path).read_text())


def fmt(value, digits=2):
    if value is None:
        return '—'
    if isinstance(value, bool):
        return 'yes' if value else 'no'
    if isinstance(value, int):
        return f'{value:,}'
    if isinstance(value, float):
        return f'{value:,.{digits}f}'
    return str(value).replace('|', '\\|').replace('\n', ' ')


def table(headers, rows):
    return '\n'.join(['| ' + ' | '.join(headers) + ' |',
                      '|' + '|'.join(['---'] * len(headers)) + '|'] +
                     ['| ' + ' | '.join(fmt(v) for v in row) + ' |' for row in rows]) + '\n'


def size(stats, key):
    v = stats.get('sizes', {}).get(key, {})
    if not v or not v.get('count'):
        return '—'
    return f"{fmt(v.get('min'))} / {fmt(v.get('mean'))} / {fmt(v.get('max'))}"


def objective(result, model):
    if model == 'c0':
        return result['bootstrap_count']
    if model == 'c1':
        return result['bootstrap_cost']
    return result['cost']['total_cost']


def summary(report, external):
    cases = report['cases']
    best = []
    for case in cases:
        valid = [r for r in report['rows'] if r['case'] == case['name'] and
                 r.get('c2_cost') is not None and r['status'] in ('validated', 'recovered_valid_incumbent')]
        local = [r for r in valid if r['kind'] == 'local']
        value = min(r['c2_cost'] for r in local)
        winners = [r for r in local if r['c2_cost'] == value]
        fastest = min(winners, key=lambda r: r['process_seconds'])
        refs = [r for r in report['references'] if r['name'] == case['name']]
        reference = refs[0].get('reference', {}) if refs else {}
        optimum = reference.get('incumbent_objective') if reference.get('certified_optimal') else None
        best.append({'case': case['name'], 'nodes': case['nodes'], 'initial_cost': case['initial_cost'],
                     'best_c2_cost': value, 'best_methods': [r['method'] for r in winners],
                     'fastest_tied_method': fastest['method'], 'process_seconds': fastest['process_seconds'],
                     'local_seconds': fastest.get('local_seconds'),
                     'common_cost': fastest.get('common_cost'),
                     'seed_plus_process_seconds': case['common_seed_preparation_seconds'] + fastest['process_seconds'],
                     'reference_optimum': optimum,
                     'relative_gap_to_certified_optimum': (value - optimum) / optimum if optimum else None})
    return {'scope': report['contract'], 'best_by_case': best, 'external': external,
            'verified_run_count': sum(r['status'] in ('validated', 'recovered_valid_incumbent') for r in report['rows']),
            'unique_verified_schedules': len({(r['case'], r['schedule_sha256']) for r in report['rows']
                                             if r['status'] in ('validated', 'recovered_valid_incumbent')}),
            'no_verified_optimizer_result_count': sum(r['status'] == 'no_verified_optimizer_result' for r in report['rows']),
            'seed_not_found_count': sum(r.get('termination') == 'seed_not_found' for r in report['rows'])}


def make_document(report, external, compact):
    chunks = []
    def add(text):
        chunks.append(text.rstrip() + '\n')
    cases = report['cases']
    names = [c['name'] for c in cases]
    lookup = {(r['case'], r['method']): r for r in report['rows']}
    add('# 전체 방식 비교 — 2026-11-02')
    add('현재 구현된 C2 방식 20개를 5개 입력에서 다시 실행했다. 구간 선택기 15개, '
        'native micro B&B 1개, 기존 native optimizer 3개, fresh greedy 초기화 1개다. '
        '전역 ILP, Orbit+HiGHS, DaCapo를 별도 기준으로 두고, C0/C1·이전 행렬·실제 ML·'
        'seed portfolio·실행 엔진 대조까지 아래에 구분해 모았다. 비용은 작을수록 좋다. '
        '각 방식 1회 관측이며 확률적 선택기의 통계적 순위나 자동 선택 임계값을 확정한 실험은 아니다.')
    add('2026-11-03 후속 연구 방향은 [CKKS 공동 관리·시간–품질 평가 계획]'
        '(JOINT_CKKS_RESEARCH_DIRECTION_2026_11_03.md)에 정리했다. 아래 기존 결과는 '
        '그대로 보존하며, Orbit의 동일 문제 정해를 능가하는 것을 C2의 목표로 삼지 않는다.')
    add('## 1. 무엇을 비교하는가')
    add(table(['차원', '방식', '해석'], [
        ['목적함수', 'C0 / C1 / C2', '개수 / target-level 가중 bootstrap / bootstrap+rescale. 목적함수가 달라 직접 비용 순위를 섞지 않음'],
        ['기존 이동', '삭제·target 변경·(1,1) 이동·(2,1) 통합·(1,2) 분할·ejection chain', '기존 native optimizer; C2의 재스케줄 경로와 resident local ILP는 구현 비용도 다름'],
        ['부분 최적화', 'BFS candidate / overlapping-window / hybrid', 'core만 자유, 외부 action 고정 halo를 포함하는 조건부 ILP'],
        ['정적 사각형', 'node/mul 좌표 × IID/random walk', '사용자 원안. 구간 선택 자체에는 BFS를 사용하지 않음'],
        ['K-path', 'K=1/2/4 full-path union', 'source→sink 경로 전체, 경로 길이 제한 없음; 겹치는 경로일 수 있음'],
        ['Chain 제한', 'HLD K=1/2/4, K=2 whole', '정적 primary-parent forest의 HLD; 원본 DAG cross-edge 보존. Ejection chain과 다름'],
        ['부분 solver', 'HiGHS ILP / native bounded B&B', '둘 다 같은 조건부 문제를 목표. 제한 종료는 부분 최적성 증명 아님'],
        ['초기화', 'rescale-greedy / fresh native greedy / two-price portfolio', '구간 선택과 독립인 축. Portfolio는 실제 목적함수로 재평가해 seed 선택'],
        ['실행 엔진', 'stateless / resident transactional delta', '같은 탐색 순서·같은 해의 실행 비용 대조'],
        ['외부 기준', 'C2 global ILP / Orbit original Gurobi 및 HiGHS port / DaCapo', '전역 ILP만 동일 C2 목적함수의 정해 기준. 외부 compiler는 완성 IR을 공통 가격으로 평가'],
        ['별도 계획', '학습 selector, probe/cone closure, kick, 정확한 chain 전이표', '미구현. 성능 열을 만들지 않음'],
    ]))
    add('Overlapping-window ILP와 hybrid에는 경계 상태를 저장·결합하는 DP 점화식이 없다. '
        '따라서 이 보고서에서는 DP라고 부르지 않는다. 전역 ILP는 비교용 정해 계산이며 '
        '각 휴리스틱의 최종 비용에 전역 ILP 후처리를 적용하지 않았다.')
    add('## 2. 새 C2 실험 조건')
    add('공통 가격은 bootstrap(target level 3) 1000, rescale 1이다. 같은 정규화 입력과 '
        '같은 rescale-greedy seed를 고정하고, 각 local process에 시작·입력 로딩·인덱스 생성·'
        '초기 native 검증을 포함한 10초 deadline을 준다. Solver 1 thread, 개별 ILP 최대 3초, '
        'core+fixed-halo cap 512, 입력 proxy는 별도 집계다. 종료 audit/보고서 쓰기는 최대 30초 '
        'cleanup 유예를 쓰므로 실제 process가 10초를 넘을 수 있다. Seed를 한 번 만드는 시간은 '
        '아래 별도 열에 있으며 각 10초에 포함되지 않는다. 따라서 외부 compiler의 처음부터 10초와 '
        '완전히 같은 end-to-end 예산이라고 해석하면 안 된다. 별도 export·검증 시간도 포함해 판단한다.')
    add('BFS/window/hybrid/HLD는 총 core 32(별도 BFS12와 native-micro12는 12), window stride 16이다. '
        'HLD K=2 whole은 총 core 예산도 해제한다. K-path는 길이를 자르지 않는다. '
        '정적 사각형은 폭 8/16/32, 높이 1/2/4, core cap 128, seed 20261102를 사용한다. '
        '큰 구간은 halo 한도를 넘으면 전체 후보를 거절하며 잘라서 다른 문제로 바꾸지 않는다. '
        'Random region의 proposal_limit은 수렴 증명이 아니다. Native micro는 stateless 경로이므로 '
        'ILP와의 실행 시간 차이에는 backend뿐 아니라 검증/직렬화 구현 차이도 있다.')
    add('모든 C2 local 방식은 앞 경계의 외부 입력 level/scale을 고정하고 core의 raw '
        '입력 제약을 검사한다. 뒤쪽은 외부 관리 action을 고정한 채 다음 bootstrap의 '
        '직전 raw 입력 조건까지, bootstrap이 없으면 실제 sink까지 halo로 검사한다. '
        '출구 상태를 과거 값에 모두 고정하지는 않는다. 따라서 외부 상태는 실행 가능한 '
        '범위에서 변할 수 있지만 외부 bootstrap/rescale 배치는 유지한다. C0/C1의 '
        'scalar A/R 요약을 C2의 coupled level/scale 경계와 동일시하지 않는다.')
    add(table(['입력', 'C2 nodes', 'use edges', '초기 비용', '공통 seed 준비 초', '소스'],
              [[c['name'], c['nodes'], c['use_edges'], c['initial_cost'],
                c['common_seed_preparation_seconds'], c['source_kind']] for c in cases]))
    add('MNIST는 HEIR 실제 소스에서 추출한 DAG이며 public weight를 CtPt로 유지한다. '
        'Closed/braided는 비대칭·재수렴 구조를 통제한 합성 DAG, matrix2는 합성 행렬 제어군이다. '
        'Matrix2의 다중 입력은 현재 Earth bridge가 지원하지 않아 native 스케줄만 검증했다. '
        '다른 입력은 완성 Earth IR의 독립 upstream state checker까지 실행했다. 합성 단일 입력의 '
        '산술 spot check는 두 유한체에서 수행한다. MNIST의 opaque public constant에는 literal이 '
        '없어 산술 동치/CKKS 정확도는 이 실험에서 확인하지 않았다.')
    add('## 3. 동일 seed에서 얻은 C2 비용')
    rows = []
    for method in report['methods']:
        rows.append([method['name']] + [lookup[(name, method['name'])].get('c2_cost')
                                        if lookup[(name, method['name'])]['status'] in ('validated', 'recovered_valid_incumbent')
                                        else ('seed 미발견' if lookup[(name, method['name'])].get('termination') == 'seed_not_found' else '미반환')
                                        for name in names])
    add(table(['방식'] + names, rows))
    add('`native-greedy-seed`만 자체 fresh seed를 만드는 초기화 기준이다. 나머지는 공통 seed에서 '
        '출발한다. `legacy-joint/chain`의 미반환은 10초 내 optimizer가 검증 가능한 최종 schedule을 '
        '돌려주지 못했다는 뜻이다. 남아 있는 초기 checkpoint를 optimizer 결과로 채점하지 않았다. '
        '실행 불가능 판정이나 장시간 품질의 열등함을 의미하지 않는다.')
    add('99,996노드 fresh native greedy는 반환은 했지만 seed_not_found 상태였다. '
        '공통 rescale-greedy seed는 실행 가능하므로 이를 문제 자체의 infeasible 판정으로 '
        '해석하지 않는다.')
    add(table(['입력', '최저 관측 비용', '동률 중 가장 빨리 반환한 방식', 'local / process 초',
               'seed+process 초', '인증 정해 대비 gap'],
              [[r['case'], r['best_c2_cost'], r['fastest_tied_method'],
                f"{fmt(r['local_seconds'])} / {fmt(r['process_seconds'])}", r['seed_plus_process_seconds'],
                f"{100*r['relative_gap_to_certified_optimum']:.2f}%" if r['relative_gap_to_certified_optimum'] is not None else '정해 없음']
               for r in compact['best_by_case']]))
    add('최저 관측값과 전역 정해는 구분한다. 동률 최단 시간은 이번 단일 실행의 반환 시간이며 '
        '최초로 그 비용에 도달한 시각이나 반복 실행 평균은 아니다.')
    add('## 4. C2 전역 ILP 정해와 계산 시간')
    refrows = []
    for row in report['references']:
        ref = row.get('reference', {})
        refrows.append([row['name'], ref.get('status', row.get('status')), ref.get('certified_optimal', False),
                        ref.get('incumbent_objective'), ref.get('best_bound'), ref.get('runtime_seconds'),
                        row.get('build_seconds'), row.get('process_seconds'),
                        '기존 동일 instance hash; solver thread 조건 다름' if row.get('reused') else
                        ('미실행 (size policy)' if row.get('status') == 'not_run_size_policy' else '이번 실행, 1 thread')])
    add(table(['입력', '상태', '정해 인증', 'ILP incumbent', 'lower bound', 'ILP solve 초',
               'model 초', 'process 초', '측정'], refrows))
    add('동일 정규화 인스턴스 hash의 기존 정해는 다시 풀지 않고 재사용했다. 그 solve 시간은 '
        '이번 1-thread local 실행과 solver 속도를 직접 비교하는 값이 아니다. 신규 전역 ILP는 '
        '180초 제한이다. 99,996노드는 size policy(전역 모델 2000노드 이하)로 실행하지 않았으므로 '
        'timeout·infeasible·정해 gap을 만들지 않는다. Orbit의 출력 proxy 포함 목적값/bound도 '
        '이 C2 lower bound로 사용하지 않는다.')
    add('## 5. 구간 선택·solver·후처리 상세')
    add('Local 1호출을 1 step으로 센다. 선택 후보 수, 실제 ILP 호출 수, 개선 채택, 마지막 개선, '
        '인증된 최종 무개선 sweep step을 구분한다. Confirm 열이 비어 있으면 수렴을 주장하지 않는다. '
        '크기 셀은 최소 / 평균 / 최대이며, 실제 nodes=core+fixed halo+proxy다. Factor는 ILP 제약 행이다. '
        'Native B&B에는 ILP 변수·행 수가 없으므로 비워 둔다. 단계별 시간이 있는 완료 호출만 '
        'ILP 합계에 들어가며, 복구된 partial report의 시간은 하한일 수 있다.')
    add('Process는 초기화·local·최종 audit·보고서 쓰기를 포함한다. Seed 열은 공통 seed를 읽고 '
        '검증하는 process 내 시간이며 init의 일부다. 마지막 export/check 열은 별도 물리 IR 출력과 '
        '검증, 또는 동일 schedule hash 검증 cache 조회다. Cache 조회를 새로운 IR 전체 검사 시간으로 '
        '해석하지 않는다. 후처리에서 objective 개선을 위한 추가 ILP를 돌리지 않았다.')
    for case in cases:
        name = case['name']
        add(f'### {name} ({case["nodes"]:,} nodes)')
        timing, steps, sizes = [], [], []
        for method in report['methods']:
            r = lookup[(name, method['name'])]
            s = r.get('statistics', {})
            timing.append([method['name'], r.get('seed_seconds'), r.get('initialization_seconds'),
                           r.get('local_seconds', r.get('optimizer_seconds')), r.get('ilp_solve_seconds'),
                           r.get('final_audit_seconds'), r.get('process_seconds'), r.get('verification_seconds'),
                           ('fresh_native_only' if not case['external_graph_available'] and r.get('verification_mode') == 'fresh_native_and_foreign'
                            else r.get('verification_mode', '—'))])
            steps.append([method['name'], s.get('local_calls', r.get('evaluations')), r.get('actual_ilp_calls'),
                          s.get('accepted_improvements', r.get('accepted_moves')), s.get('last_improvement_step'),
                          s.get('confirmed_no_improvement_step'), r.get('halo_limited_calls'),
                          r.get('termination', r['status'])])
            sizes.append([method['name'], size(s, 'core_nodes'), size(s, 'reduced_nodes'),
                          size(s, 'use_edges'), size(s, 'model_variables'), size(s, 'model_constraints')])
        add(table(['방식', 'seed read 초', 'init 초', 'local/optimizer 초', 'ILP 합계 초',
                   '최종 audit 초', 'process 초', '별도 export/check 초', '검증 방식'], timing))
        add(table(['방식', 'local calls / native evals', '실제 ILP calls', '개선', '마지막 개선 step',
                   'Confirm step', 'halo 거절', '종료'], steps))
        add(table(['방식', 'core nodes', '실제 nodes', 'use edges', 'ILP vars', 'factor rows'], sizes))
    add('## 6. Orbit·DaCapo와 완성 코드 비교')
    add('단일 입력 4개에 대해 같은 원본 IR·물리 profile·공통 가격을 사용한다. Orbit은 원본 '
        '압축·SISO/bypass 분할·QBP 정책에 HiGHS backend를 연결했고 1 thread, process 시작 기준 '
        '10초 deadline, 30초 cleanup 유예다. DaCapo는 고정 Docker image를 네트워크 없이 1 CPU로 '
        '실행하며 compiler process를 10초 제한한다. VM/container·구현 언어·초기화 정책이 달라 '
        '같은 기계의 동일 native solver 속도 실험은 아니다. DaCapo process 시간에는 container '
        '시작이 제외되고, C2 seed 준비와 모든 방식의 별도 검증은 따로 표시한다.')
    erows = []
    for case in cases:
        name = case['name']
        locals_ = [r for r in report['rows'] if r['case'] == name and r['kind'] == 'local' and
                   r.get('common_cost') is not None and r['status'] in ('validated', 'recovered_valid_incumbent')]
        if locals_:
            best = min(locals_, key=lambda r: (r['common_cost'], r['process_seconds']))
            erows.append([name, 'FarkFHE ' + best['method'], best['common_cost'], None, 'validated whole IR',
                          best['process_seconds'], case['common_seed_preparation_seconds'], best['verification_seconds']])
        else:
            erows.append([name, 'FarkFHE', None, None, 'native-only multi-input; Earth bridge unsupported', None, None, None])
        for method in ['orbit-highs', 'dacapo']:
            r = next((r for r in external if r['case'] == name and r['method'] == method), {})
            erows.append([name, method, r.get('common_cost'), r.get('in_memory_common_cost'), r.get('status', 'not_run'),
                          r.get('process_seconds'), None, r.get('verification_seconds')])
    add(table(['입력', '방식', '완성 IR 공통 비용', 'in-memory만 확인한 비용', '코드 출력/검증', 'process 초',
               '별도 seed 준비 초', '별도 검증 초'], erows))
    add('FarkFHE 공통 비용에는 bootstrap 입력 scale 준비에 필요한 물리 rescale도 포함되어 '
        'C2 내부 목적값보다 클 수 있다. Orbit에는 평가 adapter의 sink scale 40 정규화 비용이 '
        '포함된다. 부분 모델 incumbent만 있고 whole-DAG plan이 없으면 비용은 표시하지 않는다. '
        '실제 코드 점검은 IR 상태 계약·지원되는 합성 입력의 산술 동치까지다. 이 표는 실제 CKKS '
        '암호화 실행 시간이나 복호화 오차를 새로 측정한 결과가 아니다.')
    add('이번 Orbit closed8은 deadline에서 일부 QBP 요청을 완료하지 못해 optimizer_failed로 '
        '종료했다. MNIST는 in-memory 상태 검증과 비용 3006을 얻었지만 원본 writer의 mixed '
        'single/double add 오류로 IR을 출력하지 못했다. 99,996노드는 QBP 부분 ILP 요청 단계에 '
        '진입했으나 40초 outer limit으로 종료했고 완료 solver record가 0개다. '
        '완료 기록이 없다고 solve가 시작되지 않았다고 단정할 수 없으며, 모델 구성과 '
        'solver 실행 시간을 이 기록으로 분리할 수 없다.')
    orbit_sizes = []
    for r in external:
        if r['method'] != 'orbit-highs':
            continue
        records = r.get('solver_records', [])
        orbit_sizes.append([r['case'], len(records),
                            sum(x.get('solve_seconds', 0) or 0 for x in records),
                            max((x.get('variables') or 0 for x in records), default=0),
                            max((x.get('linear_constraints') or 0 for x in records), default=0)])
    add(table(['Orbit 입력', '부분 ILP 요청', '기록된 solve 합계 초', '최대 vars', '최대 factor rows'], orbit_sizes))
    add('## 7. 이전 C0/C1 및 원래 가중 행렬 결과 — 별도 조건')
    add('아래는 기존 artifact를 재집계한 결과다. C0는 개수, C1은 레벨별 가중 가격, '
        'C2는 원래 target 가격 1/3/10·rescale 2(또는 명시적 rescale0 ablation)를 사용한다. '
        '새 1000/1 C2 표와 숫자를 직접 비교하지 않는다. 기존 move/chain이 어디서 막혔는지와 '
        '부분 최적화의 개선 효과를 보존하기 위한 표다. Limit incumbent를 정해라고 부르지 않는다.')
    old = read('results/completion-2026-10-30/matrices/report.json')['rows']
    add(table(['입력', '모델', 'nodes', 'greedy 비용 / ms', 'ejection 비용 / ms',
               'global incumbent', 'bound', 'global solve 초 / 상태'],
              [[r['workload'], r['model'], r['nodes'],
                f"{fmt(objective(r['greedy']['result'],r['model']))} / {fmt(r['greedy']['median_ms'])}",
                f"{fmt(objective(r['chain']['result'],r['model']))} / {fmt(r['chain']['median_ms'])}",
                r['reference'].get('incumbent_objective'), r['reference'].get('best_bound'),
                f"{fmt(r['reference'].get('runtime_seconds'))} / {r['reference']['status']}"] for r in old]))
    add('### C0/C1 A/R 경계 + native micro-exact')
    add('동일 seed 정책, domain core 최대 24·free sites 최대 8·DFS work 4096, '
        'Release 5회 median process ms. Micro µs는 부분 solver 내부 시간이며 선택·'
        'required-level 갱신·최종 검증을 제외한다. 같은 외부 호출 수는 같은 compute 예산이 아니다.')
    old = read('results/slack-domains-2026-10-30/benchmark.json')['rows']
    add(table(['matrix', '모델', 'ejection 비용', 'domain 비용', 'ejection ms', 'domain ms',
               'micro mean µs', 'global incumbent / solve 초 / 상태'],
              [[r['n'], r['model'], objective(r['chain'], r['model']), objective(r['domain'], r['model']),
                r['chain_median_ms'], r['domain_median_ms'], r['micro_mean_us'],
                f"{fmt(r['reference'].get('incumbent_objective'))} / {fmt(r['reference'].get('runtime_seconds'))} / {r['reference']['status']}"]
               for r in old]))
    add('### C2 원래 가중 matrix: BFS / window / hybrid')
    old = read('results/local-search-reporting-2026-10-31/comparison.json')['rows']
    add('Core12, stride6, 기존 chain seed, local 30초·최대 2 sweep. 모두 선택된 최종 '
        'sweep의 부분 최적성을 확인했다. 전역 모든 domain의 최적성은 아니다. Halo가 전체 '
        '그래프에 가까워질 수 있다는 원래 관측도 남긴다.')
    add(table(['matrix', '선택', '초기→최종', 'local 초', 'calls / 개선', '마지막 / Confirm step',
               '실제 nodes min/mean/max', 'factor rows min/mean/max'],
              [[r['matrix'], r['selection'], f"{r['before']}→{r['after']}", r['seconds'],
                f"{r['local_calls']} / {r['accepted_improvements']}",
                f"{r['last_improvement_step']} / {r['confirmed_no_improvement_step']}",
                size(r, 'reduced_nodes'), size(r, 'model_constraints')] for r in old]))
    weighted_refs = []
    for n, file in [(2, 'results/completion-2026-10-30/c2-2x2-extended-reference.json'),
                    (3, 'results/slack-domains-2026-10-30/c2-global-3.json'),
                    (4, 'results/slack-domains-2026-10-30/c2-global-4.json')]:
        raw = read(file); ref = raw.get('reference', raw)
        local_value = min(r['after'] for r in old if r['matrix'] == n)
        weighted_refs.append([n, ref['incumbent_objective'], ref['best_bound'],
                              ref['runtime_seconds'], ref['status'], local_value,
                              f"[{fmt(ref['best_bound'])}, {fmt(min(local_value, ref['incumbent_objective']))}]"])
    add('같은 원래 가중 모델의 후속 180초 전역 reference는 다음과 같다. 4×4에서 '
        'local 비용 160은 제한 종료 ILP incumbent 212보다 좋지만 정해 인증은 아니다.')
    add(table(['matrix', 'global incumbent', 'bound', 'solve 초', '상태', 'local 최저',
               '전역 최적값의 알려진 구간'], weighted_refs))
    add('## 8. 실제 ML/vision 6개 및 seed portfolio — 이전 별도 조건')
    add('같은 실제 소스라도 공개 weight·정규화·가격·seed가 다른 실험을 새 표에 섞지 않는다. '
        '아래 2026-10-31 공통 가격 결과의 Orbit 원본 Gurobi는 일부 in-memory plan만 검증하고 '
        'writer가 실패했다. 그 비용은 완성 IR을 emit한 결과와 표시를 구분한다. '
        'Two-price portfolio는 base seed와 auxiliary 가격 seed를 실제 가격으로 다시 평가해 '
        '고른 뒤 각 selector를 독립 실행한 초기화 비교다. 두 seed 생성 시간을 모두 포함한다.')
    local = read('results/baselines-2026-10-31/farkfhe-comparison.json')['rows']
    port = read('results/baselines-2026-10-31/farkfhe-portfolio-comparison.json')['rows']
    dacapo = read('results/baselines-2026-10-31/dacapo-comparison.json')['rows']
    orbit = read('results/baselines-2026-10-31/summary.json')['rows']
    refs = read('results/baselines-2026-10-31/farkfhe/report.json')['rows']
    mrows = []
    for rr in refs:
        name = rr['name']; ref = rr['reference']
        one = next(r for r in local if r['name'] == name and r['kind'] == 'local')
        many = next(r for r in port if r['name'] == name and r['kind'] == 'local')
        dr = next(r for r in dacapo if r['name'] == name)
        orb_row = next(r for r in orbit if r['name'] == name)
        orb = orb_row['orbit']
        mrows.append([name, one['management_cost'], many['management_cost'],
                      f"{fmt(many.get('seed_seconds'))} + {fmt(many.get('local_seconds'))}",
                      ref.get('incumbent_objective'), ref.get('runtime_seconds'), ref['status'],
                      dr.get('management_cost', dr.get('status')), dr.get('process_seconds'),
                      orb.get('sink_scale40_normalization', {}).get('normalized_management_cost'),
                      orb.get('optimizer_seconds'), orb_row['orbit_mode'] + ' / ' + orb.get('emission', {}).get('status', 'unknown')])
    add(table(['소스', '기존 local 공통 비용', 'portfolio 공통 비용', 'portfolio seed+local 초',
               'C2 global 내부 비용', 'global solve 초', 'global 상태', 'DaCapo 비용',
               'DaCapo process 초', 'Orbit 비용', 'Orbit optimizer 초', 'Orbit IR 출력'], mrows))
    add('Sigmoid/ReLU의 Orbit 열은 기본 압축 writer 실패 후 원본이 지원하는 '
        '`--no-compress` 재실행으로 IR 출력까지 성공한 기록이다. MNIST는 여전히 in-memory '
        '계획만 확인한 값이다. DaCapo upstream_crash는 낮은 3-level 조건의 exit 139이며 '
        '다른 파라미터 모두에서의 실패를 의미하지 않는다.')
    add('Portfolio 비용은 selector별 실행 중 가장 좋은 결과이며 단일 selector와 동일 총시간 '
        '실험이 아니다. ReLU/MNIST에서 seed 영향과 local domain 영향은 분리해서 봐야 한다. '
        '원본 코드 provenance·정규화·CtPt·opaque constant의 한계는 '
        '[baseline 보고서](BASELINE_COMPARISON_2026_10_31.md)와 '
        '[실제 소스 보고서](NONMATRIX_WORKLOADS_2026_10_31.md)에 있다. AES/검색/정렬 소스는 '
        'workload catalog에 확보했지만 이번 C2 CKKS end-to-end 비교 대상은 아니다.')
    add('## 9. 같은 탐색의 실행 엔진: stateless vs resident')
    old = read('results/c2-resident-2026-11-01/prefix-report.json')['rows']
    pairs = {}
    for r in old:
        pairs.setdefault(r['name'], {})[r['execution']] = r
    arows = []
    for name, pair in pairs.items():
        a, b = pair['stateless'], pair['resident']
        arows.append([name, a['local_seconds'], b['local_seconds'],
                      a['local_seconds'] / b['local_seconds'], a['process_seconds'], b['process_seconds'],
                      b['initialization_seconds'], b['final_audit_seconds']])
    add(table(['입력', 'stateless local 초', 'resident local 초', 'local 배수',
               'stateless process 초', 'resident process 초', 'resident init 초', 'resident audit 초'], arows))
    add('모든 쌍은 같은 첫 12회 구간·같은 action diff·같은 최종 schedule이다. '
        '따라서 이 이득은 새로운 heuristic의 품질 향상이 아니라 전체 그래프 반복 '
        '직렬화·재평가를 제거한 구현 효과다. 최악의 영향 cone이 크면 여전히 전파가 커질 수 '
        '있으므로 step 비용이 항상 O(core)라고 주장하지 않는다.')
    old = read('results/c2-resident-2026-11-01/quality60/report.json')['rows']
    add('동일 resident BFS32를 60초 실행했던 별도 대규모 품질 관측:')
    add(table(['입력', 'nodes', '공통 비용', 'process / local / export check 초', 'calls / 개선',
               '실제 nodes min/mean/max', 'factor rows min/mean/max', '종료'],
              [[r['name'], r['nodes'], r['common_cost'],
                f"{fmt(r['process_seconds'])} / {fmt(r['local_seconds'])} / {fmt(r['verification_seconds'])}",
                f"{r['statistics']['local_calls']} / {r['statistics']['accepted_improvements']}",
                size(r['statistics'], 'reduced_nodes'), size(r['statistics'], 'model_constraints'),
                r['statistics']['termination']] for r in old]))
    add('60초 비용을 새 10초 표의 순위에 섞지 않는다. 모두 시간 제한이며 수렴을 확인한 결과가 아니다.')
    add('### 이전 동일 전체 예산의 Orbit / domain 규모 비교')
    scale_rows = []
    for group in ['matched410', 'matched10k', 'pilot100k', 'large-core32']:
        artifact = read(f'results/orbit-domain-2026-11-01/{group}/report.json')
        for r in artifact['rows']:
            scale_rows.append([group, r['name'], r['method'], r.get('common_cost'),
                               r['process_seconds'], r.get('verification_seconds'), r.get('status')])
    add('이 표의 410노드는 180초, 약 1만/10만 노드는 60초 전체 예산이다. '
        'Seed 생성도 예산 안에 포함한 이전 stateless 실험이며 위 resident 수정 효과와 '
        '시간이 다르다. Closed 반복 구조에서는 Orbit의 작은 SISO/QBP 재사용이 유리하고, '
        '교차 공유 braided에서는 큰 부분 ILP가 부담이 되는 관측을 함께 보존한다.')
    add(table(['묶음', '입력', '방식', '공통 비용', 'process 초', '별도 export/check 초', '상태'], scale_rows))
    add('특히 closed588에서 Orbit 1,767,116 대비 수정 후 resident BFS32도 3,490,837로 '
        '높았다. 따라서 10만 노드에서 유효해를 반환했다는 것만으로 전반적인 품질 우위나 '
        '전역 근접성을 주장할 수 없다. [원본 규모 비교](ORBIT_DOMAIN_COMPARISON_2026_11_01.md)에 '
        '각 호출·factor·ILP 제한 상태가 있다.')
    add('### 이전 실제 CKKS 실행 확인')
    runtime = read('results/completion-2026-10-30/runtime/report.json')
    runtime_rows = [r for r in runtime['rows'] if 'mode' in r]
    add('아래는 이전 Lattigo v6.1.0 / Apple M3 Pro 실행 기록이다. 실제 암호화·'
        '복호화를 수행한 작은 코드 검증으로, 새 20개 selector를 실제 CKKS 실행한 '
        '표가 아니다. 45-bit scale·logN14, 행렬 5회/chain 3회 evaluation median이며 key setup·'
        'encrypt/decrypt는 evaluation 시간에서 제외했다. 새 10만 노드의 실행 가능성이나 '
        '수치 오차로 일반화하지 않는다.')
    add(table(['workload', '스케줄', 'eval median ms', 'samples', '최대 절대 오차'],
              [[r['workload'], r['mode'], r['eval_median_ms'], len(r['eval_samples_ms']), f"{r['max_abs_error']:.3e}"]
               for r in runtime_rows]))
    add('## 10. 라이선스·구현 상태 및 해석')
    add('Orbit 원본은 BSD artifact지만 원래 연결된 Gurobi는 별도 proprietary solver다. '
        '기본 제한 라이선스에서 2000변수/제약 제한으로 중단했던 braided24도 '
        'Orbit+HiGHS에서는 3006변수·3080행을 구성해 실행했다. 기존 대조에서 '
        '제한 안의 5개 사례는 원본 Gurobi와 같은 비용을 얻었고 braided24는 공통 비용 '
        '71169(180.03초 solve 합계, 시간 제한 incumbent)를 반환했다. 이는 라이선스 제거를 '
        '확인한 결과이며 Gurobi 대비 속도 우위나 C2 전역 정해를 의미하지 않는다. '
        '[backend port 검증](ORBIT_HIGHS_PORT_2026_11_01.md)을 참조한다.')
    add('상수 K나 core 크기만으로 전체 실제 부분 문제가 작다고 보장할 수 없다. '
        'Full path/whole chain은 외부 재수렴 halo가 커질 수 있고, K=1 HLD는 한 합류의 '
        '다른 입력을 함께 바꾸지 못해 개선이 막힐 수 있다. 이번 결과는 비용·진행 step·'
        '실제 factor 크기·초기화 비용을 함께 보고 조합해야 한다는 근거로 사용한다. '
        '자동 selector portfolio, probe 기반 closure, 중립 kick, chain 전이표, 학습 net의 '
        '유효성은 아직 이 표로 주장하지 않는다.')
    add('## 11. 검증·재현 자료')
    add(f"검증 가능한 optimizer 결과 {compact['verified_run_count']}개, 서로 다른 입력/schedule hash "
        f"조합 {compact['unique_verified_schedules']}개다. 동일 schedule은 instance·engine·source graph·"
        'profile hash까지 같은 경우에만 검증 결과를 재사용했다. 비용/실행 가능성 확인 없이 '
        '초기 checkpoint를 결과로 올린 행은 없다. Final source/seed hash·순차 실행 로그·'
        '출력 IR·native 스케줄·개별 호출 통계는 원본 JSON에 보존한다.')
    add('비교 후 Release CTest 15/15가 통과했다. '
        '[검증 로그](../results/all-methods-2026-11-02/ctest.log).')
    add('[품질 비교 그림](../results/all-methods-2026-11-02/local-quality.png)은 각 입력의 '
        '최저 관측 local 비용 대비 초과 비용(%)이다. 전역 optimality gap과 다르다. '
        '[PDF](../results/all-methods-2026-11-02/local-quality.pdf), '
        '[최종 artifact audit](../results/all-methods-2026-11-02/audit.json)도 보존했다.')
    add('```sh\npython3 tools/compare_all_methods.py --resume\n'
        'python3 tools/run_all_external.py --wait\n'
        '# DaCapo: results/all-methods-2026-11-02/external/run_dacapo.sh, 고정 image에서 실행\n'
        'python3 tools/collect_all_dacapo.py\n'
        'python3 tools/summarize_all_methods.py\n```')
    add('데이터: [fresh C2 report](../results/all-methods-2026-11-02/report.json), '
        '[압축 summary](../results/all-methods-2026-11-02/summary.json), '
        '[provenance](../results/all-methods-2026-11-02/provenance.json), '
        '[Orbit](../results/all-methods-2026-11-02/external/orbit-report.json), '
        '[DaCapo](../results/all-methods-2026-11-02/external/dacapo-report.json). '
        '이번 비교 도구는 알고리즘을 수정하지 않았으며 측정/검증/집계만 추가했다.')
    return '\n'.join(chunks)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.parse_args()
    report = read(BASE / 'report.json')
    expected = len(report['cases']) * len(report['methods'])
    if len(report['rows']) != expected:
        raise ValueError(f'incomplete campaign: {len(report["rows"])}/{expected}')
    external = []
    for file in ['external/orbit-report.json', 'external/dacapo-report.json']:
        path = BASE / file
        if not path.exists():
            raise ValueError(f'missing {path}')
        else:
            rows = read(path)['rows']
            if file.endswith('orbit-report.json'):
                for row in rows:
                    answer_path = BASE / 'external' / f"orbit-{row['case']}.json"
                    if answer_path.exists():
                        answer = read(answer_path)
                        row['emission'] = answer.get('emission')
                        row['diagnostic'] = answer.get('diagnostic')
                        if answer.get('status') == 'completed' and row.get('common_cost') is None:
                            row['in_memory_common_cost'] = answer.get('sink_scale40_normalization', {}).get('normalized_management_cost')
            external += rows
    compact = summary(report, external)
    (BASE / 'summary.json').write_text(json.dumps(compact, indent=2) + '\n')
    DOC.write_text(make_document(report, external, compact))
    code = ['tools/summarize_all_methods.py', 'tools/run_all_external.py', 'tools/collect_all_dacapo.py',
            'tools/plot_all_methods.py', 'tools/audit_all_methods.py',
            'integration/baselines/run_orbit.py', 'integration/baselines/orbit_highs.py',
            'integration/baselines/evaluate_earth.py', 'integration/baselines/c2_to_earth.py',
            'integration/baselines/ideal_arithmetic.py', 'integration/baselines/Dockerfile.dacapo',
            'results/all-methods-2026-11-02/external/run_dacapo.sh']
    (BASE / 'report-provenance.json').write_text(json.dumps({
        'code_sha256': {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in code},
        'docker_image_id': 'sha256:0b5852611640e81e0509e5decb2b12114a17b4923e6a6bf2dcedd19b918643ec',
        'historical_results': 'Reaggregated separately; not rerun or combined into same-budget rankings.'}, indent=2) + '\n')
    print(DOC)
    print(json.dumps(compact['best_by_case'], indent=2))


if __name__ == '__main__':
    main()
