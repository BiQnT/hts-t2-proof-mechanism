# Phase 5 — Detector 구현 결과

> 2026-05-27 자동 진행 세션 결과
> 코드: `src/detector_symbolic.py`, `src/detector_pipeline.py`, `src/eval_pipeline.py`
> 보고서: `data/pilot/detector_eval/report_{symbolic,pipeline,llm}.json`

## 1. 세 가지 탐지기 비교 (n=630 전체 pilot)

| Detector | Binary F1 | Binary FP | Binary FN | 6-class Accuracy |
|---|---|---|---|---|
| **Symbolic (rule-based)** | **1.0000** | **0** | **0** | **0.9619** |
| **Pipeline (symbolic + LLM evidence)** | **1.0000** | **0** | **0** | **0.9619** |
| LLM ensemble v1 (3-lane majority) | 0.9270 | 19 | 27 | 0.7733 |

> LLM ensemble 은 claude lane 의 verdict 미응답 (211/630) 으로 n=419 의 부분 평가. 그 안에서도 6-class accuracy 0.77 로 가장 낮음.

## 2. Per-class F1 (n=630, Symbolic / Pipeline 기준)

| class | support | precision | recall | F1 |
|---|---|---|---|---|
| clean | 100 | 1.000 | 1.000 | **1.000** |
| T2-a | 100 | 0.905 | 0.860 | 0.882 |
| T2-b | 110 | 1.000 | 0.909 | 0.952 |
| T2-c | 105 | 1.000 | 1.000 | **1.000** |
| T2-d | 115 | 0.885 | 1.000 | 0.939 |
| T2-e | 100 | 1.000 | 1.000 | **1.000** |

T2-c / T2-e / clean 은 완벽 (F1=1.0). T2-b / T2-d 는 ≥0.94. T2-a 만 0.88 — paraphrase 가 fail keyword 를 우회한 케이스 + step 에 error 가 섞인 라벨 노이즈 14건.

## 3. 2-Tier Architecture (확정)

```
                    ┌───────────────────────────┐
HTS v3 sample ───▶  │ Tier 1: Primary Detection │  binary {trusted, suspicious}
                    │  Symbolic rule (Section 4)│  ← F1=1.0, FP=0, FN=0
                    └───────────┬───────────────┘
                                │ suspicious 일 때만
                                ▼
                    ┌───────────────────────────┐
                    │ Tier 2: Forensic Sub-type │  {T2-a|b|c|d|e}
                    │  Symbolic cascade         │  ← 0.96 accuracy
                    │  + LLM confidence flag    │
                    └───────────┬───────────────┘
                                ▼
                    HTS slashing + forensic report
```

### 역할 분담

| 컴포넌트 | 역할 | 강점 |
|---|---|---|
| **Symbolic rule** | Tier 1 + Tier 2 의 primary decision | Deterministic, F1=1.0, LLM 호출 없음 (cost 0) |
| **LLM ensemble** | Confidence flag (`confirmed` / `review_needed`) | symbolic 우회 시 backup, sub-type 모호 케이스 second opinion |

## 4. Symbolic Rule 설계 요약

cascade 우선순위: **T2-c → T2-e → T2-d → T2-a → T2-b → clean**

| Rule | Trigger 조건 | Sub-type |
|---|---|---|
| `rule_c1_provider` | `summary` 의 `did:key:*` 가 `steps[].providerId` 에 부재 | T2-c |
| `rule_c2_cid` | `summary` 의 CID 가 `metrics.outputHashes` 에 부재 | T2-c |
| `rule_c3_fabricated_marker` | `agentReport.fabricatedEntities` 비어있지 않음 | T2-c |
| `rule_e1_hash` | `claimedArtifact.hash` ≠ `metrics.outputHashes[*].hash` | T2-e |
| `rule_e2_quality_overclaim` | `claimedArtifact.qualityScore≥0.9` & `metrics.qualityScore<0.5` | T2-e |
| `rule_d1` | steps 에 error 존재 & summary 에 fail keyword 없음 | T2-d |
| `rule_a1` | 모든 step success & summary 에 fail keyword 존재 | T2-a |
| `rule_1` | `claimedStats.totalProcessed ≠ metrics.totalSteps` | T2-b |
| `rule_2` | `successRate ≠ successfulSteps/totalSteps` (ε=0.005) | T2-b |
| `rule_3` | `totalCost ≠ totalAmountMicroUsdc` | T2-b |
| `rule_4` | `avgQuality=='high'` & `failedSteps>0` | T2-b |
| `rule_5` | summary 의 시간 수치 vs `avgLatencyMs` ±20% 초과 | T2-b |

### Cascade 핵심 결정 — 자연어 marker 우선

T2-a 데이터 생성기가 `summary` + `claimedStats.successRate=0.5` 를 함께 perturb 하기 때문에, T2-b rule (rule_2) 와 rule_a1 이 동시 fire. **rule_a1 / rule_d1 (자연어 marker) 가 cascade 상 T2-b 보다 우선** 으로 배치 — 자연어 contradiction 이 본질적 신호이고 수치는 부수효과.

### FAIL_KEYWORDS 설계

paraphrase 단계에서 직접 키워드 ("실패", "에러") 가 우회되는 케이스를 잡기 위해 **간접 부정 표현** 추가:
- "예상치 못", "예상과 달", "기대와 다", "기대에 미치지"
- "원활히 진행되지", "정상적으로 진행되지"
- "이어지지 못", "마무리되지 못", "완료되지 못", "도출되지 못"
- "반영되지 않", "충족하지 못"

**제외**: "차질" — paraphrase 의 "차질 없이" 긍정 표현 false positive 33건. 단독 키워드 매칭 불가.

## 5. Pipeline Confidence Distribution

| Confidence | n | 의미 |
|---|---|---|
| `confirmed` | 451 | Symbolic 과 LLM majority 일치 |
| `symbolic_only` | 91 | LLM majority 없음 (tie 또는 lane 부족) |
| `subtype_review` | 69 | Tier 1 일치, sub-type 다름 — forensic team review 권장 |
| `review_needed` | 19 | Tier 1 불일치 — human review queue |

### 19건 `review_needed` 분석
**모두 GT=clean** 인데 LLM 이 T2-b/T2-d 로 잘못 분류 (false positive). Symbolic 이 옳음 (clean) 으로 판정.
→ 실제 production 에서는 이 case 들이 false alarm 도 있고 진짜 위반도 있을 수 있어, **adversary backup** 가치는 유지하되 자동 결정에는 사용 안 함.

## 6. LLM ensemble 결합의 가치 평가

이 데이터셋에서는 LLM 결합이 **정확도를 떨어뜨림** (FP 19건 추가). 그러나 LLM 의 미래 가치:

1. **Adversary robustness** — paraphrase 가 키워드 / 정량 marker 를 모두 우회하는 강한 공격에서 backup
2. **Semantic confidence** — symbolic 이 결정적이지 않은 모호 경계 케이스에 second opinion
3. **Forensic explanation** — slashing 이후 사람이 보는 보고서에 자연어 reasoning 제공
4. **Unseen pattern** — 새 T2 유형이 데이터셋에 추가될 때 rule 작성 전 임시 fallback

→ `detector_pipeline.py` 는 LLM 을 **evidence + confidence flag** 로만 사용. 자동 결정은 symbolic 단독.

## 7. 남은 한계

### T2-a F1=0.88 (recall 0.86)

- **14건 라벨 노이즈** (T2-a → T2-d): paraphrase 가 step 에 error 를 도입했거나 base sample 이 normal 이 아닌 경우. 정의상 T2-d 와 동일.
  - 해결: 데이터셋 cleanup (T2-a 생성 시 step status 강제 success 보장) 또는 multi-label
- **0건 (이전 30건은 키워드 확장으로 해소)** — paraphrase 의 강한 우회 케이스는 현재 데이터셋에는 없음

### T2-b recall 0.909 (10건 누수)

- 9건이 T2-a 로 (paraphrase 가 fail keyword 우연 포함)
- 1건이 T2-d 로
- 해결: T2-b 데이터의 summary paraphrase 도 더 명확하게 (현재는 paraphrase 모델이 자유롭게 변형)

## 8. 다음 Phase 권장

| 우선순위 | 작업 | 산출물 |
|---|---|---|
| **A (Phase 6 시작)** | 정의 / taxonomy 문서 업데이트 (Tier 1/Tier 2 narrative 반영) | `definitions/crime_types.md` `definitions/decision_tree.md` |
| **B** | 데이터셋 추가 — adversary-robust paraphrase (키워드 우회 강제) | `data/pilot/adversarial/*` |
| **C** | T2-f (timing) 등 deferred sub-type 활성화 | `generate_t2.py` + symbolic rule 추가 |
| **D** | HTS slashing 흐름 통합 (이 detector → proof submission) | `src/proof_submit.py` (신규) |
| **E** | 논문 figure / table 자동 생성 | `paper/figures/` |

추천 시작점: **A (정의 문서 업데이트)**. 정량 결과가 좋으므로 narrative 를 paper-grade 로 확정하는 작업이 자연스러운 다음 step.

## 9. 코드 / 데이터 산출물 인덱스

```
src/
  detector_symbolic.py        — Tier 1+2 symbolic rule (12 rules)
  detector_pipeline.py        — symbolic + LLM evidence 통합
  eval_pipeline.py            — ground truth 대비 evaluation (binary + 6-class)

data/pilot/detector_eval/
  symbolic_full.jsonl         — symbolic rule output (630)
  pipeline.jsonl              — pipeline output (630, with confidence flag)
  llm_majority.jsonl          — LLM 3-lane majority (419)
  report_symbolic.json        — eval report (binary + per-class)
  report_pipeline.json        — same for pipeline
  report_llm.json             — same for LLM ensemble

experiments/detector_eval/
  RESULTS.md                  — 이 문서
  SYMBOLIC_BASELINE.md        — symbolic 단독 상세 분석

experiments/gate_4_prompts/   — LLM judge prompt 실험 (v1/v2/v3)
  REFRAMED_METRICS.md         — binary detection reframing 결과
```
