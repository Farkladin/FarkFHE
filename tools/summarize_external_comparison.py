#!/usr/bin/env python3
"""Render auditable upstream comparisons with separate objectives and timers."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / 'results/baselines-2026-10-31'


def read(name):
    return json.loads((FOLDER / name).read_text())


def main():
    c2 = {(r['name'], r['kind']): r for r in read('farkfhe-portfolio-comparison.json')['rows']}
    orbit = {r['name']: r for r in read('orbit-comparison.json')['rows']}
    fallback = {r['name']: r for r in read('orbit-nocompress-comparison.json')['rows']}
    dacapo = {r['name']: r for r in read('dacapo-comparison.json')['rows']}
    names = ['conv1d', 'conv2d', 'sigmoid', 'relu', 'mnist', 'batchnorm']
    lines = ['# FarkFHE·DaCapo·Orbit 원본 실행 비교', '',
        '2026-10-31. 실제 packed HEIR 프로그램 6개를 공통 Earth arithmetic 입력으로 변환해 두 원본 최적화기를 실행했다. 결과는 합성 관리 비용에 대한 compiler/planning 비교이며 CKKS 암호화 실행시간 측정이 아니다.', '',
        '## 공통 입력과 평가 계약', '',
        '- 동일한 source lowering과 rotation offset을 유지한다. CtCt subtraction은 negate + add로, public subtraction은 부호를 포함한 public SSA ID로 변환한다. 따라서 ReLU는 원래 C2 136 nodes 대신 141 nodes, sigmoid는 19 대신 20 nodes다.',
        '- 공개 weight를 ciphertext로 바꾸지 않는다. Earth constant는 원래 public SSA와 부호를 가리키는 opaque ID다. 실제 constant store를 생성하지 않았으며 모든 public RMS는 양쪽 도구에 동일하게 1을 선언했다. 실제 수치 정확도나 암호화 실행을 재현한 입력은 아니다.',
        '- 공통 가격: bootstrap 1000 tick, rescale 1 tick, 나머지 연산 0. Remaining level 최대 3, native log-scale 하한 40, rescale bits 40이다. 이 설정은 관리 배치만 비교하기 위한 낮은 예산의 ablation이며 논문의 실제 profiled 성능이나 Orbit 전체 산술 비용 목적함수 재현이 아니다.',
        '- C2는 scale 1..3의 정수 격자(40-bit 단위), fresh/bootstrap/sink scale 1, fresh level 3, target level 3만 사용한다. Orbit은 bit 단위 scale, node/edge management와 variable output level을 허용한다. DaCapo는 자체 proactive rescaling 및 liveness 기반 배치를 사용한다. 이 feasible set들을 동일하다고 주장하지 않는다.',
        '- C2의 추상 bootstrap을 native Earth로 emit할 때 입력을 level 1 / scale 40으로 맞추는 rescale/modswitch를 명시적으로 추가했다. 아래 공통 비용에는 이 추가 rescale도 포함한다. C2 ILP가 증명한 값은 이 추가 작업을 가격에 넣기 전의 C2 목적함수에 대한 정해다.',
        '- Orbit 출력은 평가 adapter에서 scale 40 / level≥1로 정규화하는 추가 rescale을 계산했다. 여섯 출력 모두 bootstrap 없이 이 정규화가 가능했다. 이 비용은 포함하되 원본 optimizer 시간에 adapter 시간을 합치지 않았다.', '',
        '## 공통 가격으로 재평가한 비용', '',
        '셀은 비용 `(bootstrap 수 / rescale 수)`다. C2의 local/global emit 결과, DaCapo 성공 결과 및 Orbit의 출력 가능한 결과는 동일한 upstream `check_tdag`로 level/scale/연산 전이를 확인했다. 이는 plaintext 함수 동등성이나 수치 정확도 검증을 대체하지 않는다.', '',
        '| Program | FarkFHE local | C2 전역 ILP 해 재평가 | DaCapo | Orbit |',
        '|---|---:|---:|---:|---:|']
    summary = []

    def cell(r, normalized=False):
        if r.get('status') not in ('completed', 'validated'):
            return '실행 중단 (139)' if r.get('exit_code') == 139 else r.get('status', '—')
        counts = r['counts']
        cost = r['management_cost']
        extra = 0
        if normalized:
            normalization = r['sink_scale40_normalization']
            cost = normalization['normalized_management_cost']
            extra = normalization['additional_rescales']
        return f"{cost:g} ({counts.get('bootstrap_single', 0)} / {counts.get('rescale_single', 0) + extra})"

    for name in names:
        o = fallback[name] if name in ('sigmoid', 'relu') else orbit[name]
        mark = ' †' if name == 'mnist' else ' ‡' if name in ('sigmoid', 'relu') else ''
        local, reference, d = c2[name, 'local'], c2[name, 'global'], dacapo[name]
        lines.append(f'| {name} | {cell(local)} | {cell(reference)} | {cell(d)} | {cell(o, True)}{mark} |')
        summary.append({'name': name, 'local': local, 'reference': reference, 'dacapo': d,
                        'orbit': o, 'orbit_mode': 'no-compress' if name in ('sigmoid', 'relu') else 'default'})
    lines += ['',
        '† MNIST의 Orbit 기본 경로는 배치 계산 및 in-memory level/scale checker를 통과했지만, 압축 add의 `single + double > 1` descriptor 때문에 원본 MLIR writer가 assertion으로 중단됐다. 이 셀은 코드 출력 성공 결과가 아닌 메모리상의 배치 비용이다. `--no-compress` 재시도는 Gurobi size-limited license에서 model 크기 제한으로 실패했다.', '',
        '‡ Sigmoid/ReLU는 기본 압축 경로에서도 각각 2006/16026을 얻었으나 같은 writer assertion이 발생했다. 표에는 원본이 지원하는 `--no-compress` 옵션으로 다시 실행하여 MLIR 출력 및 재파싱 검증까지 성공한 결과를 사용했다. Upstream 알고리즘 코드는 수정하지 않았다.', '',
        'DaCapo는 3-level sigmoid/ReLU에서 exit 139로 중단했다. 실패 시간을 최적화 완료 시간으로 해석하지 않는다. 원본 Orbit의 16-level / rescale-51 profiled config를 양쪽 로더에 맞춘 별도 대조에서는 두 입력 모두 DaCapo 출력과 공통 state checker를 통과했다. 따라서 낮은 예산에서 관측한 실패를 모든 파라미터에서의 실패라고 일반화하지 않는다.', '',
        'ReLU local 비용 23040은 C2 전역 ILP 해를 재평가한 16028보다 높다. 여기서는 local 23개 대 ILP/Orbit 16개 bootstrap으로 차이가 남았다. MNIST는 local/ILP/Orbit 배치의 공통 재평가 비용이 3006으로 같았다. 이 결과만으로 FarkFHE가 Orbit보다 우수하다고 주장하지 않는다.', '',
        '## 최적화 시간과 전역 ILP solve 시간', '',
        '| Program | C2 seed 초 | Local 탐색 초 | Global ILP solve 초 / 상태 | DaCapo process 초 | Orbit optimizer 초 | Orbit process 초 |',
        '|---|---:|---:|---|---:|---:|---:|']
    for row in summary:
        l, ref, d, o = (row[k] for k in ['local', 'reference', 'dacapo', 'orbit'])
        dt = f"{d['process_seconds']:.3f}" if d['status'] == 'validated' else '실패'
        lines.append(f"| {row['name']} | {l['seed_seconds']:.3f} | {l['local_seconds']:.3f} | {ref['ilp_seconds']:.3f} / {ref['ilp_status']} | {dt} | {o['optimizer_seconds']:.3f} | {o['process_seconds']:.3f} |")
    lines += ['',
        '시간 범위는 구분한다. C2 seed는 두 가격 정책의 초기화·실제 가격 재평가 합계다. Local은 seed 이후 선택한 한 selection의 모델 구성·local ILP·전체 native 검증 시간이다. Global ILP는 SciPy/HiGHS solver 호출 시간으로 모델 구성 및 검증을 제외한다. Global 제한은 180초이고 이번 고정 가격 6개 C2 모델은 모두 최적성을 인증했다. 원래 target-weighted ReLU 모델의 180초 제한 종료와 다른 실험이다.', '',
        'DaCapo process는 컨테이너 안 compiler process wall time이고 Docker 시작·빌드는 제외했다. Orbit optimizer는 Python import 이후 upstream 최적화/출력 시도, process는 interpreter import·optimizer·checker·보고서 작성을 포함한다. MNIST optimizer 시간에는 성공하지 못한 writer 시도도 들어 있다. 단일 장비의 단일 관측이며 일부 실행/빌드가 겹쳤다. 열을 그대로 나눠 동일 범위의 end-to-end speedup이라고 부르지 않는다.', '',
        '표는 세 local selection 중 비용, 동률이면 관측 시간으로 선택한 결과다. 세 selection을 모두 실행하는 portfolio의 총시간은 선택된 한 실행보다 길다. 전체 후보 결과/시간은 `portfolio/report.json`에 있다.', '',
        '## Local step과 실제 문제 크기', '',
        '| Program | 선택 | 호출 / 개선 | 마지막 개선 step | 선택 이웃 무개선 확인 step | core 최소/평균/최대 | 실제 local 노드 최소/평균/최대 | ILP 제약 factor 최소/평균/최대 |',
        '|---|---|---|---:|---:|---|---|---|']

    def size(s):
        return f"{s['min']} / {s['mean']:.2f} / {s['max']}"

    for row in summary:
        l = row['local']
        s = l['statistics']
        sizes = s['sizes']
        # The statistics schema deliberately uses its recorded names.
        core = sizes.get('free_nodes', sizes.get('core_nodes', sizes.get('core')))
        lines.append(f"| {row['name']} | {l['selection']} | {s['local_calls']} / {s['accepted_improvements']} | {s['last_improvement_step'] if s['last_improvement_step'] is not None else '—'} | {s['confirmed_no_improvement_step'] if s['confirmed_no_improvement_step'] is not None else '—'} | {size(core) if core else '별도 JSON'} | {size(sizes['reduced_nodes'])} | {size(sizes['model_constraints'])} |")
    lines += ['',
        '실제 local 노드는 자유 core + fixed halo + 입력 proxy다. 제약 행을 factor로 표기했으며 node 수와 혼용하지 않는다. 확인 step은 마지막 sweep의 선택 이웃들을 최적으로 풀었을 때의 값이고, 모든 domain이나 전역 최적성의 증명은 아니다. Variable/use-edge/halo/proxy 통계와 호출별 bound/status도 원본 JSON에 보존했다.', '',
        '## 초기 해 민감도', '',
        '고정 target 3 / 가격 1000만으로 기존 chain seed를 생성하면 MNIST 비용이 201000이었다. 이 seed에서 local best는 제한 안에 C2 비용 152000에 머물렀다. 문제를 숨기지 않고 `farkfhe/report.json`에 보존했다.', '',
        '보완 실행은 같은 입력에서 기존 chain으로 (1) 실제 고정 가격, (2) target 1/2/3 가격 1000/1200/1500의 보조 가격을 각각 사용했다. 두 번째 해는 모든 target을 3으로 올리고 outgoing modswitch drop을 보상해 외부 use 상태를 그대로 보존한 뒤 실제 고정 가격으로 재평가했다. 이 두 초기 해 중 더 싼 해에서 새 local 탐색을 독립적으로 시작했다. 보조 가격을 최종 비용에 섞지 않았다. MNIST 시작 비용 6001에서 local 3001(부트스트랩 입력 정규화 포함 재평가 3006)에 도달했다.', '',
        '따라서 현재 selector/conditional solver만으로 초기 해에 대한 민감도를 모두 해결한 상태는 아니다. 다중 초기화의 효과와 local 이웃 개선 효과를 분리해 보고한다.', '',
        '## 원본과 검증', '',
        '- Orbit `ec4c2a3ef98ef2f6811772c3834f3f27e1b2c6ad`, DaCapo `4616402710f39df3e5f5bd7930a6c036025aaac3`를 수정 없이 사용했다. [Orbit 원본](https://github.com/cmu-cryptosystems/Orbit), [DaCapo 원본](https://github.com/corelab-src/dacapo).',
        '- Native CTest 10/10, Orbit upstream tests 33/33. 새 bridge/부호/회전/repeated use/초기 target 변환 회귀 4/4. 모든 C2 local/global 결과를 native 평가와 외부 Earth state checker로 교차 확인했다.',
        '- DaCapo는 Linux arm64 Docker, LLVM/MLIR 18.1.3, SEAL 4.0.0으로 compiler를 빌드했다. 문서의 LLVM 18.1.2와 패치 버전이 다르다. Python 3.13 때문에 Orbit의 numpy/matplotlib 두 의존성 버전을 변경했고 알고리즘 source는 수정하지 않았다. 정확한 버전/이미지·바이너리 hash는 provenance.json에 있다.',
        '- 실제 HEAAN/Lattigo 암호화 실행, 복호화 오차·분류 정확도·실측 runtime 비교는 이 표에 포함하지 않았다. 합성 비용 tick을 CPU/GPU 실행시간으로 해석하지 않는다.', '',
        '## 재현', '', '```sh',
        'python3 tools/prepare_external_comparison.py',
        'python3 tools/run_orbit_comparison.py',
        'python3 tools/run_orbit_comparison.py --no-compress --cases sigmoid relu mnist',
        '# DaCapo container/setup: integration/baselines/README.md',
        'python3 tools/summarize_dacapo_comparison.py',
        'python3 tools/benchmark_workloads.py --imports results/baselines-2026-10-31/shared/imports.json --output results/baselines-2026-10-31/farkfhe --global-seconds 180 --global-max-nodes 2000 --passes 10 --total-local-seconds 30',
        'python3 tools/benchmark_external_seed_portfolio.py',
        'python3 tools/export_c2_comparison.py --portfolio',
        'python3 tools/summarize_external_comparison.py', '```', '',
        '공통 입력·프로파일, 원본 IR, 실제 명령, 성공/중단 로그와 상태, 전체 management plan은 `results/baselines-2026-10-31/`에 있다.']
    output = ROOT / 'docs/BASELINE_COMPARISON_2026_10_31.md'
    output.write_text('\n'.join(lines) + '\n')
    (FOLDER / 'summary.json').write_text(json.dumps({'rows': summary}, indent=2) + '\n')
    print(output)


if __name__ == '__main__':
    main()
