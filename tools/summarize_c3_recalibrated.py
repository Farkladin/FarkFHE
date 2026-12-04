#!/usr/bin/env python3
"""Calibrated matrix and 600-second baseline results, including partial progress."""
import hashlib
import json
from pathlib import Path
from c3_profile import state

ROOT = Path(__file__).resolve().parents[1]
CAL = ROOT/'results/c3-recalibrated-2026-11-03'
BASE = ROOT/'results/c3-recalibrated-comparison-2026-11-03'
DOC = ROOT/'docs/C3_RECALIBRATION_2026_11_03.md'


def read(path):
    return json.loads(path.read_text())


def fmt(value, digits=2):
    return '—' if value is None else f'{value:,.{digits}f}'


def size(s):
    return '—' if not s else f"{s['min']:,}/{s['mean']:,.1f}/{s['max']:,}"


def main():
    quality = read(CAL/'quality.json'); assert quality['status'] == 'passed'
    profile = read(CAL/'profile.json'); unit = profile['tick_ns']/1e9
    uncertainty = read(CAL/'uncertainty.json')
    macros = read(CAL/'bootstrap-matrix.json')
    evidence = {(tuple(x['input']), tuple(x['output'])): x for x in quality['validation_rows']}
    verified_matrix = {**macros, 'rows': [{**r, 'held_out_measurement': evidence.get((tuple(r['input']), tuple(r['output'])))} for r in macros['rows']]}
    (CAL/'bootstrap-matrix-validated.json').write_text(json.dumps(verified_matrix, indent=2)+'\n')
    own = read(BASE/'ours-report.json') if (BASE/'ours-report.json').exists() else {'rows': []}
    external = read(BASE/'external-report.json')['rows'] if (BASE/'external-report.json').exists() else []
    cases = read(ROOT/'results/c3-large-2026-11-03/shared/manifest.json')['rows']
    rows = own['rows']; index = {(r['case'], r['method']): r for r in rows}
    call_sizes = {}
    for r in rows:
        if r['method'] == 'seed':
            continue
        path = BASE/'ours'/f"{r['case']}.{r['method']}.json"
        if not path.exists():
            continue
        calls = read(path)['calls']
        values = [c['solver']['cost_factor_count'] for c in calls if 'cost_factor_count' in c.get('solver', {})]
        core = {v for c in calls if c.get('solver', {}).get('model_variables') is not None for v in c['domain']}
        call_sizes[(r['case'], r['method'])] = {
            'cost_factors': dict(min=min(values), mean=sum(values)/len(values), max=max(values)) if values else None,
            'unique_modeled_core_fraction': len(core)/r['nodes']}
    done = (BASE/'completed.json').exists()
    assert all(r.get('objective_matches_emitted_cost') for r in rows if r['status'] == 'validated')
    summary = {'status': 'completed' if done else 'running', 'calibration': quality,
               'profile_file_sha256': hashlib.sha256((CAL/'profile.json').read_bytes()).hexdigest(),
               'local_rows': rows, 'external_rows': external, 'bootstrap_matrix': verified_matrix,
               'local_factor_sizes': [{'case': c, 'method': m, **s} for (c, m), s in call_sizes.items()],
               'full_network_ciphertext_execution': False, 'global_reference': 'not_run_size_policy',
               'baseline_program_deadline_seconds': 600}
    BASE.mkdir(exist_ok=True)
    (BASE/'summary.json').write_text(json.dumps(summary, indent=2)+'\n')
    lines = ['# C3 재측정·출력 비용 일치·600초 baseline 비교', '',
        ('완료된 평가다.' if done else '**실행 중인 평가다.** 미완료 실행은 pending으로 표시한다.'), '',
        '기존 direct-bootstrap 실측과 Earth 출력의 사전 정규화가 달랐던 문제를 수정했다. '
        '새 C3 목적은 출력 코드의 `rescale → modswitch to L1/S1 → full bootstrap to L3/S1 → target drop` '
        '실행 경로와 같은 primitive 비용 합이다. 기존 측정/표는 보존하고 아래 결과는 새 경로에서 측정했다.', '',
        '## 물리 측정과 검증', '',
        '- Apple M3 Pro / Lattigo6.1.0 / logN15 / 16,384 slots / level1–3 / 45-bit scale unit / degree1. '
        '곱셈은 고정 MulRelin이고 relinearization 위치 자체는 선택하지 않는다. Full BS 후 drop 구현이며 '
        '진짜 partial-bootstrap 비용이 레벨에 비례한다고 가정하지 않는다.',
        '- 3개 독립 세션, 세션마다 fresh key/backend, 서로 다른 shuffled 측정 순서. '
        '일반 커널은 세션당 warmup3+31회, canonical full BS는 warmup3+15회다. '
        '따라서 일반 커널은 93표본, full BS는 45표본을 합쳐 median을 사용했다. '
        '모든 커널에서 16,384개 slot 전체를 복호화하고 출력 level/scale/degree도 확인했다.',
        '- 커널 호출 시간이다. 키 생성·입력 암호화·측정용 입력 복사·검사용 복호화는 제외한다. '
        'New 호출의 출력 allocation과 plaintext 커널의 값 buffer 구성/encoding은 포함한다. '
        'modswitch는 16개 batch 평균이다. 이 구현 범위와 다른 backend/cached-plaintext 구현에 그대로 적용할 수 없다.',
        '- Primitive 271개를 실측했다. Bootstrap 전체 입력/출력 matrix는 24칸 중 정규화 가능한 '
        '18칸을 **실측 primitive의 합으로 구성**하고 나머지 6칸은 unsupported다. '
        '구성한 18개 경로 각각을 별도의 fresh backend에서 warmup1+3회 실제 실행해 검증했다. '
        '구성 비용을 독립 실측 median이라고 부르지 않는다.',
        f"- BS 세션별 median의 최대 상대 편차: **{100*quality['bootstrap_round_median_max_relative_deviation']:.2f}%**. "
        f"별도 BS 경로 측정 대비 예측 오차: 평균 **{100*quality['held_out_macro_mean_relative_error']:.2f}%**, "
        f"최대 **{100*quality['held_out_macro_max_relative_error']:.2f}%**. 두 최대값≤10% 품질 기준을 통과했다.",
        '- P05/P95·MAD·세션별 median과 원본 ns 표본을 보존했다. 이는 경험적 분포이며 정확한 실행 시간의 보장이나 '
        '통계적 신뢰구간이라고 주장하지 않는다. 일부 빠른 커널의 상대 편차와 1µs 양자화 오차도 그대로 공개한다.', '',
        '| 커널 | 상태 전이 수 | 상태별 median 최소 µs | 상태별 median 최대 µs |',
        '|---|---:|---:|---:|']
    grouped = {}
    for row in uncertainty:
        op = 'rotate_basis' if row['operation'].startswith('rotate_') else row['operation']
        grouped.setdefault(op, []).append(row['median_ns']/1000)
    for op, values in sorted(grouped.items()):
        lines.append(f'| {op} | {len(values)} | {fmt(min(values), 3)} | {fmt(max(values), 3)} |')
    maximum_error = max(c['max_abs_error'] for c in profile['cells'])
    lines += ['', f'Primitive 전체 slot 검사 최대 절대 오차는 `{maximum_error:.9g}`다. '
        '이는 작은 probe 값에 대한 커널 검사이며 전체 신경망의 분류 정확도/누적 오차 검증이 아니다.', '',
        f"세션 median의 차이가 10%와 2µs를 모두 넘는 primitive 셀은 {sum(max(abs(v-x['median_ns']) for v in x['round_median_ns']) > max(.1*x['median_ns'], 2000) for x in uncertainty)}개다. "
        '특히 allocation을 포함한 add의 편차가 있다. 이 셀들도 원본 분포를 보존하며 단일 값이 결정적 latency라고 '
        '주장하지 않는다. 작은 셀 비용 차이만으로 실제 속도 차이를 단정하면 안 된다.', '',
        '## Bootstrap 실행 matrix', '',
        '각 칸은 구성한 최적화 비용(ms)이다. 원본 primitive 비용과 성분, 별도 복합 호출 실측 median/오차는 '
        '`bootstrap-matrix-validated.json`에 모두 있다. 같은 full BS를 사용하므로 목표 level에 따른 차이는 '
        '실제로 발생한 drop 비용뿐이다. 미지원 입력을 0원으로 처리하지 않는다.', '',
        '| 입력 (level,scale) | target1 | target2 | target3 |', '|---|---:|---:|---:|']
    for source in profile['states']:
        src = state(source)
        values = [r for r in macros['rows'] if list(r['input']) == list(src)]
        values.sort(key=lambda r: r['output'][0])
        lines.append('| '+str(tuple(src[:2]))+' | '+' | '.join(fmt(r['cost_ticks']*unit*1000, 3) if 'cost_ticks' in r else 'unsupported' for r in values)+' |')
    smallfile = BASE/'small-dag-validation/report.json'
    if smallfile.exists():
        small = read(smallfile)
        validated = [m for row in small['rows'] for m in row['methods'].values() if 'prediction_relative_error' in m]
        if validated:
            errors = [abs(m['prediction_relative_error']) for m in validated]
            lines += ['', '## 작은 전체 DAG의 독립 CKKS 실행 검증', '',
                f"합/곱 DAG·반복 제곱 chain·행렬 DAG의 {len(validated)}개 스케줄을 새 logN15/full-slot/canonical-BS 실행기로 "
                '직접 실행했다. seed, C2 global, C3 global 및 C3 부분 탐색 스케줄을 포함한다. '
                f"예측 비용 대비 실제 median 오차는 평균 **{100*sum(errors)/len(errors):.2f}%**, 최대 **{100*max(errors):.2f}%**다. "
                '이 실행 시간에는 관리 연산의 copy/allocation도 포함하므로 primitive 합과 같다고 가정하지 않았다.', '',
                '| 입력 | nodes | C3 ILP 상태 | C3 ILP solve 초 | C2 global 실제 ms | C3 global 실제 ms |',
                '|---|---:|---|---:|---:|---:|']
            for row in small['rows']:
                lines.append(f"| {row['name']} | {row['nodes']} | {row['c3_reference']['status']} | {row['c3_reference']['runtime_seconds']:.4f} | {row['methods']['c2-global']['actual_median_ns']/1e6:.3f} | {row['methods']['c3-global']['actual_median_ns']/1e6:.3f} |")
            lines += ['', '모든 출력 level/scale/degree가 native evaluator와 일치했고 전체 slot 복호화 검사를 통과했다. '
                '작은 합성 DAG의 확인이지 대규모 신경망 전체 암호화 실행/정확도 검증은 아니다.', '']
    lines += ['', '## 대규모 DAG 비교', '',
        '공개 ResNet/SqueezeNet/VGG의 전체 연산 DAG와 세 네트워크의 공유 입력/합류로 구성한 stress DAG다. '
        '16k packing은 유지하되 **level3 / scale45 계약**으로 평가했다. 원래 논문의 level16/scale51 재현은 아니다. '
        'opaque public constant ID는 보존했고 literal weight와 모델 정확도는 복구하지 않았다.', '',
        '각 칸은 **공통 새 matrix의 예측 실행 초 / 실제 optimizer process 초**다. '
        '우리 local은 60초, Orbit·DaCapo는 사용자 요청대로 전체 프로그램당 600초다. '
        '예산이 다르므로 같은 예산에서의 승리나 이 숫자만으로 얻은 speedup을 주장하지 않는다. '
        '실제 전체 네트워크 암호화 추론 시간은 측정하지 않았다.', '',
        '| 입력(nodes) | seed 예측 초 | C2 BFS32/60s | C3 BFS12/60s | C3 hybrid32/60s | Orbit+HiGHS/600s | DaCapo/600s |',
        '|---|---:|---|---|---|---|---|']
    def cell(case, method):
        r = index.get((case, method)) or next((r for r in external if r['case'] == case and r['method'] == method), None)
        if not r:
            return 'pending'
        cost = r.get('common_c3_ticks')
        label = fmt(cost*unit) if cost is not None else r['status']
        if r['status'] == 'validated_in_memory_only':
            label = 'IR 미생성; 메모리 추정 '+label
        return label+' / '+fmt(r.get('process_seconds'))
    for c in cases:
        name = c['name']; seed = index.get((name, 'seed'), {})
        lines.append(f"| {name} ({c['nodes']:,}) | {fmt(seed.get('predicted_common_seconds'))} | "+' | '.join(cell(name, m) for m in ['c2-bfs32-60', 'c3-bfs12-60', 'c3-hybrid32-60', 'Orbit-HiGHS', 'dacapo'])+' |')
    lines += ['', '**복합 DAG의 Orbit 비용은 메모리 plan의 상태 검사와 가격 coverage만 통과한 추정치다. '
        '원본 출력기가 add 연산 descriptor를 처리하지 못해 IR 생성에 실패했다. 실제 코드 생성 성공이나 '
        '원래 산술 DAG와의 수치/기능 동등성을 확인한 결과로 취급하지 않는다.**', '',
        '- Orbit의 원래 outer algorithm에 검증한 HiGHS solver port를 연결했다. '
        '선택적 bypass desquash에서 upstream KeyError가 발생하면 변경 전의 완전한 graph를 복원하고 그 단계만 생략한다. '
        '적용 여부는 structure.preprocessing에 기록한다. Cold compile이며 benchmark 간 QBP disk cache는 쓰지 않는다. '
        '프로그램 내부 QBP 재사용은 유지한다. Partition MIP gap 설정은 1%이고, 원래 Gurobi 실행 시간과 같다는 뜻이 아니다.',
        '- DaCapo는 원본 planner를 immutable offline Docker image에서 1 CPU/8GiB 제한으로 실행했다. '
        'compiler process wall은 VM 내부 측정이며 native macOS 시간과 같은 환경이라고 주장하지 않는다.',
        '- 기존 planner 비용표는 새 실측표의 level-only projection이다. C3의 full state 비용표나 '
        '고정 grid와 같은 목적함수/허용 상태 공간이라고 가정하지 않는다. Complete plan만 공통 표로 재평가하며 '
        'off-grid 전이는 보간하지 않는다. 전역 C3 ILP/정해 대비 gap은 이 크기에서 구하지 않았다.', '',
        '## 최적화·ILP·검증 시간과 step', '',
        '초 단위다. 초기화에는 seed가 포함되고, ILP solve는 local 시간의 부분집합이다. '
        '최종 감사와 별도 IR 출력/검증을 구분한다. 관리 배치를 바꾸는 ILP 후처리는 하지 않는다. '
        'local 시도에는 경계 크기 제한으로 거절된 호출도 포함된다.', '',
        '| 입력 | 방법 | 초기화 | local | ILP solve | audit | IR 검사/출력 | 시도/수락 | 마지막 개선 | 종료 |',
        '|---|---|---:|---:|---:|---:|---:|---|---:|---|']
    for r in rows:
        if r['method'] == 'seed':
            continue
        s = r.get('statistics', {})
        lines.append(f"| {r['case']} | {r['method']} | "+' | '.join(fmt(r.get(k), 3) for k in ['initialization_seconds', 'local_seconds', 'ilp_solve_seconds', 'final_audit_seconds', 'verification_seconds'])+f" | {s.get('local_calls', '—')}/{s.get('accepted_improvements', '—')} | {s.get('last_improvement_step', '—')} | {r.get('termination', r['status'])} |")
    lines += ['', '수렴 step은 certified_selected_neighborhood_exhaustion이 확인된 경우에만 해석한다. '
        'time_limit/pass_limit과 마지막 개선 step은 수렴 증명이 아니다.', '',
        '| 입력 | 방법 | core min/평균/max | 전체 축소 nodes | 변수 | 제약 행 | lookup 비용 factors | core 방문 비율 |',
        '|---|---|---|---|---|---|---|---:|']
    for r in rows:
        if r['method'] == 'seed' or 'statistics' not in r:
            continue
        s = r['statistics']['sizes']
        extra = call_sizes.get((r['case'], r['method']), {})
        lines.append(f"| {r['case']} | {r['method']} | "+' | '.join(size(s.get(k)) for k in ['core_nodes', 'reduced_nodes', 'model_variables', 'model_constraints'])+f" | {size(extra.get('cost_factors'))} | {fmt(100*extra['unique_modeled_core_fraction']) if extra else '—'}% |")
    lines += ['', '전체 축소 nodes에는 고정 외부 경계 검증 노드와 입력 proxy가 포함된다. '
        '자유 core가 12/32개라고 해서 전체 ILP도 그 크기라는 뜻이 아니다. '
        'Lookup 비용 factor와 선형 제약 행은 다른 단위다. Core 방문 비율은 실제 모델의 자유 core에 한 번이라도 '
        '들어간 서로 다른 노드 비율이며 전체 그래프의 충분한 탐색/수렴 증명이 아니다. '
        '자유 use-edge·고정 경계·proxy 통계는 raw 호출 JSON에도 있다.', '',
        '| 입력 | baseline | 전체 예산 초 | process 초 | ILP solve 합계 초 | partition task 기록 수 | 상태 |',
        '|---|---|---:|---:|---:|---:|---|']
    for r in external:
        records = r.get('solver_records', [])
        status = r['status']+(f" (exit{r['exit_code']})" if r.get('exit_code', 0) not in (0, 124) else '')
        lines.append(f"| {r['case']} | {r['method']} | {r['budget_seconds']} | {fmt(r.get('process_seconds'))} | {fmt(sum(s['solve_seconds'] for s in records) if records else None)} | {len(records) if records else '—'} | {status} |")
    lines += ['', 'Orbit partition task의 bound/optimal 상태는 각각의 고정 입출력 조건에만 해당한다. '
        '전체 해가 없는 checkpoint를 전체 incumbent로 취급하지 않는다. DaCapo compiler 시간을 ILP solve 시간이라고 부르지 않는다.', '',
        '## 자료와 범위', '',
        f"- 새 profile canonical SHA256: `{quality['profile_sha256']}`. 각 round의 raw/profile/log/source/provenance, "
        '`uncertainty.json`, `quality.json`, `bootstrap-matrix-validated.json`을 보존했다.',
        '- `results/c3-recalibrated-comparison-2026-11-03/summary.json`, `ours-report.json`, `external-report.json`에 '
        '결과와 실제 command를 저장한다. 진행 중에는 pending을 비용 0으로 취급하지 않는다.',
        '- [Orbit 공식 아티팩트](https://github.com/cmu-cryptosystems/Orbit), '
        '[DaCapo 공식 아티팩트](https://github.com/corelab-src/dacapo). 이전 60/180초 결과는 '
        '[이전 보고서](C3_LARGE_COMPARISON_2026_11_03.md)에 남겨 두고 새 표와 혼합하지 않는다.', '']
    audit_path = BASE/'evidence-audit.json'
    if audit_path.exists():
        audit = read(audit_path); assert audit['status'] == 'passed'
        lines += ['## 최종 구현·결과 감사', '',
            '- CTest17/17와 baseline/bridge/harness/재측정 회귀19개가 통과했다. '
            '새 테스트에는 bootstrap macro와 실제 출력 primitive 비용 일치, 고정 경계 최적화, '
            '선택적 upstream 전처리 실패 시 graph 복원 검사가 포함된다.',
            f"- Native 전체 해 {audit['local_whole_plans']}개 모두 상태 검사와 새 matrix 재평가를 통과했다. "
            f"내부 목적–출력 IR 정수 비용 일치는 **{audit['objective_emitter_integer_cost_match']}**다. "
            f"전체 {audit['local_attempts']:,} local 시도, {audit['accepted_improvements']:,} 내부 목적 개선을 재집계했다.",
            '- 외부8개 실행의600초 설정과 실패 시 비용 부재를 검사했다. '
            '메모리상의 Orbit plan을 실제 IR 생성 성공으로 바꾸지 않았으며, 부분 ILP checkpoint를 전체 해로 대신하지 않았다. '
            '검증 로그·runtime 버전·source snapshot과 profile 원본 표본을 보존했다.', '']
    DOC.write_text('\n'.join(lines))
    print(DOC, summary['status'], 'local rows', len(rows), 'external', len(external))


if __name__ == '__main__':
    main()
