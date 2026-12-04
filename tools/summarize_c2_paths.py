#!/usr/bin/env python3
"""Report the path-union pilot without generalizing a synthetic witness."""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'results/kpath-check-2026-11-01'
def read(p):return json.loads(p.read_text())
def dist(v):return f"{v['min']} / {v['mean']:.2f} / {v['max']}" if v else '—'


def main():
    report=read(BASE/'report.json');diagnostics=read(BASE/'diagnostics.json')
    lines=['# K-path 초기 검사: 긴 이동의 가능성과 경로 선택·halo 한계','',
        '2026-11-01. C2에 실험용 full-path union 선택기를 구현하고, 작은 반례·138-node recurrence·큰 그래프의 구조를 검사했다. 기본 candidate/BFS 선택기는 유지한다. 단순한 결정적 경로 선택 prototype의 결과이며 일반적인 k-path 알고리즘 전체의 우열을 뜻하지 않는다.','',
        '## 구현과 비교 계약','',
        '- `--selection kpath --paths 1|2|4`로 실행한다. 첫 경로는 anchor를 통과하는 실제 source-to-sink 경로다. 이후 경로는 선택 경로에 닿는 미포함 간선을 고른 뒤 양쪽을 source/sink까지 연장한다. Bootstrap 비용·현재 level·합류점 등을 이용한 결정적 점수이며, 추가 경로의 전체 다양성을 직접 최적화하지 않는다.',
        '- Hop/node 길이 제한을 두지 않는다. `--domain-nodes`는 K-path 길이 제한으로 사용하지 않는다. Bootstrap을 여러 개 가로질러 전체 경로의 actions를 공동 최적화한다. 초기 최소 scale의 부적격·무관리 source는 고정 입력 인터페이스로 남긴다.',
        '- 원본 DAG와 모든 side dependency를 유지한다. 선택 경로 합집합의 vertex/incoming-use actions를 자유롭게 두고, 나머지 actions는 고정한다. 기존 fixed-action halo·proxy와 resident native 검증기를 그대로 사용한다. 경로별 독립 최적해를 합치지 않는다.',
        '- 자원 한도를 넘으면 전체 이웃을 `halo_limit`으로 거절하며 경로를 짧게 자르지 않는다. Chain 전이표 압축·삭제 probe·adaptive-k·학습 selector는 아직 구현하지 않았다.',
        '- Recurrence는 동일 seed 정책(rescale-greedy), 1 solver thread, local ILP 최대 3초, parsing/초기화 포함 전체 20초 예산이다. 조기 무개선 종료를 허용한다. 결과 export/독립 검증은 별도다. 순차 실행 각 1회 관측이다.','',
        '## 긴 두 분기 반례','',
        '입력 level2에서 두 분기의 마지막 multiply에 bootstrap이 각각 있다. 공통 trunk에서 bootstrap 하나를 수행하면 두 분기 끝 reset을 없애고 join 뒤의 rescale 하나로 출력을 맞출 수 있다. 초기 비용은 2000, 정해는 1001이다.','',
        '| 분기 내부 identity 수 | 경로당 nodes | 전체 nodes | BFS32 비용 | 1-path 비용 | 2-path 비용 | 2-path local / ILP 초 | 전역 ILP 초 / 상태 |',
        '|---:|---:|---:|---:|---:|---:|---|---|']
    for length in [0,16,64,256,1024]:
        rows={r['method']:r for r in report['witness'] if r['branch_length']==length};b=rows['path2'];ref=b['reference']
        lines.append(f"| {length} | {length+5} | {b['nodes']} | {rows['bfs32']['final_cost']} | {rows['path1']['final_cost']} | {b['final_cost']} | {b['local_seconds']:.3f} / {b['timing']['solver_seconds']:.3f} | {ref['runtime_seconds']:.3f} / {ref['status']} |")
    lines+=['',
        '각 방법은 같은 초기 해에서 local 1회, 한도 10초로 실행했고 모두 조건부 최적성을 확인했다. 초기화·선택·종료 audit는 원본에 별도 기록했다. 2-path는 이 반례의 source를 제외한 전체 component를 덮으므로, 이 결과는 장거리 공동 변경의 필요성과 길이 제한 없음의 검증이다. 일반 프로그램에서 작은 모델로 빠르게 푼다는 증거는 아니다. 1024-identity 반례의 2-path 모델은 2054 nodes, 26712 variables, 45202 factor rows다.','',
        '## 138-node 기존 workload 결과','',
        '표의 비용은 같은 C2 formulation의 bootstrap+rescale 목적함수다. 두 입력 모두 정해는 23033이다. 공통 native 비용(bootstrap 입력 준비 포함)은 원본의 common_cost에 별도로 저장했다.','',
        '| 구조 | BFS32 비용 / local 초 | 1-path 비용 / local 초 | 2-path 비용 / local 초 | 4-path 비용 / local 초 | 전역 C2 정해 / 기존 solve 초 |',
        '|---|---|---|---|---|---|']
    for name in ['closed8','braided8']:
        rows={r['method']:r for r in report['workloads'] if r['name']==name};ref=rows['bfs32']['reference']
        values=[f"{rows[m]['final_cost']} / {rows[m]['local_seconds']:.2f}" for m in ['bfs32','path1','path2','path4']]
        lines.append('| '+name+' | '+' | '.join(values)+f" | {ref['incumbent_objective']} / {ref['runtime_seconds']:.3f} |")
    lines+=['',
        '전역 reference는 normalized instance hash를 확인한 기존 정해를 재사용했다. 기존 전역 solve 시간의 thread 설정을 이번 1-thread pilot과 맞춰 다시 측정한 것은 아니므로 직접적인 속도 배수로 해석하지 않는다. Closed BFS32는 시간 제한, 나머지는 선택된 이웃의 무개선 sweep으로 끝났다.','',
        '## 실행 시간과 local step','',
        '| 사례 / 방법 | 초기화 초 | 전체 process 초 | local / ILP 합계 초 | 호출 / 개선 | 마지막 개선 | 무개선 확인 step |',
        '|---|---:|---:|---|---|---:|---:|']
    for r in report['workloads']:
        s=r['statistics'];t=s['timing_totals_seconds']
        lines.append(f"| {r['name']} / {r['method']} | {r['initialization_seconds']:.3f} | {r['process_seconds']:.3f} | {r['local_seconds']:.3f} / {t['solver_seconds']:.3f} | {s['local_calls']} / {s['accepted_improvements']} | {s['last_improvement_step']} | {s['confirmed_no_improvement_step'] or '—'} |")
    lines+=['',
        '무개선 확인은 해당 시점에 선택한 이웃의 local solve가 모두 최적임을 확인했다는 뜻이다. 모든 가능한 k-path나 전역 탐색의 수렴 증명이 아니다. Export/foreign 검증, seed와 final audit 시간은 원본에 별도로 기록했다.','',
        '## 실제 구간과 factor 크기','',
        '최소 / 평균 / 최대. Local nodes는 core+fixed halo+proxy, factor는 선형 제약 행이다. 경로 길이는 입력 source와 출력 sink를 포함한다.','',
        '| 사례 / 방법 | 경로 nodes | Local nodes | Factor rows | 최적 확인 / 호출 | 종료 |',
        '|---|---|---|---|---|---|']
    for r in report['workloads']:
        s=r['statistics'];paths=s.get('path_sizes',{}).get('path_nodes')
        lines.append(f"| {r['name']} / {r['method']} | {dist(paths)} | {dist(s['sizes']['reduced_nodes'])} | {dist(s['sizes']['model_constraints'])} | {s['certified_local_calls']} / {s['local_calls']} | {s['termination']} |")
    lines+=['',
        '## 실패 원인 진단','',
        'Braided의 path-only 무개선 해에서 BFS32로 처음 찾은 개선만 아래에 표시했다. 추가 10초 한도의 사후 진단이며, 미리 정한 동일 시간 portfolio benchmark가 아니다.','',
        '| 시작 해 | 비용 전→후 | BFS 호출 | 진단 전체 초 |',
        '|---|---|---:|---:|']
    for r in diagnostics['bfs_probes']:
        lines.append(f"| {r['initial_method']} | {r['before']} → {r['after']} | {r['local_calls']} | {r['seconds']:.3f} |")
    lines+=['',
        '즉 local ILP가 주어진 부분 문제의 최적해를 놓쳐서 멈춘 것은 아니다. 현재 선택 경로들의 이웃이 유용한 교차 조합을 놓친다. K를 늘리면 같은 incumbent의 자유 domain은 넓어지지만, 전체 탐색은 다른 중간 해를 선택하므로 최종 비용의 단조 개선을 보장하지 않는다.','',
        '## 큰 입력의 구조 검사: 비용 최적화 실행 아님','',
        '첫 bootstrap anchor에서 전체 경로를 선택하고 정확한 fixed-action halo를 추출했다. 4096-node halo 한도에서는 모두 거절됐다. 아래는 별도 구조 진단에서 그 한도를 전체 graph 크기까지 늘려 측정한 실제 크기이며 ILP는 구성·실행하지 않았다.','',
        '| 전체 nodes | K | 경로 길이들 | Core nodes | Fixed-action halo 포함 nodes | Proxy | 실제 축소 nodes |',
        '|---:|---:|---|---:|---:|---:|---:|']
    for r in diagnostics['unbounded_halo_audits']:
        selected=next(x for x in report['large_structure'] if x['name']==r['name'] and x['requested_paths']==r['requested_paths'])
        lines.append(f"| {selected['nodes']} | {r['requested_paths']} | {', '.join(map(str,selected['path_lengths']))} | {r['core_nodes']} | {r['halo_nodes']} | {r['proxy_nodes']} | {r['reduced_nodes']} |")
    lines+=['',
        '현재 대체 경로 선택은 첫 경로와 지나치게 겹치기도 한다. 100k 입력에서 K=1→4로 늘려도 core는 23530→23538개뿐이다. 반면 자유 경로에 걸친 분기/합류 때문에 외부 제약을 표현하는 halo는 약 58.8k, proxy 포함 모델은 약 70.6k nodes가 된다. 작은 K만으로 작은 ILP가 되지 않는 실제 예다. 이것을 빠르게 만들려고 side dependency나 halo를 생략하면 기존 문제와 다른 문제를 풀게 된다.','',
        '## 판단과 후속 범위','',
        '- 긴 경로를 함께 골라야 성립하는 개선은 확인했다. 32-node cap을 늘리는 것과 다른 선택 단위로 구현·검증할 수 있다.',
        '- 이번 단순 full-path selector는 기존 BFS의 대체재로 채택할 근거가 부족하다. K-path를 보조 이웃으로 유지하고 선택 경로의 다양성·다른 분기 묶음·BFS와의 혼합을 검토한다.',
        '- 대규모에서는 경로 길이의 고정 cap을 도입해 이름만 K-path로 바꾸지 않는다. 의미 있는 경계에서의 path segment 선택, 정확한 chain 전이표 압축과 외부 boundary relation 요약을 검토해야 한다. 이들도 실제 재수렴 구조에서 충분히 줄이는지는 별도 측정이 필요하다.',
        '- 이후 lazy boundary constraint를 검토할 경우 native 검증 실패 후보를 그대로 수락하지 않는다. 위반 경계에 대해 정확한 제약을 추가하고, 시간 제한 동안은 알려진 feasible incumbent를 유지해야 한다. 이번 prototype에는 구현하지 않았다.',
        '- CTest 13/13 통과. 새 path 회귀 6개는 긴 경로·반복 operand·뒤섞인 ID·외부 action 고정·자원 거절 시 비절단·CLI node cap 무시를 검사한다. 모든 8개 workload 해는 native full audit와 완성 IR의 foreign state/ideal arithmetic 검증을 통과했다. CKKS 암호화 실행 결과는 아니다.',
        '- 실행: `python3 tools/check_c2_paths.py`, 진단: `python3 tools/diagnose_c2_paths.py`, 요약: `python3 tools/summarize_c2_paths.py`. 원본 입력·해·시간·명령·hash는 `results/kpath-check-2026-11-01/`에 있다.']
    target=ROOT/'docs/KPATH_CHECK_2026_11_01.md';target.write_text('\n'.join(lines)+'\n');print(target)


if __name__=='__main__':main()
