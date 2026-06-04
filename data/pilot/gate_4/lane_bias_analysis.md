# Gate 4 — Lane Bias Analysis

## Per-lane accuracy (vs expected_verdict)

| lane | n | accuracy |
|------|---|----------|
| claude | 419 | 0.7208 |
| openai | 419 | 0.6897 |
| qwen3 | 419 | 0.8115 |

## paraphrase_model × judge_lane accuracy (Δ vs mean)

| paraphrase_model | claude | openai | qwen3 |
|---|---|---|---|
| claude-opus-4-7 | 0.613 (Δ-0.108, n=111) | 0.829 (Δ+0.139, n=111) | 0.811 (Δ-0.001, n=111) |
| gemma-4-31b-it | 0.733 (Δ+0.013, n=105) | 0.819 (Δ+0.129, n=105) | 0.838 (Δ+0.027, n=105) |
| qwen-plus | 0.631 (Δ-0.090, n=103) | 0.709 (Δ+0.019, n=103) | 0.806 (Δ-0.006, n=103) |

## Pairwise Cohen's κ (main lanes)

| pair | κ |
|------|---|
| openai__claude | 0.4722 |
