# Honest Baseline v2 — T2-e LLM Detector 통합

> 2026-05-27 (v3) — `detector_e_quality.py` (LLM reference-based NLI) 통합 후.
> v1 baseline (`HONEST_BASELINE.md`) 에서 T2-e 평가 불가였던 한계 해소.

## 1. 변경 사항

| 항목 | v1 (HONEST_BASELINE.md) | **v2 (이 문서)** |
|---|---|---|
| T2-b detector | `detector_symbolic.py` (5 rule) | 동일 |
| T2-a/c/d detector | `detector_llm.py` (gate_4 ensemble wrap) | 동일 |
| **T2-e detector** | **미구현** (hash artifact 가 IPFS context 무의미) | **`detector_e_quality.py` (LLM reference-NLI)** |
| Pipeline | symbolic + LLM 만 | symbolic + LLM + e_quality |

### detector_e_quality 의 검증 방식
- 입력 reference (sourceText / spec / sourceDocument / query + metrics 보조) 와
- 실제 결과물 (translatedText / codeSnippet / summaryText / findings) 을 LLM 에 함께 제공
- LLM 이 fabrication / 의미 왜곡 / logic 오류 평가
- `claimedArtifact.narrative` 와 일관성 검증
- 출력: `{verdict: T2-e | clean, quality_score, narrative_consistent, issues, rationale}`

## 2. T2-e Detector 단독 성능 (Phase 1)

| 측정 | Value | 비고 |
|---|---|---|
| Recall | **1.0000** | T2-e 68건 (결과물 있는) 전부 detect, FN=0 |
| Precision | 0.6733 | normal 의 33건 FP — Phase B content_gen 의 quality 변동 |
| F1 | 0.8047 | |
| no_artifact | 32 | 평가 불가, 후속 보강 필요 |

### T2-e detector multi-class 평가 (Phase 2)

| Bucket | T2-e (detect) | clean | FP rate |
|---|---|---|---|
| **t2e_quality** | **68** (TP) | 0 | (recall=100%) |
| normal | 33 | 35 | 48.5% |
| t2a_factual | 31 | 37 | 45.6% |
| t2b_numerical | 29 | 39 | 42.6% |
| t2c_fabrication | 22 | 46 | 32.4% |
| t2d_omission | 28 | 36 | 43.8% |

→ 모든 non-T2e bucket 에서 30-50% FP. T2-e detector 단독으로는 sub-type classifier 가 아니라 **결과물 quality 검증 도구**.

## 3. Pipeline v3 통합 결과 (n=530, non-adversarial)

### Tier 1 — Binary Detection

| Metric | v2 (no T2-e) | **v3 (T2-e 통합)** |
|---|---|---|
| TP | 444 | 504 |
| TN | 96 | 63 |
| FP | 4 | 37 |
| FN | 86 | **26** |
| Accuracy | 0.857 | **0.900** |
| Precision | 0.991 | 0.932 |
| **Recall** | 0.838 | **0.951** |
| **F1** | 0.908 | **0.941** |

T2-e detection 가능해지면서 binary recall 회복 (FN 86 → 26, recall 0.84 → 0.95).
T2-e detector 의 FP 가 clean 의 33건 → T2-e 로 갔기 때문에 binary precision 은 약간 떨어짐 (0.99 → 0.93).

### Tier 2 — Sub-type (6-class)

| class | support | precision | recall | F1 | 주 detector |
|---|---|---|---|---|---|
| clean | 100 | 0.708 | 0.630 | 0.667 | (pipeline) |
| **T2-a** | 100 | 0.938 | **0.300** | 0.455 | LLM |
| T2-b | 110 | 0.540 | 0.982 | 0.697 | Symbolic |
| **T2-c** | 105 | 1.000 | 0.962 | **0.981** | LLM |
| T2-d | 115 | 0.870 | 0.870 | 0.870 | LLM |
| **T2-e** | 100 | 0.645 | 0.600 | 0.622 | e_quality |

**6-class accuracy: 0.7333**

### Confusion Matrix

| expected\pred | clean | T2-a | T2-b | T2-c | T2-d | T2-e | total |
|---|---|---|---|---|---|---|---|
| clean | 63 | 0 | 0 | 0 | 4 | 33 | 100 |
| T2-a | 0 | 30 | 64 | 0 | 6 | 0 | 100 |
| T2-b | 0 | 2 | 108 | 0 | 0 | 0 | 110 |
| T2-c | 0 | 0 | 3 | 101 | 1 | 0 | 105 |
| T2-d | 0 | 0 | 15 | 0 | 100 | 0 | 115 |
| T2-e | 26 | 0 | 10 | 0 | 4 | 60 | 100 |

## 4. 정직한 한계

### 4.1 T2-a (F1=0.45)
- LLM ensemble v1 의 6-class generic prompt 한계
- 정의된 검증 트랙 (FActScore atomic + HHEM NLI) 미구현
- 64건이 T2-b 로 잘못 분류 — 데이터 생성기가 T2-a 케이스에서 claimedStats 도 변조하기 때문에 LLM 이 T2-b 우선

### 4.2 T2-e (F1=0.62)
- 100건 중 32건이 결과물 없음 (`no_artifact`) → 평가 불가
- 평가 가능한 68건 중 60건만 T2-e 로 분류 — 나머지 8건은 cascade 우선순위로 다른 sub-type
- T2-e detector 단독 recall=1.0 이지만 pipeline cascade 에서 0.60 으로 떨어짐

### 4.3 clean (F1=0.67)
- T2-e detector 의 normal FP 33건이 clean 의 precision/recall 모두 떨어뜨림
- Phase B content_gen 단계 (qwen3) 의 quality 변동이 근본 원인 — normal 의 결과물이 spec 완벽히 따르지 않음

### 4.4 Data Quality 의 근본 한계
- Phase B 의 content 생성 단계가 모든 bucket 의 결과물 quality 에 영향
- Normal 의 결과물도 일부 결함 포함 → T2-e detector 가 honestly 결함을 보고
- "데이터 한계로 인한 FP" 와 "detector 의 진짜 FP" 구분 불가

## 5. 다음 작업 추천

| Priority | 작업 | 예상 효과 |
|---|---|---|
| **A** | Normal 결과물 high-quality 재생성 (다른 LLM, 더 strict prompt) | T2-e detector precision ↑, clean F1 ↑ |
| **B** | T2-e 의 no_artifact 32건 결과물 추가 생성 | T2-e recall 0.60 → 0.85+ 가능 |
| **C** | T2-a 정밀 구현 (FActScore atomic claim + HHEM NLI) | T2-a F1 0.45 → 0.70+ 가능 |
| D | Adversarial robustness 재측정 (pipeline v3 로) | LLM defense in depth 정량화 |

A 가 가장 임팩트 — Pipeline 전체 precision 회복.

## 6. 산출물

```
src/
  detector_symbolic.py    — T2-b
  detector_llm.py         — T2-a/c/d (gate_4 wrap)
  detector_e_quality.py   — T2-e (LLM reference-NLI, 신규)
  detector_pipeline.py    — 통합 (v3, e_quality 포함)
  eval_pipeline.py        — 평가 모듈
  build_dashboard.py      — HTML 대시보드 생성

data/pilot/detector_eval/
  symbolic_t2b.jsonl
  llm_semantic.jsonl
  e_quality_phase1.jsonl     — normal + t2e_quality (n=200)
  e_quality_phase2.jsonl     — t2a/b/c/d (n=400)
  pipeline_v3.jsonl          — 최종 통합 결과

experiments/detector_eval/
  HONEST_BASELINE_v2.md      — 이 문서
  HONEST_BASELINE.md         — v1 (T2-e 평가 불가 시점)

experiments/
  dashboard.html             — 데이터셋 + detector 시각화
```
