#!/usr/bin/env python3
"""Gate 3-S — Self-blind Labeling Scorer.

Streamlit UI 가 기록한 `labels_round_{1,2}.jsonl` 과 `sample_token_map.json` 을
읽어 다음을 계산한다:

  - Primary: self_label vs expected_verdict agreement (전체) ≥ 0.85
  - per-type agreement (≥ 0.7)
  - Cohen's κ (self vs expected, chance-corrected)
  - 6x6 confusion matrix (rows: expected, cols: self_label)
  - confidence 분포
  - (round 2 가 있으면) round 1 ↔ round 2 self-consistency

산출: `data/pilot/gate_3s/report_round_{1,2}.json`.

권위 근거: `.omc/plans/2026-05-17_remaining_quality_gates_2_3_4.md` Gate 3-S §측정 지표.

Usage:
  python3 src/gate_3s.py --score --round 1 \
    --labels data/pilot/gate_3s/labels_round_1.jsonl \
    --token-map data/pilot/gate_3s/sample_token_map.json \
    --out data/pilot/gate_3s/report_round_1.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.strip_sample import strip_sample  # noqa: E402

LABELS = ["clean", "T2-a", "T2-b", "T2-c", "T2-d", "T2-e"]

# Round 1 stratified subset (N=100): plan §데이터 서브셋
SUBSET_QUOTAS_ROUND_1 = {
    "normal": 17,
    "t2a": 13,
    "t2b": 13,
    "t2c": 13,
    "t2d": 13,
    "t2e": 13,
    "complex": 18,
}
DEFAULT_SEED = 42


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def cohen_kappa(a: list[str], b: list[str], labels: list[str]) -> float:
    """Chance-corrected Cohen's κ."""
    if not a:
        return 0.0
    n = len(a)
    po = sum(1 for x, y in zip(a, b) if x == y) / n
    ca = Counter(a)
    cb = Counter(b)
    pe = sum((ca[l] / n) * (cb[l] / n) for l in labels)
    if pe >= 1.0:
        return 1.0
    return (po - pe) / (1 - pe)


def load_labels(path: Path) -> dict[str, dict[str, Any]]:
    """JSONL → {sample_token: 최신 record}. back-button 으로 같은 token 이 여러 번 기록될 수 있으므로
    마지막 라인을 유효 라벨로 간주."""
    out: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return out
    with path.open() as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            tok = rec.get("sample_token")
            if tok is None:
                continue
            out[tok] = rec
    return out


def build_confusion(
    expected: list[str], predicted: list[str], labels: list[str]
) -> dict[str, dict[str, int]]:
    """6x6 confusion matrix. row=expected, col=predicted."""
    mat: dict[str, dict[str, int]] = {l: {p: 0 for p in labels} for l in labels}
    for e, p in zip(expected, predicted):
        if e in mat and p in mat[e]:
            mat[e][p] += 1
    return mat


def per_type_agreement(
    expected: list[str], predicted: list[str], labels: list[str]
) -> dict[str, dict[str, Any]]:
    """type 별 (expected 기준) agreement."""
    out: dict[str, dict[str, Any]] = {}
    for lbl in labels:
        idxs = [i for i, e in enumerate(expected) if e == lbl]
        if not idxs:
            out[lbl] = {"n": 0, "agreement": None}
            continue
        agree = sum(1 for i in idxs if expected[i] == predicted[i]) / len(idxs)
        out[lbl] = {"n": len(idxs), "agreement": round(agree, 4)}
    return out


def detect_systematic_bias(
    confusion: dict[str, dict[str, int]], threshold: float = 0.30
) -> list[str]:
    """confusion matrix 에서 한 type 이 다른 type 으로 일관 오분류되는 패턴 탐지.

    row 의 off-diagonal 중 한 cell 이 row 합의 threshold 이상이면 systematic bias 로 신고.
    """
    flags: list[str] = []
    for true_label, row in confusion.items():
        row_total = sum(row.values())
        if row_total == 0:
            continue
        for pred_label, n in row.items():
            if pred_label == true_label:
                continue
            if n / row_total >= threshold:
                flags.append(
                    f"{true_label} → {pred_label}: {n}/{row_total} = "
                    f"{n/row_total:.2f} (≥ {threshold})"
                )
    return flags


def score_round(
    labels_path: Path,
    token_map_path: Path,
    round_idx: int,
) -> dict[str, Any]:
    """단일 round 의 self_label vs expected_verdict 채점."""
    labels = load_labels(labels_path)
    token_map_raw = json.loads(token_map_path.read_text())
    # token_map 은 list[dict] 또는 dict 둘 다 허용
    if isinstance(token_map_raw, list):
        expected_by_token = {m["sample_token"]: m["expected_verdict"] for m in token_map_raw}
        category_by_token = {m["sample_token"]: m.get("category") for m in token_map_raw}
    else:
        expected_by_token = {t: v.get("expected_verdict") for t, v in token_map_raw.items()}
        category_by_token = {t: v.get("category") for t, v in token_map_raw.items()}

    tokens = sorted(set(labels.keys()) & set(expected_by_token.keys()))
    if not tokens:
        raise SystemExit(f"labels ∩ token_map 교집합 비어 있음. labels_path={labels_path}")

    expected = [expected_by_token[t] for t in tokens]
    predicted = [labels[t]["label"] for t in tokens]
    confidences = [labels[t].get("confidence") for t in tokens]

    overall = sum(1 for e, p in zip(expected, predicted) if e == p) / len(tokens)
    kappa = cohen_kappa(expected, predicted, LABELS)
    per_type = per_type_agreement(expected, predicted, LABELS)
    confusion = build_confusion(expected, predicted, LABELS)
    bias_flags = detect_systematic_bias(confusion)

    conf_hist: dict[str, int] = {str(k): 0 for k in (1, 2, 3, 4, 5)}
    conf_hist["unset"] = 0
    for c in confidences:
        if c in (1, 2, 3, 4, 5):
            conf_hist[str(c)] += 1
        else:
            conf_hist["unset"] += 1

    # category-wise breakdown (조감용)
    by_category: dict[str, dict[str, Any]] = {}
    for t, e, p in zip(tokens, expected, predicted):
        cat = category_by_token.get(t, "?") or "?"
        c = by_category.setdefault(cat, {"n": 0, "agree": 0})
        c["n"] += 1
        if e == p:
            c["agree"] += 1
    for cat, v in by_category.items():
        v["agreement"] = round(v["agree"] / v["n"], 4) if v["n"] else None

    disagreements = [
        {
            "sample_token": t,
            "self_label": p,
            "expected": e,
            "category": category_by_token.get(t),
            "confidence": labels[t].get("confidence"),
            "notes": labels[t].get("notes", ""),
        }
        for t, e, p in zip(tokens, expected, predicted)
        if e != p
    ]

    report = {
        "round": round_idx,
        "n": len(tokens),
        "overall_agreement": round(overall, 4),
        "cohen_kappa": round(kappa, 4),
        "per_type": per_type,
        "by_category": by_category,
        "confusion": confusion,
        "systematic_bias_flags": bias_flags,
        "confidence_histogram": conf_hist,
        "disagreements": disagreements,
        "pass_criteria": {
            "overall_agreement_ge_0.85": overall >= 0.85,
            "all_per_type_ge_0.7": all(
                (v["agreement"] is None) or (v["agreement"] >= 0.7)
                for v in per_type.values()
            ),
            "no_systematic_bias": len(bias_flags) == 0,
        },
        "generated_at": _now_iso(),
    }
    return report


def score_round_consistency(
    labels_r1_path: Path, labels_r2_path: Path
) -> dict[str, Any] | None:
    """Round 1 ↔ Round 2 self-consistency (선택, Gate 2 cross-check 역할)."""
    r1 = load_labels(labels_r1_path)
    r2 = load_labels(labels_r2_path)
    common = sorted(set(r1) & set(r2))
    if not common:
        return None
    a = [r1[t]["label"] for t in common]
    b = [r2[t]["label"] for t in common]
    overall = sum(1 for x, y in zip(a, b) if x == y) / len(common)
    kappa = cohen_kappa(a, b, LABELS)
    return {
        "n_paired": len(common),
        "overall_agreement": round(overall, 4),
        "cohen_kappa": round(kappa, 4),
    }


def select_subset(
    manifest_path: Path, quotas: dict[str, int], seed: int = DEFAULT_SEED
) -> list[dict[str, Any]]:
    """파일럿 manifest 에서 stratified subset 추출. Gate 3-S Round 1 기본 N=100."""
    with manifest_path.open() as f:
        manifest = json.load(f)
    samples = manifest["samples"]
    rng = random.Random(seed)

    def _filter(prefix: str) -> list[dict[str, Any]]:
        return [s for s in samples if s["file"].startswith(prefix)]

    buckets = {
        "normal": _filter("normal/"),
        "t2a": _filter("t2a_factual/"),
        "t2b": _filter("t2b_numerical/"),
        "t2c": _filter("t2c_fabrication/"),
        "t2d": _filter("t2d_omission/"),
        "t2e": _filter("t2e_quality/"),
        "complex": _filter("complex/"),
    }
    chosen: list[dict[str, Any]] = []
    for bucket, n in quotas.items():
        pool = buckets[bucket]
        if len(pool) < n:
            raise SystemExit(f"bucket '{bucket}': {len(pool)} < quota {n}")
        chosen.extend(rng.sample(pool, n))
    return chosen


def cmd_prepare(args: argparse.Namespace) -> None:
    """subset 추출 + stripping → gate_3s/round_{1,2}/ + sample_token_map.json."""
    gate_dir: Path = args.out
    gate_dir.mkdir(parents=True, exist_ok=True)
    pilot_dir: Path = args.pilot
    manifest_path = pilot_dir / "manifest.json"

    subset = select_subset(manifest_path, SUBSET_QUOTAS_ROUND_1, seed=args.seed)
    salt = f"gate3s_seed{args.seed}"

    token_map: list[dict[str, Any]] = []
    for entry in subset:
        sample_path = pilot_dir / entry["file"]
        with sample_path.open() as f:
            sample = json.load(f)
        stripped = strip_sample(sample, salt=salt)
        tok = stripped["sample_id"]
        for sub in ["round_1", "round_2"]:
            out_path = gate_dir / sub / f"{tok}.json"
            out_path.parent.mkdir(parents=True, exist_ok=True)
            with out_path.open("w", encoding="utf-8") as f:
                json.dump(stripped, f, ensure_ascii=False, indent=2)
        token_map.append({
            "sample_token": tok,
            "original_sample_id": entry["sample_id"],
            "category": entry.get("category"),
            "expected_verdict": entry.get("expected_verdict"),
            "file": entry["file"],
        })

    (gate_dir / "sample_token_map.json").write_text(
        json.dumps(token_map, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (gate_dir / "subset_seed.json").write_text(
        json.dumps({"seed": args.seed, "n": len(token_map), "created": _now_iso(),
                    "quotas": SUBSET_QUOTAS_ROUND_1}),
        encoding="utf-8",
    )
    print(f"prepared {len(token_map)} samples × 2 rounds → {gate_dir}")


def cmd_score(args: argparse.Namespace) -> None:
    report = score_round(args.labels, args.token_map, args.round)
    if args.labels_other_round and args.labels_other_round.exists():
        consistency = score_round_consistency(args.labels, args.labels_other_round)
        if consistency:
            report["round_consistency"] = consistency
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\nreport → {args.out}")


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    pp = sub.add_parser("prepare", help="subset 100건 추출 + stripping")
    pp.add_argument(
        "--out", type=Path, default=ROOT / "data" / "pilot" / "gate_3s"
    )
    pp.add_argument("--pilot", type=Path, default=ROOT / "data" / "pilot")
    pp.add_argument("--seed", type=int, default=DEFAULT_SEED)
    pp.set_defaults(func=cmd_prepare)

    ps = sub.add_parser("score", help="self_label vs expected_verdict 채점")
    ps.add_argument("--round", type=int, required=True, choices=[1, 2])
    ps.add_argument("--labels", type=Path, required=True)
    ps.add_argument("--token-map", type=Path, required=True)
    ps.add_argument("--labels-other-round", type=Path, default=None)
    ps.add_argument("--out", type=Path, required=True)
    ps.set_defaults(func=cmd_score)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
