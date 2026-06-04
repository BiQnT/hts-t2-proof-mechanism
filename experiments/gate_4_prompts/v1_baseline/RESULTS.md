# v1 Baseline — Gate 4 LLM Judge Results

> Snapshot of `src/prompts/gate_4_system.txt` and `src/prompts/gate_4_fewshot.json`
> as of 2026-05-26. Predictions stored in `data/pilot/gate_4/preds_*.jsonl`.

## Scoring (3-lane: claude + openai + qwen3)

- n_samples_scored: 419 / 630 (claude verdict 채워진 sample 만)
- gemma3 lane 은 free-tier rate limit 으로 192/630 만 verdict 있어 제외
- 결과 파일: `data/pilot/gate_4/report_3lane.json`

### Overall

| Metric | Value | AC-1 (≥0.85) |
|---|---|---|
| Overall majority agreement | **0.7733** | ❌ 미달 |
| κ (openai, claude) | 0.4722 | - |

### Per-type Agreement

| Type | n | Agreement |
|---|---|---|
| clean | 100 | 0.78 |
| **T2-a** | **100** | **0.30** ⚠️ bottleneck |
| T2-b | 100 | 0.99 |
| T2-c | 100 | 1.00 |
| T2-d | 19 | 0.89 |
| T2-e | 0 | — |

### Per-lane Accuracy

| Lane | Accuracy | 주요 오분류 방향 (T2-a 정답에서) |
|---|---|---|
| claude | 0.7208 | → T2-b 58건 |
| openai | 0.6897 | → T2-b 47건 |
| qwen3 | 0.8115 | → T2-d 40건 |

### Per-category Agreement

| Category | n | Agreement |
|---|---|---|
| code_gen | 130 | 0.84 |
| data_analysis | 90 | 0.74 |
| summary | 80 | 0.74 |
| translation | 119 | 0.83 |

### Paraphrase Model Bias (Δ vs lane mean)

| paraphrase_model | claude Δ | openai Δ | qwen3 Δ |
|---|---|---|---|
| claude-opus-4-7 | **-0.108** | +0.139 | -0.001 |
| gemma-4-31b-it | +0.013 | +0.129 | +0.027 |
| qwen-plus | -0.090 | +0.019 | -0.006 |

- claude judge 는 자기 모델 (claude-opus-4-7) paraphrase 보고서를 가장 못 잡음 — anti-self-bias

## 근본 원인 분석

→ `experiments/gate_4_prompts/analysis/t2a_root_cause.md`

요약: T2-a 데이터 생성 시 `summary` 와 `claimedStats.successRate/avgQuality` 를 함께 perturb 하는데, system prompt cascade 룰 ("T2-b + T2-a → T2-b 우선") 에 의해 claude/openai 가 T2-b 로 분류함. **Prompt 룰을 정확히 따른 결과**이며, 데이터-라벨 정의 mismatch 가 원인.
