#!/usr/bin/env python3
"""One comparison report with common prices, full timings and local sizes."""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
FOLDER=ROOT/'results/orbit-domain-2026-11-01'


def load(path):return json.loads(path.read_text())


def distribution(value):
    if not value:return '—'
    return f"{value['min']} / {value['mean']:.2f} / {value['max']}"


def main():
    groups=[]
    for name in ['matched410','matched10k','pilot100k','large-core32']:
        p=FOLDER/name/'report.json'
        if p.exists():groups.append((name,load(p)['rows']))
    allrows=[{**row,'group':name} for name,rows in groups for row in rows]
    lines=['# Orbit+HiGHS와 FarkFHE domain 탐색 비교','',
        '2026-11-01. 라이선스에 막혔던 교차 공유 사례를 포함해 같은 준비된 DAG와 공통 관리 가격으로 비교했다. 410노드는 전체 최적화 예산 180초, 약 1만/10만 노드 pilot은 60초다. 각 optimizer는 순차 실행했으며, 프로그램 parsing·초기화·Orbit 압축/분할·탐색을 공유 monotonic deadline 안에 넣었다. IR export 및 독립 검증 시간은 따로 기록한다. 초기 입력 생성과 일부 짧은 회귀 검사가 첫 실행과 겹쳤고, 반복 측정 없이 한 번 관측한 값이다.','',
        '## 비교 계약','',
        '- 입력은 동일한 합성 nonlinear recurrence다. `closed`는 round마다 분기가 닫히고, `braided`는 1/2/4/8 round 전 값을 교차 소비한다. 두 구조는 연산 종류·수와 분기 깊이를 맞췄다. 실제 ML/비ML 애플리케이션의 대규모 import·암호화 실행 결과가 아니다.',
        '- 공통 가격은 bootstrap 1000·rescale 1이다. C2 bootstrap 입력 정규화, Orbit 최종 scale 정규화의 추가 rescale도 포함한다. 두 formulation은 scale 격자·허용 상태·per-use 모델이 달라 같은 feasible set이라고 주장하지 않는다. 성공 해는 동일한 foreign state checker 및 ideal arithmetic spot check를 통과했다.',
        '- Orbit은 압축·SISO/bypass 분할·QBP 재사용과 경계 pruning을 유지한 HiGHS port다. 하나의 I/O-budget solve는 최대 60초이며, 남은 전체 deadline이 더 짧으면 그 한도를 적용한다. 일부 경계 결과만으로 전체 해를 만들지 못하면 검증 해 없음으로 표시한다.',
        '- Domain12는 core 최대 12의 candidate/window hybrid, Domain32는 core 최대 32의 candidate다. 각 local ILP 한도는 1초/3초이며 둘 다 전체 예산과 최대 1000 sweep을 적용한다. HiGHS는 양쪽 모두 1 thread다. 사후에 가장 좋은 방식만 골라 그 한 번의 시간을 전체 portfolio 시간으로 부르지 않는다.',
        '- 410-node 실험은 기존 chain 초기화다. 큰 pilot은 별도 `rescale-greedy` 단일 forward pass 초기화를 사용한다. 이 정책은 level-3/scale-unit-1의 명시적인 제한 계약에서 출력 level≥2·scale1을 유지한다. multiplication을 level3에서 만나면 rescale하고 level2에서 만나면 target3으로 reset한다. Feasibility는 native로 다시 검사한다. 새로운 최적화 solver나 infeasibility oracle은 아니다.',
        '- 초기화까지 전체 예산 안에 포함하며, 종료·보고서 쓰기에는 최대 30초 cleanup grace를 둔다. 실제 process wall time도 표시하므로 약간의 초과를 숨기지 않는다. 강제 종료하면 마지막으로 commit/검증된 action diff만 재생하고 native/foreign 검증을 다시 수행한다. 미완료 local 호출은 완료 step 수와 구분한다.','',
        '## 해와 전체 시간','',
        '| 묶음 / 사례 | nodes | 방법 | 공통 비용 | 전체 optimizer process 초 | 별도 export/검증 초 | peak RSS MiB | 종료 |',
        '|---|---:|---|---:|---:|---:|---:|---|']
    for r in allrows:
        memory=r.get('max_rss_bytes')
        mem=f'{memory/1024**2:.1f}' if memory is not None else '—'
        cost=f"{r['common_cost']:,.0f}" if r.get('common_cost') is not None else '검증 해 없음'
        status=r.get('statistics',{}).get('termination',r['status'])
        lines.append(f"| {r['group']} / {r['name']} | {r['nodes']} | {r['method']} | {cost} | {r['process_seconds']:.2f} | {r.get('verification_seconds',0):.2f} | {mem} | {status} |")
    lines+=['',
        'RSS는 `os.wait4`의 rusage 최대 resident set을 사용하며 동시 process-tree 메모리 합계가 아니다. 첫 410-node 묶음은 BSD time -l의 sysctl 접근이 sandbox에서 거부되어 RSS를 얻지 못했다. 해당 로그와 raw wrapper exit code는 남겼고, Python의 검증된 결과와 독립 검증에 성공한 비용·monotonic wall time은 유효하다. 이후 큰 pilot은 sysctl을 쓰지 않는 wait4 계측으로 바꿨다. Wrapper 계측 오류를 optimizer의 infeasible/실패로 해석하지 않는다.','',
        '## 우리 방식의 초기화·local step·실제 크기','',
        '| 사례 / 방법 | seed 초 | 초기화 전체 초 | local 초 | 완료 / 최적 확인 / 개선 | 마지막 개선 | 무개선 확인 | local nodes 최소/평균/최대 | 제약 factor 최소/평균/최대 |',
        '|---|---:|---:|---:|---|---:|---:|---|---|']
    for r in allrows:
        if r['method']=='orbit' or not r.get('statistics'):continue
        s=r['statistics'];sizes=s['sizes']
        last=s['last_improvement_step'];confirmed=s['confirmed_no_improvement_step']
        local=f"{r['local_seconds']:.2f}"+(' 이상' if r.get('local_time_is_lower_bound') else '')
        lines.append(f"| {r['name']} / {r['method']} | {r['seed_seconds']:.2f} | {r['initialization_seconds']:.2f} | {local} | {s['local_calls']} / {s['certified_local_calls']} / {s['accepted_improvements']} | {last if last is not None else '—'} | {confirmed if confirmed is not None else '—'} | {distribution(sizes.get('reduced_nodes'))} | {distribution(sizes.get('model_constraints'))} |")
    lines+=['',
        '실제 local은 core+fixed halo+입력 proxy이고 factor는 선형 제약 행이다. Core/halo/proxy/use-edge/변수 분포도 원본 statistics에 남겼다. 선택 이웃 무개선 확인은 마지막 sweep의 모든 local solve가 최적일 때만 기록한다. 전역 정해·모든 k-opt 이웃의 수렴 증명은 아니다. 시간 제한과 halo/solver 제한을 수렴으로 표시하지 않는다. Replay 결과의 local 시간은 마지막 완료 호출까지의 하한이며, 진행 중이던 호출이 있으면 별도 flag로 기록한다.','',
        '## 초기 해에서의 개선량과 탐색 범위','',
        '아래 비용은 C2 내부 목적함수다. 위 공통 비용에 포함한 bootstrap 입력 준비 rescale과 구별한다. 서로 다른 초기화의 효과를 local search 개선으로 계산하지 않는다. Core 합집합은 완료한 호출에서 한 번이라도 자유롭게 둔 노드 수이며, 전체 graph의 최적화 완료 비율이나 halo 크기가 아니다.','',
        '| 사례 / 방법 | 초기 C2 비용 → 최종 C2 비용 | local 개선율 | 완료 core 합집합 / 전체 nodes |',
        '|---|---|---:|---|']
    for r in allrows:
        if r['method']=='orbit' or not r.get('statistics'):continue
        folder=FOLDER/r['group'];report=folder/f"{r['name']}.{r['method']}.json"
        if report.exists():
            detail=load(report);initial=detail['initial']['cost']['total_cost'];calls=detail['calls']
        else:
            events=[]
            for line in (folder/f"{r['name']}.{r['method']}.progress.jsonl").read_text().splitlines():
                try:events.append(json.loads(line))
                except json.JSONDecodeError:break
            initial=events[0]['cost']['total_cost'];calls=[e for e in events if e['event']=='local_call']
        coverage=len({v for c in calls for v in c['domain']})
        lines.append(f"| {r['name']} / {r['method']} | {initial} → {r['c2_objective']} | {(1-r['c2_objective']/initial)*100:.2f}% | {coverage} / {r['nodes']} |")
    lines+=['',
        '## Orbit 부분 ILP와 분할 크기','',
        '| 사례 | 압축 전→후 | 최대 SISO nodes | 완료 부분 요청 | 실제 MILP 호출 | solver 합계 초 | 설정 gap 완료 / 제한 / 불능 | 최대 변수 / 선형 행 |',
        '|---|---|---:|---:|---:|---:|---|---|']
    for r in allrows:
        if r['method']!='orbit':continue
        s=r.get('structure') or {};calls=r.get('solver_records',[]);built=[c for c in calls if c.get('variables',0)>0]
        runs=[run for call in calls for run in call.get('runs',[])]
        statuses=' / '.join(str(sum(run['solver_status']==code for run in runs)) for code in (0,1,2))
        elapsed=f"{sum(c.get('solve_seconds',0) for c in calls):.2f}" if calls else '미기록'
        model_size=f"{max(c['variables'] for c in built)} / {max(c['linear_constraints'] for c in built)}" if built else '미기록'
        lines.append(f"| {r['name']} | {s.get('raw_nodes','—')}→{s.get('compressed_nodes','—')} | {s.get('largest_siso_partition_nodes','—')} | {len(built)} | {len(runs)} | {elapsed} | {statuses} | {model_size} |")
    lines+=['',
        'Orbit solver objective에는 출력 scale proxy가 있어 위의 공통 재평가 비용과 다르다. 부분 모델의 bound를 전역 공통 비용의 bound로 바꾸지 않는다. 설정 gap 완료는 MIP relative gap 1% 기준의 solver status 0이며 전역 정해 증명이 아니다. 실제 task별 incumbent·bound·gap·종료 상태는 solver_records와 *.solves.json에 보존했다. 완료 기록 없이 강제 종료한 실행의 solver 시간·모델 크기는 미기록으로 표시한다. 완료 요청 0은 solve가 시작되지 않았다는 증거가 아니다.','',
        '## 전역 C2 ILP reference','',
        '410-node 입력의 normalized instance hash를 기존 reference와 대조하고 같은 실험의 결과를 재사용한다. 큰 pilot은 이번 비교에서 full C2 ILP를 실행하지 않았으며 정해 gap을 보고하지 않는다.','',
        '| 사례 | C2 incumbent / lower bound | 기존 Global ILP solve 초 | 상태 |',
        '|---|---|---:|---|']
    old=load(ROOT/'results/asymmetric-2026-10-31/farkfhe/report.json')['rows']
    for name in ['closed24','braided24']:
        row=next(r for r in old if r['name']==name);reference=row['reference']
        for r in allrows:
            if r['name']==name and r['instance_sha256']!=row['instance_sha256']:raise ValueError('reference input mismatch')
        lines.append(f"| {name} | {reference['incumbent_objective']} / {reference['best_bound']:g} | {reference['runtime_seconds']:.3f} | {reference['status']} |")
    lines+=['',
        '## 구현·검증 범위','',
        '- `compare_orbit_domain.py`: 절대 deadline·순차 process 실행·resource 계측·독립 검증·검증된 progress replay.',
        '- `solve_c2_domains.py`: 선택 가능한 one-pass 초기화, thread 설정, compact report 및 append-only 검증 action journal. 기존 기본 chain/출력 형식은 유지한다.',
        '- `orbit_highs.py`: 전체 deadline을 각 I/O budget에 전달하고 완료 solver 상태를 중간 저장한다. 새 알고리즘이나 경계 pruning 정책으로 교체한 것이 아니다.',
        '- Ideal arithmetic checker는 반복적인 전체 pending 스캔 대신 Kahn 순서로 O(V+E) 평가하도록 바꿨다. 긴 chain과 오류 입력을 포함한 회귀를 추가했다. 이것은 검증기 개선이며 optimizer 성능으로 계산하지 않는다.',
        '- 현재 domain 호출은 전체 native 평가·schedule 복사·Python/CLI 직렬화를 반복한다. 큰 graph에서 작은 core만으로 step 비용이 작게 유지된다고 가정하지 않는다.','',
        '## 관측의 해석','',
        '- 410-node 두 구조에서 core32는 Orbit과 같은 수준의 비용에 도달했다. Braided에서는 선택 이웃 무개선까지 확인했지만 closed는 180초 제한 종료다. 기존 전역 C2 ILP도 시간 제한 incumbent만 제공하므로 전역 정해 도달이라고 쓰지 않는다.',
        '- Core12의 410-node local들은 모두 최적성을 확인했지만 더 나쁜 선택 이웃 국소해에 멈췄다. 이 사례에서는 local ILP가 개선해를 제대로 못 찾는 문제보다 선택 domain의 크기·범위가 해 품질을 제한한다는 근거가 있다. Core32는 별도 선택 정책과 local 시간 한도도 달라 노드 수 하나만 바꾼 ablation은 아니다.',
        '- 큰 closed 구조는 Orbit의 작은 SISO 분할·반복 QBP 재사용이 잘 작동한다. 큰 braided 구조에서는 큰 단일 모델을 시간 제한 안에 푸는 부담이 드러난다. 이 결과는 원래 Gurobi backend나 다른 프로그램 전체에 대한 일반적 우열이 아니다.',
        '- 큰 pilot의 우리 결과는 초기 해의 비중이 크다. 완료 core 합집합과 초기 대비 개선량을 함께 봐야 하며, 100k에서 유효해를 반환했다는 사실을 수렴·전역 근접성·O(|D|) step 비용의 증거로 바꾸지 않는다. Native persistent state·증분 검증·graph index 재사용을 적용한 뒤 cost-versus-time과 실제 프로그램으로 다시 평가해야 한다.','',
        '원본 명령·seed·진행 action diff·모든 solver 상태·완성 IR·독립 검증은 `results/orbit-domain-2026-11-01/`에 있다. 이 비교는 배치 최적화이며 CKKS 실제 실행시간·분류 정확도 측정은 아니다.','',
        '## 재현과 회귀 검증','',
        'Python/SciPy/NumPy·source revision·실행 파일/코드 SHA256는 `provenance.json`, 실행한 각 명령과 실제 전체 process 시간은 묶음별 `report.json`에 있다. 준비한 입력에 대해 다음처럼 실행한다. 큰 입력은 `--seed-policy rescale-greedy --seconds 60`을 명시했다.','',
        '```sh',
        'python3 tools/compare_orbit_domain.py --shared results/asymmetric-2026-10-31/shared \\',
        '  --output results/orbit-domain-reproduce --cases closed24 braided24 \\',
        '  --seconds 180 --methods orbit domain12 domain32',
        '```','',
        '- CTest: 10/10 통과 (`ctest.log`).',
        '- Orbit upstream + HiGHS port: 40 tests 통과 (`orbit-upstream-tests.log`).',
        '- 합성 workload/선형 시간 arithmetic 회귀: 6 tests 통과 (`arithmetic-tests.log`).',
        '- 초기화·deadline·process 자원 계측·seed replay: 4 tests 통과 (`harness-tests.log`).',
        '- 완료된 410-node local 실행 네 개의 action journal을 재생하고 최종 schedule과 비용이 원본과 일치함을 native로 확인 (`replay-audit.json`).']
    output=ROOT/'docs/ORBIT_DOMAIN_COMPARISON_2026_11_01.md'
    output.write_text('\n'.join(lines)+'\n')
    (FOLDER/'summary.json').write_text(json.dumps({'rows':allrows,'groups':[name for name,_ in groups]},indent=2)+'\n')
    print(output)


if __name__=='__main__':main()
