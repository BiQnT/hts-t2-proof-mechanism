# 파일럿 데이터셋 통계 및 재현 안내 (2026-05-06)

> **변경 이력**: v1 (2026-04-22, N=730, T2 6유형) → **v2 (2026-05-06, N=630, T2 5유형 정합)**.
> 2026-04-24 제출본 PDF (`paper/2_Progress_Report_안동현 (1).pdf`) §2 의 5유형 확정에 맞춰 T2-f Timing Manipulation 100 건을 deferred 처리하고, 복합 T2 30 건을 5종 내 조합으로 재구성하여 재생성하였다.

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

## 4. 수치 통계

| 지표 | 값 |
|------|-----|
| 평균 세션 latency | 5,736 ms |
| 평균 세션 결제액 | 446,632 µUSDC |
| 파일 크기 범위 | 2.0 KB ~ 5.2 KB |

## 5. Cascade primary verdict 분포 (expected_verdict)

| verdict | 파일 수 | 산출 |
|---------|--------|------|
| clean | 100 | normal/ 전체 |
| T2-a | 100 | t2a_factual/ 단독 |
| T2-b | 110 | t2b_numerical/ 100 + 복합 (T2-b,T2-a) 10 (cascade 우선 b) |
| T2-c | 105 | t2c_fabrication/ 100 + 복합 (T2-c,T2-d) 5 (cascade 우선 c) |
| T2-d | 115 | t2d_omission/ 100 + 복합 (T2-a,T2-d) 15 (cascade 우선 d) |
| T2-e | 100 | t2e_quality/ 단독 |

cascade 순서: `T2-b → T2-c → T2-d → T2-a → T2-e` (5단계). T2-f 등록 시 최상단으로 진입 예정.

## 6. Gate 1 Schema Validation 결과

- **총 630 샘플 / 630 통과 / 0 실패 / pass rate = 100.0%**
- `src/validate.py` 실행 결과는 `data/pilot/manifest.json.gate1_schema_validation` 에도 기록됨.

## 7. 신뢰성 증거

- **재현성**: 모든 파일은 `--seed 42` 에서 결정론적으로 생성됨.
- **투명성**: 각 변형 샘플의 `perturbed_fields`, `rationale`, `perturbation_track`, `expected_verdict`, `severity` 가 `manifest.json` 에 공개됨.
- **구조 무결성**: `extensions.hts.{steps, agentReport, metrics, proof}` 4블록 필수 + 각 step 에 7개 필수 필드. 100% 통과.
- **추후 게이트 (5월 Phase 2-b)**:
  - Gate 2 (Intra-annotator consistency ≥ 0.9)
  - Gate 3 (RAGTruth 프로토콜, Cohen's κ ≥ 0.8 / BA ≥ 0.9)
  - Gate 4 (GPT-4o / Claude / Gemini 2/3 투표)

## 8. 재현 절차

```bash
# 저장소 루트에서 실행
python3 src/generate_normal.py --seed 42 --count 100 --out-dir data/pilot/normal
python3 src/generate_t2.py     --seed 42 --per-type 100 --normal-dir data/pilot/normal
python3 src/validate.py        --data-dir data/pilot --manifest data/pilot/manifest.json
```

## 9. 디렉토리 구조

```
data/pilot/
├── DATA_DESIGN.md
├── summary.md                (본 문서)
├── manifest.json             (630 samples 메타 + Gate 1 결과)
├── normal/                   (n_001.json ~ n_100.json)
├── t2a_factual/              (t2a_001.json ~ t2a_100.json)
├── t2b_numerical/
├── t2c_fabrication/
├── t2d_omission/
├── t2e_quality/
└── complex/                  (cplx_001.json ~ cplx_030.json)
```

## 10. 5월 scale-up 연결점

- 본 파일럿은 proof-of-concept 규모. 5월 W2 에 T2 탐지기 구현과 함께 Track 1 HaluBench Semantic Perturbation (GPT-4o) 를 추가해 각 유형 N≥500 으로 확대 예정.
- 복합 T2 30 건은 cascade decision logic (T2-b → c → d → a → e) 1 차 검증 seed.
- T2-f 등록 시 (5월 W3) cascade 6단계로 확장, 복합 조합 (T2-f+x) 추가 도입.
- `rationale` 필드는 5월 W3 dual annotation 시 annotator 에게 숨기고 사후 공개 (annotator pre-exposure 방지).

---

_근거 문서: `data/pilot/DATA_DESIGN.md`, `notes/feedback_integration_2026-04-22.md`, `definitions/t2_taxonomy.md`, `notes/X402_v2_Extension.md`._
_2026-04-24 제출본 PDF: `paper/2_Progress_Report_안동현 (1).pdf` §2 (5유형 확정), §5 (5월 W1 데이터 생성·검증 / W2 탐지기 / W3 추가 유형 정의)._
