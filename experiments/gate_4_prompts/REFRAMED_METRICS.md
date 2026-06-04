# Gate 4 Reframed Metrics — Binary Detection + Sub-type Forensic

> 2026-05-27 — 사용자 통찰 ("clean 이 아닌 걸 잡는 게 핵심") 에 따른 metric reframe.
> v1 baseline 으로 binary detection 목표가 이미 달성됨. v2/v3 prompt 실험은 sub-type forensic 단계의 잠재적 개선안으로 보존.

## 1. Reframing 핵심

기존 6-class strict agreement (AC-1 ≥0.85) 는 sub-type 까지 정확해야 통과 — 너무 strict.

HTS proof mechanism 의 1차 목표는 **"이 보고서를 신뢰할 수 있는가? (clean) vs 슬래싱이 필요한가? (T2-*)"** 의 binary 판단. Sub-type 은 forensic 정보 (어떤 종류 위반인지) 로 2차 단계.

## 2. v1 Baseline 측정 결과 (n=419, 3-lane majority)

### 2.1 Primary Detection (binary: clean vs T2-*)

| Metric | Value |
|---|---|
| TP / TN / FP / FN | 319 / 78 / 22 / **0** |
| Accuracy | **0.9475** |
| Precision | 0.9355 |
| Recall | **1.0000** |
| F1 | **0.9667** |
| FN rate | **0.0000** |

**FN=0** — T2-* 위반을 clean 으로 분류한 케이스가 단 1건도 없음.

### 2.2 Per-lane Binary

| Lane | Accuracy | Recall | FP |
|---|---|---|---|
| claude | 0.9809 | 1.0000 | 8 |
| openai | 0.8520 | 1.0000 | 62 |
| qwen3 | 0.9499 | 1.0000 | 21 |

각 lane 단독 recall=1.0. ensemble 없이도 binary 탐지 robust. openai 는 FP 가 많지만 (over-detection) recall 은 완벽.

### 2.3 Sub-type Forensic (T2-* 안의 분류)

| | Value |
|---|---|
| Conditional accuracy (when both expected/majority are T2-*) | 0.8425 |
| Strict 6-class agreement (전체) | 0.7733 |

Sub-type 의 0.30 짜리 T2-a 누수 (→ T2-b/T2-d) 는 binary 관점에서 cost 없음 — 위반이라는 판정은 동일.

## 3. 2-Tier Proof Mechanism Narrative

논문 / 시스템 설계 reframe:

### Tier 1 — Detection (Primary, binary)
- 입력: agentReport + steps (HTS v3 sample)
- 출력: `{trusted | suspicious}` binary
- 메커니즘: LLM judge ensemble, 3-lane (claude + openai + qwen3) majority
- AC-1 metric: Binary F1 ≥ 0.95, Recall ≥ 0.99
- 측정 결과 (v1): F1=0.97, Recall=1.0 ✅
- 슬래싱 트리거: `suspicious` 일 때

### Tier 2 — Forensic (Secondary, sub-type)
- 입력: Tier 1 에서 `suspicious` 로 판정된 보고서
- 출력: `T2-a | T2-b | T2-c | T2-d | T2-e` sub-type
- 메커니즘: LLM judge ensemble + deterministic 보조 (수치 비교, hash 검증, entity 존재성)
- AC-2 metric: Conditional sub-type accuracy
- 측정 결과 (v1): 0.84, T2-a 가 약점 (cascade rule 의 부산물 — root_cause.md 참조)
- 운영: forensic report 로서 사용자에게 표시, 슬래싱 결정에는 영향 없음

## 4. T2-a sub-type 누수의 위치

- Tier 1 에는 영향 없음 (T2-a → T2-b 오분류여도 둘 다 `suspicious`)
- Tier 2 에서만 정밀화 필요
- 정밀화 방향:
  - **Deterministic 보조** — `steps[].status` vs `summary` 의 자연어 keyword scan (regex 또는 fine-tuned classifier) 으로 T2-a 우선 판별
  - **v2/v3 prompt 의 cascade 룰 변경** — over-correction 위험은 있지만 forensic 단계의 confidence score 와 결합하면 활용 가능
  - **T2-a / T2-d 통합** — 두 라벨이 본질적으로 "자연어 적극적 거짓 단언" 이라 데이터 정의 자체를 수정 (5-class)

## 5. v2/v3 Prompt 실험 결과 (backlog)

| Prompt | T2-a acc | T2-b acc | T2-d acc | 비고 |
|---|---|---|---|---|
| v1 | 0.58 | 0.86 | 0.84 | baseline, sub-type 측정 |
| v2 | 1.00 | 0.51 | 0.20 | over-correction |
| v3 | 1.00 | 0.72 | 0.70 | 부분 회복, 데이터 정의 모호성 노출 |

v2/v3 는 Tier 2 forensic stage 의 prompt 후보로 보존. T2-a 우선 mode 가 필요한 케이스 (예: factual error 가 비즈니스적으로 더 중요한 도메인) 에 선택적 활용 가능.

## 6. 결정 사항

- ✅ AC-1 metric 을 binary detection F1/Recall 로 정의
- ✅ v1 prompt 를 production prompt 로 확정 (src/prompts/gate_4_system.txt)
- ✅ v2/v3 는 experiments/ 에 보존, 향후 forensic stage 후보
- 🔜 Tier 2 forensic 정밀화는 다음 phase (deterministic 보조 + LLM 결합)
