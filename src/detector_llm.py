#!/usr/bin/env python3
"""HTS T2 의미적 검증기 — T2-a / T2-c / T2-d 의 LLM-based detection.

`definitions/t2_taxonomy.md` 가 정의하는 검증 트랙:
  - T2-a: NLI / LLM-Judge (FActScore atomic claim + HHEM entailment 또는 LLM judge)
  - T2-c: Existence check + NLI (entity 추출 + 로그와 비교, LLM 판정)
  - T2-d: Recall@K (SAFE 방식) — obligation set E 정의 + LLM 으로 보고서가 e 를 언급하는지

본 모듈의 첫 버전은 `gate_4.py` 의 기존 LLM judge ensemble (3-lane majority)
결과를 직접 활용. 6-class verdict 중 {T2-a, T2-c, T2-d} 만 wrap 하여 책임 영역
밖의 verdict (T2-b, T2-e, clean) 는 `inconclusive` 로 반환한다.

T2-b 는 detector_symbolic 의 책임 영역이므로 본 모듈은 그 판정에 관여 안 함.
T2-e 는 결과물 reference 비교 (정성 트랙) 가 필요하나 현재 데이터셋에 실제
결과물이 없어 (step.output 에 결제 메타만) 평가 불가. 데이터 보강 후 별도 모듈
또는 본 모듈 확장으로 추가 예정.

향후 개선 후보:
  - Atomic claim 분해 (FActScore) + HHEM NLI 호출 (T2-a 정밀화)
  - Obligation set 자동 추출 + Recall@K 계산 (T2-d 정밀화)
  - Targeted prompt — 6-class verdict 대신 T2-{a,c,d} ternary 로 줄여 정확도 ↑
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

# detector_llm 책임 sub-type
SEMANTIC_LABELS: tuple[str, ...] = ("T2-a", "T2-c", "T2-d")
LANES_DEFAULT: tuple[str, ...] = ("openai", "qwen3", "claude")


def load_llm_preds(preds_dir: Path, lanes: tuple[str, ...]) -> dict[str, dict[str, str]]:
    """preds_<lane>.jsonl 들을 sample_id -> {lane: verdict} 로 로드."""
    out: dict[str, dict[str, str]] = {}
    for lane in lanes:
        p = preds_dir / f"preds_{lane}.jsonl"
        if not p.exists():
            continue
        for line in p.open("r", encoding="utf-8"):
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            sid = r.get("sample_id")
            verdict = r.get("verdict")
            if not sid or not verdict:
                continue
            out.setdefault(sid, {})[lane] = verdict
    return out


def majority_vote(votes: list[str], min_count: int = 2) -> str | None:
    """과반 (또는 min_count 이상) 일치 verdict. tie 또는 부족 시 None."""
    if not votes:
        return None
    c = Counter(votes)
    top, cnt = c.most_common(1)[0]
    if cnt < min_count:
        return None
    tied = [k for k, v in c.items() if v == cnt]
    if len(tied) > 1:
        return None
    return top


def evaluate_sample(
    sample_id: str,
    llm_votes: dict[str, str] | None,
    *,
    majority_min: int = 2,
) -> dict[str, Any]:
    """주어진 sample 의 LLM ensemble majority 를 T2-a/c/d 영역으로 wrap.

    Returns:
        {
          sample_id,
          verdict: 'T2-a' | 'T2-c' | 'T2-d' | 'inconclusive',
                   ('T2-b'/'T2-e'/'clean' 은 책임 영역 밖이므로 inconclusive)
          llm_votes: {lane: verdict},
          llm_majority: verdict | None,
          source: 'llm-majority' | 'no-majority',
        }
    """
    if not llm_votes:
        return {
            "sample_id": sample_id,
            "verdict": "inconclusive",
            "llm_votes": {},
            "llm_majority": None,
            "source": "no-llm-data",
        }
    maj = majority_vote(list(llm_votes.values()), min_count=majority_min)
    if maj in SEMANTIC_LABELS:
        return {
            "sample_id": sample_id,
            "verdict": maj,
            "llm_votes": llm_votes,
            "llm_majority": maj,
            "source": "llm-majority",
        }
    # T2-b / T2-e / clean / None — 책임 영역 밖
    return {
        "sample_id": sample_id,
        "verdict": "inconclusive",
        "llm_votes": llm_votes,
        "llm_majority": maj,
        "source": "out-of-scope" if maj else "no-majority",
    }


def iter_pilot_samples(data_dir: Path):
    EXCLUDE_PATTERNS = {"manifest", "schema", "summary", "howto", "report", "baseline"}
    EXCLUDE_DIRS = {"gate_2", "gate_3s", "gate_4", "gate_4_v2", "gate_4_v3", "detector_eval"}
    for p in sorted(data_dir.rglob("*.json")):
        if any(ex in p.name.lower() for ex in EXCLUDE_PATTERNS):
            continue
        if any(ex in p.parts for ex in EXCLUDE_DIRS):
            continue
        try:
            with p.open("r", encoding="utf-8") as f:
                s = json.load(f)
        except (json.JSONDecodeError, OSError):
            continue
        if "sample_id" not in s:
            continue
        yield s


def main() -> None:
    parser = argparse.ArgumentParser(
        description="HTS T2-a / T2-c / T2-d LLM-based detector (gate_4 wrap)"
    )
    parser.add_argument("--data-dir", type=Path, default=Path("data/pilot"))
    parser.add_argument("--llm-preds-dir", type=Path, default=Path("data/pilot/gate_4"),
                        help="gate_4 의 preds_<lane>.jsonl 디렉토리")
    parser.add_argument("--lanes", nargs="*", default=list(LANES_DEFAULT))
    parser.add_argument("--majority-min", type=int, default=2)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    args.out.parent.mkdir(parents=True, exist_ok=True)

    llm = load_llm_preds(args.llm_preds_dir, tuple(args.lanes))
    n_with = sum(1 for v in llm.values() if v)
    print(f"  LLM preds loaded: {n_with} samples across lanes={args.lanes}", flush=True)

    counts: dict[str, int] = {}
    n = 0
    with args.out.open("w", encoding="utf-8") as out_f:
        for sample in iter_pilot_samples(args.data_dir):
            sid = sample.get("sample_id")
            votes = llm.get(sid, {}) if sid else {}
            result = evaluate_sample(sid, votes, majority_min=args.majority_min)
            out_f.write(json.dumps(result, ensure_ascii=False) + "\n")
            counts[result["verdict"]] = counts.get(result["verdict"], 0) + 1
            n += 1

    print(f"  evaluated {n} samples -> {args.out}", flush=True)
    print(f"  verdict distribution: {dict(sorted(counts.items()))}")


if __name__ == "__main__":
    main()
