#!/usr/bin/env python3
"""HTS T2 통합 탐지 pipeline — 책임 영역 분리 design.

`definitions/t2_taxonomy.md` 의 verification-track 정합 구조:

  ┌────────────────────┬────────────────────────────────────────┐
  │  Detector          │  책임 영역 (정의된 검증 트랙)         │
  ├────────────────────┼────────────────────────────────────────┤
  │  detector_symbolic │  T2-b (Numerical compare)             │
  │  detector_llm      │  T2-a / T2-c / T2-d (NLI / Recall@K)  │
  │  (미구현)          │  T2-e (reference-based NLI, 데이터    │
  │                    │       보강 후)                         │
  └────────────────────┴────────────────────────────────────────┘

결합 정책:
1. LLM detector 가 T2-a / T2-c / T2-d 중 하나로 판정 → 그 sub-type 확정
   (의미적 영역은 LLM 이 primary)
2. LLM 이 inconclusive 인 경우 → symbolic detector 의 결과로 판정
   ('T2-b' 또는 'clean' = 비-T2-b 이고 LLM 도 안 잡음)
3. T2-e 는 현재 데이터셋에서 평가 불가 — verdict='not_evaluated' 로 별도 표기

Binary (Tier 1) 은 두 detector 의 OR — 어느 하나라도 T2-* 이면 suspicious.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from detector_symbolic import evaluate_sample as eval_symbolic  # noqa: E402
from detector_llm import (  # noqa: E402
    LANES_DEFAULT,
    SEMANTIC_LABELS,
    evaluate_sample as eval_llm,
    load_llm_preds,
)


def load_e_quality_preds(paths: list[Path]) -> dict[str, str]:
    """detector_e_quality 의 결과 (e_quality_*.jsonl) 를 sample_id -> verdict 로 로드.

    no_artifact 와 call_error 는 빈 dict 에서 제외 (downstream 에서 inconclusive 로 처리).
    """
    out: dict[str, str] = {}
    for path in paths:
        if not path.exists():
            continue
        for line in path.open("r", encoding="utf-8"):
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            sid = r.get("sample_id")
            v = r.get("verdict")
            if sid and v in ("T2-e", "clean"):
                out[sid] = v
    return out


def load_nli_preds(path: Path) -> dict[str, str]:
    """detector_t2a_nli 결과 로드 — T2-a / clean 만 채택."""
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for line in path.open("r", encoding="utf-8"):
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        sid = r.get("sample_id")
        v = r.get("verdict")
        if sid and v in ("T2-a", "clean"):
            out[sid] = v
    return out


def _is_t2(label: str | None) -> bool:
    return bool(label) and label.startswith("T2-")  # type: ignore[union-attr]


def detect(
    sample: dict[str, Any],
    llm_votes: dict[str, str] | None = None,
    e_quality_verdict: str | None = None,
    nli_verdict: str | None = None,
    *,
    majority_min: int = 2,
) -> dict[str, Any]:
    """단일 sample 에 대해 책임 영역 분리한 2-tier 결정.

    Returns:
        {
          sample_id,
          symbolic: {verdict, rule_violations, evidence},
          llm:      {verdict, llm_votes, llm_majority},
          tier1_decision: 'trusted' | 'suspicious',
          tier2_subtype:  'T2-a' | 'T2-b' | 'T2-c' | 'T2-d' | None | 'not_evaluated',
          source:         어디서 sub-type 이 결정됐는지 ('llm-semantic' | 'symbolic-t2b' | 'both-agree' | 'both-conflict' | 'none'),
        }
    """
    sym = eval_symbolic(sample)
    sid = sample.get("sample_id", "unknown")
    llm = eval_llm(sid, llm_votes, majority_min=majority_min)

    sym_v = sym["verdict"]
    llm_v = llm["verdict"]

    # Sub-type 결정 — production cascade (v4 균형 design, ablation v5 에서 over-correction 확인)
    #
    # 1) LLM ensemble (T2-a/c/d) primary — 의미 영역 권위
    # 2) Symbolic (T2-b) — 수치 영역
    # 3) e_quality (T2-e) — 결과물 quality
    # 4) NLI (T2-a) — backup, 다른 cascade 가 못 잡은 자연어 contradiction
    # 5) else → clean
    #
    # 근거: NLI 단독 recall=1.0 이지만 T2-c/d 의 자연어도 contradiction 으로
    # over-detect 함. cascade 우선시 시 T2-c/d 가 T2-a 로 흡수 (v5 ablation 확인,
    # 6-class accuracy 0.51로 하락). NLI 는 backup 위치가 균형.
    sub_type: str | None
    source: str
    if llm_v in SEMANTIC_LABELS:
        sub_type = llm_v
        source = "llm-semantic"
        if sym_v == "T2-b":
            source = "both-conflict-llm-wins"
    elif sym_v == "T2-b":
        sub_type = "T2-b"
        source = "symbolic-t2b"
    elif e_quality_verdict == "T2-e":
        sub_type = "T2-e"
        source = "e-quality"
    elif nli_verdict == "T2-a":
        sub_type = "T2-a"
        source = "nli-backup"
    else:
        sub_type = None
        source = "none"

    # Binary (Tier 1) — 네 detector OR
    sus = (
        (sym_v == "T2-b")
        or (llm_v in SEMANTIC_LABELS)
        or (e_quality_verdict == "T2-e")
        or (nli_verdict == "T2-a")
    )
    tier1 = "suspicious" if sus else "trusted"

    return {
        "sample_id": sid,
        "symbolic": {
            "verdict": sym_v,
            "rule_violations": sym.get("rule_violations", []),
            "evidence": sym.get("evidence", {}),
        },
        "llm": {
            "verdict": llm_v,
            "llm_votes": llm.get("llm_votes", {}),
            "llm_majority": llm.get("llm_majority"),
        },
        "e_quality": {"verdict": e_quality_verdict},
        "nli": {"verdict": nli_verdict},
        "tier1_decision": tier1,
        "tier2_subtype": sub_type,
        "source": source,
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
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--data-dir", type=Path, default=Path("data/pilot"))
    parser.add_argument("--llm-preds-dir", type=Path, default=Path("data/pilot/gate_4"),
                        help="gate_4 의 preds_<lane>.jsonl 디렉토리")
    parser.add_argument("--lanes", nargs="*", default=list(LANES_DEFAULT))
    parser.add_argument("--majority-min", type=int, default=2)
    parser.add_argument("--e-quality-preds", nargs="*", type=Path, default=[
        Path("data/pilot/detector_eval/e_quality_phase1.jsonl"),
        Path("data/pilot/detector_eval/e_quality_phase2.jsonl"),
    ], help="detector_e_quality 의 결과 JSONL 경로들")
    parser.add_argument("--nli-preds", type=Path, default=Path("data/pilot/detector_eval/t2a_nli.jsonl"),
                        help="detector_t2a_nli 결과 JSONL")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    args.out.parent.mkdir(parents=True, exist_ok=True)

    llm = load_llm_preds(args.llm_preds_dir, tuple(args.lanes))
    print(f"  LLM preds loaded: {sum(1 for v in llm.values() if v)} samples", flush=True)

    e_quality = load_e_quality_preds(args.e_quality_preds)
    print(f"  e_quality preds loaded: {len(e_quality)} samples", flush=True)

    nli = load_nli_preds(args.nli_preds)
    print(f"  nli preds loaded: {len(nli)} samples", flush=True)

    n = 0
    with args.out.open("w", encoding="utf-8") as out_f:
        for sample in iter_pilot_samples(args.data_dir):
            sid = sample.get("sample_id")
            votes = llm.get(sid, {}) if sid else {}
            eqv = e_quality.get(sid) if sid else None
            nliv = nli.get(sid) if sid else None
            result = detect(sample, votes, eqv, nliv, majority_min=args.majority_min)
            out_f.write(json.dumps(result, ensure_ascii=False) + "\n")
            n += 1
    print(f"  evaluated {n} samples -> {args.out}", flush=True)

    # Summary
    tier1 = Counter()
    tier2 = Counter()
    source = Counter()
    with args.out.open("r", encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            tier1[r["tier1_decision"]] += 1
            tier2[r["tier2_subtype"] or "—"] += 1
            source[r["source"]] += 1
    print(f"  Tier 1: {dict(sorted(tier1.items()))}")
    print(f"  Tier 2: {dict(sorted(tier2.items()))}")
    print(f"  Source: {dict(sorted(source.items()))}")


if __name__ == "__main__":
    main()
