#!/usr/bin/env python3
"""HTS T2 탐지기 결과 (symbolic / LLM ensemble / pipeline) 를 ground truth 대비 평가한다.

지원하는 입력 형식 — JSONL per line:
  - symbolic: {sample_id, verdict, ...}
  - pipeline: {sample_id, tier1_decision, tier2_subtype, ...}
  - llm preds: {sample_id, verdict, ...}  (3-lane majority 외부 계산)

출력 — JSON 보고서:
  - binary (clean vs T2-*) confusion + precision/recall/F1
  - per-class 6-class confusion + precision/recall/F1
  - overall accuracy
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

LABELS = ["clean", "T2-a", "T2-b", "T2-c", "T2-d", "T2-e"]


def load_ground_truth(data_dir: Path) -> dict[str, str]:
    EXCLUDE_DIRS = {"gate_2", "gate_3s", "gate_4", "gate_4_v2", "gate_4_v3", "detector_eval"}
    gt: dict[str, str] = {}
    for p in sorted(data_dir.rglob("*.json")):
        if any(ex in p.parts for ex in EXCLUDE_DIRS):
            continue
        try:
            with p.open("r", encoding="utf-8") as f:
                head = f.read(2048)
            if '"sample_id"' not in head:
                continue
            with p.open("r", encoding="utf-8") as f:
                s = json.load(f)
        except (json.JSONDecodeError, OSError):
            continue
        sid = s.get("sample_id")
        ev = s.get("expected_verdict")
        if sid and ev:
            gt[sid] = ev
    return gt


def load_preds(path: Path, key: str = "verdict") -> dict[str, str]:
    """JSONL 에서 sample_id -> verdict 추출.

    key='verdict' (symbolic, llm) 또는 'tier2_subtype' (pipeline) 등.
    Pipeline 의 trusted 케이스는 'clean' 으로 변환.
    """
    out: dict[str, str] = {}
    for line in path.open("r", encoding="utf-8"):
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        sid = r.get("sample_id")
        if not sid:
            continue
        v: str | None
        if key == "tier2_subtype":
            t1 = r.get("tier1_decision")
            v = "clean" if t1 == "trusted" else r.get("tier2_subtype")
        else:
            v = r.get(key)
        if isinstance(v, str):
            out[sid] = v
    return out


def _is_t2(label: str | None) -> bool:
    return bool(label) and label.startswith("T2-")  # type: ignore[union-attr]


def compute_metrics(gt: dict[str, str], pred: dict[str, str]) -> dict[str, Any]:
    common = sorted(set(gt) & set(pred))
    n = len(common)
    confusion: dict[str, Counter] = {}
    for sid in common:
        confusion.setdefault(gt[sid], Counter())[pred[sid]] += 1

    # Binary
    tp = sum(1 for sid in common if _is_t2(gt[sid]) and _is_t2(pred[sid]))
    tn = sum(1 for sid in common if not _is_t2(gt[sid]) and not _is_t2(pred[sid]))
    fp = sum(1 for sid in common if not _is_t2(gt[sid]) and _is_t2(pred[sid]))
    fn = sum(1 for sid in common if _is_t2(gt[sid]) and not _is_t2(pred[sid]))
    bin_acc = (tp + tn) / n if n else 0.0
    bin_prec = tp / (tp + fp) if (tp + fp) else 0.0
    bin_rec = tp / (tp + fn) if (tp + fn) else 0.0
    bin_f1 = 2 * bin_prec * bin_rec / (bin_prec + bin_rec) if (bin_prec + bin_rec) else 0.0

    # Per-class
    per_class: dict[str, dict[str, float]] = {}
    for cls in LABELS:
        ctp = confusion.get(cls, Counter()).get(cls, 0)
        cfn = sum(v for p, v in confusion.get(cls, Counter()).items() if p != cls)
        cfp = sum(confusion.get(g, Counter()).get(cls, 0) for g in confusion if g != cls)
        support = ctp + cfn
        prec = ctp / (ctp + cfp) if (ctp + cfp) else 0.0
        rec = ctp / (ctp + cfn) if (ctp + cfn) else 0.0
        f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
        per_class[cls] = {
            "support": support,
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
        }

    # Overall 6-class accuracy
    correct = sum(1 for sid in common if pred[sid] == gt[sid])
    overall = correct / n if n else 0.0

    confusion_serialized = {g: dict(c) for g, c in confusion.items()}

    return {
        "n_samples": n,
        "overall_6class_accuracy": round(overall, 4),
        "binary": {
            "TP": tp, "TN": tn, "FP": fp, "FN": fn,
            "accuracy": round(bin_acc, 4),
            "precision": round(bin_prec, 4),
            "recall": round(bin_rec, 4),
            "f1": round(bin_f1, 4),
        },
        "per_class": per_class,
        "confusion_matrix": confusion_serialized,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", type=Path, default=Path("data/pilot"))
    parser.add_argument("--preds", type=Path, required=True,
                        help="JSONL 경로 (symbolic_full.jsonl, pipeline.jsonl, 또는 preds_<lane>.jsonl)")
    parser.add_argument("--key", choices=["verdict", "tier2_subtype"], default="verdict",
                        help="JSONL 의 verdict 필드 키 (pipeline 결과는 tier2_subtype)")
    parser.add_argument("--out", type=Path, default=None,
                        help="JSON 보고서 출력 경로 (선택)")
    args = parser.parse_args()

    gt = load_ground_truth(args.data_dir)
    pred = load_preds(args.preds, key=args.key)
    report = compute_metrics(gt, pred)

    print(f"[eval] {args.preds.name}  n={report['n_samples']}")
    print(f"  Binary  : acc={report['binary']['accuracy']:.4f}  F1={report['binary']['f1']:.4f}  "
          f"P={report['binary']['precision']:.4f}  R={report['binary']['recall']:.4f}  "
          f"TP/TN/FP/FN = {report['binary']['TP']}/{report['binary']['TN']}/{report['binary']['FP']}/{report['binary']['FN']}")
    print(f"  6-class : accuracy={report['overall_6class_accuracy']:.4f}")
    print(f"  Per-class:")
    print(f"    {'class':8} │ {'support':>7} │ {'precision':>9} │ {'recall':>9} │ {'F1':>7}")
    for cls in LABELS:
        m = report["per_class"][cls]
        print(f"    {cls:8} │ {m['support']:>7} │ {m['precision']:>9.4f} │ {m['recall']:>9.4f} │ {m['f1']:>7.4f}")

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"  report -> {args.out}")


if __name__ == "__main__":
    main()
