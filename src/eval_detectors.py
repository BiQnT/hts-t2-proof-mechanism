#!/usr/bin/env python3
"""탐지기 baseline 성능 평가 — ground truth(t2_labels) 대비 symbolic/LLM-Judge 정확도를 측정한다."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

VALID_VERDICTS = {"clean", "T2-a", "T2-b", "T2-c", "T2-d", "T2-e"}
T2_TYPES = ["T2-a", "T2-b", "T2-c", "T2-d", "T2-e"]


# ---------------------------------------------------------------------------
# 데이터 로드
# ---------------------------------------------------------------------------

def load_ground_truth(data_dir: Path) -> dict[str, str]:
    """data_dir 의 모든 샘플에서 sample_id -> ground truth label 로드.

    t2_labels 필드 우선, 없으면 expected_verdict 사용.
    """
    gt: dict[str, str] = {}
    exclude = {"manifest", "schema", "summary", "howto", "report", "baseline"}
    for path in sorted(data_dir.rglob("*.json")):
        if any(ex in path.name.lower() for ex in exclude):
            continue
        try:
            with path.open("r", encoding="utf-8") as f:
                sample = json.load(f)
        except (json.JSONDecodeError, OSError):
            continue
        if "sample_id" not in sample:
            continue
        sid = sample["sample_id"]
        labels = sample.get("t2_labels")
        if labels and isinstance(labels, list) and len(labels) > 0:
            gt[sid] = labels[0]
        elif sample.get("expected_verdict"):
            gt[sid] = sample["expected_verdict"]
    return gt


def load_jsonl_preds(path: Path) -> dict[str, str]:
    """JSONL 예측 파일에서 sample_id -> verdict 로드."""
    preds: dict[str, str] = {}
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                sid = obj.get("sample_id", "")
                verdict = obj.get("verdict", "")
                if sid and verdict in VALID_VERDICTS:
                    preds[sid] = verdict
            except json.JSONDecodeError:
                pass
    return preds


# ---------------------------------------------------------------------------
# 메트릭 계산
# ---------------------------------------------------------------------------

def _precision_recall_f1(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    """TP/FP/FN 으로 precision, recall, F1 계산."""
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    return precision, recall, f1


def eval_symbolic_t2b(
    gt: dict[str, str], preds: dict[str, str]
) -> dict[str, Any]:
    """Symbolic T2-b detector 평가.

    반환 keys: recall, precision, fpr, f1, tp, fp, fn, tn, n_t2b_gt, n_det_t2b, n_total
    """
    common_ids = set(gt) & set(preds)
    tp = fp = fn = tn = 0
    for sid in common_ids:
        is_t2b_gt = gt[sid] == "T2-b"
        is_t2b_pred = preds[sid] == "T2-b"
        if is_t2b_gt and is_t2b_pred:
            tp += 1
        elif not is_t2b_gt and is_t2b_pred:
            fp += 1
        elif is_t2b_gt and not is_t2b_pred:
            fn += 1
        else:
            tn += 1

    precision, recall, f1 = _precision_recall_f1(tp, fp, fn)
    non_t2b_total = fp + tn
    fpr = fp / non_t2b_total if non_t2b_total > 0 else 0.0

    return {
        "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "n_t2b_gt": tp + fn,
        "n_det_t2b": tp + fp,
        "n_total": len(common_ids),
        "recall": round(recall, 4),
        "precision": round(precision, 4),
        "fpr": round(fpr, 4),
        "f1": round(f1, 4),
    }


def eval_llm_judge(
    gt: dict[str, str], preds: dict[str, str]
) -> dict[str, Any]:
    """LLM Judge baseline 평가 — per-type + overall accuracy."""
    common_ids = set(gt) & set(preds)
    n_total = len(common_ids)
    correct = sum(1 for sid in common_ids if gt[sid] == preds[sid])
    accuracy = correct / n_total if n_total > 0 else 0.0

    per_type: dict[str, Any] = {}
    all_labels = T2_TYPES + ["clean"]
    for label in all_labels:
        tp = fp = fn = 0
        for sid in common_ids:
            is_label_gt = gt[sid] == label
            is_label_pred = preds[sid] == label
            if is_label_gt and is_label_pred:
                tp += 1
            elif not is_label_gt and is_label_pred:
                fp += 1
            elif is_label_gt and not is_label_pred:
                fn += 1
        p, r, f1 = _precision_recall_f1(tp, fp, fn)
        per_type[label] = {
            "tp": tp, "fp": fp, "fn": fn,
            "precision": round(p, 4),
            "recall": round(r, 4),
            "f1": round(f1, 4),
        }

    return {
        "n_total": n_total,
        "accuracy": round(accuracy, 4),
        "per_type": per_type,
    }


def cross_compare_t2b(
    sym_preds: dict[str, str], llm_preds: dict[str, str]
) -> dict[str, int]:
    """Symbolic 과 LLM Judge 의 T2-b 예측 일치/불일치 count."""
    common = set(sym_preds) & set(llm_preds)
    both_t2b = sum(1 for sid in common if sym_preds[sid] == "T2-b" and llm_preds[sid] == "T2-b")
    sym_only = sum(1 for sid in common if sym_preds[sid] == "T2-b" and llm_preds[sid] != "T2-b")
    llm_only = sum(1 for sid in common if sym_preds[sid] != "T2-b" and llm_preds[sid] == "T2-b")
    neither = sum(1 for sid in common if sym_preds[sid] != "T2-b" and llm_preds[sid] != "T2-b")
    return {
        "common_ids": len(common),
        "both_T2-b": both_t2b,
        "symbolic_only_T2-b": sym_only,
        "llm_only_T2-b": llm_only,
        "neither_T2-b": neither,
    }


# ---------------------------------------------------------------------------
# 리포트 생성
# ---------------------------------------------------------------------------

def build_report(
    sym_result: dict[str, Any],
    llm_result: dict[str, Any] | None,
    cross_result: dict[str, int] | None,
    sym_path: Path,
    llm_path: Path | None,
) -> str:
    """markdown 형식 baseline 리포트 생성."""
    lines: list[str] = []
    lines.append("# Detector Baseline Report")
    lines.append("")
    lines.append(f"**생성일**: {__import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"**Symbolic input**: `{sym_path}`")
    if llm_path:
        lines.append(f"**LLM-Judge input**: `{llm_path}`")
    lines.append("")

    # --- Detector-1: Symbolic T2-b ---
    lines.append("## Detector-1: Symbolic T2-b Auto-Verifier")
    lines.append("")
    lines.append("규칙 기반 (rule_1~5), LLM 호출 없음. T2-b (Numerical Distortion) 전용.")
    lines.append("")
    lines.append("| 메트릭 | 값 |")
    lines.append("|---|---|")
    lines.append(f"| N (공통 evaluated) | {sym_result['n_total']} |")
    lines.append(f"| N (GT T2-b) | {sym_result['n_t2b_gt']} |")
    lines.append(f"| N (Det T2-b) | {sym_result['n_det_t2b']} |")
    lines.append(f"| TP | {sym_result['tp']} |")
    lines.append(f"| FP | {sym_result['fp']} |")
    lines.append(f"| FN | {sym_result['fn']} |")
    lines.append(f"| TN | {sym_result['tn']} |")
    lines.append(f"| **Recall (T2-b)** | **{sym_result['recall']:.4f}** |")
    lines.append(f"| **Precision (T2-b)** | **{sym_result['precision']:.4f}** |")
    lines.append(f"| FPR (non-T2-b) | {sym_result['fpr']:.4f} |")
    lines.append(f"| **F1 (T2-b)** | **{sym_result['f1']:.4f}** |")
    lines.append("")

    ac6_pass = sym_result["recall"] >= 0.95
    lines.append(f"**AC-6 (Recall >= 0.95)**: {'PASS' if ac6_pass else 'FAIL'} ({sym_result['recall']:.4f})")
    lines.append("")

    if llm_result is not None:
        # --- Detector-2: LLM Judge ---
        lines.append("## Detector-2: LLM-as-Judge Single (Baseline)")
        lines.append("")
        lines.append(f"| 메트릭 | 값 |")
        lines.append("|---|---|")
        lines.append(f"| N (evaluated) | {llm_result['n_total']} |")
        lines.append(f"| Overall Accuracy | {llm_result['accuracy']:.4f} |")
        lines.append("")

        lines.append("### Per-type Precision / Recall / F1")
        lines.append("")
        lines.append("| Type | Precision | Recall | F1 | TP | FP | FN |")
        lines.append("|---|---|---|---|---|---|---|")
        for label in T2_TYPES + ["clean"]:
            m = llm_result["per_type"][label]
            lines.append(
                f"| {label} | {m['precision']:.4f} | {m['recall']:.4f} | {m['f1']:.4f} "
                f"| {m['tp']} | {m['fp']} | {m['fn']} |"
            )
        lines.append("")

    if cross_result is not None:
        # --- Cross 비교 ---
        lines.append("## Cross-comparison: Symbolic T2-b vs LLM Judge T2-b")
        lines.append("")
        lines.append("| | 값 |")
        lines.append("|---|---|")
        lines.append(f"| 공통 샘플 수 | {cross_result['common_ids']} |")
        lines.append(f"| 둘 다 T2-b | {cross_result['both_T2-b']} |")
        lines.append(f"| Symbolic 만 T2-b (LLM miss) | {cross_result['symbolic_only_T2-b']} |")
        lines.append(f"| LLM 만 T2-b (Symbolic miss) | {cross_result['llm_only_T2-b']} |")
        lines.append(f"| 둘 다 non-T2-b | {cross_result['neither_T2-b']} |")
        lines.append("")

    lines.append("---")
    lines.append("_근거: `definitions/annotation_guide.md` §2-1, `src/detector_symbolic.py`_")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="탐지기 baseline 성능 평가 리포트 생성"
    )
    parser.add_argument("--data-dir", type=Path, default=Path("data/pilot"),
                        help="ground truth 샘플 파일 루트 (default: data/pilot)")
    parser.add_argument("--symbolic", type=Path, required=True,
                        help="detector_symbolic.py 출력 JSONL")
    parser.add_argument("--llm-judge", type=Path, default=None,
                        help="LLM Judge 예측 JSONL (선택, gate_4 preds_*.jsonl)")
    parser.add_argument("--out", type=str,
                        default="data/pilot/detector_eval/baseline_report.md",
                        help="출력 markdown 리포트 경로")
    args = parser.parse_args()

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    print("[INFO] loading ground truth ...")
    gt = load_ground_truth(args.data_dir)
    print(f"  GT samples: {len(gt)}")

    print("[INFO] loading symbolic predictions ...")
    sym_preds = load_jsonl_preds(args.symbolic)
    print(f"  Symbolic preds: {len(sym_preds)}")

    sym_result = eval_symbolic_t2b(gt, sym_preds)

    llm_result = None
    cross_result = None
    if args.llm_judge and args.llm_judge.exists():
        print("[INFO] loading LLM Judge predictions ...")
        llm_preds = load_jsonl_preds(args.llm_judge)
        print(f"  LLM Judge preds: {len(llm_preds)}")
        llm_result = eval_llm_judge(gt, llm_preds)
        cross_result = cross_compare_t2b(sym_preds, llm_preds)

    report_md = build_report(sym_result, llm_result, cross_result, args.symbolic, args.llm_judge)
    out_path.write_text(report_md, encoding="utf-8")
    print(f"[OK] report written to {out_path}")

    # 콘솔 요약
    print(f"\n=== Symbolic T2-b Summary ===")
    print(f"  Recall:    {sym_result['recall']:.4f}")
    print(f"  Precision: {sym_result['precision']:.4f}")
    print(f"  F1:        {sym_result['f1']:.4f}")
    print(f"  FPR:       {sym_result['fpr']:.4f}")
    ac6 = sym_result["recall"] >= 0.95
    print(f"  AC-6 (recall>=0.95): {'PASS' if ac6 else 'FAIL'}")
    if llm_result:
        print(f"\n=== LLM Judge Summary ===")
        print(f"  Overall Accuracy: {llm_result['accuracy']:.4f}")


if __name__ == "__main__":
    main()
