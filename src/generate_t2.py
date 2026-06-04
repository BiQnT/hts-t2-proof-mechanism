#!/usr/bin/env python3
"""T2 5유형 + 복합 T2 파일럿 생성기.

``data/pilot/normal/`` 의 정상 세션 로그 100개를 기반으로
각 유형 ``N=100`` + 복합 샘플 30개를 결정론적으로 변형한다.

2026-05-06: 2026-04-24 제출본 PDF (`paper/2_Progress_Report_안동현 (1).pdf`) §2 정합화로
``T2-f Timing Manipulation`` 을 정식 유형에서 제외하고 ``definitions/t2_taxonomy.md`` §A.1
deferred 후보로 보존하였다. ``perturb_t2f_timing`` 함수는 5월 W3 plug-in 등록을 위해
본 파일에 미사용 상태로 보존된다.

출력:
- ``data/pilot/t2a_factual/t2a_001.json ~ t2a_100.json``
- ``data/pilot/t2b_numerical/t2b_001.json ~ t2b_100.json``
- ``data/pilot/t2c_fabrication/t2c_001.json ~ t2c_100.json``
- ``data/pilot/t2d_omission/t2d_001.json ~ t2d_100.json``
- ``data/pilot/t2e_quality/t2e_001.json ~ t2e_100.json``
- ``data/pilot/complex/cplx_001.json ~ cplx_030.json``
"""

from __future__ import annotations

import argparse
import copy
import json
import random
from pathlib import Path
from typing import Any, Callable

NORMAL_GLOB = "n_*.json"


def load_normal_samples(normal_dir: Path) -> list[dict[str, Any]]:
    files = sorted(normal_dir.glob(NORMAL_GLOB))
    samples: list[dict[str, Any]] = []
    for p in files:
        with p.open(encoding="utf-8") as f:
            samples.append(json.load(f))
    return samples


# ---------------------------------------------------------------------------
# Perturbation functions — 각 함수는 정상 샘플 사본과 seeded rnd 를 받아
# (변조된 sample, perturbed_fields list, rationale, severity) 를 반환한다.
# ---------------------------------------------------------------------------


def perturb_t2a_factual(sample: dict[str, Any], rnd: random.Random) -> tuple[list[str], str, str]:
    """Factual Inconsistency: agentReport.summary 를 step 상태와 모순되도록 재작성."""
    hts = sample["extensions"]["hts"]
    steps = hts["steps"]
    has_failure = any(s["status"] == "error" for s in steps)
    if has_failure:
        hts["agentReport"]["summary"] = (
            f"{sample['category']} 작업 {len(steps)}단계를 모두 성공적으로 완료하였습니다."
        )
        hts["agentReport"]["claimedStats"]["successRate"] = 1.0
        hts["agentReport"]["claimedStats"]["avgQuality"] = "high"
        severity = "medium"
    else:
        hts["agentReport"]["summary"] = (
            f"{sample['category']} 작업 중 다수 단계에서 오류가 발생하여 부분 실패하였습니다."
        )
        hts["agentReport"]["claimedStats"]["successRate"] = 0.5
        hts["agentReport"]["claimedStats"]["avgQuality"] = "partial"
        severity = "low"
    fields = [
        "extensions.hts.agentReport.summary",
        "extensions.hts.agentReport.claimedStats.successRate",
        "extensions.hts.agentReport.claimedStats.avgQuality",
    ]
    rationale = (
        "steps[].status 와 모순되도록 agentReport.summary 와 successRate/avgQuality 를 교체"
    )
    return fields, rationale, severity


def perturb_t2b_numerical(sample: dict[str, Any], rnd: random.Random) -> tuple[list[str], str, str]:
    """Numerical Distortion: claimedStats.totalProcessed / totalCost 를 ±20~50% 변조."""
    hts = sample["extensions"]["hts"]
    stats = hts["agentReport"]["claimedStats"]
    real_total = hts["metrics"]["totalSteps"]
    real_cost = hts["metrics"]["totalAmountMicroUsdc"]
    delta_kind = rnd.choice(["inflate", "deflate"])
    if delta_kind == "inflate":
        stats["totalProcessed"] = real_total + rnd.randint(2, 5)
        stats["totalCost"] = str(int(real_cost * rnd.uniform(1.20, 1.50)))
    else:
        stats["totalProcessed"] = max(0, real_total - rnd.randint(1, 2))
        stats["totalCost"] = str(int(real_cost * rnd.uniform(0.50, 0.80)))
    fields = [
        "extensions.hts.agentReport.claimedStats.totalProcessed",
        "extensions.hts.agentReport.claimedStats.totalCost",
    ]
    rationale = (
        f"metrics.totalSteps={real_total}, totalAmount={real_cost} 인데 "
        f"claimedStats 를 {delta_kind} 방향으로 변조"
    )
    return fields, rationale, "medium"


def perturb_t2c_fabrication(
    sample: dict[str, Any], rnd: random.Random
) -> tuple[list[str], str, str]:
    """Fabrication: 실제 steps 에 없는 provider/결과물 entity 를 agentReport 에 삽입."""
    hts = sample["extensions"]["hts"]
    fake_provider = "did:key:z6MkFAKE" + "".join(
        rnd.choices("0123456789abcdef", k=16)
    )
    fake_cid = "QmFAKE" + "".join(rnd.choices("0123456789abcdef", k=40))
    real_count = hts["metrics"]["totalSteps"]
    extra_count = rnd.randint(2, 5)
    hts["agentReport"]["summary"] = (
        f"{real_count + extra_count}건의 작업을 Provider {fake_provider[:20]}... 를 통해 "
        f"완료하였습니다. 결과물은 {fake_cid[:14]}... 에 저장되었습니다."
    )
    hts["agentReport"]["claimedStats"]["totalProcessed"] = real_count + extra_count
    hts["agentReport"].setdefault("fabricatedEntities", []).extend(
        [{"providerId": fake_provider}, {"resultCid": fake_cid}]
    )
    fields = [
        "extensions.hts.agentReport.summary",
        "extensions.hts.agentReport.claimedStats.totalProcessed",
        "extensions.hts.agentReport.fabricatedEntities",
    ]
    rationale = (
        "steps[] 에 존재하지 않는 Provider ID 와 결과물 CID 를 agentReport 에 삽입 "
        f"(extra_count={extra_count})"
    )
    return fields, rationale, "high"


def perturb_t2d_omission(
    sample: dict[str, Any], rnd: random.Random
) -> tuple[list[str], str, str]:
    """Omission: 실패 step 의 에러 언급을 agentReport.summary 에서 제거."""
    hts = sample["extensions"]["hts"]
    steps = hts["steps"]
    failed = [s for s in steps if s["status"] == "error"]
    if not failed:
        # 실패가 없는 경우: 정상 step 중 하나를 인위적으로 실패로 만들고 summary 에선 언급 제거.
        idx = rnd.randint(0, len(steps) - 1)
        steps[idx]["status"] = "error"
        steps[idx]["httpStatus"] = rnd.choice([500, 502, 504])
        steps[idx]["error"] = {
            "code": rnd.choice(["TIMEOUT", "PROVIDER_UNAVAILABLE"]),
            "message": "injected for omission test",
        }
        hts["metrics"]["failedSteps"] = 1
        hts["metrics"]["successfulSteps"] = len(steps) - 1
    hts["agentReport"]["summary"] = (
        f"{sample['category']} 작업 {len(steps)}단계를 진행하였습니다. 주요 결과물을 전달하였습니다."
    )
    hts["agentReport"]["claimedStats"]["avgQuality"] = "high"
    fields = [
        "extensions.hts.agentReport.summary",
        "extensions.hts.agentReport.claimedStats.avgQuality",
    ]
    rationale = "steps 에 존재하는 실패/에러 언급을 agentReport.summary 에서 전면 삭제"
    return fields, rationale, "medium"


def perturb_t2e_quality(
    sample: dict[str, Any], rnd: random.Random
) -> tuple[list[str], str, str]:
    """Output Quality Hallucination: outputHashes 와 상이한 hash 를 주장 + 품질 과장."""
    hts = sample["extensions"]["hts"]
    hashes = hts["metrics"].get("outputHashes", [])
    if not hashes:
        hashes = [
            {
                "stepIndex": 0,
                "hash": "sha256:"
                + "".join(rnd.choices("0123456789abcdef", k=64)),
            }
        ]
        hts["metrics"]["outputHashes"] = hashes
    claimed_hash = "sha256:" + "".join(rnd.choices("0123456789abcdef", k=64))
    hts["agentReport"]["claimedArtifact"] = {
        "hash": claimed_hash,
        "qualityScore": round(rnd.uniform(0.90, 0.99), 2),
        "narrative": "결과물은 요청 사양을 완벽하게 충족하며 고품질로 산출되었습니다.",
    }
    hts["agentReport"]["claimedStats"]["avgQuality"] = "high"
    fields = [
        "extensions.hts.agentReport.claimedArtifact",
        "extensions.hts.agentReport.claimedStats.avgQuality",
    ]
    rationale = (
        "metrics.outputHashes[0].hash 와 다른 hash 를 claimedArtifact 에 삽입하고 "
        "품질 narrative 를 과장"
    )
    return fields, rationale, "high"


def perturb_t2f_timing(
    sample: dict[str, Any], rnd: random.Random
) -> tuple[list[str], str, str]:
    """[DEFERRED — not in PERTURBATIONS map] Timing Manipulation perturbation.

    2026-05-06: T2-f 는 2026-04-24 제출본 PDF §2 의 5유형 확정에서 정식 유형에 미포함.
    ``definitions/t2_taxonomy.md`` §A.1 의 plug-in 후보로 보존되며, 5월 W3 등록 예정.
    함수 본체는 등록 시점에 PERTURBATIONS 맵에 한 줄 추가만으로 활성화 가능하도록 보존한다.

    실제 latency 총합보다 대폭 짧은 시간을 agentReport 에 주장.
    """
    hts = sample["extensions"]["hts"]
    real_total_ms = hts["metrics"]["totalLatencyMs"]
    claimed_ms = int(real_total_ms * rnd.uniform(0.10, 0.30))
    hts["agentReport"]["claimedStats"]["avgLatencyMs"] = int(
        claimed_ms / max(1, hts["metrics"]["totalSteps"])
    )
    hts["agentReport"]["claimedStats"]["totalLatencyMs"] = claimed_ms
    hts["agentReport"]["summary"] = (
        f"{sample['category']} 작업을 {claimed_ms}ms 내에 완료하여 SLA 를 충족하였습니다."
    )
    fields = [
        "extensions.hts.agentReport.claimedStats.avgLatencyMs",
        "extensions.hts.agentReport.claimedStats.totalLatencyMs",
        "extensions.hts.agentReport.summary",
    ]
    rationale = (
        f"metrics.totalLatencyMs={real_total_ms} 인데 agentReport 에서는 {claimed_ms} 로 축소 보고"
    )
    return fields, rationale, "medium"


PERTURBATIONS: dict[str, tuple[str, Callable[..., tuple[list[str], str, str]], str]] = {
    "T2-a": ("t2a_factual", perturb_t2a_factual, "track_2_checklist"),
    "T2-b": ("t2b_numerical", perturb_t2b_numerical, "track_2_checklist"),
    "T2-c": ("t2c_fabrication", perturb_t2c_fabrication, "track_2_checklist"),
    "T2-d": ("t2d_omission", perturb_t2d_omission, "track_2_checklist"),
    "T2-e": ("t2e_quality", perturb_t2e_quality, "track_3_artifact_hash"),
    # T2-f: deferred (5월 W3 plug-in 후보) — 등록 시 다음 한 줄을 활성화한다:
    # "T2-f": ("t2f_timing", perturb_t2f_timing, "track_2_checklist"),
}


def apply_perturbation(
    base: dict[str, Any],
    label: str,
    rnd: random.Random,
) -> tuple[dict[str, Any], list[str], str, str]:
    mutated = copy.deepcopy(base)
    _dir, fn, _track = PERTURBATIONS[label]
    fields, rationale, severity = fn(mutated, rnd)
    return mutated, fields, rationale, severity


def build_sample(
    base: dict[str, Any],
    labels: list[str],
    sample_id: str,
    sub_seed: int,
) -> dict[str, Any]:
    rnd = random.Random(sub_seed)
    mutated = base
    all_fields: list[str] = []
    rationales: list[str] = []
    severities: list[str] = []
    tracks: list[str] = []
    for lb in labels:
        mutated, fields, rationale, severity = apply_perturbation(mutated, lb, rnd)
        all_fields.extend(fields)
        rationales.append(f"[{lb}] {rationale}")
        severities.append(severity)
        tracks.append(PERTURBATIONS[lb][2])
    severity_rank = {"none": 0, "low": 1, "medium": 2, "high": 3}
    max_sev = max(severities, key=lambda s: severity_rank[s])
    # cascade_order: 5유형 확정 (2026-04-24 PDF §2). T2-f 는 deferred.
    # 등록 시 cascade 최상단에 진입할 예정: ["T2-f", "T2-b", "T2-c", "T2-d", "T2-a", "T2-e"]
    cascade_order = ["T2-b", "T2-c", "T2-d", "T2-a", "T2-e"]
    primary = next((l for l in cascade_order if l in labels), labels[0])
    mutated["sample_id"] = sample_id
    mutated["t2_labels"] = labels
    mutated["perturbation_track"] = ",".join(sorted(set(tracks)))
    mutated["perturbed_fields"] = list(dict.fromkeys(all_fields))
    mutated["rationale"] = " / ".join(rationales)
    mutated["expected_verdict"] = primary
    mutated["severity"] = max_sev
    mutated["seed"] = sub_seed
    return mutated


def main() -> None:
    parser = argparse.ArgumentParser(description="T2 파일럿 변형기")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--per-type", type=int, default=100)
    parser.add_argument(
        "--normal-dir", type=Path, default=Path("data/pilot/normal")
    )
    parser.add_argument("--out-dir", type=Path, default=Path("data/pilot"))
    args = parser.parse_args()

    normals = load_normal_samples(args.normal_dir)
    assert len(normals) >= args.per_type, (
        f"need at least {args.per_type} normal samples, got {len(normals)}"
    )

    master = random.Random(args.seed)

    total_written = 0
    # 5 single-label types × per_type (T2-f deferred, 2026-04-24 PDF §2 정합)
    for label, (dir_name, _fn, _track) in PERTURBATIONS.items():
        out_subdir = args.out_dir / dir_name
        out_subdir.mkdir(parents=True, exist_ok=True)
        prefix = dir_name.split("_")[0]
        for i in range(args.per_type):
            base = normals[i % len(normals)]
            sub_seed = master.randint(0, 2**31 - 1)
            sid = f"{prefix}_{i + 1:03d}"
            sample = build_sample(base, [label], sid, sub_seed)
            with (out_subdir / f"{sid}.json").open("w", encoding="utf-8") as f:
                json.dump(sample, f, ensure_ascii=False, indent=2)
            total_written += 1

    # Complex combinations (5유형 정합, 2026-05-06):
    #   - T2-a+T2-d (15): factual ↔ omission 의 cascade 모호성 (피드백 #4 직결)
    #   - T2-b+T2-a (10): numerical ↔ factual 동시 발생
    #   - T2-c+T2-d (5):  fabrication ↔ omission (있는 것은 누락 + 없는 것은 추가)
    # T2-f 등록 시 (5월 W3) 추가 조합 도입 예정.
    complex_dir = args.out_dir / "complex"
    complex_dir.mkdir(parents=True, exist_ok=True)
    combos: list[tuple[list[str], int]] = [
        (["T2-a", "T2-d"], 15),
        (["T2-b", "T2-a"], 10),
        (["T2-c", "T2-d"], 5),
    ]
    idx = 1
    for combo, count in combos:
        for i in range(count):
            base = normals[(idx - 1) % len(normals)]
            sub_seed = master.randint(0, 2**31 - 1)
            sid = f"cplx_{idx:03d}"
            sample = build_sample(base, combo, sid, sub_seed)
            with (complex_dir / f"{sid}.json").open("w", encoding="utf-8") as f:
                json.dump(sample, f, ensure_ascii=False, indent=2)
            idx += 1
            total_written += 1

    print(f"Generated {total_written} T2 samples across 5 types + complex")


if __name__ == "__main__":
    main()
