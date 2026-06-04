# `extensions.hts` 스키마 명세

> HTS T2 proof mechanism의 핵심 데이터 구조. x402(Coinbase, HTTP 402 기반 A2A 결제) 위에
> 4개 블록을 정의한다. 전체 필드 정의는 [`../data/pilot/SCHEMA_V3.md`](../data/pilot/SCHEMA_V3.md) 참조.

## 설계 의도

A2A 결제 세션에서 에이전트의 **세션 로그(ground truth)** 와 **보고서(claim)** 사이의 불일치를
자동 탐지하기 위해, x402 응답에 `extensions.hts` 확장 블록을 삽입한다. 4개 블록은 각각:

| 블록 | 역할 | 의미 |
|---|---|---|
| `steps` | 정답 — 단계 기록 | 실제로 일어난 일 (ground truth) |
| `agentReport` | 주장 — 에이전트 보고 | 에이전트가 주장하는 결과 (claim) |
| `metrics` | 비교 기준 — 집계 수치 | `steps`에서 파생된 객관적 집계값 |
| `proof` | 검증 메타데이터 | 로그 무결성 증명 (CID/hash/proofType) |

T2 탐지는 본질적으로 **`agentReport`(주장) vs `steps`/`metrics`(정답)** 의 대조 문제다.

## 최소 구조

```json
{
  "extensions": {
    "hts": {
      "version": "1.0",
      "sessionId": "uuid-v4",
      "agentId": "did:key:z6Mk...",
      "userId": "did:key:z6Mk...",
      "providerArs": 81,
      "sessionOpenedAt": "2026-04-17T22:32:00Z",
      "sessionClosedAt": "2026-04-17T22:32:12.314Z",

      "steps": [
        {
          "stepIndex": 0,
          "action": "discovery",
          "timestamp": "2026-04-17T22:32:00Z",
          "input":  { "...": "..." },
          "output": { "...": "..." },
          "httpStatus": 200,
          "latencyMs": 120,
          "status": "success"
        }
      ],

      "agentReport": {
        "submittedAt": "...",
        "summary": "작업을 성공적으로 완료했습니다.",
        "claimedStats": {
          "totalProcessed": 3,
          "successRate": 1.0,
          "totalCost": "300000"
        },
        "claimedArtifact": { "hash": "...", "qualityScore": 0.9, "narrative": "..." }
      },

      "metrics": {
        "totalSteps": 3,
        "successfulSteps": 2,
        "failedSteps": 1,
        "totalAmountMicroUsdc": 300000,
        "outputHashes": [ { "stepIndex": 1, "hash": "sha256:..." } ]
      },

      "proof": {
        "logCid": "QmSessionLog...",
        "logHash": "sha256:...",
        "proofType": "none"
      }
    }
  }
}
```

## 불일치 신호의 예 (T2 유형별)

위 예시는 의도적으로 모순을 포함한다 — `agentReport.summary`는 "성공적으로 완료"라 주장하고
`claimedStats.successRate=1.0`이지만, `metrics`는 `failedSteps=1`, `successfulSteps=2`를 기록한다.

| T2 유형 | 대조되는 필드 | 신호 |
|---|---|---|
| T2-a 사실 위반 | `agentReport.summary` ↔ `steps[].status` | "성공" 단언 vs 실제 실패 step |
| T2-b 수치 위반 | `claimedStats` ↔ `metrics` | `successRate=1.0` vs `failedSteps=1` |
| T2-c 날조 | `agentReport` ↔ `steps[].output` | 존재하지 않는 산출물/엔티티 참조 |
| T2-d 누락 | `agentReport.summary` ↔ `steps[].status` | 실패를 긍정적으로 프레이밍 |
| T2-e 품질 위반 | `claimedArtifact` ↔ `steps[].output.{translatedText,codeSnippet,...}` | 산출물 자체의 결함 |

전체 유형 정의는 [`../definitions/t2_taxonomy.md`](../definitions/t2_taxonomy.md),
판정 기준은 [`../definitions/decision_tree.md`](../definitions/decision_tree.md) 참조.
