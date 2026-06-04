# HTS T2 Proof Mechanism

> Agent-to-Agent(A2A) 결제 환경에서 **T2 범죄(무결성·품질 위반)** 를 탐지하는 proof mechanism.
> 에이전트의 세션 로그(ground truth)와 보고서(claim) 사이의 불일치를 자동 탐지한다.

이 저장소는 학부 캡스톤(CSED499) 연구 *"A Two-Tier Proof Mechanism for T2 Crime Detection
in Agent-to-Agent Payment Systems"* 의 **재현용 코드·합성 데이터·정의 문서** 를 공개하는
Reference 저장소다.

---

## 핵심 아이디어

x402(Coinbase, HTTP 402 기반 A2A 결제) 응답에 `extensions.hts` 확장 블록을 삽입하고,
4개 블록의 대조로 T2 위반을 탐지한다:

| 블록 | 역할 |
|---|---|
| `steps` | 정답 — 실제 단계 기록 (ground truth) |
| `agentReport` | 주장 — 에이전트 보고 (claim) |
| `metrics` | 비교 기준 — `steps`에서 파생된 집계 수치 |
| `proof` | 검증 메타데이터 (CID/hash/proofType) |

T2 탐지 = **`agentReport`(주장) vs `steps`/`metrics`(정답)** 의 대조 문제.
전체 스키마는 [`docs/SCHEMA.md`](docs/SCHEMA.md) 참조.

---

## 저장소 구성

```
.
├── definitions/        # T1/T2/T3 정의, T2 유형화, decision tree, proof mechanism
├── docs/               # 스키마 명세(SCHEMA.md), x402 확장 노트
├── src/                # 생성 파이프라인 + 탐지기 + 평가/게이트 코드
├── data/               # 합성 데이터셋 (pilot, pilot.v2) — DATASET_CARD.md 참조
├── experiments/        # 탐지기 평가 결과·분석 (markdown)
├── tests/              # 단위 테스트
├── DATASET_CARD.md     # 데이터 카드 (출처·생성법·검증·한계)
├── requirements.txt
└── LICENSE             # 코드 MIT / 데이터 CC BY 4.0
```

## 데이터 생성 파이프라인 (3단계)

| 스크립트 | 역할 |
|---|---|
| [`src/generate_normal.py`](src/generate_normal.py) | seed 기반 정상 세션 로그(ground truth) 생성 |
| [`src/generate_t2.py`](src/generate_t2.py) | 유형별 변형(`perturb_t2{a..e}`) 및 복합 유형 합성 |
| [`src/validate.py`](src/validate.py) | 1차 관문 — 스키마/불변식 검증 |

번역 원문·코드 조각 같은 콘텐츠 필드는 **3개의 서로 다른 LLM 경로(lane)**
(Gemma / Qwen / Claude, [`src/llm_lanes.py`](src/llm_lanes.py))로 바꿔 써
표면 표현의 다양성을 확보하고 단일 모델 편향을 완화한다.

## 재현

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # LLM 호출 단계 사용 시 키 입력

# 핵심 파이프라인 (표준 라이브러리만 사용, 키 불필요)
python src/validate.py --data-dir data/pilot/normal   # Gate 1: 스키마/불변식 검증 (100/100 pass)
```

> LLM 콘텐츠 생성(Phase A/B)과 Gate 4 cross-model judge는 API 키가 필요하다.
> 키는 `.env`에만 두며 **절대 커밋하지 않는다**(`.gitignore`로 차단).

## 데이터셋 신뢰성에 대하여

데이터는 **합성(synthetic)** 세션 로그다 — 실제 사용자·결제·DID는 포함되지 않는다.
출처, 생성 방법(seed·3-lane LLM), 4-게이트 검증, 그리고 **알려진 한계**
(콘텐츠 커버리지 ~68%, T2-a/T2-d 경계 노이즈, 라벨 모호성 등)는
[`DATASET_CARD.md`](DATASET_CARD.md) §4~§6에 정직하게 문서화되어 있다.
벤치마크·방법론 검증용이며, 프로덕션 학습·실제 분포 추정용이 아니다.

## 인용 (Reference)

본 코드/데이터를 사용·인용할 때:

```
Ahn Donghyun, "HTS T2 Proof Mechanism: Schema and Synthetic Dataset for
Integrity-Violation Detection in A2A Payments," GitHub repository, 2026.
https://github.com/<your-github-username>/hts-t2-proof-mechanism (commit <hash>)
```

데이터셋 전용 인용(BibTeX)은 [`DATASET_CARD.md`](DATASET_CARD.md) §9 참조.
버전 고정이 필요하면 저장소 URL과 함께 **commit hash** 또는 release tag를 명시한다.

## 라이선스

- 코드(`src/`, `tests/`, `docs/`): **MIT**
- 데이터(`data/`): **CC BY 4.0**

자세한 내용은 [`LICENSE`](LICENSE) 참조.

## 연락

안동현 (Ahn Donghyun) · `noeulahn@gmail.com` · CSED499 capstone, Hexa-Trust System (HTS) Research
