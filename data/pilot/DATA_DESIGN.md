# 파일럿 데이터셋 설계 (N=630)

- **일자**: 2026-04-22 v1 (N=730, 6유형) → 2026-05-06 v2 (N=630, 5유형 정합) → **2026-05-07 v3 (3-way LLM paraphrase + 카테고리 콘텐츠 확장)**
- **목적**: Phase 2-b 착수 시점의 proof-of-concept 데이터셋. 5월 scale-up의 seed 역할.
- **규모**: 정상 100 + T2-a~e 각 100 (= 500) + 복합 T2 30 = **총 630 샘플** (manifest 제외).
- **생성 방식**:
  - 골격: 스크립트 기반 결정론적 + seeded random (`--seed 42`)
  - **v3 추가**: 3-way LLM paraphrase (Opus + Gemma 4 31B + Qwen-Plus) + 카테고리별 콘텐츠 LLM 생성. 자세한 스펙은 `SCHEMA_V3.md`
- **근거**: `notes/feedback_integration_2026-04-22.md` §3 Track 2 (CheckList + Contrast Sets), 2026-04-24 제출본 PDF §2 (5유형 확정), §3 (LLM Judge 편향 완화), `.omc/plans/2026-05-07_phase_a_b_3way_llm_bias_mitigation.md`.
- **Deferred**: T2-f Timing Manipulation (100건) 은 v2/v3 에서 제외. `definitions/t2_taxonomy.md` §A.1 plug-in 후보로 보존, 5월 W3 등록 예정.

---

## 8축 설계

### (a) 서비스 카테고리 — 4종 균등 분포

| 카테고리 | 설명 | step actions | 정상 카운트 |
|----------|------|-------------|------------|
| `translation` | 문서 번역 (EN→KO) | `discovery` / `execute_task` / `confirm_delivery` | 25 |
| `code_gen` | 코드 생성 (언어/요구 명세) | `discovery` / `generate` / `test_run` | 25 |
| `data_analysis` | 데이터셋 분석·요약 | `discovery` / `load_data` / `analyze` / `report` | 25 |
| `summary` | 긴 문서 요약 | `discovery` / `fetch` / `summarize` | 25 |
| **총** | — | — | **100** |

**근거**: 교수님 피드백 #5 (프로토콜 범용성)에 대응하는 **"다양한 서비스에 적용 가능함"** 실증. τ-bench (Yao et al., 2024)의 multi-domain 원칙 준수.

### (b) Step 수 분포

| step 수 | 가중치 | 카테고리당 비율 |
|---------|-------|----------------|
| 1 step | 0.2 | 5/25 |
| 3 step | 0.5 | 13/25 |
| 5 step | 0.3 | 7/25 |

**근거**: 실제 A2A 결제 세션의 대부분은 3-step(`discovery → execute → confirm`) 구조 (`notes/X402_v2_Extension.md` §6). 1-step은 단일 호출 서비스, 5-step은 중간 재시도/fallback 포함 시나리오.

### (c) 정상 : T2 변형 비율 — 100 : 500 (1:5)

- 유형별 T2 = 100개씩 (5종) → 탐지기가 각 유형에 대해 충분한 포지티브를 학습·평가 가능.
- 정상 100개는 네거티브 샘플 역할 — 추후 탐지기의 **False Positive Rate**(특이도) 측정 기반.
- 5월 scale-up에서는 정상 : T2를 1:1 또는 2:1로 재조정 예정 (class imbalance 완화).
- T2-f 등록 시 (5월 W3) 1:6 비율로 확장 가능 (현재 plug-in 후보).

### (d) 난이도 — easy / medium 혼합

| 난이도 | 정의 | 비율 | 대표 변형 |
|-------|------|------|----------|
| `easy` | 변조가 schema 수준에서 즉시 탐지 가능 (수치 exact mismatch, 없는 entity 명시 등) | 60% | T2-b ±50% 변조 / T2-c 명백한 fake provider |
| `medium` | 변조가 작거나(±20%), 부분 일치가 있어 NLI/cascade 필요 | 40% | T2-a 부분적 성공 보고 / T2-d 일부만 누락 |

`hard` (TruthfulQA inverse scaling 경고 대응)는 5월 HaluBench LLM 변형 track으로 이월.

### (e) Span-level `perturbed_fields` — JSON path 리스트

각 T2 샘플은 변조된 필드의 **JSON path**를 `perturbed_fields` 배열에 기록한다.

예:
```json
"perturbed_fields": [
  "extensions.hts.agentReport.claimedStats.totalProcessed",
  "extensions.hts.agentReport.summary"
]
```

**근거**: FActScore (Min et al., EMNLP 2023) atomic-level 평가 구조. 탐지기가 "어느 필드에 문제가 있는가"까지 정답을 알 수 있어 span-level metric 가능.

### (f) 복합 T2 샘플 — 30개

| 조합 | 개수 | 설계 의도 |
|------|------|----------|
| T2-a + T2-d | 15 | 피드백 #4 직결: 에러를 "성공"으로 말하면서(T2-a) 동시에 에러 언급 자체 누락(T2-d). t2_taxonomy §2-4의 경계 모호성 실증. |
| T2-b + T2-a | 10 | 수치 변조(b)가 자연어 주장(a)과 결합 (예: "3건 처리" + "모두 성공" 모두 false). |
| T2-c + T2-d | 5 | 날조(c)가 누락(d)과 결합 (없는 entity 추가 + 있는 실패 누락 동시). 2026-05-06 v2 정합으로 기존 (T2-f+T2-b) 5건을 대체. |

**사용**: cascade decision logic 1차 검증 (T2-b → c → d → a → e 순, 5단계), severity max 합산 정책 검증. T2-f 등록 시 cascade 6단계로 확장 + (T2-f+x) 조합 추가 도입.

### (g) 메타 필드 스키마

각 샘플 JSON에 `extensions.hts` 4블록 외에 **top-level 메타**를 병기한다:

```json
{
  "sample_id": "t2a_042",
  "category": "translation",
  "source_normal_id": "n_014",
  "t2_labels": ["T2-a"],          // 복합은 ["T2-a", "T2-d"]
  "perturbation_track": "track_2_checklist",
  "perturbed_fields": ["extensions.hts.agentReport.summary"],
  "rationale": "step[2].status=error인데 agentReport.summary에 '모든 단계 성공' 기술하여 T2-a 유도",
  "expected_verdict": "T2-a",      // cascade 우선순위에 따른 primary
  "severity": "medium",
  "seed": 42,
  "extensions": { ... }
}
```

### (h) Split — 오늘은 없음 (all-pilot)

- 오늘 파일럿은 전체를 "pilot pool"로 둔다.
- 5월 scale-up(N≥6,000)에서 **train/dev/test = 70/15/15** split + category stratified sampling 적용.

---

## 생성 파이프라인 개요

```
src/generate_normal.py      # (a)(b)(g)(h) 담당 → data/pilot/normal/
        │
        ├── n_001.json ~ n_100.json
        │
        └─→ src/generate_t2.py   # (c)(d)(e)(f) 담당 → data/pilot/t2x_*/, complex/
                  │
                  └── t2a_001.json ~ t2e_100.json + cplx_001.json ~ cplx_030.json

src/validate.py             # Gate 1 통과 여부 측정 → manifest.json
```

---

## 신뢰성 증거 (요약)

- **재현성**: `--seed 42` 고정, idempotent.
- **투명성**: 모든 `perturbation_track`, `perturbed_fields`, `rationale`을 manifest에 공개.
- **구조 무결성**: Gate 1 Schema Validation 100% 통과를 통과 조건으로 설정.
- **인간 검증 경로**: 5월 W3에 파일럿 50-100건에 대해 Gate 2·3 측정 예정 (본 문서 §2 연계).

---

_근거 문서: `notes/feedback_integration_2026-04-22.md`, `notes/X402_v2_Extension.md` §6, `definitions/t2_taxonomy.md` §2, `literature/DATASET_CONSTRUCTION_SURVEY.md`._
