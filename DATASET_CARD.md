# HTS T2 Pilot Dataset — Data Card

**Name**: HTS T2 Pilot Dataset (v3, 630 samples)
**Version**: 3.0 (2026-05-07 schema) / detector eval as of 2026-05-27
**License**: CC-BY-4.0
**Intended venues**: Kaggle, HuggingFace Datasets, academic benchmarks for hallucination / agent-trust detection

---

## 1. Overview

The **HTS T2 Pilot Dataset** is a labeled corpus for benchmarking detection of *integrity and quality failures (T2 crimes)* in agent-to-agent (A2A) payment sessions. Each sample is a structured x402-V2 session with an HTS extension block (`extensions.hts`), recording the agent's submitted report alongside the ground-truth session log. The dataset enables evaluation of detectors that classify each session into six classes: `clean` plus five T2 sub-types (T2-a Factual, T2-b Numerical, T2-c Fabrication, T2-d Omission, T2-e Output Quality).

### 1.1 Use cases

- Hallucination detection benchmarks (agent-payment context, intrinsic-hallucination flavor)
- Cross-model LLM-as-judge bias studies
- Symbolic-vs-semantic detector ablations
- Adversarial paraphrase robustness studies (via the included `adversarial/` split)

### 1.2 Out of scope

- General natural-language hallucination (not A2A-specific)
- T1 (on-chain attack) or T3 (availability fault) detection
- Production tamper-evidence (IPFS-level guarantees are assumed)

---

## 2. Dataset Composition

| Split | n | Description |
|---|---|---|
| `normal/` | 100 | Clean (no T2 violation) reference sessions |
| `t2a_factual/` | 100 | T2-a perturbations |
| `t2b_numerical/` | 110 | T2-b perturbations (some duplicates from complex set) |
| `t2c_fabrication/` | 105 | T2-c perturbations |
| `t2d_omission/` | 115 | T2-d perturbations |
| `t2e_quality/` | 100 | T2-e perturbations |
| `complex/` | 30 | Multi-label combinations (T2-a+T2-d, T2-b+T2-a, T2-c+T2-d) |
| `adversarial/` | 300 | Three escalating adversarial paraphrase variants of T2-a (n=100 each) |
| **Total (main)** | **660** | Excludes adversarial split |
| **Total (with adversarial)** | **960** | All splits |

### 2.1 Category distribution (within each T2 sub-type)

| Category | Share |
|---|---|
| translation | ~25% |
| code_gen | ~25% |
| summary | ~25% |
| data_analysis | ~25% |

### 2.2 Paraphrase-model distribution

Each sample's `summary` is independently paraphrased by one of three LLMs (assigned by seeded hash of sample_id, see §4.3):

| Lane | Model | Share |
|---|---|---|
| gemma3 | gemma-4-31b-it | ~33% |
| qwen3 | qwen-plus | ~33% |
| opus | claude-opus-4-7 | ~33% |

---

## 3. Schema

Full schema specification: `data/pilot/SCHEMA_V3.md`. Below is the abridged structure.

### 3.1 Top-level fields

```json
{
  "sample_id": "t2a_001",
  "category": "translation" | "code_gen" | "summary" | "data_analysis",
  "expected_verdict": "clean" | "T2-a" | "T2-b" | "T2-c" | "T2-d" | "T2-e",
  "t2_labels": ["T2-a", ...],         // multi-label for complex split
  "perturbation_track": "track_2_checklist" | "track_3_artifact_hash",
  "perturbed_fields": ["extensions.hts.agentReport.summary", ...],
  "severity": "low" | "medium" | "high",
  "rationale": "<generator's explanation of the perturbation>",
  "paraphrase_meta": {
    "model": "gemma-4-31b-it" | "qwen-plus" | "claude-opus-4-7",
    "lane": "gemma3" | "qwen3" | "opus",
    "prompt_hash": "<sha256[:16]>",
    "temperature": 0.85,
    "seed": <int32>,
    ...
  },
  "extensions": {
    "hts": {
      "version": "1.0",
      "sessionId": "<id>",
      "agentId": "did:key:...",
      "userId": "did:key:...",
      "providerArs": <int>,
      "steps": [ {stepIndex, action, timestamp, input, output, httpStatus, latencyMs, status}, ... ],
      "agentReport": {
        "submittedAt": "...",
        "summary": "<natural-language report>",
        "claimedStats": {totalProcessed, successRate, totalCost, avgQuality, ...},
        "claimedArtifact": {hash, qualityScore, narrative}
      },
      "metrics": {totalSteps, successfulSteps, failedSteps, totalAmountMicroUsdc, outputHashes, ...},
      "proof": { ... }
    }
  }
}
```

### 3.2 Category-specific content fields

| Category | Reference field | Artifact field |
|---|---|---|
| translation | `steps[i].input.sourceText` | `steps[i].output.translatedText` |
| code_gen | `steps[i].input.spec` | `steps[i].output.codeSnippet` |
| summary | `steps[i].input.sourceDocument` | `steps[i].output.summaryText` |
| data_analysis | `steps[i].input.query` (+ metrics.{rowsLoaded, columns}) | `steps[i].output.findings` |

**Known coverage gap**: 32% of samples (across all splits, identical sample IDs) lack the artifact field — content generation in Phase B failed or was skipped for those sample IDs. T2-e detection is impossible on these samples by construction. See §6.2.

---

## 4. Generation Methodology

### 4.1 Reproducibility primitives

| Aspect | Value |
|---|---|
| Master RNG seed | `42` (`src/generate_normal.py`, `src/generate_t2.py`) |
| Per-sample sub-seed | `master.randint(0, 2^31-1)` deterministic by sample index |
| Paraphrase seed | derived from `sample_id` hash + per-lane salt |
| Content-gen LLM | Qwen-Plus (paid tier) via DashScope API, temperature=0.7 |
| Paraphrase LLMs | see §2.2 |
| Generation script | `src/generate_normal.py` → `src/generate_t2.py` → Gate 1-4 pipeline |

### 4.2 Five-step generation pipeline

1. **Normal sessions** (`generate_normal.py`, n=100): synthesize realistic A2A sessions covering four service categories, with all status fields, latencies, hashes consistent.
2. **T2 perturbations** (`generate_t2.py`, n=530): apply per-sub-type perturbation functions (`perturb_t2{a,b,c,d,e}`) seeded by master RNG. Each function documents the fields it perturbs (`perturbed_fields`) and the human-readable rationale.
3. **Paraphrase** (Phase A, Gate 2): three-lane LLM paraphrase of `summary` to diversify natural-language surface. Each lane uses different prompts; outputs are checked for invariance (the perturbed fact must remain).
4. **Content generation** (Phase B, Gate 3s): per-category content artifacts (translatedText, codeSnippet, etc.) generated by Qwen-Plus. T2-e samples receive intentionally faulty content per §1-2 of `SCHEMA_V3.md`.
5. **Strip + judge** (Gate 4): label-relevant metadata removed; five LLM lanes cross-validate the verdict (see §5).

### 4.3 Label invariance under paraphrase

Phase A applies a *paraphrase invariant check* (`paraphrase_invariant_check.checks.t2{a,b,c,d,e}`): the paraphrased summary must preserve the original fact pattern that triggered the label. Failed paraphrases are rejected. All 660 main-split samples pass.

---

## 5. Validation — The 4-Gate Methodology

Quality assurance follows a multi-stage gating pipeline. Each gate produces durable artifacts and metrics.

| Gate | Purpose | Output | Pass criterion |
|---|---|---|---|
| **Gate 1** (schema) | x402-V2 + `extensions.hts` schema validation | `gate_1.5` JSON validator | 100% schema compliance |
| **Gate 2** (paraphrase invariant) | Confirm paraphrase preserves the labeled fact | Invariant checks per T2 sub-type | 100% checks pass |
| **Gate 3s** (strip) | Remove label-leaking metadata before LLM judge | Stripped JSONL | All `expected_verdict`/`rationale` removed |
| **Gate 4** (cross-model judge) | 3–5 lane LLM judge cross-validation | `data/pilot/gate_4/preds_*.jsonl` | majority agreement reported |

**Gate 4 result on v1 prompt**:
- 3-lane majority (openai+qwen3+claude), n=419 (claude lane has 211 timeouts): 6-class accuracy **0.7733**, binary F1 **0.9270**.
- Per-lane paraphrase-model bias: `claude-opus-4-7` paraphrases are hardest for the `claude` judge (Δ −0.108 vs lane mean) — a confirmed self-bias signal.

---

## 6. Known Limitations

### 6.1 Content artifact coverage (~68%)

32 out of every 100 samples per split lack the content artifact field. The same sample IDs are missing across all splits (deterministic by index), so it is not random. T2-e detection is impossible on these samples. **If you build a benchmark that needs full coverage, you must regenerate these artifacts** — script is `src/generate_normal.py` + the Phase B step, and the data card will be updated when the gap is closed.

### 6.2 Normal-category quality variance

Phase B content generation does not strictly verify the artifact's conformance to its spec. Some `normal` samples carry artifacts that drift from the spec — e.g., a code_gen sample whose spec says "FastAPI endpoint" but whose codeSnippet lacks the endpoint. A quality-aware T2-e detector will flag these as false positives. Honest measurement of T2-e detector precision therefore requires either (i) regenerating normal artifacts with stricter Phase B, or (ii) measuring on a curated subset.

### 6.3 T2-a / T2-d boundary noise (~14%)

For 14 out of 100 T2-a samples, the perturbation generator injected a step error into `steps[]` instead of leaving them all `success`. These samples are structurally indistinguishable from T2-d (positive framing of a failure). They are documented in `experiments/detector_eval/HONEST_BASELINE_v2.md` §4.4 and should be either re-labeled to T2-d or relabeled multi-label.

### 6.4 Symbolic detector evaluation is *not* a generalization claim

The published symbolic detector achieves F1=1.00 on the main split but F1=0.25 on the included strict-adversarial split. Users should evaluate **both** before reporting a robustness number. See §7.

### 6.5 T2-f Timing Manipulation is deferred

The schema defines `metrics.totalLatencyMs` and `avgLatencyMs`, and the generator function `perturb_t2f_timing` is preserved in `src/generate_t2.py`, but no T2-f samples are included in the current release.

---

## 7. Adversarial Split

`data/pilot/adversarial/` contains three escalating variants of the T2-a samples (n=100 each):

| Variant | Adversary capability |
|---|---|
| `t2a_keyword_evasion/` | Paraphrase the `summary` to avoid common fail-keywords ("실패", "에러"); leave `claimedStats` perturbations in place. |
| `t2a_pure/` | + Restore `claimedStats` to consistent values (so any symbolic numerical cascade detector misses too). |
| `t2a_strict/` | + Eliminate every keyword in the detector's published lexicon. |

These splits enable directly measuring symbolic-vs-semantic robustness: at the strict level, a keyword-only detector lands at F1=0.25, while LLM ensembles retain significant signal (full evaluation in `experiments/detector_eval/ADVERSARIAL_ROBUSTNESS.md`).

---

## 8. Suggested Evaluation Protocol

To compare detectors fairly on this dataset, we recommend:

1. **Tier 1 (binary)**: report `{TP, TN, FP, FN, Precision, Recall, F1}` on the *non-adversarial* split (n=660 with complex, or n=530 excluding complex).
2. **Tier 2 (six-class)**: report per-class `{Precision, Recall, F1}` and overall accuracy on the same split.
3. **Adversarial robustness**: report Tier 1 metrics on each of the three adversarial sub-splits separately.
4. **Cross-model bias** (if your detector includes an LLM judge): report your detector's accuracy stratified by `paraphrase_meta.model`.
5. **Reproducibility statement**: include seeds, LLM model versions, and (if symbolic) the exact rule list.

Reference implementations of all five tasks ship in `src/eval_pipeline.py`.

---

## 9. Citation

```bibtex
@misc{ahn2026hts_t2_pilot,
  author = {Ahn, Donghyun},
  title  = {HTS T2 Pilot Dataset: A Benchmark for Agent-Payment Hallucination Detection},
  year   = {2026},
  version = {v3.0},
  license = {CC-BY-4.0},
  howpublished = {GitHub, \url{https://github.com/<your-github-username>/hts-t2-proof-mechanism}},
  note = {Companion paper: "A Two-Tier Proof Mechanism for T2 Crime Detection in Agent-to-Agent Payment Systems"}
}
```

---

## 10. Change Log

| Version | Date | Change |
|---|---|---|
| v1 | 2026-04-16 | Initial 6-sub-type definition (T2-a–f) |
| v2 | 2026-04-22 | 5-sub-type lock per PDF §2; T2-f → Appendix |
| v3 | 2026-05-07 | Schema v3 — paraphrase + category content fields |
| v3.1 | 2026-05-27 | Adversarial split added; honest baseline documented |

---

## 11. Maintainer / Contact

- **Researcher**: 안동현 (Ahn Donghyun, `noeulahn@gmail.com`)
- **Affiliation**: Hexa-Trust System (HTS) Research, CSED499 capstone project
- **Repository**: https://github.com/<your-github-username>/hts-t2-proof-mechanism
- **Issue / question**: file via GitHub Issues or contact the maintainer email

---

## 12. Ethical and Practical Notes

- The dataset contains *synthetic* agent-payment sessions only — no real user, payment, or DID is reused.
- Generated content artifacts (translations, code snippets, summaries) are LLM output and may inherit upstream training-data biases. Do not redeploy artifact content in production.
- The dataset is not suitable for evaluating detectors that require *temporal* manipulation (T2-f deferred), *log-tampering*, or *on-chain* attack patterns. Those require complementary datasets.
- All evaluation costs (LLM API calls reported in this card) were borne by the project author; reproducing the full 3-lane gate 4 evaluation incurs roughly $5 of OpenAI API charges and free-tier Qwen / Gemma usage.

---

## 13. File Inventory (release artifact)

```
hts-t2-pilot-v3/
├── DATASET_CARD.md           — this document
├── LICENSE                   — CC-BY-4.0
├── data/
│   ├── pilot/
│   │   ├── normal/           — 100
│   │   ├── t2a_factual/      — 100
│   │   ├── t2b_numerical/    — 100
│   │   ├── t2c_fabrication/  — 100
│   │   ├── t2d_omission/     — 100
│   │   ├── t2e_quality/      — 100
│   │   ├── complex/          — 30 (multi-label)
│   │   ├── adversarial/      — 300 (3 sub-splits × 100)
│   │   ├── SCHEMA_V3.md
│   │   ├── DATA_DESIGN.md
│   │   ├── manifest.json
│   │   └── summary.md
├── definitions/
│   ├── crime_types.md
│   ├── t2_taxonomy.md
│   ├── decision_tree.md
│   └── proof_mechanism.md
├── src/                      — reference detector and evaluation code
├── experiments/
│   ├── detector_eval/
│   │   ├── HONEST_BASELINE_v2.md
│   │   ├── ADVERSARIAL_ROBUSTNESS.md
│   │   ├── RESULTS.md
│   │   └── SYMBOLIC_BASELINE.md
│   └── dashboard.html
└── paper/
    └── full_paper_v1/
        ├── paper.md
        └── DATASET_CARD.md (this file)
```
