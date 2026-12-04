#!/usr/bin/env python3
"""Report the user's static-map rectangle neighborhood and initial pilots."""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'results/regions-2026-11-01'
def dist(v):return f"{v['min']} / {v['mean']:.2f} / {v['max']}" if v else '—'


def main():
    report=json.loads((BASE/'report.json').read_text())
    lines=['# 정적 DAG 매핑 + 사각형 구간 선택','',
        '2026-11-01. 사용자가 설명한 원래 구간 선택을 별도 C2 selector로 구현했다. 기존 candidate/core12/core32는 실행 시 BFS로 core를 확장한 변형이며, 그 결과를 원래 정적 구간 선택법의 결과로 부르지 않는다. 이번 `--selection region`은 DAG 좌표를 한 번 만들고 임의의 사각 영역에서 core를 직접 조회한다. BFS·window·K-path는 별도 선택기로 유지한다. 기존 CLI 기본값은 candidate이며 region은 명시적으로 선택한다.','',
        '## 구간의 의미','',
        '- X는 source부터의 최대 노드 깊이 또는 곱셈 깊이다. `node`는 연산 노드마다 한 칸, `mul`은 CtCt/CtPt multiplication마다 한 칸 이동한다. Source는 x=0이다.',
        '- Y는 분기 lane이다. 부모 값이 다른 자식에서도 필요하면 추가 lane을 주고, 마지막 사용인 부모의 lane을 다음 노드가 이어받는다. 합류 후 죽은 lane을 재사용해 좌표 폭을 줄인다. 임베딩은 그래프와 위상 순서에만 의존하며 현재 bootstrap·level·scale에 따라 다시 만들지 않는다.',
        '- 실제 dense 격자는 만들지 않는다. 노드별 x/y와 lane별 x-정렬 배열을 저장한다. 사각형 조회는 해당 lane에서 bisect로 x 범위를 찾는다. 구간을 고르려고 DAG를 BFS/DFS하지 않는다.',
        '- Lane 재사용·곱셈 깊이 축 때문에 여러 노드가 같은 좌표를 가질 수 있다. 조회는 그 노드들을 모두 반환하며 값이나 연산을 합치지 않는다. 특히 mul 축의 긴 비곱셈 chain은 같은 x에 모일 수 있다.',
        '- 사각형 안의 모든 노드가 core다. Core는 연결돼 있을 필요가 없다. 너무 크면 전체 사각형을 core_limit으로 건너뛰며 임의로 앞의 N개만 취하지 않는다.',
        '- 외부 해를 보존하는 halo 추출은 여전히 실제 DAG 의존성을 읽는다. 현재 배치가 바뀌면 고정 bootstrap 경계도 바뀔 수 있기 때문이다. 정적으로 고정한 것은 core 선택용 매핑이며 경계의 안전성 검사를 생략한 것이 아니다.','',
        '![Static rectangle example](../results/regions-2026-11-01/rectangle-layout.png)','',
        '그림의 사각형은 좌표 범위로 core를 고른 예다. 최적화 이득을 보장하는 사각형이나 실제 program의 성능 증거는 아니다.','',
        '## 무작위 선택과 random walk','',
        '- `iid`: 노드를 균등하게 하나 뽑아 그 좌표에 사각형 중심을 놓는다. Bootstrap 비용에 가중하지 않는다. 전체 빈 공간을 균등 샘플링하는 분포와는 다르다.',
        '- `walk`: 중심을 x/y 방향으로 조금씩 이동한다. 기본 20% 확률로 다른 노드 좌표에서 재시작한다. DAG 간선을 걷는 방식이 아니라 고정된 좌표 위에서 움직인다.',
        '- 폭·높이는 지정한 목록에서 샘플링한다. 이번 pilot은 node 축, 폭 8/16/32, 높이 1/2/4, seed20261101, core 최대128, halo 최대512다. 입력 노드 개수와 사각형의 좌표상 크기는 다른 단위다.',
        '- 같은 해에서 동일한 core를 반복해서 풀지 않는다. 해가 개선되면 그 방문 기록을 지워 같은 사각형도 다시 최적화할 수 있게 한다. 좌표 membership cache는 그대로 재사용한다.',
        '- 무작위 영역을 유한 번 검사한 뒤 멈춘 것을 수렴으로 표시하지 않는다. Proposal/time/call 한도를 구분하며 proposal_limit은 선택 이웃 최적성 증명이 아니다.','',
        '## 정적 매핑의 비용과 메모리','',
        '아래 메모리는 추가 좌표·sparse range index만의 retained bytes다. 공유 GraphIndex, native state, bounded rectangle cache와 전체 프로세스 RSS는 포함하지 않는다. 그래프 인덱스는 기존 상주 경로에서 한 번 만든다.','',
        '| 전체 nodes | X 축 | lanes | X 최대 | 매핑 초 | 추가 인덱스 MiB | IID 샘플+조회 평균 µs | Walk 샘플+조회 평균 µs |',
        '|---:|---|---:|---:|---:|---:|---:|---:|']
    for name in ['braided588','braided5882']:
        for axis in ['node','mul']:
            rows={r['sampling']:r for r in report['mapping'] if r['name']==name and r['axis']==axis}
            a,b=rows['iid'],rows['walk']
            lines.append(f"| {a['nodes']:,} | {axis} | {a['lanes']} | {a['x_max']} | {a['build_seconds']:.4f} | {a['coordinate_and_range_index_bytes']/1048576:.3f} | {a['mean_sampling_and_query_us']:.2f} | {b['mean_sampling_and_query_us']:.2f} |")
    lines+=['',
        '각 평균은 1,000개 proposal 진단이며 ILP·경계 추출 시간을 포함하지 않는다. 같은 axis의 map을 IID 다음 Walk에 재사용했으며 서로 같은 초기 cache 상태를 강제한 비교는 아니다.',
        '좌표 payload는 노드당24 bytes(좌표12 + lane별 index12)이고 lane별 배열 객체의 O(lanes) overhead가 있다. 캐시는 최대64개 사각형으로 제한한다. 전체 memory가 가로×세로 격자 면적에 비례하지 않는다. Mul 축에서는 이번 진단의 약15~20% 사각형이 128-node 한도를 넘어 전체 거절됐다.','',
        '## 동일 15초 전체 예산 pilot','',
        '모두 같은 rescale-greedy seed·1 solver thread·local ILP 최대3초로 순차 실행했다. Parsing·초기화·매핑도 15초에 포함하고 최종 audit/보고서 쓰기를 위한 종료 유예30초를 허용했다. 실제 process 시간을 표시한다. 무작위 방식은 단일 seed이며, BFS core32와 rectangle의 node/factor 크기를 동일하게 맞춘 ablation은 아니다. 모두 합성 workload다.','',
        '| 사례 / 방법 | C2 비용 | 공통 native 비용 | 전체 process 초 | Local / ILP 합계 초 | 별도 export·독립 검증 초 |',
        '|---|---:|---:|---:|---|---:|']
    for r in report['workloads']:
        t=r['statistics']['timing_totals_seconds']
        lines.append(f"| {r['name']} / {r['method']} | {r['final_cost']:,} | {r['common_cost']:,.0f} | {r['process_seconds']:.2f} | {r['local_seconds']:.2f} / {t['solver_seconds']:.2f} | {r['verification_seconds']:.2f} |")
    lines+=['',
        '공통 native 비용은 bootstrap1000·rescale1 및 bootstrap 입력 준비 비용을 포함한다. 138-node 입력 C2 정해는 기존 global ILP가 확인한23033이며, 100k 입력은 이번 실험에서 전역 정해를 구하지 않아 optimality gap을 보고하지 않는다.','','## Step과 실제 크기','',
        '최소 / 평균 / 최대. Local nodes는 core+fixed halo+proxy, factor는 선형 제약 행이다.','',
        '| 사례 / 방법 | 호출 / 개선 | 마지막 개선 | Core nodes | Local nodes | Factor rows |',
        '|---|---|---:|---|---|---|']
    for r in report['workloads']:
        s=r['statistics'];z=s['sizes']
        lines.append(f"| {r['name']} / {r['method']} | {s['local_calls']} / {s['accepted_improvements']} | {s['last_improvement_step']} | {dist(z['core_nodes'])} | {dist(z['reduced_nodes'])} | {dist(z['model_constraints'])} |")
    lines+=['',
        '모든 pilot은 time_limit 종료이며 무개선 수렴을 확인한 실행은 없다. Seed/초기화·최종 audit 시간, optimal local 호출 수, proposals 중 empty/oversized/duplicate 비율, halo 제한 횟수와 각 호출의 사각형·변경 action은 원본에 기록했다.','',
        '## 해석과 검증','',
        '- 100k pilot에서는 공간적으로 분산된 사각형 선택이 고비용 anchor 순서의 BFS보다 더 낮은 비용을 얻었다. 반면 138-node 입력은 BFS가 더 좋은 비용을 얻었다. 매핑과 영역 크기, 무작위 seed의 영향을 추가로 비교해야 하며 우열을 일반화하지 않는다.',
        '- 사용자 원안의 핵심인 사전 매핑·빠른 임의 구간 선택·작은 추가 메모리는 구현으로 확인했다. 필요하면 처음 한두 번 BFS/DFS로 branch 순서나 region library를 만드는 전처리를 더할 수 있지만, 현재 구현은 topological pass와 정렬된 공간 인덱스를 쓴다.',
        '- CTest14/14 통과. 새 회귀7개는 fork/join·node/mul 축·중복 operand·brute-force와 같은 rectangle membership·희소 memory·선택 시 graph traversal 없음·조건부 ILP 대조·무작위 탐색의 잘못된 수렴 표시 방지를 검사한다.',
        '- 6개 pilot 해는 최종 native cache/full audit 외에 완성 IR의 foreign state checker와 ideal arithmetic 검사를 통과했다. 실제 CKKS 암호화 실행·정밀도 결과는 아니다.',
        '- 실행/좌표 JSON/해/step/시간/hash: `results/regions-2026-11-01/`. 재현: `python3 tools/check_c2_regions.py`, 요약: `python3 tools/summarize_c2_regions.py`.','',
        '```sh',
        'python3 tools/solve_c2_domains.py INPUT.c2.json --engine build-release/farkfhe-c2 \\',
        '  --selection region --region-axis node --region-widths 8 16 32 \\',
        '  --region-heights 1 2 4 --region-sampling walk --region-random-seed 20261101 \\',
        '  --region-proposals 10000 --save-region-map /tmp/dag-map.json --output /tmp/result.json',
        '```']
    target=ROOT/'docs/STATIC_REGION_SEARCH_2026_11_01.md';target.write_text('\n'.join(lines)+'\n');print(target)


if __name__=='__main__':main()
