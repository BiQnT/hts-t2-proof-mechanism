#!/usr/bin/env python3
"""파일럿 데이터셋 Gate 1 (Schema Validation) 검증기.

검증 항목:
1. 각 JSON 파일이 parse 가능한가 (syntactic validity)
2. ``extensions.hts`` 에 ``{steps, agentReport, metrics, proof}`` 4블록이 모두 존재
3. top-level 메타 필드 7종 (sample_id, category, source_normal_id, t2_labels,
   perturbation_track, perturbed_fields, rationale, expected_verdict, severity, seed) 존재
4. 각 step 에 ``stepIndex / action / timestamp / input / httpStatus / latencyMs / status`` 존재

출력: pass / fail count + manifest.json 생성
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

REQUIRED_META_FIELDS = [
    "sample_id",
    "category",
    "source_normal_id",
    "t2_labels",
    "perturbation_track",
    "perturbed_fields",
    "rationale",
    "expected_verdict",
    "severity",
    "seed",
]

REQUIRED_HTS_BLOCKS = ["steps", "agentReport", "metrics", "proof"]

REQUIRED_STEP_FIELDS = [
    "stepIndex",
    "action",
    "timestamp",
    "input",
    "httpStatus",
    "latencyMs",
    "status",
]


def validate_sample(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    # Normal samples (category 'normal') 은 t2_labels 없음 — meta 검증 시 normal 인지 확인
    is_normal = data.get("expected_verdict") == "clean" or data.get("t2_labels") in (None, [])
    for key in REQUIRED_META_FIELDS:
        if key not in data:
            # normal 샘플은 source_normal_id / t2_labels / perturbation_track / perturbed_fields /
            # rationale / severity 가 없을 수 있음. 단 sample_id, category, expected_verdict, seed 는 필수
            if is_normal and key in {
                "source_normal_id", "t2_labels", "perturbation_track",
                "perturbed_fields", "rationale", "severity",
            }:
                continue
            errors.append(f"missing meta field: {key}")
    ext = data.get("extensions", {})
    hts = ext.get("hts") if isinstance(ext, dict) else None
    if not isinstance(hts, dict):
        errors.append("missing extensions.hts")
        return errors
    for block in REQUIRED_HTS_BLOCKS:
        if block not in hts:
            errors.append(f"missing extensions.hts.{block}")
    steps = hts.get("steps", [])
    if not isinstance(steps, list):
        errors.append("extensions.hts.steps is not a list")
    else:
        for i, step in enumerate(steps):
            if not isinstance(step, dict):
                errors.append(f"step[{i}] is not an object")
                continue
            for fld in REQUIRED_STEP_FIELDS:
                if fld not in step:
                    errors.append(f"step[{i}] missing {fld}")
    agent_report = hts.get("agentReport", {})
    if not isinstance(agent_report, dict) or "summary" not in agent_report:
        errors.append("agentReport missing or lacks summary")
    metrics = hts.get("metrics", {})
    if not isinstance(metrics, dict) or "totalSteps" not in metrics:
        errors.append("metrics missing or lacks totalSteps")
    return errors


def collect_manifest_record(path: Path, data: dict[str, Any]) -> dict[str, Any]:
    return {
        "file": str(path.relative_to(path.parents[1])) if len(path.parents) > 1 else str(path),
        "sample_id": data.get("sample_id"),
        "category": data.get("category"),
        "source_normal_id": data.get("source_normal_id"),
        "t2_labels": data.get("t2_labels"),
        "perturbation_track": data.get("perturbation_track"),
        "perturbed_fields": data.get("perturbed_fields"),
        "expected_verdict": data.get("expected_verdict"),
        "severity": data.get("severity"),
        "seed": data.get("seed"),
        "step_count": len(
            data.get("extensions", {}).get("hts", {}).get("steps", [])
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="파일럿 데이터 Gate 1 검증기")
    parser.add_argument("--data-dir", type=Path, default=Path("data/pilot"))
    parser.add_argument(
        "--manifest", type=Path, default=Path("data/pilot/manifest.json")
    )
    args = parser.parse_args()

    paths = sorted(
        p
        for p in args.data_dir.rglob("*.json")
        if p.name != "manifest.json"
    )
    pass_count = 0
    fail_count = 0
    manifest_records: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []

    for p in paths:
        try:
            with p.open(encoding="utf-8") as f:
                data = json.load(f)
        except json.JSONDecodeError as e:
            fail_count += 1
            failures.append({"file": str(p), "error": f"JSONDecodeError: {e}"})
            continue
        errors = validate_sample(data)
        if errors:
            fail_count += 1
            failures.append({"file": str(p), "errors": errors})
        else:
            pass_count += 1
        manifest_records.append(collect_manifest_record(p, data))

    by_bucket: dict[str, int] = {}
    for rec in manifest_records:
        bucket = Path(rec["file"]).parent.name
        by_bucket[bucket] = by_bucket.get(bucket, 0) + 1

    summary = {
        "total": pass_count + fail_count,
        "pass": pass_count,
        "fail": fail_count,
        "pass_rate": round(pass_count / max(1, pass_count + fail_count), 4),
        "by_bucket": by_bucket,
        "failures": failures,
    }

    manifest = {
        "generated_at": "2026-04-22",
        "seed": 42,
        "gate1_schema_validation": summary,
        "samples": manifest_records,
    }
    with args.manifest.open("w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if fail_count:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
