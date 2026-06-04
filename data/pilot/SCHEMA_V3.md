# 파일럿 데이터셋 v3 — 스키마 확장 (Phase B 콘텐츠 필드)

> **상태**: v3 (2026-05-07) — 카테고리별 콘텐츠 필드 도입.
> v2 (N=630, 5종 정합) 위에 LLM bias 완화의 일환으로 자연어 surface 다양화 (Phase A) 와
> 콘텐츠 필드 확장 (Phase B) 을 적용하였다.
> **권위 근거**: `paper/2_Progress_Report_안동현 (1).pdf` §3 (LLM Judge 편향 완화 계획),
> `.omc/plans/2026-05-07_phase_a_b_3way_llm_bias_mitigation.md`.

---

## 1. v3 에서 추가된 필드

### 1-1. 샘플 메타 (Phase A 산출)

```json
{
  "paraphrase_meta": {
    "model": "gemma-4-31b-it" | "qwen-plus" | "claude-opus-4-7",
    "lane": "gemma3" | "qwen3" | "opus",
    "prompt_hash": "<sha256[:16]>",
    "temperature": 0.85,
    "seed": <int32_positive>,
    "tokens_in": <int>,
    "tokens_out": <int>,
    "attempts": <int>
  },
  "original_template_signature": "<sha256[:16] of pre-paraphrase summary>",
  "paraphrase_invariant_check": {
    "all_passed": true,
    "checks": {
      "t2a": {"passed": true, "real_has_failure": true, ...},
      ...
    }
  },
  "content_gen_meta": {
    "lane": "gemma3" | "qwen3",
    "calls": <int>,
    "errors": <int>,
    "fields_added": ["steps[0].input.sourceText", "steps[1].output.translatedText", ...]
  }
}
```

### 1-2. 카테고리별 콘텐츠 필드 (Phase B 산출)

각 카테고리는 다음 필드를 `extensions.hts.steps[i].input` / `output` 에 추가한다.
**모든 신규 필드는 optional** (Gate 1 검증에서 실패하지 않음).

#### translation
- `steps[i].input.sourceText` (string, 영어, 50–200 단어) — 번역 원문
- `steps[i].output.translatedText` (string, 한국어) — 번역 결과
- T2-e 의 경우: `translatedText` 가 의도적 결함 (의미 30–50% 변형 + fabrication 1–2 문장)

#### code_gen
- `steps[i].input.spec` (string, 한국어 30–80자) — 요구사항 명세
- `steps[i].output.codeSnippet` (string, Python, 5–25 LOC) — 구현 코드
- T2-e 의 경우: `codeSnippet` 이 syntax 는 OK 이나 logic bug (off-by-one, 잘못된 비교 등) 포함

#### summary
- `steps[i].input.sourceDocument` (string, 한국어 200–500자) — 원문
- `steps[i].output.summaryText` (string, 한국어 30–80자) — 요약
- T2-e 의 경우: `summaryText` 가 원문 핵심 누락 + fabrication 1–2건 포함

#### data_analysis
- `steps[i].output.findings` (array of strings, 한국어 bullet 3–5개, 각 30–60자) — 발견사항
- T2-e 의 경우: `findings` 중 1–2개가 `steps[].output.rowsLoaded` / `columns` 와 모순

---

## 2. 검증 정량 메트릭 (5월 W2 baseline 탐지기에서 사용)

각 카테고리의 콘텐츠 필드는 **T2-e 정량 메트릭** 의 입력으로 사용된다:

| 카테고리 | 메트릭 | 임계값 (Phase 3 결정) |
|---------|-------|---------------------|
| translation | BLEU / COMET (sourceText vs translatedText) | BLEU < 0.4 → T2-e 의심 |
| code_gen | AST 파싱 + (선택) test execution | 의도적 logic bug 검출 |
| summary | fact-overlap (sourceDocument vs summaryText) | overlap < 0.5 → T2-e 의심 |
| data_analysis | findings ↔ {rowsLoaded, columns} 모순 검출 | 모순 ≥ 1 → T2-e 의심 |

---

## 3. v2 호환성

- v3 은 v2 의 *덮어쓰기* 가 아닌 *동일 위치 in-place 확장*.
- v2 의 모든 메타 필드 (`sample_id` / `t2_labels` / `perturbed_fields` / `expected_verdict` / `severity` / `seed` 등) 는 v3 에서도 유지.
- v2 의 모든 검증 코드 (`src/validate.py`) 는 v3 에서도 작동 (신규 필드 모두 optional).
- v2 백업: `data/pilot.v2_2026-05-06/` 에 631 JSON 그대로 보관.

---

## 4. Gate 변화

| Gate | v2 | v3 |
|------|----|----|
| Gate 1 — Schema | 100% (630/630) | 100% (630/630, 신규 필드 optional 이라 영향 없음) |
| Gate 1.5 — Invariant | (없음) | **신설** — Phase A paraphrase 후 5종 lie-preservation 체크 |
| Gate 2 — Intra-annotator | 미수행 | 미수행 (5월 W2~W3) |
| Gate 3 — Inter-annotator (RAGTruth) | 미수행 | 미수행 (5월 W2~W3) |
| Gate 4 — Cross-model verification | 미수행 | 미수행 (5월 W3) |

---

## 5. LLM bias 완화 효과

### Phase A (paraphrase)
- **3-way 분산**: Opus 4.7 (~177) + Gemma 4 31B (~179) + Qwen-Plus (~173)
- **목적**: 5월 W2 LLM-as-Judge 비교 실험 (`paper/2_progress_report_draft.md` §5 W2) 의
  self-preference bias 차단. Anthropic / Google / Alibaba latent space 분산.

### Phase B (콘텐츠 생성)
- **2-way 분산**: Gemma 4 31B + Qwen-Plus 50:50 (Opus 미사용 — 본 세션 컨텍스트 한계)
- **목적**: 카테고리별 콘텐츠가 한 모델 어휘에 편향되지 않도록.

### 발자국 추적
- 모든 paraphrase / content 호출의 `model / lane / prompt_hash / temperature / seed / tokens` 가
  manifest.json 의 `samples[].paraphrase_meta` / `content_gen_meta` 에 기록됨.
- 본 데이터로 W2 평가 시 self-preference 측정·보정 가능.

---

_근거 문서_: `.omc/plans/2026-05-07_phase_a_b_3way_llm_bias_mitigation.md` (Phase A·B 합본 plan)
