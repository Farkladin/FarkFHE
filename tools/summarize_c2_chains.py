#!/usr/bin/env python3
"""Report chain-count control separately from node/solver resource budgets."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'results/chains-2026-11-01'
def dist(v):return f"{v['min']} / {v['mean']:.2f} / {v['max']}" if v else '—'


def main():
    report=json.loads((BASE/'report.json').read_text());shape=json.loads((BASE/'shape-diagnostics.json').read_text())
    lines=['# K-chain 제한 BFS: HLD로 폭과 길이 구분','',
        '2026-11-01. 사용자가 말한 제한은 최단 경로의 개수가 아니라 동시에 포함할 chain의 수 K다. 이를 실험용 `--selection chain --chain-count K`로 구현했다. HLD는 구간을 정의하는 도구이고 조건부 최적화는 기존 C2 ILP/상주 native 검증기를 그대로 사용한다.','',
        '## 구간 선택','',
        '1. 최초 위상 순회에서 각 노드의 가장 깊은 predecessor를 primary parent로 정한다. 이 보조 forest의 subtree 크기로 heavy child를 골라 정적 heavy/light chains를 만든다.',
        '2. 원본 DAG의 나머지 부모·우회 간선을 삭제하지 않는다. 모든 실제 인접 간선을 chain별 CSR에 저장하고 ILP와 halo는 계속 원본 DAG를 사용한다. 일반적인 tree HLD의 light-edge 성질을 DAG 전체의 경로 복잡도 보장으로 확장하지 않는다.',
        '3. Anchor의 chain에서 시작해 인접 chain을 최대K개까지만 허용한다. 각 chain의 frontier를 번갈아 확장해 한 chain이 다른 허용 chain의 기회를 모두 소모하지 않도록 한다. 동시에 전체 core node 예산을 적용할 수 있다.',
        '4. K는 폭, `--domain-nodes`는 공유 총량 한도다. 체인마다 고정 hop/길이 상한을 따로 두지 않는다. `--chain-whole`은 총 node 예산도 적용하지 않고 선택된 chains를 끝까지 확장하는 별도 모드다. 이 모드도 halo 자원 한도를 넘으면 전체 이웃을 거절하며 몰래 잘라 풀지 않는다.',
        '5. Bootstrap 입력·다음 고정 bootstrap의 admissibility·global sink·scale 정렬 등 기존 조건을 유지한다. 작은K가 필요한 다른 chain을 제외하면 개선을 놓칠 수 있지만 외부 제약을 무시한 해를 수락하지 않는다.','',
        '## 같은 node 예산에서 더 길어지는가','',
        '분기 잎이 반복해서 붙는 513-node comb DAG, 가운데 anchor, core budget32의 결과다. 연속 경로는 선택 core의 유도 DAG 안에 실제 존재하는 최장 directed path의 노드 수다. 단순히 가장 먼 두 depth 좌표를 뺀 값과 구별한다.','',
        '| 방법 | Core nodes | 포함한 chains | 연속 경로 nodes |',
        '|---|---:|---:|---:|']
    for r in shape['controlled']:lines.append(f"| {r['method']} | {r['core_nodes']} | {r['actual_chains']} | {r['longest_induced_path_nodes']} |")
    lines+=['',
        '긴 두 분기 반례에서는 총 node 예산을 끈 whole-chain 모드로도 검사했다. 분기마다256 identities를 둔 경우 1-chain은 비용2000, 2-chain은 전역 정해1001이다. 실제 core517 nodes를 처리하며, halo512 한도에서는 거절되고 충분한 한도에서는 정확하게 풀린다. 이것은 whole-chain 모드가 기본 작은-core 모드와 같은 길이 제한을 숨겨 쓰지 않는다는 검사다.','',
        '## 큰 DAG에서 구조 검사','',
        '각 입력에서 동일한200 anchors, core 최대32로 선택만 검사했다. ILP 최적화 결과가 아니다. 한 chain 자체가 짧으면 node 예산을 다 채우지 못할 수 있다.','',
        '| 전체 nodes / 방법 | Core nodes | 포함 chains | 실제 연속 경로 nodes | 선택 평균 µs |',
        '|---|---|---|---|---:|']
    for r in report['large_selection']:
        s=next(s for s in shape['large'] if s['name']==r['name'] and s['method']==r['method'])
        lines.append(f"| {r['nodes']:,} / {r['method']} | {dist(r['core_nodes'])} | {dist(r['actual_chains'])} | {dist(s['longest_induced_path_nodes'])} | {r['mean_selection_us']:.2f} |")
    lines+=['',
        'BFS의 depth 최소/최대 범위는 long-lag 간선 하나로도 커질 수 있으므로 그 수치를 연속 경로 길이로 부르지 않는다. 이번100k K=2는 평균 core30.13 nodes에서 연속 경로22.56 nodes이고 BFS는 core32에서10.47 nodes다. K=1은 많은 짧은 light chain에서 멈추므로 언제나 길거나 좋은 구간을 만든다고 할 수 없다.','',
        '## 전처리와 메모리','',
        '| 전체 nodes | Chain 수 | 가장 긴 전체 chain | 전처리 초 | 추가 CSR/HLD 배열 MiB |',
        '|---:|---:|---:|---:|---:|']
    for name in ['braided588','braided5882']:
        r=next(r for r in report['large_selection'] if r['name']==name);m=r['chain_index']
        lines.append(f"| {r['nodes']:,} | {m['chains']} | {m['max_chain_nodes']} | {m['build_seconds']:.3f} | {m['retained_array_bytes']/1048576:.3f} |")
    lines+=['',
        '공유 GraphIndex와 native state, 전체 process RSS는 위 추가 메모리에 포함하지 않는다. 큰 fork에서 매 호출마다 모든 간선을 훑지 않도록 chain별 인접 CSR을 한 번 만든다.','',
        '## 같은10초 전체 예산의 작은 C2 pilot','',
        '138-node matched synthetic closed/braided inputs, 같은 rescale-greedy seed, 1 solver thread, core 최대32, local 한도3초, halo512다. 두 입력의 C2 전역 정해는 이전 reference에서23033으로 확인했다. 해의 선택 경로와 실제 factor 크기는 방법마다 다르다. 각1회 관측이며 통계적 우열이나 일반적인 최적K를 주장하지 않는다.','',
        '| 구조 | BFS32 비용 / local 초 | K=1 비용 / local 초 | K=2 비용 / local 초 | K=4 비용 / local 초 |',
        '|---|---|---|---|---|']
    for name in ['closed8','braided8']:
        rows={r['method']:r for r in report['workloads'] if r['name']==name}
        lines.append('| '+name+' | '+' | '.join(f"{rows[m]['final_cost']} / {rows[m]['local_seconds']:.2f}" for m in ['bfs32','chain1','chain2','chain4'])+' |')
    lines+=['',
        '위 비용은 C2 목적함수다. 공통 native 비용과 bootstrap 입력 준비, seed/초기화·최종 audit·export/독립 검증·전체 process 시간은 원본에 따로 기록했다.','',
        '## 시간 구성','',
        '| 사례 / 방법 | 전체 process 초 | 초기화 초 | Local 초 | ILP solve 합계 초 | 최종 audit 초 | 별도 export/검증 초 |',
        '|---|---:|---:|---:|---:|---:|---:|']
    for r in report['workloads']:
        lines.append(f"| {r['name']} / {r['method']} | {r['process_seconds']:.3f} | {r['initialization_seconds']:.3f} | {r['local_seconds']:.3f} | {r['statistics']['timing_totals_seconds']['solver_seconds']:.3f} | {r['audit_seconds']:.3f} | {r['verification_seconds']:.3f} |")
    lines+=['',
        '## Local 호출과 실제 모델','',
        '크기는 최소 / 평균 / 최대. Factor는 선형 제약 행, local nodes는 core+fixed halo+proxy다. 무개선 확인 step은 최종 선택 sweep의 모든 부분 solve가 최적일 때만 표시한다.','',
        '| 사례 / 방법 | 호출 / 개선 | 마지막 개선 | 무개선 확인 | Local nodes | Factor rows | 종료 |',
        '|---|---|---:|---:|---|---|---|']
    for r in report['workloads']:
        s=r['statistics'];z=s['sizes']
        lines.append(f"| {r['name']} / {r['method']} | {s['local_calls']} / {s['accepted_improvements']} | {s['last_improvement_step'] or '—'} | {s['confirmed_no_improvement_step'] or '—'} | {dist(z['reduced_nodes'])} | {dist(z['model_constraints'])} | {s['termination']} |")
    lines+=['',
        '## 수치 검증 수정','','새 이웃에서 기존 가중 목적값 검증의 문제가 드러났다. 실제 사례는 변수 잔차 최대5.36e-8로 정수 허용치1e-6 안에 있고 정수화한 모든 제약과 native 해가 유효했지만, 비용1000에 증폭되어 reported objective22009.000017942와 정수 비용22009의 차이가 허용치를 넘었다. 보고된 dual bound도 같은 수치여서 유효한 정수 incumbent보다 컸다.',
        '목적값은 solver의 원래 실수 primal과 대조하고, 정수화한 정확한 선형 비용과 native 비용을 별도로 일치시킨다. 정수/제약식 검사의 허용치를 늘리지 않았다. 검증된 incumbent와 모순되는 numerical bound는 버리고 최적성을 인증하지 않는다. Raw bound와 이유는 reference에 남긴다. 부정확한 목적값이나 실제 제약 위반을 허용하는 변경이 아니다. 실패한 첫 캠페인과 재현 자료는 별도 보존했고 위 표는 수정 후 재실행 결과다.','',
        '## 판단과 재현','',
        '- 사용자가 의도한 폭 제한으로 긴 구간을 만드는 효과는 확인됐다. K=2가 이번 두 작은 사례에서 좋은 결과를 보였지만 K를 크게 하면 항상 좋아지는 것은 아니다.',
        '- K=1은 짧은 light chain에서 성급하게 멈추거나 필요한 부모 경로를 자유롭게 하지 못한다. 이후 K=1/2/4 혼합·critical sibling chain 우선순위·분해 forest 선택을 비교할 수 있다.',
        '- HLD가 전체 긴 chain의 ILP 비용을 자동으로 없애지는 않는다. Whole-chain으로 큰 구간을 다룰 때는 이전에 논의한 정확한 chain/경계 압축 문제가 남는다.',
        '- CTest15/15 및 Orbit 관련40 tests 통과. 새 chain 검사7개는 forest/HLD·원본 간선 보존·동일 core의 장거리화·whole-chain 비절단·조건부 최적해·가중 수치 잔차와 잘못된 bound 처리를 검사한다. 모든8개 pilot 해는 native full audit와 완성 IR foreign/ideal arithmetic 검사를 통과했다.',
        '- 실행: `python3 tools/check_c2_chains.py`; 구조 후처리: `python3 tools/analyze_c2_chain_shapes.py`; 요약: `python3 tools/summarize_c2_chains.py`. 원본과 hash는 `results/chains-2026-11-01/`에 있다.','',
        '```sh',
        'python3 tools/solve_c2_domains.py INPUT.c2.json --engine build-release/farkfhe-c2 \\',
        '  --selection chain --chain-count 2 --domain-nodes 64 --output /tmp/chain-result.json',
        '# Optional whole chains: add --chain-whole and set a sufficient --max-halo.',
        '```']
    target=ROOT/'docs/CHAIN_LIMITED_BFS_2026_11_01.md';target.write_text('\n'.join(lines)+'\n');print(target)


if __name__=='__main__':main()
