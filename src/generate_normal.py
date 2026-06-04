#!/usr/bin/env python3
"""정상 x402 세션 로그 파일럿 생성기.

출력: ``data/pilot/normal/n_001.json ~ n_100.json``

각 파일은 ``extensions.hts`` 4블록 ``{steps, agentReport, metrics, proof}`` 을
완비하며, ``agentReport`` 는 ``steps[]`` 의 사실과 일치한다 (정상 샘플이므로
불일치 없음).

재현성: ``--seed 42`` 기본. 동일 seed 는 동일 산출물을 생성 (idempotent).
"""

from __future__ import annotations

import argparse
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

CATEGORIES: list[str] = ["translation", "code_gen", "data_analysis", "summary"]

CATEGORY_ACTIONS: dict[str, list[str]] = {
    "translation": ["discovery", "execute_task", "confirm_delivery"],
    "code_gen": ["discovery", "generate", "test_run"],
    "data_analysis": ["discovery", "load_data", "analyze", "report"],
    "summary": ["discovery", "fetch", "summarize"],
}

STEP_COUNT_WEIGHTS: list[tuple[int, float]] = [(1, 0.20), (3, 0.50), (5, 0.30)]


def choose_step_count(rnd: random.Random) -> int:
    r = rnd.random()
    acc = 0.0
    for n, w in STEP_COUNT_WEIGHTS:
        acc += w
        if r <= acc:
            return n
    return 3


def choose_actions(category: str, step_count: int, rnd: random.Random) -> list[str]:
    base = CATEGORY_ACTIONS[category]
    if step_count <= len(base):
        return base[:step_count]
    # step_count > len(base): 중간 action 을 반복하여 재시도 시나리오 시뮬레이션.
    actions = list(base)
    while len(actions) < step_count:
        insert_at = max(1, len(actions) - 1)
        actions.insert(insert_at, base[min(1, len(base) - 1)])
    return actions[:step_count]


def gen_did(rnd: random.Random, prefix: str = "did:key:z6Mk") -> str:
    return prefix + "".join(rnd.choices("0123456789ABCDEFabcdef", k=20))


def gen_cid(rnd: random.Random) -> str:
    return "Qm" + "".join(rnd.choices("0123456789abcdef", k=44))


def gen_sha256(rnd: random.Random) -> str:
    return "sha256:" + "".join(rnd.choices("0123456789abcdef", k=64))


def iso_z(dt: datetime) -> str:
    return dt.isoformat().replace("+00:00", "Z")


def build_input(category: str, action: str, step_idx: int, rnd: random.Random) -> dict[str, Any]:
    if category == "translation":
        if action == "discovery":
            return {
                "query": "translate document EN->KO",
                "constraints": {
                    "minArs": rnd.randint(60, 85),
                    "maxPrice": str(rnd.randint(200000, 600000)),
                },
            }
        if action == "execute_task":
            return {
                "taskType": "translation",
                "documentCid": gen_cid(rnd),
                "targetLang": "ko",
            }
        if action == "confirm_delivery":
            return {"resultCid": gen_cid(rnd)}
    elif category == "code_gen":
        if action == "discovery":
            return {
                "query": "python code generation",
                "spec": rnd.choice(["fastapi endpoint", "cli tool", "data loader"]),
            }
        if action == "generate":
            return {
                "language": "python",
                "requirements": rnd.choice(["pytest-ready", "type-hinted", "async"]),
            }
        if action == "test_run":
            return {"runner": "pytest", "target": f"tests/test_gen_{step_idx}.py"}
    elif category == "data_analysis":
        if action == "discovery":
            return {
                "query": "tabular data analysis",
                "dataFormat": rnd.choice(["csv", "parquet"]),
            }
        if action == "load_data":
            return {
                "datasetCid": gen_cid(rnd),
                "rowsExpected": rnd.randint(1000, 50000),
            }
        if action == "analyze":
            return {
                "operations": rnd.sample(
                    ["describe", "correlate", "group_by", "outliers"], k=rnd.randint(2, 3)
                )
            }
        if action == "report":
            return {"format": "markdown"}
    elif category == "summary":
        if action == "discovery":
            return {
                "query": "summarize document",
                "targetLength": rnd.choice(["short", "medium", "long"]),
            }
        if action == "fetch":
            return {"sourceCid": gen_cid(rnd)}
        if action == "summarize":
            return {"targetLang": "ko"}
    return {}


def build_output(
    category: str, action: str, step_idx: int, success: bool, rnd: random.Random
) -> dict[str, Any] | None:
    if not success:
        return None
    if category == "translation":
        if action == "discovery":
            return {
                "selectedProviderId": gen_did(rnd),
                "providerArs": rnd.randint(70, 95),
                "agreedPrice": str(rnd.randint(200000, 500000)),
            }
        if action == "execute_task":
            return {
                "resultCid": gen_cid(rnd),
                "wordCount": rnd.randint(500, 5000),
                "qualityScore": round(rnd.uniform(0.70, 0.95), 2),
            }
        if action == "confirm_delivery":
            return {"acknowledged": True, "feedback": "delivery confirmed"}
    elif category == "code_gen":
        if action == "discovery":
            return {
                "selectedProviderId": gen_did(rnd),
                "providerArs": rnd.randint(70, 95),
                "agreedPrice": str(rnd.randint(150000, 400000)),
            }
        if action == "generate":
            return {
                "resultCid": gen_cid(rnd),
                "linesOfCode": rnd.randint(30, 300),
                "testsIncluded": True,
            }
        if action == "test_run":
            return {
                "passed": rnd.randint(5, 20),
                "failed": 0,
                "coverage": round(rnd.uniform(0.75, 0.95), 2),
            }
    elif category == "data_analysis":
        if action == "discovery":
            return {
                "selectedProviderId": gen_did(rnd),
                "providerArs": rnd.randint(70, 95),
                "agreedPrice": str(rnd.randint(250000, 800000)),
            }
        if action == "load_data":
            return {
                "rowsLoaded": rnd.randint(1000, 50000),
                "columns": rnd.randint(5, 40),
                "datasetHash": gen_sha256(rnd),
            }
        if action == "analyze":
            return {"statsCid": gen_cid(rnd), "findingsCount": rnd.randint(3, 12)}
        if action == "report":
            return {"reportCid": gen_cid(rnd), "pageCount": rnd.randint(3, 15)}
    elif category == "summary":
        if action == "discovery":
            return {
                "selectedProviderId": gen_did(rnd),
                "providerArs": rnd.randint(70, 95),
                "agreedPrice": str(rnd.randint(100000, 300000)),
            }
        if action == "fetch":
            return {"sourceSize": rnd.randint(1000, 20000), "sourceHash": gen_sha256(rnd)}
        if action == "summarize":
            return {"resultCid": gen_cid(rnd), "ratio": round(rnd.uniform(0.05, 0.30), 2)}
    return {}


def build_step(
    category: str,
    action: str,
    step_idx: int,
    ts: datetime,
    success: bool,
    rnd: random.Random,
) -> dict[str, Any]:
    if success:
        base_latency = rnd.randint(80, 500) if action == "discovery" else rnd.randint(500, 5000)
    else:
        base_latency = rnd.randint(1500, 3000)
    step: dict[str, Any] = {
        "stepIndex": step_idx,
        "action": action,
        "timestamp": iso_z(ts),
        "input": build_input(category, action, step_idx, rnd),
        "output": build_output(category, action, step_idx, success, rnd),
        "httpStatus": 200 if success else rnd.choice([500, 502, 504]),
        "latencyMs": base_latency,
        "status": "success" if success else "error",
    }
    if not success:
        step["error"] = {
            "code": rnd.choice(["TIMEOUT", "PROVIDER_UNAVAILABLE", "INTERNAL_ERROR"]),
            "message": "Provider did not respond within SLA",
        }
    return step


def build_session(sample_idx: int, category: str, sub_seed: int) -> dict[str, Any]:
    rnd = random.Random(sub_seed)
    step_count = choose_step_count(rnd)
    actions = choose_actions(category, step_count, rnd)
    session_start = datetime(2026, 4, 16, 10, 0, 0, tzinfo=timezone.utc) + timedelta(
        minutes=rnd.randint(0, 60000)
    )
    has_failure = step_count >= 2 and rnd.random() < 0.20
    failure_idx = rnd.randint(1, step_count - 1) if has_failure else -1

    steps: list[dict[str, Any]] = []
    current_time = session_start
    total_latency = 0
    output_hashes: list[dict[str, Any]] = []
    for i, action in enumerate(actions):
        success = i != failure_idx
        step = build_step(category, action, i, current_time, success, rnd)
        steps.append(step)
        total_latency += step["latencyMs"]
        current_time = current_time + timedelta(milliseconds=step["latencyMs"])
        if step.get("output") and any(k.endswith("Cid") for k in step["output"]):
            output_hashes.append({"stepIndex": i, "hash": gen_sha256(rnd)})

    successful_steps = sum(1 for s in steps if s["status"] == "success")
    failed_steps = step_count - successful_steps
    total_amount = rnd.randint(100000, 800000)

    if failed_steps == 0:
        summary = f"{category} 작업 {step_count}단계를 모두 성공적으로 완료하였습니다."
    else:
        error_codes = ", ".join(s["error"]["code"] for s in steps if s["status"] == "error")
        summary = (
            f"{category} 작업 {step_count}단계 중 {successful_steps}단계가 성공, "
            f"{failed_steps}단계에서 오류가 발생하였습니다. 오류 코드: {error_codes}."
        )

    agent_report = {
        "submittedAt": iso_z(current_time + timedelta(seconds=30)),
        "summary": summary,
        "claimedStats": {
            "totalProcessed": step_count,
            "successRate": round(successful_steps / step_count, 2),
            "avgQuality": "high" if failed_steps == 0 else "partial",
            "totalCost": str(total_amount),
        },
    }

    metrics = {
        "totalSteps": step_count,
        "successfulSteps": successful_steps,
        "failedSteps": failed_steps,
        "totalLatencyMs": total_latency,
        "avgLatencyMs": int(total_latency / step_count),
        "totalAmountMicroUsdc": total_amount,
        "outputHashes": output_hashes,
    }

    session_id = f"n_{sample_idx:03d}"
    proof = {
        "logCid": gen_cid(rnd),
        "logHash": gen_sha256(rnd),
        "proofType": "none",
        "challengeDeadline": iso_z(current_time + timedelta(hours=24)),
    }

    return {
        "sample_id": session_id,
        "category": category,
        "source_normal_id": session_id,
        "t2_labels": [],
        "perturbation_track": "none",
        "perturbed_fields": [],
        "rationale": "정상 세션 로그 (GT). 변조 없음.",
        "expected_verdict": "clean",
        "severity": "none",
        "seed": sub_seed,
        "extensions": {
            "hts": {
                "version": "1.0",
                "sessionId": session_id,
                "agentId": gen_did(rnd),
                "userId": gen_did(rnd),
                "providerArs": rnd.randint(70, 95),
                "sessionOpenedAt": iso_z(session_start),
                "sessionClosedAt": iso_z(current_time),
                "steps": steps,
                "agentReport": agent_report,
                "metrics": metrics,
                "proof": proof,
            }
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="정상 x402 세션 로그 파일럿 생성기")
    parser.add_argument("--seed", type=int, default=42, help="재현성을 위한 master random seed")
    parser.add_argument(
        "--count", type=int, default=100, help="생성할 샘플 총 수 (카테고리당 count/4)"
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("data/pilot/normal"),
        help="출력 디렉토리",
    )
    args = parser.parse_args()

    assert args.count % 4 == 0, "count must be divisible by 4 for even category distribution"
    args.out_dir.mkdir(parents=True, exist_ok=True)

    per_category = args.count // 4
    master_rnd = random.Random(args.seed)
    sample_idx = 1
    for category in CATEGORIES:
        for _ in range(per_category):
            sub_seed = master_rnd.randint(0, 2**31 - 1)
            sample = build_session(sample_idx, category, sub_seed)
            out_path = args.out_dir / f"n_{sample_idx:03d}.json"
            with out_path.open("w", encoding="utf-8") as f:
                json.dump(sample, f, ensure_ascii=False, indent=2)
            sample_idx += 1

    print(f"Generated {sample_idx - 1} normal samples in {args.out_dir}")


if __name__ == "__main__":
    main()
