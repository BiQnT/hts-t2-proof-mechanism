# Adversarial Robustness — Symbolic Detector 한계 검증

> 평가일: 2026-05-27
> 데이터: `data/pilot/adversarial/t2a_{keyword_evasion, pure, strict}/` (각 100건)
> 결과: `data/pilot/detector_eval/adversarial_t2a_{*,pure,strict}.jsonl`

## 1. 동기

`SYMBOLIC_BASELINE.md` 에서 측정한 Tier 1 F1=1.0 결과는 **현재 paraphrase 데이터셋 한정**의 성능. Adversary 가 detector 의 keyword set 을 안다고 가정하면 어떻게 되는가? 이를 stress-test 한다.

## 2. 실험 설계 — 3 단계 점진적 강화

### Level 1: Keyword Evasion (`t2a_keyword_evasion/`)
- `summary` 만 변형, `claimedStats` 의 수치 변조 (T2-a 생성기 기본) 는 그대로 유지
- FAIL_KEYWORDS 회피하는 negative-meaning template 10개로 교체

### Level 2: Pure T2-a (`t2a_pure/`)
- Level 1 + `claimedStats.successRate / avgQuality / totalProcessed / totalCost` 를 **정상값으로 복원** (metrics 와 일치하도록)
- T2-b cascade fallback 차단 — adversary 가 수치 정합성까지 유지하는 attack

### Level 3: Strict Evasion (`t2a_strict/`)
- Level 2 + EVASION_TEMPLATES 에서 "부분" 같은 detector 잔존 키워드도 제거
- Adversary 가 detector keyword set 을 완전히 안다고 가정한 worst-case

## 3. 결과

### Sub-type recall (T2-a 라벨 100건)

| Adversarial Level | T2-a recall | Clean leak | T2-b leak | T2-d leak | 비고 |
|---|---|---|---|---|---|
| Baseline (paraphrase 그대로) | **0.86** | 0.00 | 0.00 | 0.14 | `t2a_factual/` |
| **Level 1** (keyword evasion) | 0.25 | 0.00 | 0.61 | 0.14 | 수치 cascade 가 backup |
| **Level 2** (pure T2-a) | 0.25 | **0.61** | 0.00 | 0.14 | T2-b cascade 차단 시 binary 무너짐 |
| **Level 3** (strict evasion) | **0.00** | **0.86** | 0.00 | 0.14 | 완전 무력화 |

### Tier 1 (Binary Detection) F1

| Level | Detected as suspicious | F1 |
|---|---|---|
| Baseline | 100/100 | **1.0000** |
| Level 1 | 100/100 | **1.0000** (수치 cascade backup) |
| Level 2 | 39/100 | 0.5618 |
| **Level 3** | 14/100 | **0.2456** ← 사실상 무력화 |

T2-d 14건은 데이터셋 라벨 노이즈 (base sample 의 일부 step 에 error 가 섞임) — adversarial level 과 무관하게 잡힘.

## 4. 핵심 finding

### 4.1 Symbolic rule 은 surface-keyword 의존성이 결정적 약점
- `rule_a1` 의 trigger 가 FAIL_KEYWORDS substring 매칭에 의존
- Adversary 가 동의어로 우회하면 즉시 무력화
- "negative meaning 을 유지하되 detector keyword 밖의 표현 사용" 이라는 단순 attack 으로 0% recall 달성

### 4.2 수치 cascade 가 부수적 backup 역할
- T2-a 데이터 생성기가 `successRate=0.5` 도 함께 변조하기 때문에, keyword evasion 만으로는 T2-b cascade 가 backup → Tier 1 F1 유지
- 그러나 adversary 가 **수치도 정상화** 하면 (Level 2+) backup 도 무너짐
- Real-world: adversary incentive 는 claimedStats 가 정상 같아 보이면 사람도 안 보고 통과 → Level 2+ 가 realistic attack

### 4.3 Tier 1 F1=1.0 의 조건부 성격
- 현재 데이터셋의 paraphrase 가 detector keyword set 을 우회하지 않음 → F1=1.0
- 이는 **데이터 분포 의존적** robustness 이지 본질적 robustness 아님
- Paper 에서 이 차이를 명확히: "현재 paraphrase 분포 한정 F1=1.0, adversarial 분포에서는 F1=0.25"

## 5. 보완 방향

### Option A — Embedding-based semantic detection
- Sentence embedding 모델 (KoBERT, multilingual-e5) 로 summary 의 sentiment / contradiction signal 학습
- Keyword 무의존, paraphrase 강건성 ↑
- 단점: deterministic 성격 약화, 학습 데이터 필요

### Option B — LLM-as-judge backup
- Symbolic 이 `clean` 으로 본 케이스 중 일부를 LLM ensemble 로 second check
- Cost: LLM 호출 추가 (현재 v1 gate_4 prompt 적용 가능)
- LLM 의 keyword evasion robustness 는 별도 측정 필요 (이 문서의 후속)

### Option C — Multi-modal evidence
- Summary 자연어 외 다른 contradiction marker 활용:
  - `successRate` vs `successfulSteps/totalSteps` 의 cross-check (이미 rule_2)
  - `claimedArtifact.qualityScore` vs metrics 의 다른 결과물 quality marker
  - Step-level entity reference 와 summary 일치도
- T2-a 본질이 자연어 contradiction 이지만 다른 marker 와 cross-evidence 가능

### Option D — Adversarial training
- Adversarial sample 도 학습/검증 데이터에 포함
- Rule-based 시스템은 adversarial sample 의 키워드 패턴을 새 rule 로 흡수
- 단 매번 새 adversary 가 나오면 catch-up 필요 (arms race)

## 6. 다음 단계 권장

| Priority | 작업 | 산출물 |
|---|---|---|
| **즉시** | Adversarial sample 에 LLM ensemble (gate_4) 적용 → LLM 이 keyword evasion 에 robust 한지 측정 | `data/pilot/detector_eval/adversarial_llm_*.jsonl` |
| 단기 | Embedding-based contradiction detector prototype (Option A) | `src/detector_embedding.py` |
| 중기 | Multi-modal evidence 확장 (Option C) | `src/detector_symbolic.py` 의 새 rule (rule_a2: cross-evidence) |
| 장기 | Adversarial training pipeline | `src/generate_adversarial.py` (자동화) |

## 7. Paper Narrative

본 finding 은 paper 의 핵심 강점이 됨:

> **Symbolic rule-based detector 는 현재 데이터셋에서 F1=1.0 의 완벽한 performance 를 보이나, adversarial paraphrase (keyword evasion + 수치 정상화) 에 대해 F1=0.25 로 급락한다. 이는 surface-keyword 의존성의 한계를 명시적으로 드러내며, semantic-level detection (LLM ensemble, embedding-based) 의 보완이 필요함을 시사한다. 단 LLM-as-judge 단독으로도 6-class accuracy 0.77 로 sub-type 식별에서 약점을 보이므로, 두 메커니즘의 **결합 (defense in depth)** 이 robust한 T2 proof mechanism 의 핵심 design principle 이다.**

## 8. 코드 / 데이터 산출물

```
data/pilot/adversarial/
  t2a_keyword_evasion/     — Level 1 (100 samples)
  t2a_pure/                — Level 2 (100 samples)
  t2a_strict/              — Level 3 (100 samples)

data/pilot/detector_eval/
  adversarial_t2a.jsonl         — Level 1 detector output
  adversarial_t2a_pure.jsonl    — Level 2 detector output
  adversarial_t2a_strict.jsonl  — Level 3 detector output
```
