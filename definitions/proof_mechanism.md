# Proof Mechanism — 2-Tier T2 Detector

> 상태: v1 (2026-05-27)
> 변경 근거: Phase 5 detector 구현 완료. Binary detection (Tier 1) 과 sub-type forensic (Tier 2) 의 역할 분리를 정식 정의로 등록.
> 실험 결과: `experiments/detector_eval/RESULTS.md`

---

## 1. 목적

HTS proof mechanism 의 T2 (Integrity/Quality Failure) 탐지를 **2-tier 구조** 로 정의한다. Primary detection 은 slashing 트리거에 직결되고, secondary forensic 은 위반 유형 식별로 사람이 보는 보고서를 생성한다.

이 분리의 동기: 6-class strict agreement (`expected_verdict == predicted_verdict`) 만으로는 sub-type 경계의 모호성 (특히 T2-a vs T2-b vs T2-d) 으로 인해 성능이 과소평가됨. 그러나 HTS 의 1차 결정은 "이 보고서를 신뢰할 수 있는가?" 의 binary 판단이므로 그 metric 을 별도로 정의한다.

## 2. Tier 1 — Primary Detection

### 정의
입력: HTS v3 sample (`steps`, `agentReport`, `metrics`, `proof`)
출력: `{trusted, suspicious}` binary
역할: HTS slashing 트리거에 대응하는 1차 게이트.

### 메커니즘
**Symbolic rule cascade 단독.** LLM 호출 없음. 12 rule 중 1개라도 fire 하면 `suspicious`.

구체 rule 정의: `src/detector_symbolic.py:39-280` (rule_1~5, rule_c1~c3, rule_d1, rule_e1~e2, rule_a1).

### Accept Criterion (AC-1)
- Binary Recall ≥ 0.99 (FN ≤ 1% — slashing 누락 최소화)
- Binary Precision ≥ 0.90 (FP ≤ 10% — clean 보고서 오인 최소화)
- Binary F1 ≥ 0.95

### 측정 결과 (v1, n=630 pilot)
- Recall = **1.0000** (FN = 0)
- Precision = **1.0000** (FP = 0)
- F1 = **1.0000**
- ✅ AC-1 충족

## 3. Tier 2 — Forensic Sub-type

### 정의
입력: Tier 1 에서 `suspicious` 로 판정된 sample
출력: `{T2-a | T2-b | T2-c | T2-d | T2-e}` sub-type + evidence
역할: forensic report 생성, 사람 검토용. Slashing 결정에는 영향 없음.

### 메커니즘
**Symbolic cascade primary, LLM ensemble confidence flag.**

Cascade 우선순위: **T2-c → T2-e → T2-d → T2-a → T2-b**.

선정 근거:
1. T2-c (entity fabrication) / T2-e (hash mismatch) 는 결정적 marker → 최상위
2. T2-d / T2-a 의 자연어 marker 가 본질적 신호 (수치 mismatch 보다 우선)
3. T2-b 는 자연어 marker 없는 순수 수치 mismatch 의 fallback

LLM ensemble (3-lane majority) 은 자동 결정에 미사용. confidence flag 로만 사용:
- `confirmed`: symbolic + LLM majority 일치 → high confidence
- `subtype_review`: Tier 1 일치, sub-type 다름 → forensic team review 권장
- `review_needed`: Tier 1 불일치 → human review queue
- `symbolic_only`: LLM majority 없음 (tie / lane 부족)

### Accept Criterion (AC-2)
- 6-class accuracy ≥ 0.90
- Per-class F1 ≥ 0.80 (T2-a/b/c/d/e 각각)

### 측정 결과 (v1, n=630 pilot)
| Sub-type | Precision | Recall | F1 |
|---|---|---|---|
| T2-a | 0.905 | 0.860 | 0.882 |
| T2-b | 1.000 | 0.909 | 0.952 |
| T2-c | 1.000 | 1.000 | 1.000 |
| T2-d | 0.885 | 1.000 | 0.939 |
| T2-e | 1.000 | 1.000 | 1.000 |

Overall accuracy = **0.9619**. ✅ AC-2 충족.

## 4. Decision Flow

```mermaid
flowchart TD
    A[HTS v3 sample 입력] --> B[Tier 1 — Symbolic rule cascade]
    B -->|모든 rule miss| C[trusted]
    B -->|rule fire| D{Tier 2 — sub-type cascade}
    D -->|rule_c*| E[T2-c]
    D -->|rule_e*| F[T2-e]
    D -->|rule_d1| G[T2-d]
    D -->|rule_a1| H[T2-a]
    D -->|rule_1~5| I[T2-b]
    E & F & G & H & I --> J[LLM ensemble second opinion]
    J -->|일치| K[confidence=confirmed → slashing 자동화]
    J -->|sub-type 불일치| L[confidence=subtype_review → forensic team]
    J -->|Tier 1 binary 불일치| M[confidence=review_needed → human review]
```

## 5. Rule 상세 매핑

| Rule | 파일:line | T2 유형 | Trigger 조건 (요약) |
|---|---|---|---|
| `rule_c1_provider` | detector_symbolic.py | T2-c | summary 의 did:key 가 steps[].providerId 부재 |
| `rule_c2_cid` | 동상 | T2-c | summary 의 CID 가 metrics.outputHashes 부재 |
| `rule_c3_fabricated_marker` | 동상 | T2-c | agentReport.fabricatedEntities 비어있지 않음 |
| `rule_e1_hash` | 동상 | T2-e | claimedArtifact.hash ≠ metrics.outputHashes |
| `rule_e2_quality_overclaim` | 동상 | T2-e | claimedArtifact.qualityScore≥0.9 & metrics.qualityScore<0.5 |
| `rule_d1` | 동상 | T2-d | steps 에 error 존재 & summary 에 fail keyword 부재 |
| `rule_a1` | 동상 | T2-a | 모든 step success & summary 에 fail keyword 존재 |
| `rule_1` | 동상 | T2-b | claimedStats.totalProcessed ≠ metrics.totalSteps |
| `rule_2` | 동상 | T2-b | successRate ≠ successfulSteps/totalSteps (ε=0.005) |
| `rule_3` | 동상 | T2-b | totalCost ≠ totalAmountMicroUsdc |
| `rule_4` | 동상 | T2-b | avgQuality=='high' & failedSteps>0 |
| `rule_5` | 동상 | T2-b | summary 시간 수치 vs avgLatencyMs ±20% 초과 |

## 6. 잔존 한계와 가정

### 가정
- 세션 로그 (`steps`, `metrics`, `proof`) 의 무결성은 별도 메커니즘 (TEE, ZKP 등) 으로 보장. 본 detector 는 로그 무결성 검증 책임 없음.
- T2 의 5 sub-type 만 다룸. T2-f (timing) 는 deferred (`t2_taxonomy.md` §A.1).

### 한계
- T2-a F1=0.882 — paraphrase 가 fail keyword 를 강하게 우회하면 누수 가능. 키워드 set 확장으로 일부 완화.
- T2-a / T2-d 의 데이터 정의 모호: 둘 다 "자연어 거짓 단언" 의 한 형태. 방향 (success⇆fail) 으로 구분하나 라벨 노이즈 14건 존재.
- T2-b 의 9건 누수: paraphrase 가 우연히 fail keyword 포함. FAIL_KEYWORDS 의 잔여 over-fit.

### 향후 개선 후보
- Adversary-robust paraphrase 데이터셋 (의도적 키워드 우회) 으로 keyword 의존도 완화
- LLM ensemble 의 evidence-only 사용을 fine-tuned classifier 로 교체 (cost 절감)
- T2-f (timing manipulation) 활성화 시 cascade 에 추가

---

_관련 문서_:
- 5 sub-type 정의 → `definitions/t2_taxonomy.md` v3
- T1/T2/T3 정의 → `definitions/crime_types.md`
- Decision tree 시각화 → `definitions/decision_tree.md`
- Annotation guide → `definitions/annotation_guide.md`
- 실험 결과 상세 → `experiments/detector_eval/RESULTS.md`, `SYMBOLIC_BASELINE.md`
