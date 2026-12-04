#!/usr/bin/env python3
"""Publish execution-only equivalence and budgeted local-search measurements."""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'results/c2-resident-2026-11-01'
def read(p):return json.loads(p.read_text())
def dist(v):return f"{v['min']} / {v['mean']:.2f} / {v['max']}" if v else '—'


def main():
    prefix=read(BASE/'prefix-report.json')['rows']
    lines=['# C2 작은 구간 최적화의 전체 그래프 반복 처리 제거','',
        '2026-11-01. 기본 Python local ILP 실행 경로를 상주 native 상태와 action delta 기반으로 바꿨다. 탐색 선택 방식·비용·경계 제약을 바꾸지 않았다. K-path는 계획에만 기록했다.','',
        '## 구현 범위','',
        '- 그래프·현재 schedule·raw/output/per-use state를 native process에 한 번 올린다. Python은 한 번 만든 adjacency/topological rank/정렬된 이웃과 state mirror를 재사용한다.',
        '- Local 추출은 core와 fixed-action halo, 입력 proxy만 읽는다. 전체 schedule 검증용 직렬화, 전체 graph as_dict, 전체 topo 스캔과 전체 schedule deepcopy를 hot path에서 제거했다. 큰 fan-out에서도 선택 개수/halo 한도에 도달하면 순회를 멈춘다.',
        '- Local primal의 action 차이만 native에 보낸다. 위상 순서로 변경의 영향을 전파하고 output state가 같아지면 그 뒤는 멈춘다. Fixed bootstrap도 먼저 입력 level/scale 조건을 검사하고 raw/per-use cache를 갱신한다.',
        '- 후보가 잘못됐거나 모델/native 상태가 다르면 trial을 rollback한다. 기본 탐색은 strict 비용 개선만 commit하며 외부 action을 바꾸지 않는다. 비용은 바뀐 action만 더하고 뺀다. 전체 schedule diff 스캔은 하지 않는다.',
        '- 시작과 종료에는 전체 그래프 처리가 있다. 종료 시 상주 cache를 native full evaluator와 비교하고, 별도 전체 평가 process로 Python mirror·비용·모든 state도 확인한다. `--audit-every`로 중간 전체 audit를 명시적으로 추가할 수 있다.',
        '- 실제 영향 cone이 크면 전파 비용도 커질 수 있다. Local ILP는 halo 한도를 넘는 domain을 미증명 상태로 건너뛰며, 고정 O(core) 전체 step이라고 주장하지 않는다. Anchor 목록은 sweep마다 갱신한다.',
        '- CLI `--execution resident`가 ILP 기본이다. `--execution stateless`와 stateless `solve_local`은 독립 대조 경로로 유지했다. 기존 native B&B/HEIR 탐색 루프 전체를 이번 Python local-ILP 실행 경로와 동일하게 전환한 것은 아니다.','',
        '## 동일 12회 탐색 전후 비교','',
        '각 쌍은 같은 입력·rescale-greedy seed·candidate/core32·solver 1 thread·local 한도 10초로 실행했다. 실제 선택 domain, 매 호출 목적값·수락 여부, 최종 schedule이 모두 동일하고 모든 12회가 부분 최적성을 확인했다. 전체 시간을 포함한 순차 실행 1회 관측이며 반복 평균은 아니다. Stateless 대조 경로도 공통 인덱스/추출 코드 개선 일부를 공유한다.','',
        '| 전체 nodes | 기존 local 초 | 수정 local 초 | local 배수 | 기존 process 초 | 수정 process 초 | 수정 초기화 초 | 수정 최종 audit 초 |',
        '|---:|---:|---:|---:|---:|---:|---:|---:|']
    for name,nodes in [('braided24',410),('braided588',9998),('braided5882',99996)]:
        pair={r['execution']:r for r in prefix if r['name']==name}
        if len(pair)<2:continue
        a,b=pair['stateless'],pair['resident']
        lines.append(f"| {nodes:,} | {a['local_seconds']:.3f} | {b['local_seconds']:.3f} | {a['local_seconds']/b['local_seconds']:.2f}× | {a['process_seconds']:.3f} | {b['process_seconds']:.3f} | {b['initialization_seconds']:.3f} | {b['final_audit_seconds']:.3f} |")
    lines+=['',
        'Local 시간은 탐색 loop이며 초기화와 종료 audit를 제외한다. Process 시간은 Python 시작·초기화·graph upload·local loop·최종 audit·보고서 쓰기를 포함한다. Seed 시간은 초기화의 일부다. 12회의 부분 모델 한도는 10초이므로 60초 품질 실험의 3초 한도와 섞어 비교하지 않는다.','',
        '## 동일 60초 전체 예산의 효과','',
        '기존 관측은 `orbit-domain-2026-11-01/large-core32`, 수정 후는 `quality60`이다. Candidate/core32·local 한도 3초·같은 seed 정책·전체 parsing/초기화 포함 60초·종료 유예 30초로 맞췄다. Export/foreign state checker/ideal arithmetic 검증은 별도 시간이다. 비용은 bootstrap 1000·rescale 1이며 bootstrap 입력 준비도 포함한다.','',
        '| 사례 / nodes | 이전 공통 비용 | 수정 공통 비용 | 이전 호출 / 개선 | 수정 호출 / 개선 | 수정 마지막 개선 | 수정 process / local / 별도 export 검증 초 |',
        '|---|---:|---:|---|---|---:|---|']
    qpath=BASE/'quality60/report.json';quality=read(qpath)['rows'] if qpath.exists() else []
    previous=read(ROOT/'results/orbit-domain-2026-11-01/large-core32/report.json')['rows']
    for r in quality:
        old=next(a for a in previous if a['name']==r['name'])
        assert old['instance_sha256']==r['instance_sha256']
        assert r['ideal_arithmetic_check']['status']=='passed'
        s=r['statistics'];a=old['statistics']
        lines.append(f"| {r['name']} / {r['nodes']:,} | {old['common_cost']:,.0f} | {r['common_cost']:,.0f} | {a['local_calls']} / {a['accepted_improvements']} | {s['local_calls']} / {s['accepted_improvements']} | {s['last_improvement_step']} | {r['process_seconds']:.2f} / {r['local_seconds']:.2f} / {r['verification_seconds']:.2f} |")
    lines+=['',
        '## 수정 후 실제 local 크기·검증 작업량','',
        '크기는 최소 / 평균 / 최대다. Local nodes는 core+fixed halo+proxy이며 factor는 ILP 선형 제약 행이다. Incremental 방문 노드는 후보가 실제로 바꾼 상태를 검사한 수이며, no-op 후보에서는 0일 수 있다.','',
        '| 사례 | Local nodes | Factor rows | 실제 native 방문 nodes | 최적 확인 / 전체 호출 | 종료 |',
        '|---|---|---|---|---|---|']
    for r in quality:
        s=r['statistics']
        lines.append(f"| {r['name']} | {dist(s['sizes']['reduced_nodes'])} | {dist(s['sizes']['model_constraints'])} | {dist(s['incremental_work']['evaluated_nodes'])} | {s['certified_local_calls']} / {s['local_calls']} | {s['termination']} |")
    lines+=['',
        '시간 제한 종료는 수렴이 아니다. 각 실행의 confirmed_no_improvement_step, seed/초기화, 모든 호출의 core/use-edge/변수·factor 크기와 stage 시간도 원본 report에 있다.','',
        '## 수정 후 시간 구성','',
        '아래는 loop 중 완료 호출의 stage 합계다. 행렬 배열화·Python bookkeeping 등은 기타 loop 시간에 남으며, solver 시간만을 전체 local 시간이라고 부르지 않는다.','',
        '| 사례 | 선택 초 | 추출 초 | 모델 초 | ILP solve 초 | primal·native 검증 초 | commit/rollback 초 |',
        '|---|---:|---:|---:|---:|---:|---:|']
    for r in quality:
        s=r['statistics']['timing_totals_seconds']
        values=[s.get(k,0) for k in ['selection_seconds','reduction_seconds','model_seconds','solver_seconds','validation_seconds','commit_seconds']]
        lines.append('| '+r['name']+' | '+' | '.join(f'{v:.3f}' for v in values)+' |')
    lines+=['',
        '## 검증과 재현','',
        '- CTest 12/12 통과. Native C2 state의 1,000개 무작위 transaction, invalid rollback, 반복 operand, 위상 순서와 다른 ID, 고정 reset의 입력 제약·동일 출력 전파 중단을 검사했다.',
        '- AddressSanitizer + UndefinedBehaviorSanitizer 빌드에서도 native resident state의 3,210 checks 통과. Deadline·progress replay·process 계측 harness 4 tests도 통과했다.',
        '- Resident 결과를 full conditional ILP·stateless local ILP·native B&B와 대조했다. Hot call에서 전체 graph/schedule 전송·평가·복사가 발생하면 실패하도록 하는 검사, 잘못된 primal 응답 rollback, 큰 fan-out에서의 조기 중단, CLI 전후 동일 prefix 검사도 포함한다.',
        '- 60초 실행은 각각 최종 전체 audit 외에 완성 IR의 foreign state checker와 두 finite-field의 ideal arithmetic spot check를 통과했다. CKKS 실제 암호화 실행·수치 정확도 결과는 아니다.',
        '- 명령·hash·원본 결과: `results/c2-resident-2026-11-01/`. 실행: `python3 tools/benchmark_c2_resident.py`; 요약: `python3 tools/summarize_c2_resident.py`.',
        '- K-path 계획: `docs/PATH_NEIGHBORHOOD_DESIGN_2026_11_01.md`. 고정 경로 길이를 기본 정의에 넣지 않으며, 긴 경로 전체의 최적화를 보존하는 압축과 공동 최적화를 후속으로 검토한다.']
    path=ROOT/'docs/C2_RESIDENT_LOCAL_2026_11_01.md';path.write_text('\n'.join(lines)+'\n')
    (BASE/'summary.json').write_text(json.dumps({'prefix':prefix,'quality60':quality},indent=2)+'\n')
    print(path)


if __name__=='__main__':main()
