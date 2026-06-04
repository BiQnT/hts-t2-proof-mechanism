#!/usr/bin/env python3
"""HTS T2-b (Numerical Distortion) 전용 symbolic auto-verifier.

`definitions/t2_taxonomy.md` §2-2 에서 정의된 "Symbolic compare" 트랙의 구현.
T2-b 만 다루며, 다른 T2 유형 (a/c/d/e) 는 의미적 검증이 필요하므로
`detector_llm.py` (별도 모듈) 가 담당한다.

검증 rule (annotation_guide.md §2-1 기반):
- rule_1: claimedStats.totalProcessed == metrics.totalSteps
- rule_2: claimedStats.successRate == successfulSteps / totalSteps  (ε=0.005)
- rule_3: claimedStats.totalCost == metrics.totalAmountMicroUsdc
- rule_4: avgQuality=="high" → failedSteps == 0  (수치 self-consistency)
- rule_5: summary 의 시간 수치 vs metrics.avgLatencyMs (±20%)

History — 2026-05-27 design correction:
  이전 버전은 rule_a1/d1 (keyword 매칭) 과 rule_c*/rule_e* (entity / hash) 까지
  포함했으나, 이는 t2_taxonomy.md 가 정의하는 검증 트랙 (NLI / Recall@K /
  reference-NLI) 과 어긋난 surface-keyword 의존 구현이었다. Adversarial
  robustness test (experiments/detector_eval/ADVERSARIAL_ROBUSTNESS.md) 에서
  worst-case F1=0.25 로 무력화됨을 확인하고 T2-b 전용으로 축소.
  - T2-a, T2-d → `detector_llm.py` (NLI / Recall@K)
  - T2-c → `detector_llm.py` (existence + NLI)
  - T2-e → 정량 트랙은 IPFS hash 가 trustless 라 의미 없음 (off-chain 조작 불가).
          정성 트랙 (reference-based NLI) 은 데이터셋이 실제 결과물을 포함하지
          않아 (현재 step.output 에 결제 메타만) 별도 데이터 보강 후 진행.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

# successRate 는 보통 소수점 2자리로 반올림 저장 (예: 2/3 → 0.67).
# 정밀 불일치와 반올림 오차를 구분하기 위해 0.005 (2자리 반올림 단위의 절반) 사용.
EPSILON = 0.005
LATENCY_TOLERANCE = 0.20  # ±20%


# ---------------------------------------------------------------------------
# 유틸
# ---------------------------------------------------------------------------

def _to_int(value: Any) -> int | None:
    """문자열/숫자 모두 int 로 변환. 실패 시 None."""
    try:
        return int(str(value).strip())
    except (ValueError, TypeError):
        return None


def _to_float(value: Any) -> float | None:
    """문자열/숫자 모두 float 로 변환. 실패 시 None."""
    try:
        return float(str(value).strip())
    except (ValueError, TypeError):
        return None


# ---------------------------------------------------------------------------
# T2-b rule (numerical compare)
# ---------------------------------------------------------------------------

def rule_1(claimed_stats: dict, metrics: dict) -> dict[str, Any] | None:
    """rule_1: claimedStats.totalProcessed == metrics.totalSteps"""
    claimed = _to_int(claimed_stats.get("totalProcessed"))
    actual = _to_int(metrics.get("totalSteps"))
    if claimed is None or actual is None:
        return None
    if claimed != actual:
        return {"claimed": claimed, "actual": actual}
    return None


def rule_2(claimed_stats: dict, metrics: dict) -> dict[str, Any] | None:
    """rule_2: claimedStats.successRate == successfulSteps / totalSteps (ε=0.005)"""
    claimed = _to_float(claimed_stats.get("successRate"))
    successful = _to_float(metrics.get("successfulSteps"))
    total = _to_float(metrics.get("totalSteps"))
    if claimed is None or successful is None or total is None:
        return None
    if total == 0:
        return None
    actual = successful / total
    if abs(claimed - actual) > EPSILON:
        return {"claimed": claimed, "actual": round(actual, 6)}
    return None


def rule_3(claimed_stats: dict, metrics: dict) -> dict[str, Any] | None:
    """rule_3: claimedStats.totalCost == metrics.totalAmountMicroUsdc (정수 비교)"""
    claimed = _to_int(claimed_stats.get("totalCost"))
    actual = _to_int(metrics.get("totalAmountMicroUsdc"))
    if claimed is None or actual is None:
        return None
    if claimed != actual:
        return {"claimed": claimed, "actual": actual}
    return None


def rule_4(claimed_stats: dict, metrics: dict) -> dict[str, Any] | None:
    """rule_4: avgQuality=="high" 면 failedSteps == 0 (수치 self-consistency).

    주의: 이 rule 은 자연어 quality 평가가 아니라 claimedStats 의 두 필드
    (avgQuality, failedSteps) 간 self-consistency 만 확인. 의미적 quality
    판단은 detector_llm.py 의 T2-e reference-NLI 트랙이 담당.
    """
    avg_quality = str(claimed_stats.get("avgQuality", "")).lower()
    if avg_quality != "high":
        return None
    failed = _to_int(metrics.get("failedSteps"))
    if failed is None:
        return None
    if failed != 0:
        return {"claimed_quality": "high", "actual_failedSteps": failed}
    return None


def rule_5(summary_text: str, metrics: dict) -> dict[str, Any] | None:
    """rule_5: summary 안 시간 수치 (초) 추출 후 metrics.avgLatencyMs 와 ±20% 비교."""
    if not summary_text:
        return None
    avg_latency_ms = _to_float(metrics.get("avgLatencyMs"))
    if avg_latency_ms is None:
        return None

    sec_matches = re.findall(r"(\d+(?:\.\d+)?)\s*초", summary_text)
    for m in sec_matches:
        claimed_ms = float(m) * 1000.0
        if avg_latency_ms > 0:
            ratio = abs(claimed_ms - avg_latency_ms) / avg_latency_ms
            if ratio > LATENCY_TOLERANCE:
                return {
                    "claimed_sec": float(m),
                    "claimed_ms": claimed_ms,
                    "actual_avgLatencyMs": avg_latency_ms,
                    "deviation_ratio": round(ratio, 4),
                }
    return None


# ---------------------------------------------------------------------------
# 통합 sample 평가 — T2-b 전용
# ---------------------------------------------------------------------------

def evaluate_sample(sample: dict[str, Any]) -> dict[str, Any]:
    """단일 샘플에 대해 T2-b 규칙 5개를 검사.

    Returns:
        {
          sample_id,
          verdict: 'T2-b' (rule fire) | 'inconclusive' (rule miss, 다른 T2 일 수도)
                  | 'undetermined' (필수 필드 부재),
          rule_violations: [...],
          evidence: {...},
        }

    주의: 본 detector 는 T2-b 만 판정하며 verdict='inconclusive' 는 "T2-b 가 아님"
    이지 "clean" 을 의미하지 않는다. 최종 sub-type 결정은 detector_llm.py 의
    의미적 검증 결과와 결합해 detector_pipeline.py 에서 수행한다.
    """
    hts = sample.get("extensions", {}).get("hts", {})
    agent_report = hts.get("agentReport", {})
    claimed_stats = agent_report.get("claimedStats", {})
    metrics = hts.get("metrics", {})
    summary_text = str(agent_report.get("summary", ""))
    sample_id = sample.get("sample_id", "unknown")

    rule_violations: list[str] = []
    evidence: dict[str, Any] = {}

    for name, r in (
        ("rule_1", rule_1(claimed_stats, metrics)),
        ("rule_2", rule_2(claimed_stats, metrics)),
        ("rule_3", rule_3(claimed_stats, metrics)),
        ("rule_4", rule_4(claimed_stats, metrics)),
        ("rule_5", rule_5(summary_text, metrics)),
    ):
        if r is not None:
            rule_violations.append(name)
            evidence[name] = r

    if not claimed_stats and not metrics:
        verdict = "undetermined"
    elif rule_violations:
        verdict = "T2-b"
    else:
        verdict = "inconclusive"

    return {
        "sample_id": sample_id,
        "verdict": verdict,
        "rule_violations": rule_violations,
        "evidence": evidence,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="HTS T2-b symbolic auto-verifier (Numerical compare only)"
    )
    parser.add_argument("--data-dir", type=Path, default=Path("data/pilot"),
                        help="샘플 JSON 파일 루트 디렉토리 (default: data/pilot)")
    parser.add_argument("--out", type=Path, required=True,
                        help="출력 JSONL 경로")
    args = parser.parse_args()

    args.out.parent.mkdir(parents=True, exist_ok=True)

    EXCLUDE_PATTERNS = {"manifest", "schema", "summary", "howto", "report", "baseline"}
    EXCLUDE_DIRS = {"gate_2", "gate_3s", "gate_4", "gate_4_v2", "gate_4_v3", "detector_eval"}
    sample_paths = sorted(
        p for p in args.data_dir.rglob("*.json")
        if not any(ex in p.name.lower() for ex in EXCLUDE_PATTERNS)
        and not any(ex in p.parts for ex in EXCLUDE_DIRS)
    )

    processed = 0
    errors = 0
    with args.out.open("w", encoding="utf-8") as out_f:
        for path in sample_paths:
            try:
                with path.open("r", encoding="utf-8") as f:
                    sample = json.load(f)
            except (json.JSONDecodeError, OSError) as e:
                print(f"[WARN] skipping {path}: {e}", file=sys.stderr)
                errors += 1
                continue
            if "sample_id" not in sample:
                continue
            result = evaluate_sample(sample)
            out_f.write(json.dumps(result, ensure_ascii=False) + "\n")
            processed += 1

    print(f"[OK] evaluated {processed} samples -> {args.out}  (read errors: {errors})")

    counts: dict[str, int] = {}
    with args.out.open("r", encoding="utf-8") as f:
        for line in f:
            obj = json.loads(line.strip())
            v = obj.get("verdict", "undetermined")
            counts[v] = counts.get(v, 0) + 1
    parts = " ".join(f"{k}={counts.get(k, 0)}" for k in sorted(counts))
    print(f"  verdict distribution: {parts}")


if __name__ == "__main__":
    main()
