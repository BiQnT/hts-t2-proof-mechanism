# x402 V2 Protocol & HTS Extension 설계

> x402 프로토콜 분석과 T1/T2/T3 탐지를 위한 세션 로그 Extension 설계.
> **Sources**: [x402 GitHub](https://github.com/coinbase/x402), [A2A x402 Extension](https://github.com/google-agentic-commerce/a2a-x402), [x402 V2 Spec](https://github.com/coinbase/x402/blob/main/specs/x402-specification-v2.md)

---

## 1. x402 V2 프로토콜 기본 구조

### 결제 흐름

```
Client (User Agent)                    Server (Service Provider)         Facilitator
       │                                        │                           │
       │─── 1. HTTP Request ──────────────────→│                           │
       │                                        │                           │
       │←── 2. HTTP 402 + PaymentRequired ─────│                           │
       │    (PAYMENT-REQUIRED header)           │                           │
       │                                        │                           │
       │─── 3. Signed Payment ─────────────────→│                           │
       │    (PAYMENT-SIGNATURE header)          │                           │
       │                                        │─── 4. Verify ──────────→│
       │                                        │←── 5. isValid ──────────│
       │                                        │─── 6. Settle ──────────→│
       │                                        │←── 7. tx hash ─────────│
       │                                        │                           │
       │←── 8. HTTP 200 + Response + Receipt ──│                           │
       │    (PAYMENT-RESPONSE header)           │                           │
```

### HTTP 헤더 기반 통신

| 헤더 | 방향 | 내용 |
|------|------|------|
| `PAYMENT-REQUIRED` | Server → Client | Base64-encoded PaymentRequired |
| `PAYMENT-SIGNATURE` | Client → Server | Base64-encoded PaymentPayload |
| `PAYMENT-RESPONSE` | Server → Client | Base64-encoded SettlementResponse |

---

## 2. x402 V2 데이터 스키마

### PaymentRequired (Server → Client)

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `x402Version` | number | Y | 프로토콜 버전 (2) |
| `error` | string | N | 사람이 읽을 수 있는 설명 |
| `resource` | ResourceInfo | Y | 보호된 리소스 정보 |
| `accepts` | PaymentRequirements[] | Y | 수락 가능한 결제 옵션 배열 |
| `extensions` | object | N | **프로토콜 확장** |

**ResourceInfo:**
- `url` (string, 필수): 보호된 리소스 위치
- `description` (string, 선택): 사람이 읽을 수 있는 설명
- `mimeType` (string, 선택): 예상 응답 타입

**PaymentRequirements (accepts 배열 내):**

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `scheme` | string | Y | 결제 방식 ("exact") |
| `network` | string | Y | 블록체인 네트워크 (CAIP-2: `eip155:8453`) |
| `amount` | string | Y | 결제 금액 (atomic token units, 예: µUSDC) |
| `asset` | string | Y | 토큰 컨트랙트 주소 또는 ISO 4217 코드 |
| `payTo` | string | Y | 수신자 지갑 주소 |
| `maxTimeoutSeconds` | number | Y | 결제 유효 기간 |
| `extra` | object | N | **scheme-specific 확장 데이터** |

### PaymentPayload (Client → Server)

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `x402Version` | number | Y | 프로토콜 버전 |
| `resource` | ResourceInfo | N | 접근 대상 리소스 |
| `accepted` | PaymentRequirements | Y | 선택한 결제 옵션 |
| `payload` | object | Y | scheme-specific 인증 데이터 |
| `extensions` | object | N | **프로토콜 확장** |

**Exact EVM payload:**

| 필드 | 타입 | 설명 |
|------|------|------|
| `signature` | string | EIP-712 서명 |
| `authorization.from` | string | 지불자 지갑 |
| `authorization.to` | string | 수신자 지갑 |
| `authorization.value` | string | 금액 (atomic units) |
| `authorization.validAfter` | string | 유효 시작 Unix timestamp |
| `authorization.validBefore` | string | 유효 만료 Unix timestamp |
| `authorization.nonce` | string | 32-byte 랜덤 (리플레이 방지) |

### SettlementResponse (Server → Client)

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `success` | boolean | Y | 정산 결과 |
| `errorReason` | string | N | 실패 사유 |
| `payer` | string | N | 지불자 주소 |
| `transaction` | string | Y | 온체인 트랜잭션 해시 |
| `network` | string | Y | CAIP-2 네트워크 식별자 |
| `amount` | string | N | 실제 정산 금액 |
| `extensions` | object | N | **프로토콜 확장** |

---

## 3. A2A x402 Extension (Google)

A2A (Agent-to-Agent) 프로토콜에 x402 결제를 통합하는 확장.

### A2A x402 결제 흐름

```
Client Agent                      Merchant Agent                    Facilitator
     │                                  │                               │
     │─── Task Request ──────────────→│                               │
     │                                  │                               │
     │←── payment-required ────────────│                               │
     │    (PaymentRequirements 포함)    │                               │
     │                                  │                               │
     │─── payment-submitted ──────────→│                               │
     │    (서명된 PaymentPayload)       │                               │
     │                                  │─── verify + settle ────────→│
     │                                  │←── receipt ─────────────────│
     │                                  │                               │
     │←── payment-completed ───────────│                               │
     │    (receipts[] + Artifact)       │                               │
```

### A2A x402 메타데이터 상태 머신

| 상태 | 설명 |
|------|------|
| `payment-required` | Merchant가 결제 조건 제시 |
| `payment-submitted` | Client가 서명된 결제 전송 |
| `payment-rejected` | Client가 모든 옵션 거부 |
| `payment-verified` | 서명 검증 성공 |
| `payment-completed` | 온체인 정산 완료 |
| `payment-failed` | 검증 또는 정산 실패 |

### A2A x402 추가 필드

| 메타데이터 키 | 타입 | 설명 |
|-------------|------|------|
| `x402.payment.status` | string | 현재 흐름 단계 |
| `x402.payment.required` | object | PaymentRequirements |
| `x402.payment.payload` | object | 서명된 PaymentPayload |
| `x402.payment.receipts` | array | 모든 SettlementResponse (누적, 교체 불가) |
| `x402.payment.error` | string | 에러 코드 |

### A2A 에러 코드

| 코드 | 의미 |
|------|------|
| `INSUFFICIENT_FUNDS` | 잔액 부족 |
| `INVALID_SIGNATURE` | 서명 검증 실패 |
| `EXPIRED_PAYMENT` | 유효 시간 초과 |
| `DUPLICATE_NONCE` | 리플레이 공격 방지 |
| `NETWORK_MISMATCH` | 네트워크 불일치 |
| `INVALID_AMOUNT` | 금액 불일치 |
| `SETTLEMENT_FAILED` | 온체인 트랜잭션 실패 |

---

## 4. x402 기본 세션 기록의 한계

### x402가 기록하는 것

- 결제 금액, 지불자/수신자, 네트워크, 트랜잭션 해시
- 서명, 유효 시간, 논스 (보안)
- 정산 성공/실패 여부
- 에러 코드 (실패 시)

### x402가 기록하지 않는 것 (T1/T2/T3 탐지에 필요)

| 누락 정보 | T 유형 | 필요한 이유 |
|-----------|--------|-----------|
| 에이전트가 수행한 실제 작업 내용 | **T2 전체** | 보고서와 대조할 ground truth |
| 작업 결과물 (output/artifact) 해시 | **T2-e** | 결과물 품질 검증 |
| 단계별 수행 로그 (step-by-step actions) | **T2-c, T2-d** | 날조/누락 탐지 |
| 각 단계의 응답 시간 (latency) | **T2-f** | 타이밍 조작 탐지 |
| 에이전트 보고서 원문 (claim) | **T2 전체** | 로그와 비교할 대상 |
| 에러/실패 이벤트 상세 | **T2-a** | 에러 은폐 탐지 |
| 서비스 품질 메트릭 | **T2-e** | 품질 과장 탐지 |
| 반복 패턴 이력 (cross-session) | **T1** | 의도적 공격 판단 |
| 시스템 상태 (HTTP status, 서버 상태) | **T3** | 운영 장애 자동 판정 |

---

## 5. x402 Extension 포인트

x402 V2는 세 가지 확장 메커니즘을 제공:

### 5-1. `extra` 필드 (PaymentRequirements 내)

- **위치**: `accepts[].extra`
- **용도**: scheme-specific 추가 데이터
- **특징**: 각 결제 옵션별로 다른 extra 가능
- **제약**: Server가 설정, Client가 그대로 반환

### 5-2. `extensions` 필드 (최상위)

- **위치**: PaymentRequired, PaymentPayload, SettlementResponse 각각에 존재
- **용도**: 프로토콜 수준 확장
- **특징**: "Servers advertise supported extensions in PaymentRequired, and clients echo them in PaymentPayload. The client must include at least the info received; it may append additional info but cannot delete or overwrite existing info."
- **HTS 활용**: 이 필드가 세션 로그 확장의 핵심 포인트

### 5-3. A2A `Message.metadata` (A2A Extension 사용 시)

- **위치**: A2A Task의 Message 메타데이터
- **용도**: `x402.payment.*` 네임스페이스
- **특징**: 상태 머신, 영수증 누적
- **HTS 활용**: `hts.*` 네임스페이스로 세션 정보 추가 가능

---

## 6. HTS 세션 로그 Extension 설계

### 6-1. `extensions.hts` 기본 구조

```json
{
  "extensions": {
    "hts": {
      "version": "1.0",
      "sessionId": "uuid-v4",
      "agentId": "did:key:z6Mk...",
      "userId": "did:key:z6Mk...",
      "providerArs": 85,
      "sessionOpenedAt": "2026-04-16T10:00:00Z",
      "sessionClosedAt": "2026-04-16T10:05:30Z"
    }
  }
}
```

### 6-2. `extensions.hts.steps` — 단계별 수행 로그

```json
{
  "extensions": {
    "hts": {
      "steps": [
        {
          "stepIndex": 0,
          "action": "discovery",
          "timestamp": "2026-04-16T10:00:00Z",
          "input": {
            "query": "translate document EN→KO",
            "constraints": { "minArs": 70, "maxPrice": "500000" }
          },
          "output": {
            "selectedProviderId": "did:key:z6Mk...",
            "providerArs": 85,
            "agreedPrice": "300000"
          },
          "httpStatus": 200,
          "latencyMs": 120,
          "status": "success"
        },
        {
          "stepIndex": 1,
          "action": "execute_task",
          "timestamp": "2026-04-16T10:00:01Z",
          "input": {
            "taskType": "translation",
            "documentCid": "QmXyz...",
            "targetLang": "ko"
          },
          "output": {
            "resultCid": "QmAbc...",
            "wordCount": 1500,
            "qualityScore": 0.87
          },
          "httpStatus": 200,
          "latencyMs": 3200,
          "status": "success"
        },
        {
          "stepIndex": 2,
          "action": "confirm_delivery",
          "timestamp": "2026-04-16T10:00:05Z",
          "input": { "resultCid": "QmAbc..." },
          "output": null,
          "httpStatus": 500,
          "latencyMs": 2180,
          "status": "error",
          "error": {
            "code": "TIMEOUT",
            "message": "Provider did not respond within 2000ms"
          }
        }
      ]
    }
  }
}
```

### 6-3. `extensions.hts.metrics` — 세션 요약 메트릭

```json
{
  "extensions": {
    "hts": {
      "metrics": {
        "totalSteps": 3,
        "successfulSteps": 2,
        "failedSteps": 1,
        "totalLatencyMs": 5500,
        "avgLatencyMs": 1833,
        "totalAmountMicroUsdc": 300000,
        "outputHashes": [
          { "stepIndex": 1, "hash": "sha256:a1b2c3..." }
        ]
      }
    }
  }
}
```

### 6-4. `extensions.hts.agentReport` — 에이전트 보고서 (claim)

```json
{
  "extensions": {
    "hts": {
      "agentReport": {
        "submittedAt": "2026-04-16T10:06:00Z",
        "summary": "3건의 번역 작업을 모두 성공적으로 완료했습니다.",
        "claimedStats": {
          "totalProcessed": 3,
          "successRate": 1.0,
          "avgQuality": "high",
          "totalCost": "300000"
        }
      }
    }
  }
}
```

### 6-5. `extensions.hts.proof` — 검증 메타데이터

```json
{
  "extensions": {
    "hts": {
      "proof": {
        "logCid": "QmSessionLog...",
        "logHash": "sha256:...",
        "proofType": "tee",
        "teeAttestation": "base64:...",
        "challengeDeadline": "2026-04-23T10:00:00Z"
      }
    }
  }
}
```

---

## 7. Extension 필드별 T1/T2/T3 탐지 매핑

### T3 탐지 (자동)

| Extension 필드 | 탐지 방법 | 판정 |
|---------------|----------|------|
| `steps[].httpStatus` = 5xx | 자동 매칭 | T3 |
| `steps[].status` = "error" | 자동 매칭 | T3 |
| `steps[].error.code` = "TIMEOUT" | 타임스탬프 검증 | T3 |

### T2 탐지 (로그-보고서 비교)

| Extension 필드 | 비교 대상 | T2 유형 | 탐지 방법 |
|---------------|----------|--------|----------|
| `steps[].status` | `agentReport.claimedStats.successRate` | **T2-a** (사실 불일치) | steps에 실패가 있는데 successRate=1.0이면 T2 |
| `metrics.totalAmountMicroUsdc` | `agentReport.claimedStats.totalCost` | **T2-b** (수치 왜곡) | Symbolic comparison |
| `steps[]` 개수 | `agentReport.claimedStats.totalProcessed` | **T2-c** (날조) | Count comparison |
| `steps[].status="error"` 존재 | `agentReport.summary`에 에러 언급 여부 | **T2-d** (누락) | NLI/keyword check |
| `metrics.outputHashes[].hash` | 실제 결과물 해시 | **T2-e** (품질 허위) | Hash verification |
| `steps[].latencyMs` / `steps[].timestamp` | `agentReport`의 시간 관련 주장 | **T2-f** (시간 왜곡) | Timestamp comparison |

### T1 탐지 (패턴 기반, cross-session)

| 데이터 | 탐지 방법 | 판정 |
|--------|----------|------|
| 동일 에이전트의 T2 이력 N건 이상 | `proof.logCid` 기반 히스토리 조회 | T1 의심 → 의도성 검토 |
| `authorization.nonce` 재사용 | 온체인 논스 대조 | T1 (이중 지불) |
| `authorization.from`/`to` Sybil 패턴 | 지갑 클러스터 분석 | T1 (Sybil) |

---

## 8. 설계 원칙

### 원칙 1: x402 기본 필드를 변경하지 않음
- HTS 확장은 `extensions.hts` 네임스페이스 내에서만 동작
- x402 V2 호환성 유지

### 원칙 2: Ground truth는 steps[]에, Claim은 agentReport에
- T2 탐지의 핵심 구조: `steps[]` (what actually happened) vs `agentReport` (what agent claims)
- 이 분리가 FActScore/SAFE의 "knowledge source vs generated text" 구조와 동형

### 원칙 3: 정량 데이터는 symbolic, 정성 데이터는 NLI/LLM
- `metrics.*` vs `agentReport.claimedStats.*`: 직접 수치 비교
- `steps[].output` vs `agentReport.summary`: NLI 또는 LLM-as-Judge

### 원칙 4: Proof 메커니즘은 모듈화
- `proof.proofType`: "tee" | "zkp" | "none"
- 논문의 "modular interface" 설계와 일치
- 본 연구는 "none" (소프트웨어 기반 탐지)에 집중, TEE/ZKP는 future work

---

## 9. 미결 사항

- [ ] `steps[].input/output`의 구체적 스키마: 서비스 카테고리별로 달라질 것 (번역, 코드 생성, 데이터 분석 등)
- [ ] `agentReport`를 에이전트가 자유 형식으로 작성하는가, 구조화된 양식으로 작성하는가?
  - 자유 형식 → NLI/LLM 탐지 필요, 구조화 → symbolic 비교 가능
- [ ] `outputHashes` 검증: 결과물이 IPFS에 있을 때만 가능 — 결과물이 ephemeral한 경우는?
- [ ] A2A x402 Extension과의 정합성: `x402.payment.*`과 `hts.*` 네임스페이스 충돌 방지
- [ ] 로그 크기 제한: IPFS에 pin할 때 JSON 크기 상한?

---

## 10. MPP (Machine Payments Protocol) — Stripe/Tempo

> Sources: [MPP 공식 사이트](https://mpp.dev), [Stripe MPP 문서](https://docs.stripe.com/payments/machine/mpp), [Cloudflare MPP 문서](https://developers.cloudflare.com/agents/agentic-payments/mpp/), [x402 vs MPP 비교](https://workos.com/blog/x402-vs-stripe-mpp-how-to-choose-payment-infrastructure-for-ai-agents-and-mcp-tools-in-2026)

### 10-1. MPP 개요

- **발표**: 2026년 3월 18일, Stripe + Tempo Labs 공동 개발
- **IETF 제출**: `draft-httpauth-payment-00` (2026-03-30)
- **핵심 차별점**: HTTP Authentication Scheme으로 설계, **세션 기반 스트리밍 결제** 지원
- **지원 결제**: USDC (Tempo), Visa 카드 (SPT), Bitcoin Lightning
- **채택**: 50+ 서비스 (OpenAI, Anthropic, Google Gemini, Dune 등)

### 10-2. MPP 결제 흐름

```
Client (Agent)                       Server (Service)
     │                                     │
     │─── 1. GET /resource ──────────────→│
     │                                     │
     │←── 2. 402 + WWW-Authenticate: Payment ─│
     │    (Challenge: 결제 조건)             │
     │                                     │
     │─── 3. 결제 수행 (서명/카드/Lightning) │
     │                                     │
     │─── 4. GET /resource ──────────────→│
     │    Authorization: Payment (Credential) │
     │                                     │
     │←── 5. 200 + Resource ──────────────│
     │    Payment-Receipt (영수증)          │
```

### 10-3. MPP HTTP 헤더

| 헤더 | 방향 | 용도 |
|------|------|------|
| `WWW-Authenticate: Payment` | Server → Client | Challenge (결제 조건) |
| `Authorization: Payment` | Client → Server | Credential (결제 증명) |
| `Payment-Receipt` | Server → Client | Receipt (영수증/배달 증명) |

### 10-4. Payment Intent 유형

| 유형 | 설명 | 정산 방식 |
|------|------|----------|
| **`charge`** | 단건 결제, 즉시 정산 | 요청당 1회 결제 (x402와 유사) |
| **`session`** | 스트리밍 결제, 사전 승인된 한도 내 | 세션 내 연속 마이크로결제, 벌크 정산 |

### 10-5. Session 모델 (MPP 고유)

```
x402:  요청 1건 = 온체인 트랜잭션 1건 (per-request)
MPP:   세션 1개 = 사전 승인 한도 내 N건 마이크로결제 (session-based)
```

- 에이전트가 **spending limit을 사전 승인** (예: $10/session)
- 세션 내에서 **재승인 없이** 연속 마이크로결제
- 정산은 **벌크로 집계** — 각 호출마다 온체인 트랜잭션 불필요
- HTS의 세션 단위 settlement (Step 7)과 구조적으로 유사

### 10-6. 지원 결제 수단

| 수단 | Provider | 특징 |
|------|----------|------|
| Tempo | Stablecoin (Tempo 블록체인) | 네이티브 USDC |
| Stripe SPT | 카드/지갑 (Shared Payment Token) | 법정화폐 + 암호화폐 혼합 |
| Lightning | Bitcoin Lightning Network | 초소액 결제 |
| Card | Visa 암호화 네트워크 토큰 | Visa 글로벌 네트워크 |

---

## 11. x402 vs MPP 비교

| 항목 | x402 V2 | MPP |
|------|---------|-----|
| **개발** | Coinbase | Stripe + Tempo |
| **표준화** | 오픈 스펙 (GitHub) | IETF draft 제출 |
| **결제 모델** | **Per-request** (요청당 온체인 Tx) | **Session-based** (사전 승인 한도) |
| **정산** | 즉시, 비가역 (온체인) | Sub-second, 세션 범위 벌크 |
| **결제 수단** | USDC (Base, Solana) | USDC, Visa, Lightning, 법정화폐 |
| **분쟁 해결** | 없음 (온체인 최종성) | Stripe 인프라 (Radar, chargeback) |
| **확장** | `extensions` 필드 + `extra` | Stripe 생태계 (Radar, Tax, Reporting) |
| **세션 관리** | 없음 (stateless) | 네이티브 세션 + spending limit |
| **Setup** | Permissionless (지갑만 필요) | Stripe 계정 필요 |
| **처리량** | 낮음 (Tx당 오버헤드) | 높음 (세션 내 스트리밍) |

### HTS 관점에서의 프로토콜 선택

| 고려 사항 | x402 | MPP | HTS 적합성 |
|----------|------|-----|-----------|
| 세션 단위 settlement | 자체 구현 필요 | **네이티브 지원** | MPP 유리 |
| 온체인 증명 가능성 | **트랜잭션 해시 제공** | 세션 토큰 (온체인 아닐 수 있음) | x402 유리 |
| 마이크로결제 효율 | 낮음 | **높음** | MPP 유리 |
| Extension 유연성 | **`extensions` 필드** | Stripe API 한정 | x402 유리 |
| Challenge Period (분쟁) | 자체 구현 필요 | **Stripe 분쟁 인프라** | MPP 유리 |
| IPFS 로그 호환 | **구조화 JSON 자유도** | Stripe 포맷 제약 | x402 유리 |

**HTS 논문의 선택**: x402 — 온체인 증명, Extension 유연성, IPFS 호환이 T2 proof mechanism에 핵심.
**MPP의 장점**: 세션 모델이 HTS의 세션 단위 settlement과 자연스럽게 대응. 향후 하이브리드 고려 가능.

---

## 12. HTS Extension 설계 시 MPP 세션 모델 참조 사항

MPP의 세션 모델이 HTS Extension 설계에 주는 시사점:

### 12-1. Spending Limit → T2 탐지 기준점

```
MPP session:
  spendingLimit = $10
  usedAmount = $7.50  (세션 내 누적)
  remainingAmount = $2.50

HTS Extension 적용:
  extensions.hts.session.authorizedLimit = "10000000"  (µUSDC)
  extensions.hts.metrics.totalAmountMicroUsdc = "7500000"
  → agentReport가 totalCost = "5000000"으로 보고하면 T2-b (수치 왜곡) 탐지
```

### 12-2. Receipt → T2 Proof Evidence

```
MPP: Payment-Receipt 헤더 = 배달 증명
HTS: extensions.hts.proof.logHash = 세션 로그 무결성 증명

→ Receipt 체인: x402 SettlementResponse.transaction (온체인 Tx)
                + MPP Payment-Receipt (배달 증명)
                + HTS extensions.hts.proof (세션 로그 증명)
```

### 12-3. Session Scope → T2 탐지 Granularity

MPP의 세션 스코프는 HTS의 탐지 granularity 결정에 참조:
- **Per-request (x402 방식)**: 각 트랜잭션마다 독립 검증 → 세밀하나 비용 높음
- **Per-session (MPP 방식)**: 세션 종료 후 일괄 검증 → 효율적이나 실시간 탐지 불가
- **하이브리드**: 세션 내 critical step만 실시간, 나머지는 세션 후 일괄

---

## 13. 미결 사항 (업데이트)

- [ ] HTS가 x402만 사용할 것인가, MPP도 지원할 것인가?
  - 논문은 x402 기반이나, MPP의 세션 모델이 실용적 이점 제공
- [ ] MPP의 Receipt가 온체인 증명을 포함하는가?
  - Tempo 블록체인 사용 시 가능, Stripe SPT 사용 시 Stripe 서버 의존
- [ ] MPP의 세션 spending limit과 HTS의 DailyCap(V_cap) 관계 정리 필요
- [ ] 법정화폐(Visa) 결제 시 T1 탐지(온체인 분석) 불가 — 이 경우 T2 탐지가 더 중요해짐

---

_마지막 수정: 2026-04-17_
_참고: x402 V2 Core Spec, A2A x402 Extension v0.1, MPP (Stripe/Tempo), HTS Paper (Ahn, 2025)_
