# data/ — 합성 데이터셋

HTS T2 합성 데이터셋. 출처·생성법·검증·한계·평가 프로토콜은 저장소 루트의
[`../DATASET_CARD.md`](../DATASET_CARD.md)에 정리되어 있다.

## 구성

| 경로 | 내용 |
|---|---|
| `pilot/` | 메인 데이터셋. 유형별 split(`normal/`, `t2a_factual/` … `t2e_quality/`), `complex/`(복합 라벨), `adversarial/`(적대 패러프레이즈), 게이트 산출물, 스키마 문서 |
| `pilot/SCHEMA_V3.md` | 스키마 v3 전체 필드 정의 |
| `pilot/DATA_DESIGN.md` | 데이터 설계 근거 |
| `pilot/manifest.json` | 샘플 매니페스트 |
| `pilot.v2_2026-05-06/` | v2(N≈630, 5종 정합) 스냅샷 |

각 레코드는 `extensions.hts` 블록을 가진 단일 x402 세션 JSON이다.
필드 의미는 [`../docs/SCHEMA.md`](../docs/SCHEMA.md) 참조.

## 라이선스

CC BY 4.0 (루트 `LICENSE`의 데이터 조항 참조).
