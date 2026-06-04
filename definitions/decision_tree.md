# T1 / T2 / T3 분류 Decision Tree

> **상태: v3 — 5유형 정합 (2026-04-24 PDF 제출본 §2 와 일치)** — 2026-05-06
>
> v2(2026-04-16, 6유형) 에서 T2-f Timing Manipulation 분기를 제거하였다. T2-f 는 `t2_taxonomy.md` §A.1 Appendix 의 deferred 후보로 보존되며, 5월 W3 plug-in 등록 시 본 트리의 "그 외 케이스" 분기에 자동 매핑된다.

---

## 1단계: 주 분류 (Primary Classification)

```mermaid
flowchart TD
    A[Anomaly 발생] --> B{시스템 수준 장애인가?}
    B -->|YES| C{타임스탬프 + HTTP status로\n자동 확인 가능?}
    C -->|YES| D[T3]
    C -->|NO| E{온체인 데이터로\n T1 수준의 위반 증명 가능?}
    B -->|NO| E
    E -->|YES| F[T1]
    E -->|NO| G{보고서와 세션 로그 간\n불일치 존재?}
    G -->|YES| H[T2]
    G -->|NO| I{보고서가 제출되었는가?}
    I -->|NO| J[보고 누락 — 별도 검증 필요]
    I -->|YES| K[정상]
```

### 판정 기준 상세

| 분기점 | 판정 기준 | 데이터 소스 |
|--------|----------|------------|
| 시스템 수준 장애? | HTTP 5xx, 타임아웃, 서버 미응답 | 시스템 모니터링, status code |
| 온체인 증명 가능? | 이중 지불, Sybil 패턴 등 트랜잭션 분석 | 블록체인 트랜잭션 데이터 |
| 로그-보고서 불일치? | IPFS 세션 로그(Step 6)와 보고서 비교 | IPFS 로그 + 에이전트 보고서 |
| 보고서 제출 여부? | 세션 수 vs 보고서 수 대조 | 세션 기록 + 보고서 목록 |

---

## 2단계: 경계 케이스 검증 (Post-Classification)

### T3 판정 후 추가 검증

```mermaid
flowchart TD
    T3[T3 판정됨] --> A{에이전트가 T3 상황을\n'성공'으로 보고했는가?}
    A -->|YES| B[T3 + T2 동시 해당 -> T3처럼 보이는 T2]
    A -->|NO| C{에이전트가 장애를\n의도적으로 유발했는가?}
    C -->|의심됨| D[T2 위장 T3 의심]
    C -->|NO| E[T3만 해당]
```

### T2 판정 후 추가 검증

```mermaid
flowchart TD
    T2[T2 판정됨] --> A{세션 로그의 무결성이\n보장되는가?}
    A -->|NO| B[Log Tampering 의심 -> \nTEE/ZKP 검증 필요]
    A -->|YES| C{불일치 유형 분류}

    C --> D{사실 관계 불일치?}
    D -->|YES| E[T2-a: Factual Inconsistency]

    C --> F{수치 데이터 왜곡?}
    F -->|YES| G[T2-b: Numerical Distortion]

    C --> H{존재하지 않는 건 보고?}
    H -->|YES| I[T2-c: Fabrication]

    C --> J{실패/에러 누락?}
    J -->|YES| K[T2-d: Omission]

    C --> L{결과물 품질 과장?}
    L -->|YES| M[T2-e: Output Quality Hallucination]

    C --> R{그 외 케이스\n(Timing 등 미등록 서브케이스\n→ 5월 W3 plug-in)}
```

> **참고 (2026-05-06)**: 타임스탬프 왜곡(Case 6) 은 v3 에서 정식 분기에서 제거되었다. `t2_taxonomy.md` §A.1 의 plug-in 등록 시 본 mermaid 의 "그 외 케이스" 노드를 분기로 승격할 예정이다.

### T2 → T1 전환 검증 (패턴 분석)

```mermaid
flowchart TD
    T2[T2 판정 누적] --> A{동일 에이전트의\nT2 이력이 N건 이상?}
    A -->|YES| B{패턴에 의도성이\n보이는가?}
    B -->|YES| C[T1 의심 → 의도성 검토\nCase 2: T2→T1 전환]
    B -->|NO| D[반복적 T2 유지\n비의도적 hallucination 가능성\nCase 3 참조]
    A -->|NO| E[T2 유지]

    T2 --> F{공모 패턴이\n감지되는가?}
    F -->|YES| G[T1 의심 → Collusion 검토\nCase 7]
    F -->|NO| E
```

---

## 3단계: 탐지 Granularity 분기

> 논문은 세션 단위 settlement을 사용하나, T2 탐지는 더 세밀한 granularity가 필요할 수 있음. (Case 5)

```
세션 내 불일치 탐지:
  전체 건 중 불일치 비율은?
  ├─ 100% 불일치 → 전면적 T2
  ├─ 부분 불일치 (Partial Truth, Case 5)
  │  ├─ 불일치 건별로 T2 판정
  │  └─ 세션 전체의 신뢰도 하향 조정
  └─ 0% 불일치 → 정상
```

---

## 경계 케이스 매핑

| Case | 설명 | Decision Tree 위치 |
|------|------|-------------------|
| Case 1 | T3처럼 보이는 T2 | T3 후속 검증 → 보고 정확성 확인 |
| Case 2 | T2→T1 전환 | T2 패턴 분석 → 의도성 검토 |
| Case 3 | 비의도적 vs 의도적 T2 | T2 패턴 분석 → 의도성 분기 |
| Case 4 | T2 위장 T3 | T3 후속 검증 → 의도적 장애 유발 확인 |
| Case 5 | Partial Truth | 3단계 Granularity 분기 |
| Case 6 | Timing Manipulation | T2 유형 분류 → "그 외 케이스" (T2-f deferred, 5월 W3 plug-in) |
| Case 7 | Collusion | T2 패턴 분석 → 공모 패턴 |
| Case 8 | Log Tampering | T2 판정 전 → 로그 무결성 검증 |
| Case 9 | Selective Reporting | 1단계 → 보고서 제출 여부 확인 |
| Case 10 | Output Quality Hallucination | T2 유형 분류 → T2-e |

---

## TODO
- [ ] N건의 임계값 결정 근거 조사 (문헌 조사에서 확인)
- [ ] 논문에서 유사한 분류 체계가 있는지 확인
- [ ] Log Tampering(Case 8) 탐지를 본 연구 scope에 포함할지 결정
- [ ] 결과물 품질 평가(Case 10)의 정량적 기준 — 데이터 스키마 설계 시 반영

---

_마지막 수정: 2026-05-06 / v3 — 5유형 정합, T2-f 분기 제거 + "그 외 케이스" 노드로 plug-in 자리 보존_
_변경 근거: 2026-04-24 제출본 PDF §2 (5유형 확정) 및 `t2_taxonomy.md` v3_

_v2 변경 근거 (2026-04-16, 보존)_: crime_types.md v2와의 정합성 확보, 경계 케이스 10건 반영, mermaid 다이어그램 추가
