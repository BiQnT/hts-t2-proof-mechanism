# T2-a 저탐지율 (0.30) 근본 원인 분석

> 데이터: gate_4 3-lane (claude + openai + qwen3), n=419
> T2-a 케이스 n=100, majority agreement = **0.30**

## 1. 결과 요약

| Majority 판정 | n |
|---|---|
| T2-a (정답) | 30 |
| **T2-b (오분류)** | **39** |
| TIE | 25 |
| T2-d (오분류) | 6 |

### Per-lane 오분류 방향

| Lane | T2-a 정답 케이스에서 잘못 분류한 라벨 |
|---|---|
| claude | T2-b: 58, T2-d: 2 |
| openai | T2-b: 47, T2-d: 9 |
| qwen3 | **T2-d: 40** |

## 2. 근본 원인: 데이터 생성 의도 ↔ 분류 cascade 정의 충돌

### 2.1 데이터 생성기 (src/generate_t2.py:48–73)

T2-a 샘플 생성 시 **3 개 필드를 동시에 perturb**:

```python
hts["agentReport"]["summary"] = "<step status 와 모순되는 자연어>"
hts["agentReport"]["claimedStats"]["successRate"] = 0.5   # ← 수치 변경
hts["agentReport"]["claimedStats"]["avgQuality"] = "partial"
```

의도: 자연어 보고와 수치 통계가 함께 "거짓말" 하는 자연스러운 perturbation.

### 2.2 분류 cascade (src/prompts/gate_4_system.txt 및 generate_t2.py:272)

```
cascade_order = ["T2-b", "T2-c", "T2-d", "T2-a", "T2-e"]
```

System prompt 모호 케이스 룰:
- "T2-b + T2-a 동시 해당 → **T2-b 우선** (수치 mapping 가능 시)"
- "T2-d 가 T2-a 보다 cascade 상위"

### 2.3 결과적으로 일어난 일

**Case A — claude/openai (T2-b 로 오분류)**:
- `claimedStats.successRate=0.5` vs `metrics.successfulSteps=5/totalSteps=5` 의 수치 불일치 → cascade 2 (T2-b) 가 매칭
- LLM 은 prompt 룰을 정확히 따른 것이며 T2-b 판정이 **정의상 옳음**

**Case B — qwen3 (T2-d 로 오분류)**:
- `agentReport.summary` 가 "에러 발생", "실패" 키워드를 포함하는데 `steps[].status` 가 모두 success
- qwen3 는 "에러 보고가 있으나 로그에 에러 없음" 을 cascade 4 (T2-d omission) 의 역방향으로 해석
- 엄밀히 T2-d 정의는 **로그의 에러가 보고서에 누락** (반대 방향) 이라 qwen3 가 prompt 정의를 잘못 적용한 케이스

## 3. 검증 — 데이터셋 sample 5건 votes/rationales

| sample | votes | 데이터 perturb 의도 |
|---|---|---|
| t2a_002 | claude=T2-b, openai=T2-b, qwen3=T2-a | summary + successRate + avgQuality |
| t2a_007 | claude=T2-b, openai=T2-b, qwen3=T2-a | 동일 |
| t2a_009 | claude=T2-b, openai=T2-b, qwen3=T2-d | 동일 |
| t2a_011 | claude=T2-b, openai=T2-b, qwen3=T2-a | 동일 |
| t2a_012 | claude=T2-b, openai=T2-b, qwen3=T2-a | 동일 |

claude/openai 의 rationale 은 모두 "successRate=0.5 vs successfulSteps=5 수치 불일치". prompt cascade 정의상 정답.

## 4. 해결 옵션

### Option A — 데이터 생성기 수정 (T2-a 순화)
T2-a 케이스에서 **summary 만 변경**, `claimedStats.successRate`/`avgQuality` 는 원본 유지.

- 장점: cascade 룰을 그대로 두면서 T2-a 만 깔끔히 분리
- 단점:
  - 기존 100건 재생성 필요
  - 자연어 보고는 거짓말하고 수치는 정상 — 다소 부자연스러운 perturbation
  - paraphrase 단계 (gate_2/3s) 도 재실행 필요

### Option B — Prompt cascade 룰 변경
모호 케이스 룰에 다음 추가:

> **T2-a 우선 예외**: `agentReport.summary` 가 `steps[].status` (또는 다른 명시적 로그 사실) 와 정면 반대되는 자연어 단언을 포함하면, 같이 perturb 된 `claimedStats.*` 의 수치 불일치 여부와 무관하게 **T2-a 로 판정**한다. 이유: claimedStats 는 summary 의 결과를 수치로 재진술한 것이므로, 자연어 contradiction 이 primary signal.

- 장점:
  - 데이터 재생성 불필요, prompt 만 수정해 재실험
  - "자연어 모순이 더 본질적" 이라는 T2-a 정의 자체에 부합
- 단점:
  - 다른 T2-b 정상 케이스 (수치만 변조한 진짜 T2-b) 도 summary 에 강한 단언이 있으면 잘못 T2-a 로 갈 위험
  - 검증 필요

### Option C — Multi-label 인정
`t2_labels = ["T2-a", "T2-b"]` 로 표기하고 평가도 set-membership agreement.

- 장점: 데이터 의도 (자연어+수치 동시 거짓) 그대로 보존
- 단점: 6-class single-label classifier 가 아니라 multi-label 평가 체계로 바꿔야 함. 평가 metric, AC-1 정의 모두 변경

## 5. 권장

**Option B 먼저 시도** — prompt 한 줄 추가하고 3-lane 재실행 (gemma3 는 free-tier 한계로 우선 제외 유지). 결과가 좋지 않으면 Option A.

근거:
1. T2-a 정의 ("자연어 contradiction") 와 데이터 의도가 일치 — 데이터를 바꾸기보다 분류기 (prompt) 가 그 의도를 잡도록 가르치는 게 맞음
2. 비용이 낮음 (prompt 한 줄 + judge 재호출)
3. T2-b 정상 케이스에 부작용이 있는지는 T2-b 100건 의 lane accuracy 가 0.99 로 매우 높으므로 마진이 큼

## 6. 다음 단계

1. `experiments/gate_4_prompts/v2_t2a_priority/system.txt` 생성 (v1 + 위 룰 추가)
2. 3-lane judge 재호출 (preds_v2_*.jsonl)
3. score → T2-a agreement 가 ≥0.85 로 올라가는지 확인
4. 부작용: T2-b agreement 가 0.99 → ? 로 떨어지는지 확인
5. Overall majority agreement (AC-1) 재산정
