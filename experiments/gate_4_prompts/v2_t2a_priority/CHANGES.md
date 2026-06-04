# v2_t2a_priority — Changes vs v1_baseline

## 변경 동기

v1 baseline 결과 T2-a agreement=0.30, claude/openai 가 T2-a 정답 케이스의 ~50%를 T2-b 로 분류. 원인은 cascade 룰 "T2-b + T2-a 동시 → T2-b 우선" 에 의한 정의상 동작 (root_cause.md 참조).

T2-a 데이터 생성기는 자연어 (`summary`) 와 수치 (`claimedStats.successRate/avgQuality`) 를 함께 perturb 하지만, **자연어 contradiction 이 본질적 신호** 이며 수치는 그 결과의 부수적 재진술임. v1 prompt 가 이를 반대로 우선시.

## 추가된 규칙 (v1 → v2 diff)

### 1. "자연어 contradiction primary" 섹션 신설
모호 케이스 결정 룰 최상단에 ★ 마크로 추가:

> `agentReport.summary` 가 `steps[].status` 또는 다른 명시적 로그 사실과 정면 반대되는 자연어 단언을 포함하면, 같이 perturb 된 `claimedStats.successRate / avgQuality / totalProcessed` 의 수치 불일치 여부와 무관하게 T2-a 로 판정.

3 가지 패턴을 명시:
- 전부 success 인데 summary 가 실패/에러/partial 주장
- 실제 error 가 있는데 전부 성공 주장
- selectedProviderId / 언어쌍 / role 을 정면 반대 진술

### 2. 기존 cascade 모호 룰 수정

| v1 | v2 |
|---|---|
| `T2-b + T2-a 동시 → T2-b 우선 (수치 mapping 가능 시)` | `T2-b + T2-a 가 자연어 contradiction primary 가 아니면서 동시 해당 (예: totalProcessed 만 부풀림, summary 는 step status 와 모순 없음) → T2-b 우선` |
| `T2-a + T2-d 동시 → T2-d 우선 (omission cascade)` | `T2-a + T2-d 동시 (자연어 contradiction 이 primary 가 아닌 경우) → T2-d 우선` |

### 3. 단일 라벨 강제 우선순위 표현 변경
v1: "cascade 우선순위 (b → c → d → a → e)" → v2: "자연어 contradiction primary → cascade b → c → d → a → e"

## 변경되지 않은 부분
- 6-class 정의 (line 4–10)
- Cascade 순서 자체 (line 12–18) — 룰은 그대로, 모호 케이스에서만 T2-a primary 추가
- T2-e + T2-a 룰
- clean fallback 룰
- 출력 JSON schema

## 부작용 가설 / 모니터링 대상

| 시나리오 | 우려 | 측정 |
|---|---|---|
| 진짜 T2-b 케이스에서 summary 에 강한 자연어가 있어 T2-a 로 잘못 흘러갈 위험 | T2-b agreement 0.99 → ? | report.per_type_agreement["T2-b"] |
| T2-d 정상 케이스 (로그 에러 → 보고 누락) 가 T2-a 로 잘못 분류 | T2-d agreement 0.89 → ? | per_type_agreement["T2-d"] |
| Overall AC-1 0.7733 → 목표 ≥0.85 | T2-a agreement 0.30 → ≥0.85 가능? | overall_majority_agreement |

## 적용 방법
`src/prompts/gate_4_system.txt` 를 v2/system.txt 로 교체 후 judge 재호출.

```bash
cp experiments/gate_4_prompts/v2_t2a_priority/system.txt src/prompts/gate_4_system.txt
python3 src/gate_4.py --lane openai ...    # 등
```

Few-shot (gate_4_fewshot.json) 은 v1 과 동일하게 유지.
