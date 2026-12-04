#!/usr/bin/env python3
"""Report the backend port separately from native Orbit and FarkFHE search."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / 'results/orbit-highs-2026-11-01'


def main():
    native = {r['name']: r for r in json.loads((ROOT / 'results/asymmetric-2026-10-31/orbit-comparison.json').read_text())['rows']}
    rows = []
    lines = ['# Orbit ILP backend를 FarkFHE의 SciPy/HiGHS로 교체', '',
        '2026-11-01. Orbit의 DAG 압축·SISO/bypass 분할·QBP cache·경계 상태 pruning·목적함수·assignment decoder를 유지하고, 부분 ILP의 Gurobi backend를 SciPy 1.17.1 / HiGHS 1.12.0으로 옮겼다. 현재 우리 C0/C1/C2 reference에서 사용하는 `IntegerModel`, sparse matrix 변환, 정수 primal 검증기를 재사용한다. 이것은 **Orbit+HiGHS backend port** 결과이며 원본 Gurobi 성능 수치와 구분한다.', '',
        '## 결과', '',
        '공통 관리 가격은 bootstrap 1000, rescale 1이다. 최종 scale 정규화 비용도 포함했다. Gurobi 열은 이전 원본 실행 결과이며 4 threads, 이번 HiGHS는 1 solver thread다. 표는 비용의 대조와 port의 solve 시간 기록이며 동일 조건의 solver speedup 실험은 아니다.', '',
        '| 사례 | 원본 Orbit/Gurobi 비용 | Orbit+HiGHS 비용 | HiGHS solve 합계 초 | 부분 ILP 호출 | 최대 변수 / 선형 행 | 시간 제한 호출 |',
        '|---|---:|---:|---:|---:|---|---:|']
    for name in ['closed3', 'braided3', 'closed8', 'braided8', 'closed24', 'braided24']:
        result = json.loads((FOLDER / f'{name}.json').read_text())
        record = result['solver_records']
        subruns = [run for r in record for run in r['runs']]
        seconds = sum(r['solve_seconds'] for r in record)
        old = native[name]
        oldcost = old['sink_scale40_normalization']['normalized_management_cost'] if old['status'] == 'completed' else None
        row = {'name': name, 'gurobi_native_cost': oldcost,
            'highs_cost': result['sink_scale40_normalization']['normalized_management_cost'],
            'solve_seconds': seconds, 'partition_calls': len(record), 'milp_calls': len(subruns),
            'max_variables': max(r['variables'] for r in record),
            'max_constraints': max(r['linear_constraints'] for r in record),
            'time_limited_calls': sum(r['solver_status'] == 1 for r in subruns),
            'emission': result['emission'], 'ideal_arithmetic_check': result['ideal_arithmetic_check']}
        rows.append(row)
        lines.append(f"| {name} | {oldcost if oldcost is not None else '라이선스 제한'} | {row['highs_cost']:g} | {seconds:.3f} | {len(record)} | {row['max_variables']} / {row['max_constraints']} | {row['time_limited_calls']} |")
    lines += ['',
        '각 호출은 Orbit의 부분 ILP 요청이다. 크기 분포는 다음과 같다. 선형 행은 indicator 선형화 후의 제약 factor 수다.', '',
        '| 사례 | 변수 최소 / 평균 / 최대 | 제약 factor 최소 / 평균 / 최대 |',
        '|---|---|---|']
    for name in ['closed3', 'braided3', 'closed8', 'braided8', 'closed24', 'braided24']:
        calls = json.loads((FOLDER / f'{name}.json').read_text())['solver_records']
        distributions = []
        for key in ['variables', 'linear_constraints']:
            values = [c[key] for c in calls]
            distributions.append(f'{min(values)} / {sum(values)/len(values):.2f} / {max(values)}')
        lines.append(f'| {name} | {distributions[0]} | {distributions[1]} |')
    lines += ['',
        'Solve 합계는 scipy.optimize.milp 호출만 합한 값이다. Model 구성·정수 primal 검증·decode·IR 출력·산술 검사는 별도다. 초기 closed3 pilot은 optimizer wall time에 첫 SciPy import가 포함되었으므로 이 표는 일관되게 solver 호출 시간만 표시했다. 현재 CLI는 backend import를 optimizer 시간 이전에 분리하고 별도 기록한다. 같은 호스트에서 일부 검사를 병행했으며 단일 관측이다.', '',
        'Braided24는 이전 기본 Gurobi 라이선스에서 중단한 385-node 부분 문제다. HiGHS에서는 3006변수·3080선형 행을 구성하고 세 I/O budget을 각각 최대 60초 풀었다. 모두 시간 제한 종료지만 검증된 incumbent를 얻었고, 최종 공통 비용은 71169다. 정해를 인증한 결과가 아니다. 선택된 첫 budget 모델의 incumbent objective는 74177, lower bound는 71104였다. 이 objective에는 출력-scale proxy가 있으므로 재평가 비용 71169와 직접 gap을 계산하지 않는다.', '',
        '제한에 걸리지 않았던 다섯 사례는 이전 Gurobi 실행과 같은 공통 비용을 얻었다. 모델별 state/indicator 조건, 완성된 Earth IR state checker 및 두 소수체에서의 16회 ideal arithmetic spot check를 모두 통과했다. 이는 CKKS 반올림·복호화 정확도 검증을 의미하지 않는다.', '',
        '## 구현 범위와 수학적 보존', '',
        '- `integration/baselines/orbit_highs.py`: upstream VarPool과 동일한 node/edge 변수 alias를 구성한다. CtCt 제곱의 반복 operand, 공개 constant의 소비자별 level/scale alias, weighted operator 목적함수를 유지한다.',
        '- 원본 `add_ilp_linear_cost`와 `decode_ilp_sol`을 그대로 호출한다. 입출구 budget, 마지막 decryptability 조건, 출력-scale proxy 및 bypass 경계별 비용 선택도 유지한다.',
        '- Gurobi indicator는 각 식의 유한 변수 범위에서 big-M을 계산해 선형화한다. 임의의 큰 상수로 근사하지 않는다. 반올림한 정수 primal에 대해 모든 선형 행과 원래 active indicator를 다시 검사한다.',
        '- Rescale 보조 변수에 `0<=r<=Lmax-1`을 명시한다. Edge와 non-bootstrap node는 기존 level 부등식이 이 상한을 이미 함의한다. Bootstrap node의 r은 state에 사용되지 않고 rescale 가격이 비음수이므로 r=0인 동등하거나 더 싼 해가 항상 있다. 따라서 state의 실행 가능성과 최적 목적값을 보존한다. 음수 rescale 가격은 거부한다.',
        '- Bypass는 원본과 같이 후보 main-output 경계를 각각 풀고 최종 선택 경계를 다시 푼다. SciPy에는 warm-start 입력이 없어, 재시작 solve가 시간 제한으로 이전보다 나쁜 해를 주면 이미 검증한 incumbent를 보존한다. 경계 열거/재실행은 한 부분 문제의 시간 예산을 공유하며, 완료 여부와 각 solve 상태를 기록한다.',
        '- `ilp_worker.solve_ilp`의 runtime dispatch만 바꾼다. `third_party/orbit` tracked source는 수정하지 않았다. `--solver gurobi`로 원본 backend를 계속 사용할 수 있다.',
        '- 첫 port는 HiGHS native scheduler와 동시 호출 충돌을 피하기 위해 process 내 solver 호출을 직렬화하고 HiGHS 1 thread를 사용한다. 이 scheduling 차이를 숨겨 원본 4-thread 결과와 속도 비교하지 않는다.',
        '- 기본 상대 MIP gap은 원본과 같은 0.01이다. 시간 제한·미해결·infeasible·검증된 incumbent를 구분하며, solver 종료 code 0만으로 전역 정해라고 보고하지 않는다.', '',
        '## 검증', '',
        '- 7개 test method: indicator 두 binary branch를 유한 범위 전체에서 대조; tiny graph 24개 고정 I/O 모델과 native-scale/비영 산술 가격 모델 2개를 원본 Gurobi와 objective 대조; 두 방향 primal 교차 검증; infeasible 및 시간 예산 소진; bypass 경계 선택; Gurobi import를 강제로 차단한 전체 optimizer 실행.',
        '- 독립 Gurobi 대조는 각 solver gap=0으로 수행한다. HiGHS primal을 원본 Gurobi indicator 모델에 고정해 실행 가능한지도 확인한다. 비교에 쓰는 Gurobi 모델은 모두 기존 무료 라이선스 범위 안이다.',
        '- 실제 분할+bypass를 타는 prefixed-bypass 입력은 두 backend 모두 비용 8018과 동일한 ideal arithmetic 결과를 얻었다. HiGHS는 21개 부분 ILP 요청을 처리했으며 bypass 경계 열거·재실행도 포함한다.',
        '- 추가 deep-bypass 입력의 free-input 첫 분할에서는 두 backend 모두 원본 QBP 코드가 bypass task를 0개 생성해 whole-DAG 해를 반환하지 못했다. 이 기존 동작은 수정하지 않고 실패 로그를 보존했다. Backend 교체가 이런 원본 partition orchestration 문제까지 해결했다고 주장하지 않는다.',
        '- Gurobi import 차단 회귀를 통해 실행 backend에 gurobipy가 필수 의존성이 아님을 확인했다. Differential tests에는 원본 대조를 위해 Gurobi가 필요하다. 별도 `requirements-highs.txt`에는 Gurobi를 넣지 않았다.', '',
        '## 사용', '', '```sh',
        '# 선택한 Python 환경에 설치; Gurobi 없는 runtime 의존성',
        'python -m pip install -r integration/baselines/requirements-highs.txt',
        '',
        '.venv-baselines/bin/python integration/baselines/run_orbit.py \\',
        '  results/asymmetric-2026-10-31/shared/braided24.mlir \\',
        '  output.mlir \\',
        '  results/asymmetric-2026-10-31/shared/management-profile.json \\',
        '  report.json --solver highs --ilp-seconds 60',
        '',
        '# 모델 동등성 회귀: reference 환경에만 gurobipy 필요',
        '.venv-baselines/bin/python tests/test_orbit_highs.py',
        'python3 tools/summarize_orbit_highs.py', '```', '',
        '현재 실행 wrapper는 기존 공통 비교의 level-3 / rescale-40 contract를 요구한다. Backend 모델 자체는 다른 level/scale 파라미터도 다루며 native-scale 회귀로 검사했다. 수만~수십만 노드 최적화 실험까지 완료한 것은 아니다. 이후 큰 프로그램에서 이 backend와 FarkFHE domain search를 같은 가격·물리 계약·시간 예산으로 비교할 수 있다.', '',
        '원본 Orbit formulation의 BSD-3-Clause notice는 `integration/baselines/ORBIT_LICENSE.txt`에 보존했다. 명령·전체 solver 상태·bound·시간·IR·산술 검사·실패 로그는 `results/orbit-highs-2026-11-01/`에 있다.']
    output = ROOT / 'docs/ORBIT_HIGHS_PORT_2026_11_01.md'
    output.write_text('\n'.join(lines) + '\n')
    (FOLDER / 'summary.json').write_text(json.dumps({'rows': rows, 'scope': 'Orbit algorithm with a HiGHS backend port, separate from native Gurobi and FarkFHE domain search.'}, indent=2) + '\n')
    print(output)


if __name__ == '__main__':
    main()
