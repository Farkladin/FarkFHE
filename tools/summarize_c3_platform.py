#!/usr/bin/env python3
"""Audit measured C3 artifacts and render a reproducible pilot report."""
import hashlib
import json
from pathlib import Path
import statistics
import sys
from collections import Counter
import c2_reference as c2
import c2_domains as domains
from c3_profile import Profile, factor_costs

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT/'results/c3-platform-2026-11-03'


def table(headers, rows):
    def f(x):
        if x is None:
            return '—'
        if isinstance(x, float):
            return f'{x:.3f}'
        return str(x).replace('|', '\\|')
    return '\n'.join(['| '+' | '.join(headers)+' |', '|'+'|'.join(['---']*len(headers))+'|']+
                     ['| '+' | '.join(f(x) for x in row)+' |' for row in rows])+'\n'


def size(stats, key):
    s = stats.get('sizes', {}).get(key)
    return f"{s['min']} / {s['mean']:.2f} / {s['max']}" if s else '—'


def main():
    out = BASE/'benchmark'; path = out/'report.json'
    report = json.loads(path.read_text())
    physical = json.loads((out/'physical.json').read_text())
    profile = Profile.load(BASE/'final-profile/profile.json')
    if report['profile_sha256'] != profile.sha256:
        raise ValueError('benchmark/profile fingerprint mismatch')
    for name, value in physical['context'].items():
        if name != 'setup_seconds' and profile.document['context'].get(name) != value:
            raise ValueError(f'physical execution/profile configuration mismatch: {name}')
    engine = c2.Engine(ROOT/'build-release/farkfhe-c2')
    requests = {r['name']: r for r in json.loads((out/'physical-programs.json').read_text())}
    recovered_collection = False
    summary_rows = []
    prediction_errors = []
    for row in report['rows']:
        inst = c2.Instance.from_dict(json.loads((out/f"{row['name']}.json").read_text()))
        if row['instance_sha256'] != inst.digest():
            raise ValueError('benchmark instance changed')
        index = domains.GraphIndex(inst)
        if row['c3_reference']['profile_sha256'] != profile.sha256:
            raise ValueError('full C3 oracle used another profile')
        for method in ('candidate', 'window'):
            # The initial collector used c3- prefixes for price records but not
            # search records. Normalize saved artifacts without rerunning timing.
            extra = row['methods'].pop('c3-'+method, None)
            if extra is not None:
                row['methods'][method].update(extra); recovered_collection = True
        for method, record in row['methods'].items():
            if method in ('candidate', 'window') and (record['profile_sha256'] != profile.sha256 or record['instance_sha256'] != inst.digest()):
                raise ValueError('local search provenance mismatch')
            tag = row['name']+'.'+('c3-'+method if method in ('candidate', 'window') else method)
            request = requests[tag]
            checked = engine.evaluate(inst, request['schedule'])
            costs = factor_costs(profile, inst, request['schedule'], checked, index)
            measured = next(r for r in physical['rows'] if r['name'] == tag)
            expected = [{'level': checked['node_output'][i][0], 'scale': checked['node_output'][i][1], 'degree': 1} for i in inst.sinks]
            if measured['status'] != 'passed' or expected != measured['sink_states']:
                raise ValueError('physical output states mismatch')
            if record.get('predicted_ticks', costs['total_ticks']) != costs['total_ticks']:
                raise ValueError('saved cost mismatch')
            if measured['max_abs_error'] > profile.document['context']['precision_abs_limit']:
                raise ValueError('physical arithmetic failed')
            if method == 'c3-global' and row['c3_reference']['incumbent_objective'] != costs['total_ticks']:
                raise ValueError('C3 oracle objective mismatch')
            if method in ('candidate', 'window') and record['final_cost_ticks'] != costs['total_ticks']:
                raise ValueError('local C3 objective mismatch')
            median_ns = statistics.median(measured['samples_ns'])
            error = costs['total_ticks']*profile.tick_ns/median_ns-1
            record.update(predicted_ticks=costs['total_ticks'], actual_median_ns=median_ns,
                          predicted_ns=costs['total_ticks']*profile.tick_ns,
                          prediction_relative_error=error, expected_sink_states=expected,
                          physical=measured, native_counts=checked['cost'])
            prediction_errors.append(abs(error))
            summary_rows.append({'workload': row['name'], 'method': method,
                                 'predicted_ms': record['predicted_ns']/1e6, 'actual_ms': median_ns/1e6,
                                 'absolute_prediction_error_percent': 100*abs(error),
                                 'max_abs_error': measured['max_abs_error']})
    report['physical'] = physical
    if 'physical_process_seconds' not in report:
        report['physical_process_seconds'] = None
        report['physical_process_timing_note'] = 'Original collector failed after physical execution and before saving its wrapper timer. Kernel evaluation samples and setup_seconds are preserved; whole-batch wrapper time is not reconstructed.'
    report['collection_note'] = 'Price/search record name mapping repaired from original outputs; solver and physical timings were not rerun.' if recovered_collection else report.get('collection_note')
    path.write_text(json.dumps(report, indent=2, allow_nan=False)+'\n')
    cells = profile.document['cells']
    if len(cells) != 62 or any(c['status'] != 'measured' for c in cells):
        raise ValueError('unexpected profile coverage')
    raw = BASE/'final-profile/profile.raw.json'
    if hashlib.sha256(raw.read_bytes()).hexdigest() != profile.document['measurement']['raw_file_sha256']:
        raise ValueError('raw timing artifact changed')
    if hashlib.sha256(Path(engine.path).read_bytes()).hexdigest() != report['rows'][0]['methods']['candidate']['engine_sha256']:
        raise ValueError('legality engine changed')
    text = ['# C3 플랫폼 전이표와 공동 배치: 첫 구현 결과', '',
            '2026-11-03. Apple M3 Pro / Lattigo v6.1.0, 1 thread의 실제 CKKS 전이 측정표를 '
            'lookup 평가기·전체 ILP·상주 상태 기반 부분 ILP에 연결했다. 산술 DAG는 고정한다. '
            '부분 탐색은 기존 C2 native 상태/transaction을 재사용하고 C3 비용 factor는 Python에서 증분 갱신한다.', '',
            '## 지원 범위', '',
            '- Physical level 1~3, scale unit 45 bit, 정수 scale 1~3 중 capacity를 만족하는 8상태.',
            '- Ring logN14, 고정 Q/P·bootstrap 파라미터, degree1, 8개 slot 값 검증. 전체 파라미터와 Go/compiler/profile hash는 JSON에 있다.',
            '- Bootstrap 24, rescale·modswitch·upscale·add·mul·mul_plain을 합해 62개 선언 전이. '
            '모두 measured이며 해당 격자 밖의 모든 CKKS 전이를 측정했다는 뜻은 아니다.',
            '- Mul은 fixed relinearization을 포함한 MulRelinNew다. Relinearization 위치 자체의 선택과 임의 rotation 비용은 아직 연결하지 않았다.',
            '- Bootstrap은 full_then_drop 구현이다. 실제 partial-bootstrap 성능이나 목표 레벨에 따른 본질적 speedup을 의미하지 않는다.',
            '- Bootstrap은 셀별 warmup1+측정3회, 나머지는 warmup1+측정7회. '
            '빠른 DropLevel은 16개 batch 평균으로 clock quantization을 완화한다. Profile 값은 1µs tick으로 양자화했다.',
            '- Copy/입력 생성/복호화는 kernel 측정에서 제외한다. New 함수의 출력 allocation과 mul_plain의 plaintext encode는 포함한다. '
            '실제 전체 DAG 실행은 필요한 copy/allocation까지 포함하므로 예측 잔차를 별도로 본다.', '',
            '초기 pilot에서는 ScaleUp에 90-bit 계수를 한 번에 주면 plaintext가 깨지는 경로를 발견했다. '
            '실제 구현을 45-bit chunk들로 실행하도록 수정한 뒤 final-profile을 새로 전수 측정했다. '
            '상위 폴더의 초기 profile.raw.json/log는 진단용이고 아래 결과에 사용하지 않았다.', '',
            '## Bootstrap 전이 비용표', '',
            '각 셀은 측정 median ms이다. 반복 3회인 full-kernel 측정의 차이에는 잡음이 포함된다. '
            '타깃별 값이 다르다는 사실만으로 partial bootstrap 이득을 주장하지 않는다.', '']
    boot = []
    for s in profile.states:
        prices = []
        for t in (1, 2, 3):
            cell = profile.cells[('bootstrap', (s,), (t, 1, 1))]
            prices.append(cell['median_ns']/1e6)
        boot.append([f'L{s[0]}, S{s[1]} ({s[1]*45} bit)']+prices)
    text.append(table(['입력 상태', '출력 L1,S1', '출력 L2,S1', '출력 L3,S1'], boot))
    text += ['## 같은 코드에서 C2 가격과 C3 실측표 비교', '',
             '3개 작은 합성 DAG, 각 스케줄 actual CKKS warmup1+측정3회 median이다. '
             'C2 baseline은 bootstrap1000/rescale1의 전체 ILP 해를 같은 물리 executor로 실행했다. '
             'C3 cost에는 산술 입력 상태에 따른 비용도 들어간다. '
             '따라서 기존 C2 목적함수 정해보다 낮은 J2를 얻었다는 뜻이 아니라, '
             '동일 코드에서 더 충실한 J3에 따른 배치가 유리한지를 보는 대조다.', '']
    comparison = []
    for row in report['rows']:
        m = row['methods']; old = m['c2-global']['actual_median_ns']; new = m['candidate']['actual_median_ns']
        comparison.append([row['name'], row['nodes'], m['seed']['actual_median_ns']/1e6,
                           old/1e6, new/1e6, m['window']['actual_median_ns']/1e6,
                           100*(old-new)/old, m['candidate']['predicted_ns']/1e6,
                           row['c3_reference']['incumbent_objective'], row['c3_reference']['status']])
    text.append(table(['DAG', 'nodes', 'seed ms', 'C2 global 배치 ms', 'C3 candidate ms', 'C3 window ms',
                       'candidate 시간 감소 %', 'candidate 예측 ms', 'C3 ILP ticks', '상태'], comparison))
    text += ['모두 동일 C3 표의 전역 ILP 최적값에 도달했다. 작은 사례에서는 전체 ILP도 빠르므로 '
             '이번 결과는 local 탐색이 global보다 빠르다는 근거가 아니다. '
             '이 입력들은 세 합성 구조이며 실제 ML net이나 대규모 프로그램 성능을 증명하지 않는다.', '',
             '곱의 합과 2×2 사례는 C2/C3의 bootstrap·rescale 개수가 각각 동일하다. '
             'C3가 더 낮은 입력 level에서 산술 연산을 실행하는 배치를 선택해 비용이 달라졌다. '
             '이는 unpriced 산술을 가진 C2 baseline과의 비교이며 Orbit보다 좋다는 실험은 아니다.', '',
             '## 최적화 시간·step·실제 부분 크기', '',
             '아래 process는 Python 시작/seed 읽기/초기화/local/최종 audit를 포함한 host 관측이다. '
             '전체 입력에서 seed를 한 번 만든 시간과 마지막 actual CKKS 실행은 별도다. '
             '부분 core4, 개별 solve2초, process-start 예산10초, solver1 thread다. '
             '실제 nodes는 core+외부 경계 검증 구간+proxy이며 factor는 제약 행이다.', '']
    metrics = []
    for row in report['rows']:
        for method in ('candidate', 'window'):
            m = row['methods'][method]; s = m['statistics']
            metrics.append([row['name'], method, row['seed_preparation_seconds'], m['initialization_seconds'],
                            m['wall_seconds'], sum(c['timing']['solver_seconds'] for c in m['calls']),
                            m['final_audit_seconds'], m['measured_process_seconds'],
                            f"{s['local_calls']} / {s['accepted_improvements']}", s['last_improvement_step'],
                            s['confirmed_no_improvement_step'], size(s, 'reduced_nodes'), size(s, 'model_constraints')])
    text.append(table(['DAG', '선택', '공통 seed 초', 'init 초', 'local 초', 'ILP 합계 초', 'audit 초', 'process 초',
                       'calls / 개선', '마지막 개선', '확인 step', '실제 nodes min/mean/max', 'factor rows min/mean/max'], metrics))
    text += [table(['DAG', 'C2 ILP solve 초', 'C3 model 초', 'C3 ILP solve 초', 'C3 전체 solve 경로 초'],
                   [[r['name'], r['c2_reference']['runtime_seconds'], r['c3_reference']['build_seconds'],
                     r['c3_reference']['runtime_seconds'], r['c3_total_seconds']] for r in report['rows']]),
             '모든 선택 sweep의 부분 최적성을 확인했을 때만 확인 step을 기록한다. '
             'Full C3 optimum은 원시 정수 행·native level/scale 상태·독립 lookup 목적값을 다시 검사한 결과다.', '',
             '최초 집계기의 이름 매핑 오류 후 원시 결과에서 표를 복구했다. '
             '최적화·실제 CKKS latency 표본은 보존됐지만 physical 검증 batch 전체의 wrapper '
             '시간은 저장되지 않아 미기록이다. 이를 표본 합계나 파일 시각으로 만들어 채우지 않았다. '
             '새 harness는 해당 단계 직후 시간을 먼저 저장한다.', '',
             '## 비용 모델 검증과 한계', '',
             f"15개 스케줄 실행의 평균 절대 상대 예측 오차는 {100*statistics.mean(prediction_errors):.2f}%, "
             f"최대는 {100*max(prediction_errors):.2f}%다. 각 실행의 원시 latency samples와 복호화 오차를 보존했다. "
             '이 프로그램 결과로 표를 다시 fitting하지 않았으므로 실측표의 초기 외부 확인으로 볼 수 있지만, '
             'DAG들이 작고 일부 스케줄은 동일하다. 독립적인 대규모 validation이나 여러 기기 일반화 결과는 아니다.', '',
             '현재 표는 순차 셀 측정 pilot이다. Bootstrap 샘플이 적고 캐시/열/측정 순서 잡음이 '
             '있을 수 있다. 근접 비용을 확정 순위로 쓰기 전에 순서 무작위화·반복·추가 표본으로 '
             '안정성을 확인해야 한다. 경험적 factor fitting/압축, 여러 플랫폼, noise 전파 모델, '
             '새 관리 결정·정확한 경계 관계 요약은 후속 작업이다.', '',
             '외부 배치가 고정돼도 입력 상태가 달라지면 비용이 바뀐다. C3는 fixed reset까지의 '
             '상태 의존 비용을 local ILP에 포함하고 증분 갱신하며, 그 밖의 불변 비용만 상수로 둔다. '
             '아직 외부 경계 검증 노드를 완전히 제거한 경계 함수 구현은 아니다.', '',
             '## 재현', '', '```sh', 'python3 integration/heir/build_c3_profiler.py',
             "python3 tools/run_c3_profile.py --output results/c3-new-profile --hardware '실제 CPU 모델'",
             'python3 tests/test_c3_reference.py --engine build-release/farkfhe-c2 --verbose',
             'python3 tools/solve_c3.py instance.json --profile results/c3-new-profile/profile.json --engine build-release/farkfhe-c2 --output reference.json',
             'python3 tools/benchmark_c3_platform.py --profile results/c3-new-profile/profile.json --output results/c3-new-benchmark',
             'python3 tools/summarize_c3_platform.py', '```', '',
             '새 target만 설치하는 builder는 기존 HEIR source 변경을 보존한다. '
             '현재 파일 prefix의 기본 summarizer는 이 고정 pilot artifact를 요약한다. '
             '새 출력 경로는 benchmark report/physical JSON에서 동일한 지표를 읽을 수 있다.', '',
             '데이터: [실측 profile](../results/c3-platform-2026-11-03/final-profile/profile.json), '
             '[raw samples](../results/c3-platform-2026-11-03/final-profile/profile.raw.json), '
             '[모델·탐색·실제 실행](../results/c3-platform-2026-11-03/benchmark/report.json).', '',
             '검증: Release CTest16/16 통과. 최신 C3 개별8 tests도 통과했다. '
             '[전체 테스트 로그](../results/c3-platform-2026-11-03/ctest.log), '
             '[C3 회귀 로그](../results/c3-platform-2026-11-03/c3-tests.log).']
    (ROOT/'docs/C3_FIRST_IMPLEMENTATION_2026_11_03.md').write_text('\n'.join(text)+'\n')
    summary = {'profile_id': profile.id, 'measured_transition_cells': len(cells), 'physical_program_runs': len(summary_rows),
               'mean_absolute_prediction_error_percent': 100*statistics.mean(prediction_errors),
               'max_absolute_prediction_error_percent': 100*max(prediction_errors), 'rows': summary_rows}
    (BASE/'summary.json').write_text(json.dumps(summary, indent=2)+'\n')
    files = ['tools/c3_profile.py', 'tools/c3_reference.py', 'tools/c3_domains.py', 'tools/solve_c3.py', 'tools/solve_c3_domains.py',
             'tools/run_c3_profile.py', 'tools/build_c3_profile.py', 'tools/benchmark_c3_platform.py',
             'tools/summarize_c3_platform.py', 'tests/test_c3_reference.py', 'integration/heir/build_c3_profiler.py',
             'integration/heir/overlay/tests/Examples/farkfhe_profile/profile.go']
    (BASE/'provenance.json').write_text(json.dumps({'python': sys.version,
        'code_sha256': {f: hashlib.sha256((ROOT/f).read_bytes()).hexdigest() for f in files},
        'raw_profile_sha256': hashlib.sha256(raw.read_bytes()).hexdigest(),
        'profile_sha256': profile.sha256, 'counts': Counter(c['operation'] for c in cells),
        'validation': 'All 15 physical requests rechecked against native sink states and independent lookup prices.'}, indent=2)+'\n')
    (BASE/'audit.json').write_text(json.dumps({'status': 'passed', 'measured_transition_cells': len(cells),
        'physical_schedule_executions': len(summary_rows), 'native_cost_state_and_profile_checks': 'passed',
        'raw_profile_sha256': hashlib.sha256(raw.read_bytes()).hexdigest(),
        'physical_parameter_match': True, 'all_c3_global_references_certified': all(r['c3_reference']['certified_optimal'] for r in report['rows'])}, indent=2)+'\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
