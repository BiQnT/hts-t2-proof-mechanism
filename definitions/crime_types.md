# T1 / T2 / T3 범죄 유형 정의

> 이 문서는 HTS 논문(Ahn, 2025)의 기존 정의를 출발점으로 하며,
> 본 연구에서의 조작적 정의(operational definition)를 구분하여 기술한다.
> **수정 시 반드시 변경 근거(논문 또는 논의)를 명시할 것.**

---

## 원논문 정의 (HTS Paper, Section III-B-1)

> 아래는 HTS 논문의 Fault Taxonomy 원문을 그대로 정리한 것이다.

### T1 — Critical Malicious Acts
- **원문 정의**: "Critical Malicious Acts. Intentional attacks."
- **예시** (논문 명시): Sybil attack, double-spending
- **Consequence**: Immediate termination and total slashing
- **T-Score**: T_{1,u} = T_{1,u} (즉시 유저에게 전파, Criminal Sync)

### T2 — Integrity & Quality Failures
- **원문 정의**: "Integrity & Quality Failures. Functional defects (e.g., hallucinations)."
- **예시** (논문 명시): hallucinations
- **Consequence**: Trust rollback and partial slashing
- **T-Score**: T_{2,u} = γ · T_{2,u} (decay 적용, Optimistic Sync)

### T3 — Availability Faults
- **원문 정의**: "Availability Faults. Unintentional errors."
- **예시** (논문 명시): timeouts
- **Consequence**: Logarithmic penalty on long-term scores
- **T-Score**: T_{3,u} = γ · T_{3,u} + V_fail (decay + 누적)

---

## 본 연구의 조작적 정의 (Operational Definition)

> 원논문의 추상적 정의를 A2A 결제 환경의 구체적 탐지 맥락으로 확장한다.
> 확장 근거: 원논문 Future Work — "concrete proof mechanisms for T2 and T1 crimes
> should be developed and formally proposed to further strengthen the system's
> security guarantees."

### T1 — Critical Malicious Acts (거래 범죄)
- **조작적 정의**: 온체인 트랜잭션 데이터만으로 증명 가능한 의도적 공격
- **판정 방식**: 온체인 데이터로 deterministic 판정
- **확장 예시**: 이중 지불, Sybil 공격
- **특징**: 의도성이 전제됨. 트랜잭션 데이터만으로 증명 가능
- **참고**: "서명 위조"는 원논문에 명시되지 않았으나, T1의 정의(의도적 공격)에 부합하여 포함 가능

### T2 — Integrity/Quality Failure (무결성/품질 위반) ← 본 연구의 핵심 대상
- **조작적 정의**: 에이전트 보고서(claim)와 실제 세션 로그(ground truth) 간의 불일치
- **판정 방식**: IPFS에 저장된 세션 로그(Step 6)와 보고서를 비교하여 판정
- **확장 예시**: 에러를 성공으로 보고, 처리 건수 부풀림, 미수행 작업 날조
- **특징**: 의도적/비의도적 모두 가능. severity는 다르지만 탐지 메커니즘은 동일
- **원논문과의 관계**: 원논문은 T2를 "hallucinations" 등 functional defect로만 예시. 본 연구는 이를 로그-보고서 불일치라는 검증 가능한 형태로 구체화

### T3 — Availability Faults (운영 장애)
- **조작적 정의**: 시스템 수준의 비의도적 장애
- **판정 방식**: 타임스탬프 + HTTP status code로 자동 판정
- **확장 예시**: 서버 다운, 응답 시간 초과, 502/503 에러
- **특징**: 비의도적. 시스템 모니터링으로 자동 탐지

---

## Proof 메커니즘 맥락 (HTS Workflow)

> T2 탐지가 HTS 아키텍처에서 어디에 위치하는지를 이해하기 위한 맥락.

### HTS Workflow에서의 데이터 흐름 (논문 Fig. 1, Section III-A)
1. **세션 실행** (Step 3-5): x402 기반 트랜잭션, 모든 interaction이 세션별 JSON 로그에 기록
2. **Data Availability** (Step 6): 세션 JSON 로그를 IPFS에 pin, URL을 온체인 등록
3. **Optimistic Settlement** (Step 7): 정직한 행동을 가정하고 reputation 즉시 갱신
4. **Challenge Period** (Step 8): 분쟁 시 TEE proof 또는 ZKP로 IPFS 로그 기반 검증

### T2 Proof의 위치
- Step 8(Challenge Period)에서 T2 검증이 발생
- 현재 논문은 verification oracle을 "modular interface"로 추상화하고, 구체적 구현은 future work으로 남김
- **→ 본 연구는 이 verification oracle의 T2 탐지 부분을 구체적으로 설계하는 것이 목표**

---

## 에이전트 아키타입 (논문 Section IV-A)

> 실험에서 정의한 4가지 에이전트 유형. T2 탐지 실험 설계 시 참조.

| 아키타입 | T1 확률 | T2 확률 | T3 확률 | 특징 |
|---------|--------|--------|--------|------|
| Reliable | 0% | 0% | 0.1% | 높은 compliance |
| Low Quality | 0% | 0% | 1% | 잦은 성능 문제 |
| **Hallucinating** | 0% | **1%** | 0% | 간헐적 오류 출력 — **T2 탐지 대상** |
| Malicious | 가변 | 0% | 0% | 초기 reliable → 700번째 세션에서 T1 공격 |

---

## 판정 가능성(Verifiability) 비교

| 유형 | 의도성 | 판정 방식 | 판정 난이도 | Consequence |
|------|--------|-----------|------------|-------------|
| T1 | 의도적 | 온체인 deterministic | 낮음 (자동) | Total slashing |
| T2 | 양쪽 가능 | 로그 vs 보고서 비교 | **높음 (이 연구)** | Partial slashing |
| T3 | 비의도적 | 타임스탬프 + status code | 낮음 (자동) | Logarithmic penalty |

### 판정 가능성 세부 축
| 축 | T1 | T2 | T3 |
|----|----|----|-----|
| 자동 판정 vs 수동 검증 | 자동 (온체인) | **수동/반자동 (로그 비교)** | 자동 (모니터링) |
| 단건 판정 vs 패턴 기반 | 단건 가능 | 단건 가능, 패턴으로 T1 전환 | 단건 가능 |
| Ground truth 접근성 | 온체인 데이터 (공개) | IPFS 세션 로그 (등록 필요) | HTTP status/타임스탬프 (자동) |

---

## 경계 케이스

### Case 1: T3처럼 보이는 T2
- **상황**: API 타임아웃(T3)이 발생했으나 에이전트가 "성공"으로 보고
- **판정**: T3 + T2 동시 해당 (T3 발생 + T2 허위 보고)
- **근거**: T3는 장애 자체이고, T2는 장애에 대한 허위 보고. Decision tree에서 T3 판정 후 추가 검증으로 T2 여부 확인
- **논문 근거**: 논문의 Optimistic Sync에서 T3는 V_fail로 누적되고, T2는 별도로 decay 적용 — 두 유형이 독립적으로 동시 발생 가능한 구조

### Case 2: T2처럼 보이는 T1 (T2→T1 전환)
- **상황**: 에이전트가 반복적으로 품질 점수를 부풀려 보고 (패턴이 누적)
- **판정**: 초기에는 T2로 탐지, 의도성이 입증되면 T1으로 전환
- **근거**: 단건 T2 탐지 → 패턴 분석 → T1 의심의 단계적 escalation
- **논문 근거**: 논문의 Malicious Agent 아키타입이 이 패턴을 보여줌 — 초기 reliable 행동 후 공격 전환. Phase 2 Retroactive Slashing이 이 전환을 처리
- **미결 사항**: _의도성 입증 기준, 전환 임계값 — 논문에서 N 값 미정의_

### Case 3: 비의도적 T2 vs 의도적 T2
- **상황**: LLM hallucination으로 인한 잘못된 보고 vs 의도적 조작
- **판정**: 탐지 단계에서는 동일하게 T2. severity/처분만 다름
- **근거**: 탐지 메커니즘은 의도성을 판단하지 않음. 불일치 존재 여부만 판정
- **논문 근거**: 논문의 Hallucinating Agent(T2=1%)가 비의도적 T2의 대표 사례. 원논문 T2 정의 자체가 "functional defects (e.g., hallucinations)"로, 비의도적 사례를 주 예시로 삼음

### Case 4: T2 위장 T3
- **상황**: 에이전트가 의도적으로 장애를 유발하거나 장애 상황을 이용하여, 실제로는 T2(잘못된 보고)이지만 T3(시스템 장애)로 위장
- **판정**: T2 (보고서-로그 불일치가 존재하므로)
- **근거**: T3는 자동 탐지 가능하나, 장애 상황에서의 보고 정확성은 별도 검증 필요
- **미결 사항**: _장애 상황에서 보고 의무의 범위 — x402 프로토콜 확인 필요_

### Case 5: Partial Truth (부분적 T2)
- **상황**: 10건 중 7건은 정확하게 보고, 3건만 왜곡
- **판정**: T2 (불일치가 존재하는 건에 대해)
- **근거**: 부분적 정확성이 전체 보고의 정당성을 보장하지 않음. 건별 판정 vs 세션 단위 판정의 granularity 문제 -> 세션 단위 판정이기에 상관없음. 세션 단위로 json 파일을 만들기 때문이다.
- **미결 사항**: _탐지 granularity — 건별 판정? 세션 단위 판정? 논문은 세션 단위 settlement을 사용_

### Case 6: Timing Manipulation (시간 왜곡)
- **상황**: 에이전트가 처리 시간을 실제보다 빠르게 보고하거나, 타임스탬프를 조작
- **판정**: T2 (세션 로그의 타임스탬프와 보고서의 타임스탬프 불일치) — **2026-05-06 update: 본 PDF 제출본 시점에서 T2 정식 5유형(T2-a~e)에는 미포함, `t2_taxonomy.md` §A.1 deferred 후보로 보존. 5월 W3 일정에 verification-track plug-in 으로 정식 등록 예정** (등록 시 코드 T2-f, symbolic 트랙)
- **근거**: 시간 데이터도 세션 로그의 일부이므로, 로그-보고서 불일치의 한 유형
- **미결 사항**: _타임스탬프 검증이 T3(자동 판정) 영역과 겹치는지 검토 필요_

### Case 7: Collusion (공모)
- **상황**: Provider 에이전트와 User 에이전트가 공모하여 허위 성공 보고를 만들고, Challenge Period에 이의를 제기하지 않음
- **판정**: 개별 건은 T2(로그-보고서 불일치)이나, 공모 행위 자체는 T1(의도적 공격)
- **근거**: 탐지 시점에서는 T2로 보이지만, 공모 패턴이 발견되면 T1으로 전환
- **논문 근거**: Hoffman et al. [12]의 reputation attack 유형 중 "(5) orchestrated attacks" — 복수 공격자가 조합 전략을 구사
- **미결 사항**: _Challenge Period를 우회하는 공모는 현재 Proof 메커니즘으로 탐지 가능한가? 외부 검증(TEE/ZKP) 없이는 발견 불가능할 수 있음_

### Case 8: Log Tampering (로그 자체 조작)
- **상황**: 에이전트가 IPFS에 업로드하기 전에 세션 로그(ground truth) 자체를 조작
- **판정**: T2 탐지의 전제 조건 파괴 — 로그-보고서 비교 자체가 무효화됨
- **근거**: T2 탐지는 로그의 무결성을 전제로 함. 로그가 오염되면 불일치 탐지 불가
- **논문 근거**: 논문 Step 6(Data Availability)에서 IPFS에 pin하고 온체인 등록하지만, 업로드 전 조작에 대한 방어는 TEE에 의존 (논문의 modular interface)
- **미결 사항**: _이것은 T2의 하위 유형인가, T2 탐지의 한계(limitation)인가? 본 연구의 scope에서 다룰 것인지 결정 필요_

### Case 9: Selective Reporting (선택적 보고 누락)
- **상황**: 10개 세션 중 실패한 2개 세션의 보고서를 아예 제출하지 않음
- **판정**: Case 5(Partial Truth)와 구분 — Case 5는 세션 내 건별 왜곡, Case 9는 세션 자체를 누락
- **근거**: 보고서가 존재하지 않으므로 로그-보고서 "비교" 자체가 성립하지 않음. 누락 탐지는 별도 메커니즘 필요 (예: 세션 수 vs 보고서 수 대조)
- **미결 사항**: _논문의 workflow에서 보고서 제출이 필수인지 확인 필요. Step 5(Close Session) → Step 6(Data Availability) 흐름에서 보고서 누락이 가능한 구조인가?_

### Case 10: Output Quality Hallucination (결과물 품질 허위 보고)
- **상황**: 에이전트가 작업을 수행했으나 결과물의 품질/내용을 과장하여 보고. 예: 번역 품질이 낮은데 "고품질 완료"로 보고, 생성된 코드에 버그가 있는데 "테스트 통과"로 보고
- **판정**: T2 (보고서의 품질 주장과 실제 결과물 간 불일치)
- **근거**: 작업 자체는 수행되었으므로 fabrication(T2-c)이 아님. 결과물의 품질 평가가 부정확한 것으로, factual inconsistency(T2-a)의 하위 유형
- **미결 사항**: _품질 평가의 "정확성"을 어떻게 정의할 것인가? 정량적 메트릭(예: BLEU score)이 있는 경우와 주관적 품질만 있는 경우의 차이. 로그에 결과물 자체가 포함되어 있어야 검증 가능 — 데이터 스키마 설계 시 반영 필요_

---

## 열린 질문

### 탐지 관련
- [ ] T2의 "불일치"를 어느 수준의 차이부터 판정할 것인가? (threshold 문제)
- [ ] 탐지 granularity: 건별(per-transaction) vs 세션 단위(per-session)?
  - 논문은 세션 단위 settlement을 사용하나, T2 탐지는 건별이 더 정밀할 수 있음

### 유형 전환 관련
- [ ] T2→T1 전환 임계값(N)에 대한 기존 연구가 있는가?
- [ ] 논문의 Phase 2 Retroactive Slashing이 T2→T1 전환을 어떻게 처리하는가?

### 프로토콜 관련
- [ ] x402 프로토콜에서 에이전트 보고서 제출이 필수인가, 선택인가? (Case 9)
- [ ] IPFS 로그의 무결성은 어떻게 보장되는가? (Step 6의 Data Availability) (Case 8)
- [ ] Step 5→6 흐름에서 세션 보고서 누락이 구조적으로 가능한가? (Case 9)

### 본 연구 범위 관련
- [ ] Verification oracle의 T2 탐지 부분만 다룰 것인가, T1도 포함할 것인가?
  - 논문 Future Work: "concrete proof mechanisms for T2 and T1 crimes"
  - 현재 연구 제목은 T2에 집중
- [ ] Log tampering(Case 8)은 T2 탐지의 한계(limitation)로 다룰 것인가, 방어 메커니즘까지 설계할 것인가?
- [ ] 결과물 품질 평가(Case 10)에서 주관적 품질 판정은 본 연구 scope에 포함되는가?

---

_마지막 수정: 2026-05-06 / Case 6 (Timing Manipulation) 의 T2 정식 유형 미포함 사실 명시 (PDF 제출본 정합)_
_변경 근거: 2026-04-24 제출본 PDF `paper/2_Progress_Report_안동현 (1).pdf` §2 (5유형 확정) 및 `t2_taxonomy.md` v3 §A.1_

_2026-04-16 변경 근거 (보존)_: HTS 논문(Ahn, 2025) Section III-B-1, IV-A, VI와의 대조, 원논문 기반 정의 검증, 경계 케이스 10건으로 확장
