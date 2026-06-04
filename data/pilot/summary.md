# 파일럿 데이터셋 통계 및 재현 안내 (v3, 2026-05-07)

> **변경 이력**:
> - v1 (2026-04-22, N=730, T2 6유형) — 결정론적 템플릿 기반
> - v2 (2026-05-06, N=630, T2 5유형) — PDF §2 5유형 정합
> - **v3 (2026-05-07, N=630, T2 5유형 + 3-way LLM paraphrase + 카테고리별 콘텐츠 확장)** — 본 문서
>
> 2026-04-24 제출본 PDF (`paper/2_Progress_Report_안동현 (1).pdf`) §3 의 "LLM Judge 를 통한 데이터 편향 완화" 의 1차 구현. Phase A (자연어 표면 paraphrase) + Phase B (카테고리별 콘텐츠 필드 추가) 적용.

## 1. 규모 요약

| 분류 | 파일 수 | 비고 |
|------|--------|------|
| 정상 (GT, Ground Truth) | 100 | 네거티브 샘플 |
| T2-a Factual Inconsistency | 100 | NLI 트랙 |
| T2-b Numerical Distortion | 100 | Symbolic 트랙 |
| T2-c Fabrication | 100 | Existence 트랙 |
| T2-d Omission | 100 | Recall 트랙 |
| T2-e Output Quality | 100 | Hash + NLI 트랙 |
| 복합 T2 (T2-a+d / T2-b+a / T2-c+d) | 30 | cascade 검증용 |
| **합계** | **630** | |

**Deferred (5월 W3 plug-in 후보)**: T2-f Timing Manipulation — `definitions/t2_taxonomy.md` §A.1 보존, `src/generate_t2.py:perturb_t2f_timing` 함수 보존.

## 2. 서비스 카테고리 분포 (전체 630 샘플 기준)

| 카테고리 | 파일 수 |
|---------|--------|
| translation | 175 |
| code_gen | 155 |
| data_analysis | 150 |
| summary | 150 |

정상 100 샘플은 카테고리별 25/25/25/25 균등. 각 T2 유형은 정상을 순환 샘플링하므로 분포가 카테고리별로 완전 균등하지 않다 (복합 30은 초반 normals 를 재사용).

## 3. Step 수 분포

| step 수 | 파일 수 |
|--------|--------|
| 1 step | 165 |
| 3 step | 308 |
| 5 step | 157 |

가중치 0.20 / 0.50 / 0.30 로 설계 (DATA_DESIGN.md §(b)).

## 4. Phase A — Paraphrase 분포 (자연어 표면 다양화)

대상: T2 + complex 530 샘플 (정상 100 제외, 정상은 templated 유지).

| Lane | 모델 | 건수 | 비율 |
|------|------|------|------|
| opus | claude-opus-4-7 (본 세션 batch I/O) | 178 | 33.6% |
| gemma3 | gemma-4-31b-it (Google AI Studio) | 175 | 33.0% |
| qwen3 | qwen-plus (DashScope) | 177 | 33.4% |
| **합계** | | **530** | **100%** |

**Cross-model 분산 효과**: 5월 W2 LLM-as-Judge 비교 실험 시 단일 provider self-preference bias 차단. 3 provider (Anthropic / Google / Alibaba) 의 latent space 가 균등 분포.

## 5. Phase B — 카테고리별 콘텐츠 필드 분포 (정량 메트릭 가능화)

대상: 전체 630 샘플 (정상 + T2 + complex). 카테고리별 input/output 콘텐츠 추가.

| Lane | 모델 | 건수 | 총 LLM 호출 |
|------|------|------|------|
| qwen3 | qwen-plus | 548 (87.0%) | 약 753 |
| gemma3 | gemma-4-31b-it | 82 (13.0%) | 약 86 |
| **합계** | | **630** | **839** |

**Lane bias 발생 사실 (사후 명시)**: Phase A 의 Gemma4 lane 에서 hang 패턴이 Phase B 에서도 재발하여 잔여 246건을 force-qwen3 로 재처리하였다. 결과적으로 Phase B 콘텐츠는 qwen3 우세 (87%) 분포가 되어 cross-model 효과가 약화되었다. 이 약화는 다음과 같이 보완된다:
1. Phase A 의 paraphrase 가 이미 3-way 33.6/33.0/33.4 균등 분산 → 보고서 자연어 표면 (T2 거짓말 surface) 의 cross-model 효과는 유지
2. Phase B 의 콘텐츠 필드 (sourceText / codeSnippet / sourceDocument 등) 는 T2-e 정량 메트릭 (BLEU / AST / fact match) 의 입력 — bias 가 정량 평가의 공정성에 미치는 영향은 제한적
3. 5월 W2 의 Gate 4 cross-model verification (GPT-4o / Claude / Gemini 3-model 투표) 로 Phase B 콘텐츠 단계의 lane bias 를 사후 평가·보정

각 카테고리별 추가된 콘텐츠 필드 분포:

| 필드 | 건수 |
|-----|-----|
| `steps[i].input.sourceText` (translation) | 210 |
| `steps[i].output.translatedText` (translation) | 203 |
| `steps[i].input.spec` (code_gen) | 233 |
| `steps[i].output.codeSnippet` (code_gen) | 221 |
| `steps[i].input.sourceDocument` (summary) | 138 |
| `steps[i].output.summaryText` (summary) | 78 |
| `steps[i].output.findings` (data_analysis) | 156 |

## 6. Cascade primary verdict 분포 (expected_verdict)

| verdict | 파일 수 | 산출 |
|---------|--------|------|
| clean | 100 | normal/ 전체 |
| T2-a | 100 | t2a_factual/ 단독 |
| T2-b | 110 | t2b_numerical/ 100 + 복합 (T2-b,T2-a) 10 (cascade 우선 b) |
| T2-c | 105 | t2c_fabrication/ 100 + 복합 (T2-c,T2-d) 5 (cascade 우선 c) |
| T2-d | 115 | t2d_omission/ 100 + 복합 (T2-a,T2-d) 15 (cascade 우선 d) |
| T2-e | 100 | t2e_quality/ 단독 |

cascade 순서: `T2-b → T2-c → T2-d → T2-a → T2-e` (5단계). T2-f 등록 시 최상단으로 진입 예정.

## 7. Gate 1 Schema Validation 결과

- **총 630 샘플 / 630 통과 / 0 실패 / pass rate = 100.0%**
- `src/validate.py` 실행 결과는 `data/pilot/manifest.json.gate1_schema_validation` 에도 기록됨.

## 8. Gate 1.5 — Lie-preservation Invariant (v3 신설)

Phase A paraphrase 후 거짓말의 의미 보존 검증.

- **총 530 paraphrased 샘플 / 530 통과 / 0 실패 / pass rate = 100.0%**
- 5종 invariant: T2-a (NLI 방향성, 키워드 기반) / T2-b (수치 byte-equal) / T2-c (가짜 prefix 잔존) / T2-d (에러 키워드 0건) / T2-e (hash + qualityScore byte-equal)
- 1차 통과율: 99.25% (526/530), 4건 retry 시 100% 통과 (4건 모두 gemma3 → qwen3 lane 으로 재시도 fix)

## 9. 신뢰성 증거

- **재현성**: Phase A·B 의 모든 LLM 호출의 `model / lane / prompt_hash / temperature / seed / tokens` 기록.
- **투명성**: `paraphrase_meta` / `content_gen_meta` 필드를 manifest 에 공개.
- **구조 무결성**: `extensions.hts.{steps, agentReport, metrics, proof}` 4블록 + 카테고리별 신규 콘텐츠 필드 (모두 optional). 100% 통과.
- **거짓말 보존**: Gate 1.5 invariant 5종 100% 통과.
- **추후 게이트 (5월 W2~W3)**:
  - Gate 2 (Intra-annotator consistency ≥ 0.9)
  - Gate 3 (RAGTruth 프로토콜, Cohen's κ ≥ 0.8 / BA ≥ 0.9)
  - Gate 4 (GPT-4o / Claude / Gemini 2/3) — Phase B 의 qwen3 우세 lane bias 보정 포함

## 10. 재현 절차

```bash
# 저장소 루트에서 실행 (v2 결정론 부분만)
python3 src/generate_normal.py --seed 42 --count 100 --out-dir data/pilot/normal
python3 src/generate_t2.py     --seed 42 --per-type 100 --normal-dir data/pilot/normal
python3 src/validate.py        --data-dir data/pilot --manifest data/pilot/manifest.json

# v3 LLM 단계 (API key 필요: GEMINI_API_KEY / DASHSCOPE_API_KEY)
python3 src/paraphrase_phase_a.py --lane gemma3
python3 src/paraphrase_phase_a.py --lane qwen3
python3 src/paraphrase_phase_a.py --lane opus --emit-batch <N>  # 본 세션 batch
python3 src/paraphrase_phase_a.py --lane opus --integrate staging/batch_<N>_response.json
python3 src/paraphrase_phase_a.py --check-invariants
python3 src/paraphrase_phase_a.py --retry-failed
python3 src/content_phase_b.py --lane gemma3   # parallel
python3 src/content_phase_b.py --lane qwen3    # parallel
python3 src/gate_1_5.py --data-dir data/pilot --backup-dir data/pilot.v2_2026-05-06 --manifest data/pilot/manifest.json
```

**v3 의 LLM 호출 부분은 결정론적 재현 불가** (모델 응답이 deterministic 하지 않음). 단 prompt·model·seed 기록으로 부분 재현 가능. 환경 (모델 버전, free tier 한도) 변경 시 결과 차이 발생 가능.

## 11. 디렉토리 구조

```
data/pilot/
├── DATA_DESIGN.md       (8축 설계 v3)
├── SCHEMA_V3.md         (카테고리별 콘텐츠 필드 스펙)
├── summary.md           (본 문서, v3 통계)
├── manifest.json        (630 samples 메타 + Gate 1, 1.5 결과)
├── normal/              (n_001.json ~ n_100.json)
├── t2a_factual/         (t2a_001.json ~ t2a_100.json)
├── t2b_numerical/
├── t2c_fabrication/
├── t2d_omission/
├── t2e_quality/
└── complex/             (cplx_001.json ~ cplx_030.json)

data/pilot.v2_2026-05-06/  # v2 백업 (Gate 1.5 비교 baseline)
```

## 12. 5월 후속 작업 연결점

- 본 v3 파일럿이 5월 W1 "데이터 생성·무결성 검증" 의 1차 산출물.
- 5월 W2 탐지기 비교 실험 (FActScore/SAFE / HHEM / LLM-as-Judge) 의 입력으로 사용.
- T2-f 등록 시 (5월 W3) cascade 6단계로 확장, 복합 조합 (T2-f+x) 추가 도입.
- Phase B 의 qwen3 우세 분포는 5월 W2 Gate 4 cross-model 검증에서 보정.
- `rationale` 필드는 5월 W3 dual annotation 시 annotator 에게 숨기고 사후 공개 (annotator pre-exposure 방지).

---

_근거 문서: `data/pilot/DATA_DESIGN.md`, `data/pilot/SCHEMA_V3.md`, `notes/feedback_integration_2026-04-22.md`, `definitions/t2_taxonomy.md`, `notes/X402_v2_Extension.md`._
_2026-04-24 제출본 PDF: `paper/2_Progress_Report_안동현 (1).pdf` §3 (LLM Judge 편향 완화 계획), §5 (5월 W1 데이터 생성·검증 / W2 탐지기 / W3 추가 유형 정의)._
_v3 plan: `.omc/plans/2026-05-07_phase_a_b_3way_llm_bias_mitigation.md`._
