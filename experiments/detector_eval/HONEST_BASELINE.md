# Honest Baseline — 책임 영역 분리 design 후 측정

> 2026-05-27 design correction 이후 재측정.
> 변경 근거: 사용자가 짚은 두 가지 문제 — (1) `t2_taxonomy.md` 의 검증 트랙 정의와 어긋난 surface-keyword 구현, (2) IPFS context 에서 hash 검증 무의미.

## 1. Design Correction 요약

### Before (Phase 5 v1)
- `detector_symbolic.py` 가 5종 T2 (a/b/c/d/e) 모두 다룸
- T2-a/d 는 keyword 매칭, T2-c 는 entity existence, T2-e 는 hash mismatch
- F1=1.0, 6-class 0.96 — 정의된 검증 트랙 부합 안 함, surface artifact

### After (Honest)
| Detector | 책임 영역 | 정의된 검증 트랙 |
|---|---|---|
| `detector_symbolic.py` | T2-b only | Symbolic compare (§2-2) |
| `detector_llm.py` | T2-a / T2-c / T2-d | NLI / Recall@K (§2-1, §2-3, §2-4) |
| **(미구현)** | T2-e | reference-based NLI (§2-5) — 데이터셋 보강 후 |

### T2-e 미구현 근거 (사용자 지적)
- 정의 §2-5 의 정량 트랙은 hash 비교지만, **IPFS hash 는 trustless 보장으로 production 에서 조작 불가** → hash mismatch 시나리오 자체가 비현실적
- 진짜 T2-e 는 **결과물 자체 (translatedText/codeSnippet 등) 와 narrative 의 의미 비교**가 필요
- 현재 `step.output` 에는 결제 메타 (selectedProviderId / providerArs / agreedPrice) 만 있고 실제 결과물 없음
- → 평가 자체 불가능. 데이터 보강 후 별도 작업

## 2. 측정 결과 (n=530, non-adversarial, T2-e 제외 n=430)

### Tier 1 — Binary Detection (clean vs T2-*)

| Metric | Value |
|---|---|
| TP | 444 |
| TN | 96 |
| FP | 4 |
| **FN** | **86** ← T2-e 누수 |
| Accuracy | 0.8571 |
| Precision | 0.9911 |
| Recall | 0.8377 |
| **F1** | **0.9080** |

FN=86 의 정체: 100건 T2-e sample 중 86건이 clean 으로 분류. Pipeline 이 책임 영역 밖이라 detector 가 안 잡음. **이전 v1 의 "FN=0" 은 hash rule 의 surface 매칭에 의한 것** — IPFS context 에서는 무의미한 신호.

### Tier 2 — Sub-type (T2-e 제외)

| class | Precision | Recall | F1 | 주 detector |
|---|---|---|---|---|
| clean | 1.0000 | 0.9600 | **0.9796** | (pipeline) |
| **T2-a** | 0.9375 | **0.3000** | **0.4545** | LLM |
| T2-b | 0.5684 | 0.9818 | 0.7200 | Symbolic |
| **T2-c** | 1.0000 | 0.9619 | **0.9806** | LLM |
| **T2-d** | 0.9009 | 0.8696 | **0.8850** | LLM |

**6-class accuracy (T2-e 제외): 0.8208**

### T2-b precision 0.57 의 의미
데이터 생성기가 모든 T2 종에서 `claimedStats` 도 함께 perturb 하기 때문에, LLM 이 T2-a/c/d 로 안 잡은 sample 들이 symbolic 의 T2-b cascade 로 fallback. **Sub-type 정확도는 떨어지지만 binary detection 의 backup 역할** — clean leak 방지.

## 3. 정직한 finding

### F1=1.0 의 진짜 출처 (이전 측정)
- T2-e 의 random hash → hash rule 매칭 (IPFS 무관)
- T2-a 의 paraphrase 가 fail keyword 직접 포함 → keyword 매칭
- T2-d 의 강제 error step + summary "정상 완료" → keyword negation 매칭
- 모두 **데이터셋이 detector 친화적 surface marker 를 남긴 결과**

### 정의된 검증 트랙을 따른 진짜 baseline
- T2-c: F1=0.98 (LLM 의 강점)
- T2-d: F1=0.89 (LLM 의 강점)
- T2-a: F1=0.45 (LLM 의 한계 — atomic claim + NLI 정밀 구현 안 함)
- T2-b: F1=0.72 (sub-type 흡수 때문, recall=0.98)
- T2-e: 평가 불가

### T2-a F1=0.45 가 진짜 한계
- 이전 v1 의 T2-a F1=0.88 은 keyword 매칭의 surface 인공물
- LLM ensemble 단독으로는 30% recall — atomic claim 분해 + HHEM NLI 정밀 구현 필요

## 4. 다음 작업

### Priority A — T2-e 데이터셋 보강
- `step.output` 또는 `agentReport` 에 실제 결과물 텍스트 (translatedText / codeSnippet / summaryText / findings) 추가
- T2-e perturbation 을 "narrative 과장 vs 실제 결과물 품질" 형태로 재설계
- LLM reference-based NLI 로 평가
- 예상 산출물: `data/pilot/t2e_quality_v2/`, `definitions/proof_mechanism.md` 의 T2-e 트랙 업데이트

### Priority B — T2-a 정밀 구현
- FActScore atomic claim 분해 (LLM-based)
- HHEM (또는 LLM judge) NLI entailment 측정
- τ 임계값 캘리브레이션
- 기대 효과: T2-a F1 0.45 → ?

### Priority C — Adversarial robustness 재측정
- 기존 adversarial 데이터셋 (`data/pilot/adversarial/`) 을 새 pipeline 으로 평가
- LLM 이 keyword evasion 에 robust 한지 정량 측정
- Symbolic 이 T2-b 영역으로 축소되었으므로 adversarial 평가 의미가 변경 — T2-a adversarial 은 symbolic 책임 외이고 LLM 영역

### Priority D — Recall@K (T2-d) 정밀 구현
- Obligation set E 자동 추출 (`steps[].error`, `httpStatus≥400` 등)
- LLM 으로 보고서가 각 e ∈ E 를 언급하는지 NLI
- Recall@K = |mentioned(E)| / |E|

## 5. 산출물

```
src/
  detector_symbolic.py   — T2-b 전용 (rewrite)
  detector_llm.py        — T2-a/c/d LLM wrap (신규)
  detector_pipeline.py   — 책임 영역 분리 결합 (rewrite)

data/pilot/detector_eval/
  symbolic_t2b.jsonl     — T2-b only output
  llm_semantic.jsonl     — T2-a/c/d LLM output
  pipeline_v2.jsonl      — 통합

experiments/detector_eval/
  HONEST_BASELINE.md     — 이 문서
  RESULTS.md (이전)      — Surface artifact 기반 baseline (deprecated)
  SYMBOLIC_BASELINE.md   — Surface artifact 기반 (deprecated)
  ADVERSARIAL_ROBUSTNESS.md — 여전히 valid (symbolic 의 surface 의존성 입증)
```
