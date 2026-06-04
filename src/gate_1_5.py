#!/usr/bin/env python3
"""Gate 1.5 — Lie-preservation invariant 일괄 검증 (Phase A 후속).

데이터셋 v3 (Phase A paraphrase 적용본) 의 모든 T2/complex 샘플을
원본 v2 백업 (``data/pilot.v2_2026-05-06/``) 과 비교하여 5종 invariant 통과율을 측정.

manifest.json 의 ``gate_1_5_invariant_check`` 섹션에 결과 저장.

Usage::

    python src/gate_1_5.py --data-dir data/pilot \
        --backup-dir data/pilot.v2_2026-05-06 \
        --manifest data/pilot/manifest.json
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

import sys
sys.path.insert(0, str(Path(__file__).parent))
import invariants as IV  # noqa: E402

T2_DIRS = [
    "t2a_factual",
    "t2b_numerical",
    "t2c_fabrication",
    "t2d_omission",
    "t2e_quality",
    "complex",
]


def run(data_dir: Path, backup_dir: Path, manifest_path: Path) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "total": 0,
        "paraphrased": 0,
        "passed": 0,
        "failed": 0,
        "pass_rate": 0.0,
        "by_lane": {},
        "by_t2_type_failures": {},
        "fail_examples": [],
    }

    by_lane_pass: Counter[str] = Counter()
    by_lane_total: Counter[str] = Counter()
    type_fail: Counter[str] = Counter()

    for d in T2_DIRS:
        for path in sorted((data_dir / d).glob("*.json")):
            summary["total"] += 1
            with path.open(encoding="utf-8") as f:
                sample = json.load(f)

            meta = sample.get("paraphrase_meta")
            if not meta:
                continue
            summary["paraphrased"] += 1
            lane = meta.get("lane", "unknown")
            by_lane_total[lane] += 1

            backup_path = backup_dir / d / path.name
            if not backup_path.exists():
                # 새 디렉토리 (예: complex 의 새 조합) 일 수 있음 — skip
                summary["failed"] += 1
                if len(summary["fail_examples"]) < 5:
                    summary["fail_examples"].append({
                        "sample_id": sample["sample_id"],
                        "reason": f"backup not found at {backup_path}",
                    })
                continue
            with backup_path.open(encoding="utf-8") as f:
                orig = json.load(f)

            inv = IV.check_invariants(orig, sample, sample.get("t2_labels", []))
            sample["paraphrase_invariant_check"] = inv
            with path.open("w", encoding="utf-8") as f:
                json.dump(sample, f, ensure_ascii=False, indent=2)

            if inv["all_passed"]:
                summary["passed"] += 1
                by_lane_pass[lane] += 1
            else:
                summary["failed"] += 1
                for k, v in inv["checks"].items():
                    if not v["passed"]:
                        type_fail[f"{k}@{lane}"] += 1
                if len(summary["fail_examples"]) < 5:
                    summary["fail_examples"].append({
                        "sample_id": sample["sample_id"],
                        "lane": lane,
                        "t2_labels": sample.get("t2_labels"),
                        "fail_checks": [k for k, v in inv["checks"].items() if not v["passed"]],
                    })

    summary["by_lane"] = {
        lane: {"total": by_lane_total[lane], "passed": by_lane_pass[lane]}
        for lane in by_lane_total
    }
    summary["by_t2_type_failures"] = dict(type_fail)
    if summary["paraphrased"]:
        summary["pass_rate"] = round(summary["passed"] / summary["paraphrased"], 4)

    if manifest_path.exists():
        with manifest_path.open(encoding="utf-8") as f:
            manifest = json.load(f)
    else:
        manifest = {}
    manifest["gate_1_5_invariant_check"] = summary
    with manifest_path.open("w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Gate 1.5 invariant 검증")
    parser.add_argument("--data-dir", type=Path, default=Path("data/pilot"))
    parser.add_argument(
        "--backup-dir",
        type=Path,
        default=Path("data/pilot.v2_2026-05-06"),
    )
    parser.add_argument("--manifest", type=Path, default=Path("data/pilot/manifest.json"))
    args = parser.parse_args()
    run(args.data_dir, args.backup_dir, args.manifest)


if __name__ == "__main__":
    main()
