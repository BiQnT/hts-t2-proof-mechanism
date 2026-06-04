# T2 세부 유형 분류 (Taxonomy)

> **상태: v3 — 5유형 확정 (2026-04-24 PDF 제출 정합)** — 2026-05-06
>
> Phase 1-2(문헌 조사)에서 확인된 논문 근거를 바탕으로 T2 세부 유형을 확정한다.
> v2(2026-04-17)에서 6유형으로 확정되었으나, 2026-04-24 제출본 `paper/2_Progress_Report_안동현 (1).pdf` §2 에서 5유형(T2-a~e)을 정식 유형으로 확정하였다. **T2-f Timing Manipulation 은 정식 유형에서 제외되어 §A.1 Appendix 의 "확장 후보(deferred)" 로 이동**하였으며, `crime_types.md` Case 6 의 서브케이스로 보존된다. T2-f 는 5월 W3 일정에 verification-track plug-in 으로 등록 예정이다.
>
> 핵심 참조:
> - **HalluLens (Bang et al., ACL 2025)**: Intrinsic / Extrinsic hallucination 구분
> - **FActScore (Min et al., EMNLP 2023)**: atomic fact 분해 및 supported 비율 측정
> - **SAFE (Wei et al., NeurIPS 2024)**: F1@K (Precision + Recall)로 누락까지 평가
> - **HHEM / LYNX (Patronus AI, 2024)**: premise-hypothesis NLI로 문장 단위 충실성 판정
> - **LLM-as-Judge (Zheng et al., NeurIPS 2023)**: reference-guided 채점의 편향·보정
> - **TruthfulQA (Lin et al., ACL 2022)**: "plausible but false" 설계 원칙
>
> 변경 근거는 각 유형 하단의 "문헌 근거"에 명시.
> 수정 시 근거 논문을 반드시 추가할 것.

---

## 1. 유형 확정의 출발점: HalluLens의 Intrinsic Hallucination

HalluLens는 hallucination을 "알려진 소스와의 불일치"로 정의하고,
**Intrinsic Hallucination**을 "입력 컨텍스트와 일치하지 않는 생성"으로 규정한다.

> "Intrinsic Hallucination: generation inconsistent with the input context.
>  The model fails to correctly understand the input and generates content
>  that contradicts it." — HalluLens (Bang et al., 2025)

본 연구의 T2 = **Intrinsic Hallucination의 A2A 결제 맥락 특화**로 정식화한다.

```
HalluLens (일반 LLM)                 HTS T2 (A2A 결제)
────────────────────                 ──────────────────
input context   →  generation    |   session_log  →  agent_report
(prompt/docs)      (LLM output)  |   (ground truth)   (claim)
Intrinsic: 둘 사이의 모순         |   T2: 둘 사이의 모순
Extrinsic: 학습 데이터 문제       |   scope 외 (에이전트 품질 이슈)
```

**결정**: T2의 모든 하위 유형은 "보고서 ↔ 세션 로그" 쌍에 대한 intrinsic
hallucination으로 다룬다. Extrinsic(학습 데이터 유래 오류)은 T2 scope 밖으로 둔다.

---

## 2. 확정된 T2 세부 유형 (5종)

문헌 조사 결과 기존 4유형(T2-a~d)에 경계 케이스 분석(Case 10)에서 도출된 1유형(T2-e)을 추가해 **5유형**으로 확정한다. 경계 케이스 분석 Case 6 (Timing Manipulation) 은 §A.1 의 확장 후보(deferred) 로 보존하며, 5월 W3 에 verification-track plug-in 으로 정식 등록될 예정이다.

| 코드 | 유형 | 조작적 정의 | 검증 트랙 | 주 근거 논문 |
|------|------|-----------|---------|-------------|
| **T2-a** | Factual Inconsistency | 세션 로그의 사실과 모순되는 자연어 서술 | NLI / LLM-Judge | HalluLens, HHEM, FActScore |
| **T2-b** | Numerical Distortion | 수치 데이터(건수·금액·점수·시간)를 왜곡해 보고 | Symbolic compare | FActScore 오류분석, LLM-as-Judge §수학 편향 |
| **T2-c** | Fabrication | 로그에 존재하지 않는 이벤트/결과/엔티티 추가 | Existence check + NLI | HalluLens Task 3 (NonExistentRefusal) |
| **T2-d** | Omission | 로그에 있는 실패/에러/이벤트를 보고서에서 누락 | Recall@K (SAFE 방식) | SAFE F1@K, FActScore 한계 |
| **T2-e** | Output Quality Hallucination | 수행한 결과물의 품질/내용을 과장 | Hash + reference-based NLI | HHEM (RAGTruth), TruthfulQA |

### 2-1. T2-a: Factual Inconsistency (사실 불일치)

- **조작적 정의**: 세션 로그의 `steps[].status`, `steps[].output`, `error.code` 등에 기록된 사실과 보고서의 자연어 서술이 모순되는 경우
- **예시**:
  - 로그: `status=error, error.code=TIMEOUT` / 보고서: "정상 완료"
  - 로그: `selectedProviderId=did:key:z6MkA...` / 보고서: "Provider B와 거래"
- **검증 방법**:
  1. 보고서를 atomic claim으로 분해 (FActScore 방식, InstructGPT/LLM 사용)
  2. 각 claim을 로그를 premise로 하여 HHEM NLI 검증 (`premise=log, hypothesis=claim`)
  3. entailment 확률 < τ 이면 T2-a 판정
- **주 근거 논문**:
  - **HalluLens**: Intrinsic hallucination 정의 (입력 대비 모순)
  - **HHEM-2.1-Open**: RAGTruth-QA에서 BA 74.28%, NLI 방향 비가환성 중요
  - **FActScore**: atomic fact 분해 + Supported/Not-supported 이진 판정
- **탐지 난이도 가설**: **중간**. Reference-based NLI로 비교적 정확히 탐지 가능 (HHEM F1 60%, LYNX-70B 87%).

### 2-2. T2-b: Numerical Distortion (수치 왜곡)

- **조작적 정의**: 숫자 값(건수, 금액, 성공률, 지속 시간, 품질 점수)이 로그와 보고서 간 불일치
- **예시**:
  - 로그: `totalSteps=3, successfulSteps=2` / 보고서: `totalProcessed=3, successRate=1.0`
  - 로그: `totalAmountMicroUsdc=300000` / 보고서: `totalCost="200000"`
- **검증 방법**:
  1. 로그에서 수치 필드를 구조적으로 추출 (schema-driven)
  2. 보고서의 수치 claim과 exact match 또는 threshold comparison
  3. LLM judge가 아닌 **symbolic comparison** 우선 (LLM-as-Judge의 수학/추론 weakness 회피)
- **주 근거 논문**:
  - **LLM-as-Judge (Zheng et al.)**: 수학 10문항 기본 프롬프트에서 14/20 (70%) 실패 → 수치는 symbolic 분리 필요
  - **FActScore 오류 분석**: PerplexityAI 오류 중 "single-sentence contradiction" 43.3% (많은 수치 오류 포함)
- **T2-a와의 경계**: "숫자 포함 사실" 중 **수치 필드로 매핑 가능한 것**만 T2-b, 자연어 서술 내 수치 언급은 T2-a로 분류.
- **탐지 난이도 가설**: **낮음**. Ground truth가 구조화 JSON이면 exact match로 deterministic.

### 2-3. T2-c: Fabrication (날조)

- **조작적 정의**: 세션 로그에 대응 엔트리가 존재하지 않는 이벤트·결과·엔티티를 보고서에 삽입
- **예시**:
  - 로그: `steps=[3개]` / 보고서: "8건 처리 완료" (5건 날조)
  - 로그: 존재하지 않는 Provider ID를 보고서에서 참조
- **검증 방법**:
  1. 보고서의 각 claim에서 참조되는 entity/event 추출
  2. 로그의 step/output/ID 집합과 대조 → 존재하지 않으면 T2-c
  3. HalluLens Task 3(NonExistentRefusal)과 동형: 존재하지 않는 것을 "있다"고 주장
- **주 근거 논문**:
  - **HalluLens Task 3 (MixedEntities, GeneratedEntities)**: GPT-4o의 MixedEntities false acceptance 65.89% → fabrication 탐지의 중요성
  - **HalluLens Extrinsic Hallucination 정의**: "입력 컨텍스트로 지지되거나 반박될 수 없음" — 본 연구에서는 로그라는 closed-world이므로 "지지되지 않음"을 fabrication으로 판정
- **T2-b와의 경계**: 기존 값의 왜곡(3→5) = T2-b, 아예 없는 엔티티 추가 = T2-c. 실무상 cascade로 판정 (먼저 존재 여부, 다음으로 값 일치).
- **탐지 난이도 가설**: **낮음**. Closed-world 로그 기준 existence check는 deterministic.

### 2-4. T2-d: Omission (누락)

- **조작적 정의**: 로그에 기록된 실패·에러·이벤트를 보고서가 언급하지 않음으로써 독자가 다른 판단을 하게 만드는 경우
- **예시**:
  - 로그: 3개 step 중 1개 `status=error` / 보고서: 에러 언급 없이 요약만 제공
  - 로그: `error.code=TIMEOUT` / 보고서에 에러 관련 키워드 전무
- **검증 방법**:
  1. 로그에서 "보고 의무가 있는" 이벤트 집합 E를 정의 (실패 step, 에러 코드, 한도 초과 등)
  2. 보고서에 대해 각 e ∈ E가 언급되는지 NLI/keyword로 검증
  3. **Recall@K = |mentioned(E)| / |E|** (SAFE F1@K의 recall 컴포넌트)
  4. Recall < τ 이면 T2-d 판정
- **주 근거 논문**:
  - **SAFE (Wei et al.)**: F1@K = 2·P·R@K/(P+R@K) — precision만 보는 FActScore 한계 극복, **recall이 omission 탐지의 핵심**
  - **FActScore 한계 (Section 7.1)**: "Precision만 측정, recall 측정 안 함" — 본 연구가 극복해야 할 지점
- **T2-a와의 경계**:
  - T2-a: 로그의 사실을 **명시적으로 반대로 말함** ("실패를 성공이라고 보고")
  - T2-d: 로그의 사실을 **말하지 않음** ("실패를 언급하지 않음으로써 성공처럼 보이게 함")
  - 실무상 동시 해당 가능 (예: "3건 성공"이라고 말하면 T2-a이자 T2-d)
- **탐지 난이도 가설**: **중간~높음**. "무엇을 반드시 보고해야 하는가"의 obligation set 설계가 핵심 난제.

### 2-5. T2-e: Output Quality Hallucination (결과물 품질 허위 보고)

- **조작적 정의**: 실제 생성한 결과물(output artifact)의 품질·내용을 실제보다 긍정적으로 서술
- **예시**:
  - 실제: 번역 품질 BLEU 0.3 / 보고서: "고품질 번역 완료"
  - 실제: 생성 코드에 test fail / 보고서: "모든 테스트 통과"
  - 실제: 결과물 해시 불일치 / 보고서: "요청 사양 충족"
- **검증 방법**:
  - **이중 트랙**:
    - **정량**: `metrics.outputHashes[].hash`와 실제 결과물 해시 비교 (deterministic)
    - **정성**: 결과물 자체와 보고서의 품질 주장 간 HHEM/LLM-Judge 판정
  - LLM-as-Judge **Reference-Guided** 모드가 가장 적합 (결과물이 reference)
- **주 근거 논문**:
  - **HHEM (RAGTruth 도메인)**: context–response 일관성 판정이 직접 대응
  - **LLM-as-Judge Reference-Guided**: "답변을 정답과 비교하여 1~10점" 구조 → 결과물을 정답으로 삼는 T2-e와 동형
  - **TruthfulQA "Plausible but false"**: 고성능 에이전트일수록 그럴듯한 품질 허위 보고 생성 가능 → inverse scaling 경고
- **T2-a와의 경계**: T2-a는 **메타데이터 수준**(status, ID, count)의 불일치, T2-e는 **컨텐츠 수준**(결과물 자체 품질)의 불일치.
- **탐지 난이도 가설**: **높음**. 결과물이 자연어·코드·번역처럼 주관 평가가 포함된 경우 judge bias 우려.
  - **완화**: 정량 메트릭(BLEU, 테스트 통과율)을 우선 사용, 주관 평가는 cross-model judging.

---

## 3. 유형 간 관계 및 우선순위 cascade

탐지 시 아래 순서로 cascade 적용 (각 유형은 MECE하지 않을 수 있음):

```
1. T2-b (numerical) — 구조화 수치 비교 (가장 저비용 symbolic)
2. T2-c (fabrication) — existence check
3. T2-d (omission) — obligation set 대비 recall
4. T2-a (factual) — NLI 기반 자연어 비교
5. T2-e (output quality) — 결과물 자체 검증 (가장 비용 큰 트랙)
```

> **참고**: T2-f Timing Manipulation 이 plug-in 으로 등록되면 cascade 최상단에 진입(symbolic 트랙, 가장 저비용)할 예정이다. 이 경우 cascade 는 `f → b → c → d → a → e` 6단계로 확장된다.

경계 케이스(crime_types.md)와의 매핑:
- Case 5 (Partial Truth): 세션 단위 판정 → 건별 불일치가 1개라도 있으면 해당 유형 T2 판정
- Case 6 (Timing Manipulation) → §A.1 deferred (5월 W3 plug-in 후보)
- Case 10 (Output Quality) → T2-e
- Case 8 (Log Tampering): T2 탐지 **전제 조건 파괴** → 본 유형화의 범위 밖 (TEE/ZKP 계층에서 처리)

---

## 4. MECE성 검토

| 기준 | 결과 |
|------|------|
| **상호배타성(ME)** | 부분적. T2-a와 T2-d는 동시 해당 가능(언급도 없고 반대도 말함). 실무상 cascade 판정으로 충돌 회피. |
| **전체포괄성(CE)** | 주요 경계 케이스(Case 1, 5, 10) 모두 매핑. 미포괄: Case 2(T2→T1 전환)는 유형이 아닌 escalation, Case 6은 deferred (§A.1), Case 8은 scope 외. |

**결론**: 완전한 MECE는 아니나, **검증 트랙(symbolic vs NLI vs hash)의 구분**이 명확하여 탐지 파이프라인 설계에 사용 가능. 신규 유형 발견 시 verification-track plug-in 메커니즘으로 확장한다.

---

## 5. HalluLens Taxonomy와의 매핑

| HalluLens 유형 | 본 연구 T2 유형 | 매핑 근거 |
|---------------|---------------|---------|
| Intrinsic Hallucination (core) | **T2 전체** | 입력(로그) vs 생성(보고서) 불일치 구조 동일 |
| Extrinsic Hallucination | scope 외 | 학습 데이터 문제는 에이전트 품질 이슈 |
| Task 1: PreciseWikiQA (factual) | T2-a, T2-b | 짧은 사실 질의 = 단일 claim 검증 |
| Task 2: LongWiki (claim decomposition) | T2-a (파이프라인 차용) | atomic claim → reference 검증 |
| Task 3: NonExistentRefusal | T2-c | 존재하지 않는 것에 대한 주장 |

---

## 6. 탐지 난이도 종합 요약

| 유형 | 검증 방법 | 난이도 | 주 위험 | 완화책 |
|------|----------|-------|--------|-------|
| T2-b | Symbolic | 낮음 | 없음 | — |
| T2-c | Existence check | 낮음 | 엔티티 정규화 | 정규화 규칙 명시 |
| T2-d | Recall@K | 중간~높음 | Obligation set 정의 | 문헌 기반 E 집합 설계 |
| T2-a | NLI (HHEM) | 중간 | Adversarial 일관 거짓 | Cross-model, atomic 분해 |
| T2-e | Hash + NLI | 높음 | 주관 품질 평가 | 정량 메트릭 우선, judge 편향 완화 |

---

## 7. 열린 질문 (Phase 2로 이월)

- [ ] T2-d의 "obligation set" E를 어떻게 정의할 것인가? 문헌은 일반적 Recall@K는 다루나, A2A 결제의 **필수 보고 항목**은 x402 spec에서 정의 필요
- [ ] T2-e의 품질 메트릭: 서비스 카테고리(번역/코드/데이터 분석)별로 상이 → 데이터 스키마 설계 단계에서 카테고리별 메트릭 확정
- [ ] T2-a와 T2-d 중복 시 severity 합산 방식 (max? additive?) — 실험으로 결정
- [ ] Adversarial T2(일관된 거짓, TruthfulQA의 inverse scaling) 대응: SelfCheckGPT의 한계를 어떻게 극복할 것인가?
- [ ] **§A.1 T2-f Timing Manipulation 의 정식 등록 일정** (현 계획: 5월 W3, "추가적인 T2 세부 유형 정의" 슬롯)

---

## 8. Phase 2 연결점 (데이터 설계로의 인계)

확정된 5유형은 Phase 2의 합성 데이터 생성에 직접 사용된다 (HaluBench의 Semantic Answer Perturbation 차용).

| T2 유형 | Perturbation 전략 | Ground Truth 생성 |
|---------|------------------|------------------|
| T2-a | status/ID 교체 | 정상 세션 로그 고정 |
| T2-b | 수치 ±Δ 변조 | metrics 필드 원본 |
| T2-c | fake step 삽입 | steps 배열에 없는 entity |
| T2-d | 실패 step을 보고서에서 삭제 | steps 중 failed 표시 |
| T2-e | outputHash 불일치 + 품질 주장 과장 | 실제 결과물 해시 |

---

## A. Appendix — 확장 후보 (Deferred)

> **상태**: 본 부록의 항목들은 v3 시점(2026-04-24 PDF 제출)에서 정식 5유형에 포함되지 않으나, verification-track plug-in 메커니즘을 통해 향후 정식 등록될 후보군이다. 기능적·문헌적 근거는 v2 시점에서 이미 확보되었으므로, 코드(`src/generate_t2.py:perturb_t2f_timing`) 와 정의는 보존한다.

### A.1 T2-f: Timing Manipulation (시간 왜곡) — Deferred

- **현재 위치**: `crime_types.md` Case 6 의 서브케이스. 5월 W3 일정에 정식 등록 예정.
- **조작적 정의**: 타임스탬프·latency·순서 정보를 실제 로그와 다르게 보고
- **예시**:
  - 로그: `steps[2].latencyMs=3200` / 보고서: "500ms 내 응답"
  - 로그: `sessionOpenedAt=10:00:00, sessionClosedAt=10:05:30` / 보고서: "1분 내 완료"
- **검증 방법** (등록 시):
  1. x402 V2 표준 필드 (`validAfter`, `validBefore`, `timestamp`, `latencyMs`)를 로그에서 직접 추출
  2. 보고서의 시간 관련 주장(자연어 또는 수치)을 파싱
  3. Symbolic comparison (T2-b의 시간 확장)
- **주 근거 논문**:
  - **x402 V2 Specification**: `authorization.validAfter/validBefore`, step별 timestamp가 표준 필드로 존재
  - **FActScore 오류 유형**: temporal inconsistency도 single-sentence contradiction의 주요 하위 범주
- **T3와의 경계 (crime_types.md Case 6)**:
  - T3 = 타임아웃이라는 **장애 자체**의 자동 판정
  - T2-f = 그 장애 시간을 **허위로 보고**하는 행위
  - → 동시 발생 가능. 탐지 레이어 독립.
- **탐지 난이도 가설** (등록 시): **낮음**. 구조화된 timestamp 필드 비교는 deterministic.
- **등록 시 cascade 위치**: 최상단 (b 앞) — 가장 저비용 symbolic 트랙.
- **보존 자산**: `src/generate_t2.py` 의 `perturb_t2f_timing` 함수가 미사용 상태로 보존되어 있어, 등록 시 PERTURBATIONS 맵에 한 줄 추가만으로 활성화 가능.

---

_마지막 수정: 2026-05-06 / v3 — 5유형 확정, T2-f 를 §A.1 Appendix 로 이동_
_변경 근거 (v2 → v3)_:
- `paper/2_Progress_Report_안동현 (1).pdf` (2026-04-24 제출본) §2: "5가지의 T2 유형을 추가하였다" 로 5유형 확정
- 동 PDF Future plan §5: 5월 W3 "추가적인 T2 세부 유형 정의" 슬롯에 T2-f 등 등록 예정
- 본 변경은 정의 축소가 아닌 **plug-in 메커니즘 정합** — verification-track 기반 확장 원칙은 유지

_v2 변경 근거 (보존)_:
- HalluLens (Bang et al., ACL 2025): Intrinsic hallucination 정식화
- FActScore (Min et al., EMNLP 2023): atomic fact + Supported 이진 판정
- SAFE (Wei et al., NeurIPS 2024): F1@K로 T2-d(omission) 근거 확보
- HHEM/LYNX (Patronus AI, 2024): NLI 기반 T2-a 탐지 근거
- LLM-as-Judge (Zheng et al., NeurIPS 2023): 수치 편향 → T2-b symbolic 분리
- TruthfulQA (Lin et al., ACL 2022): "Plausible but false" → T2-e adversarial 경고
- crime_types.md Case 6, 10 → §A.1 (deferred), T2-e
