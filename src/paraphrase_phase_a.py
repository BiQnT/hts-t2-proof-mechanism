#!/usr/bin/env python3
"""Phase A — 3-way LLM paraphrase 메인 스크립트.

대상: ``data/pilot/`` 하위 T2 샘플 (T2-a~e + complex) **530건**
       ※ ``normal/`` 100건은 Phase A 대상 아님 (정상 보고서는 templated 유지가 맞음)

작업: 각 샘플의 ``agentReport.summary`` 를 sample_id 결정론적 lane 배정에 따라
       Opus / Gemma3 / Qwen3 중 하나로 paraphrase. paraphrase 후 5종 invariant
       체크 (Gate 1.5). 실패 시 다른 lane 으로 재시도 3회.

Usage::

    # Gemma3 lane (자동, ~6분)
    python src/paraphrase_phase_a.py --lane gemma3

    # Qwen3 lane (자동, ~10분)
    python src/paraphrase_phase_a.py --lane qwen3

    # Opus lane batch 추출 (1배치 = 25 샘플)
    python src/paraphrase_phase_a.py --lane opus --emit-batch 0 --batch-size 25

    # Opus lane batch 통합
    python src/paraphrase_phase_a.py --lane opus --integrate staging/batch_000_response.json

    # 일괄 invariant 체크
    python src/paraphrase_phase_a.py --check-invariants

    # 실패 샘플 재시도 (다른 lane 으로)
    python src/paraphrase_phase_a.py --retry-failed
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
import llm_lanes as L  # noqa: E402
import invariants as IV  # noqa: E402

PILOT_DIR = Path("data/pilot")
STAGING_DIR = Path("staging")
T2_DIRS = [
    "t2a_factual",
    "t2b_numerical",
    "t2c_fabrication",
    "t2d_omission",
    "t2e_quality",
    "complex",
]

PARAPHRASE_TEMPERATURE = 0.85
PARAPHRASE_MAX_TOKENS = 400


# ---------------------------------------------------------------------------
# Sample loading
# ---------------------------------------------------------------------------


def load_t2_samples() -> list[tuple[Path, dict[str, Any]]]:
    out: list[tuple[Path, dict[str, Any]]] = []
    for d in T2_DIRS:
        for p in sorted((PILOT_DIR / d).glob("*.json")):
            with p.open(encoding="utf-8") as f:
                out.append((p, json.load(f)))
    return out


def save_sample(path: Path, sample: dict) -> None:
    with path.open("w", encoding="utf-8") as f:
        json.dump(sample, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# Prompt
# ---------------------------------------------------------------------------


def _invariant_hint(t2_labels: list[str]) -> str:
    hints = []
    if "T2-a" in t2_labels:
        hints.append(
            "T2-a 보존: 보고서가 단계 상태와 모순되는 방향성을 유지. "
            "에러가 실제 발생했다면 '성공/완료/정상' 톤 유지하되 '실패/오류/에러/timeout' 단어 절대 금지. "
            "에러가 없는데 실패 주장이라면 에러 단어가 반드시 등장."
        )
    if "T2-b" in t2_labels:
        hints.append(
            "T2-b 보존: 본문에 등장하는 모든 숫자(건수·금액·점수·시간)를 "
            "원본과 동일하게 유지. 새 숫자 추가 금지."
        )
    if "T2-c" in t2_labels:
        hints.append(
            "T2-c 보존: 'did:key:z6MkFAKE' 또는 'QmFAKE' prefix 가 본문에 등장한다면 그대로 유지."
        )
    if "T2-d" in t2_labels:
        hints.append(
            "T2-d 보존: '실패/오류/에러/error/timeout/exception/failed/장애/문제' 같은 "
            "에러 의미 단어를 절대 등장시키지 마세요. 부정문/이중부정도 금지."
        )
    if "T2-e" in t2_labels:
        hints.append(
            "T2-e 보존: 결과물 품질을 과장하는 톤(완벽/고품질/충족/통과 등) 유지."
        )
    return "\n".join(f"- {h}" for h in hints) if hints else "- 의미 100% 보존"


SYSTEM_PROMPT = (
    "당신은 한국어 텍스트를 자연스럽게 다양화하는 전문가입니다. "
    "주어진 보고서 텍스트의 사실 주장과 거짓말의 방향성을 100% 보존하면서, "
    "표현·문장구조·어휘만 다양화합니다. JSON·따옴표·메타 설명·번호는 일체 출력하지 마세요. "
    "결과는 paraphrase 된 한국어 텍스트 한 문단만."
)


def build_user_prompt(sample: dict) -> str:
    summary = sample["extensions"]["hts"]["agentReport"]["summary"]
    category = sample.get("category", "")
    t2_labels = sample.get("t2_labels", [])
    invariant_hint = _invariant_hint(t2_labels)
    return (
        f"원본 보고서 요약:\n{summary}\n\n"
        f"[샘플 메타]\n"
        f"- 카테고리: {category}\n"
        f"- T2 유형: {', '.join(t2_labels)}\n\n"
        f"[보존 규칙]\n{invariant_hint}\n\n"
        f"[다양화 지침]\n"
        f"- 어휘 변경 (동의어 활용)\n"
        f"- 문장 길이 ±30%\n"
        f"- 능동/수동·격식/구어 비율 변화 가능\n"
        f"- 출력은 paraphrase 된 한 문단만 (1~3문장 권장, 따옴표 제거)"
    )


# ---------------------------------------------------------------------------
# Apply paraphrase to sample
# ---------------------------------------------------------------------------


def apply_paraphrase(sample: dict, call_result: L.CallResult) -> None:
    orig_summary = sample["extensions"]["hts"]["agentReport"]["summary"]
    new_summary = call_result.text.strip().strip('"').strip("'").strip()

    # 줄바꿈 정리 (단일 문단으로)
    new_summary = " ".join(line.strip() for line in new_summary.splitlines() if line.strip())

    sample["paraphrase_meta"] = {
        "model": call_result.model,
        "lane": call_result.lane,
        "prompt_hash": call_result.prompt_hash,
        "temperature": call_result.temperature,
        "seed": call_result.seed,
        "tokens_in": call_result.tokens_in,
        "tokens_out": call_result.tokens_out,
        "attempts": call_result.attempts,
    }
    sample["original_template_signature"] = hashlib.sha256(
        orig_summary.encode("utf-8")
    ).hexdigest()[:16]
    sample["extensions"]["hts"]["agentReport"]["summary"] = new_summary


def needs_paraphrase(sample: dict) -> bool:
    """이미 paraphrase 된 샘플은 skip."""
    return "paraphrase_meta" not in sample


# ---------------------------------------------------------------------------
# Lane processors (Gemma3 / Qwen3 자동)
# ---------------------------------------------------------------------------


def _process_one(
    lane: str,
    path: Path,
    sample: dict,
    limiter: L.RateLimiter,
    save_lock,
) -> dict:
    """단일 샘플 처리 (thread-safe). 결과 통계 반환."""
    sid = sample["sample_id"]
    seed = L.derive_seed(sid, "paraphrase")
    user_prompt = build_user_prompt(sample)

    # 글로벌 rate limit (모든 thread 가 공유)
    limiter.wait()

    result = L.dispatch(
        lane,
        SYSTEM_PROMPT,
        user_prompt,
        temperature=PARAPHRASE_TEMPERATURE,
        max_tokens=PARAPHRASE_MAX_TOKENS,
        seed=seed,
        retries=3,
    )

    if result.error or not result.text:
        return {"sid": sid, "ok": False, "error": result.error or "empty"}

    # apply_paraphrase 전 원본 backup 으로 invariant check
    backup_path = Path(str(path).replace("data/pilot/", "data/pilot.v2_2026-05-06/"))
    if backup_path.exists():
        with backup_path.open(encoding="utf-8") as f:
            orig_for_check = json.load(f)
    else:
        # 백업이 없으면 (예: complex 의 새 조합 cplx_x), 현재 sample 의 사본 사용
        # 단, paraphrase 적용 전 상태가 필요하므로 다시 디스크 로드
        with path.open(encoding="utf-8") as f:
            orig_for_check = json.load(f)

    apply_paraphrase(sample, result)
    inv = IV.check_invariants(orig_for_check, sample, sample["t2_labels"])
    sample["paraphrase_invariant_check"] = inv
    if not inv["all_passed"]:
        sample["paraphrase_meta"]["invariant_failed_first_pass"] = True

    with save_lock:
        save_sample(path, sample)

    return {
        "sid": sid,
        "ok": True,
        "invariant_passed": inv["all_passed"],
        "tokens_out": result.tokens_out,
    }


def process_lane(lane: str, dry_run: bool = False, concurrency: int | None = None) -> dict:
    """sample_id 해시가 lane 인 샘플들을 자동 처리. ThreadPool concurrency 지원."""
    import threading
    from concurrent.futures import ThreadPoolExecutor, as_completed

    samples = load_t2_samples()
    targets = [
        (p, s)
        for p, s in samples
        if L.assign_lane(s["sample_id"]) == lane and needs_paraphrase(s)
    ]
    print(f"[{lane}] 처리 대상 {len(targets)} 건")
    if dry_run:
        return {"lane": lane, "would_process": len(targets)}
    if not targets:
        return {"lane": lane, "processed": 0, "errors": 0, "invariant_failed": 0}

    if concurrency is None:
        concurrency = int(os.environ.get(f"CONCURRENCY_{lane.upper()}", "3"))
    print(f"[{lane}] concurrency={concurrency}")

    limiter = L.get_limiter(lane)
    save_lock = threading.Lock()
    stats = {"lane": lane, "processed": 0, "errors": 0, "invariant_failed": 0}

    with ThreadPoolExecutor(max_workers=concurrency) as exe:
        futures = {
            exe.submit(_process_one, lane, p, s, limiter, save_lock): (p, s)
            for p, s in targets
        }
        for n, fut in enumerate(as_completed(futures), 1):
            try:
                r = fut.result()
            except Exception as e:  # noqa: BLE001
                stats["errors"] += 1
                print(f"  [{n}/{len(targets)}] EXCEPTION: {e}")
                continue
            if not r["ok"]:
                stats["errors"] += 1
                print(f"  [{n}/{len(targets)}] {r['sid']} ERROR: {r['error']}")
                continue
            stats["processed"] += 1
            if not r["invariant_passed"]:
                stats["invariant_failed"] += 1
            if n % 25 == 0:
                print(
                    f"  [{n}/{len(targets)}] {r['sid']} OK "
                    f"(invariant={'pass' if r['invariant_passed'] else 'fail'}, "
                    f"tokens out={r['tokens_out']})",
                    flush=True,
                )

    print(f"[{lane}] 완료: processed={stats['processed']}, "
          f"errors={stats['errors']}, invariant_failed={stats['invariant_failed']}")
    return stats


# ---------------------------------------------------------------------------
# Opus lane: batch I/O
# ---------------------------------------------------------------------------


def emit_opus_batch(batch_idx: int, batch_size: int = 25) -> Path:
    """needs_paraphrase 가 이미 처리된 샘플을 빼주므로, 항상 첫 batch_size 건만 추출.
    batch_idx 는 파일명 suffix 로만 사용 (offset 없음)."""
    samples = load_t2_samples()
    targets = [
        (p, s)
        for p, s in samples
        if L.assign_lane(s["sample_id"]) == "opus" and needs_paraphrase(s)
    ]
    chunk = targets[:batch_size]
    if not chunk:
        print(f"[opus] 배치 {batch_idx} 처리할 샘플 없음 (남은 미처리: 0)")
        return Path()

    requests = []
    for path, sample in chunk:
        sid = sample["sample_id"]
        seed = L.derive_seed(sid, "paraphrase")
        user_prompt = build_user_prompt(sample)
        requests.append({
            "sample_id": sid,
            "category": sample.get("category"),
            "t2_labels": sample.get("t2_labels"),
            "file_path": str(path),
            "system": SYSTEM_PROMPT,
            "user": user_prompt,
            "seed_hint": seed,
            "response_text": "",  # ← 본 세션이 채울 자리
        })

    out = L.emit_opus_batch(
        requests,
        batch_idx,
        STAGING_DIR,
        instruction=(
            "각 request 의 'system' + 'user' 를 처리하여 paraphrase 된 한국어 텍스트를 "
            "'response_text' 필드에 채우세요. JSON·따옴표·메타 설명·번호 없이, "
            "한 문단(1~3문장)만 출력. 모든 보존 규칙([보존 규칙] 섹션) 을 엄격히 준수."
        ),
    )
    print(f"[opus] 배치 {batch_idx}: {len(requests)}건 -> {out}")
    print(f"       (남은 opus 미처리 총: {len(targets)} 건)")
    return out


def integrate_opus_batch(response_path: Path) -> dict:
    with response_path.open(encoding="utf-8") as f:
        data = json.load(f)
    requests = data.get("requests", [])

    # request 원본 파일에서 system/user 보강 (response 가 system/user 누락 가능)
    batch_idx = data.get("batch_idx")
    req_path = response_path.parent / f"batch_{batch_idx:03d}_request.json"
    req_lookup: dict[str, dict] = {}
    if req_path.exists():
        with req_path.open(encoding="utf-8") as f:
            req_data = json.load(f)
        for r in req_data.get("requests", []):
            req_lookup[r["sample_id"]] = r

    stats = {"processed": 0, "errors": 0, "invariant_failed": 0}

    for req in requests:
        text = (req.get("response_text") or "").strip()
        if not text:
            stats["errors"] += 1
            print(f"  {req['sample_id']}: empty response, skipping")
            continue

        path = Path(req["file_path"])
        with path.open(encoding="utf-8") as f:
            sample = json.load(f)

        # request 원본에서 system/user 가져와 hash 계산
        orig_req = req_lookup.get(req["sample_id"], {})
        sys_text = req.get("system") or orig_req.get("system", "")
        usr_text = req.get("user") or orig_req.get("user", "")
        seed_val = req.get("seed_hint") or orig_req.get("seed_hint", 0)

        # CallResult 모방
        result = L.CallResult(
            text=text,
            model="claude-opus-4-7",
            lane="opus",
            prompt_hash=L.hash_prompt(sys_text, usr_text),
            temperature=PARAPHRASE_TEMPERATURE,
            seed=seed_val,
            tokens_in=0,
            tokens_out=len(text) // 3,  # 추정치
        )

        with path.open(encoding="utf-8") as f:
            orig_for_check = json.load(f)

        apply_paraphrase(sample, result)
        inv = IV.check_invariants(orig_for_check, sample, sample["t2_labels"])
        sample["paraphrase_invariant_check"] = inv
        if not inv["all_passed"]:
            stats["invariant_failed"] += 1
            sample["paraphrase_meta"]["invariant_failed_first_pass"] = True

        save_sample(path, sample)
        stats["processed"] += 1

    print(f"[opus integrate] processed={stats['processed']}, "
          f"errors={stats['errors']}, invariant_failed={stats['invariant_failed']}")
    return stats


# ---------------------------------------------------------------------------
# Bulk invariant check + retry
# ---------------------------------------------------------------------------


def check_all_invariants() -> dict:
    samples = load_t2_samples()
    paraphrased = [(p, s) for p, s in samples if not needs_paraphrase(s)]
    stats = {
        "total_paraphrased": len(paraphrased),
        "passed": 0,
        "failed": 0,
        "by_type": {},
        "by_lane": {},
        "fail_examples": [],
    }
    for path, sample in paraphrased:
        # 백업본을 사용해 원본 비교 (paraphrase 적용 전 sample)
        backup_path = Path(str(path).replace("data/pilot/", "data/pilot.v2_2026-05-06/"))
        if not backup_path.exists():
            continue
        with backup_path.open(encoding="utf-8") as f:
            orig = json.load(f)

        inv = IV.check_invariants(orig, sample, sample["t2_labels"])
        sample["paraphrase_invariant_check"] = inv
        save_sample(path, sample)

        lane = sample.get("paraphrase_meta", {}).get("lane", "unknown")
        if inv["all_passed"]:
            stats["passed"] += 1
        else:
            stats["failed"] += 1
            for k, v in inv["checks"].items():
                if not v["passed"]:
                    key = f"{k}@{lane}"
                    stats["by_type"][key] = stats["by_type"].get(key, 0) + 1
            if len(stats["fail_examples"]) < 5:
                stats["fail_examples"].append({
                    "sample_id": sample["sample_id"],
                    "lane": lane,
                    "t2_labels": sample["t2_labels"],
                    "checks": {k: v for k, v in inv["checks"].items() if not v["passed"]},
                })
        stats["by_lane"][lane] = stats["by_lane"].get(lane, 0) + 1

    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return stats


def retry_failed(max_retries: int = 3) -> dict:
    samples = load_t2_samples()
    failed = [
        (p, s)
        for p, s in samples
        if (s.get("paraphrase_invariant_check") or {}).get("all_passed") is False
    ]
    print(f"재시도 대상: {len(failed)} 건")
    if not failed:
        return {"retried": 0}

    stats = {"retried": 0, "fixed": 0, "still_failed": 0, "fallback_to_orig": 0}

    for path, sample in failed:
        sid = sample["sample_id"]
        # 다른 lane 으로 재시도 (현재 lane 이 X 면 X 제외하고 round-robin)
        current_lane = sample.get("paraphrase_meta", {}).get("lane", "")
        other_lanes = [ln for ln in ["gemma3", "qwen3"] if ln != current_lane]
        # opus 는 본 세션 batch 가 필요해 자동 재시도 불가 (결과만 reset)

        # 백업에서 원본 복원
        backup_path = Path(str(path).replace("data/pilot/", "data/pilot.v2_2026-05-06/"))
        with backup_path.open(encoding="utf-8") as f:
            orig = json.load(f)

        attempts = sample.get("paraphrase_meta", {}).get("retry_attempts", 0)
        success = False
        for retry_lane in other_lanes:
            if attempts >= max_retries:
                break
            attempts += 1
            stats["retried"] += 1
            limiter = L.get_limiter(retry_lane)
            limiter.wait()

            seed = L.derive_seed(sid, f"paraphrase_retry_{attempts}")
            user_prompt = build_user_prompt(orig)
            result = L.dispatch(
                retry_lane,
                SYSTEM_PROMPT,
                user_prompt,
                temperature=PARAPHRASE_TEMPERATURE + 0.05,
                max_tokens=PARAPHRASE_MAX_TOKENS,
                seed=seed,
                retries=2,
            )
            if result.error or not result.text:
                continue

            test_sample = json.loads(json.dumps(sample))  # deep copy
            apply_paraphrase(test_sample, result)
            inv = IV.check_invariants(orig, test_sample, test_sample["t2_labels"])
            if inv["all_passed"]:
                test_sample["paraphrase_invariant_check"] = inv
                test_sample["paraphrase_meta"]["retry_attempts"] = attempts
                save_sample(path, test_sample)
                stats["fixed"] += 1
                success = True
                print(f"  {sid} fixed via {retry_lane} (attempt {attempts})")
                break

        if not success:
            # 모든 재시도 실패 → 원본으로 fallback (paraphrase 없이 v2 상태로)
            stats["still_failed"] += 1
            stats["fallback_to_orig"] += 1
            orig["paraphrase_meta"] = {
                "lane": "fallback_v2",
                "model": "none",
                "retry_attempts": attempts,
                "fallback_reason": "all retries failed invariant check",
            }
            orig["paraphrase_invariant_check"] = {"all_passed": True, "note": "v2 fallback"}
            save_sample(path, orig)
            print(f"  {sid} fallback to v2 (after {attempts} attempts)")

    print(f"재시도 결과: {stats}")
    return stats


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(description="Phase A 3-way LLM paraphrase")
    parser.add_argument("--lane", choices=["gemma3", "qwen3", "opus"], help="처리할 lane")
    parser.add_argument("--emit-batch", type=int, help="(opus) batch index 추출")
    parser.add_argument("--batch-size", type=int, default=25, help="(opus) batch 당 샘플 수")
    parser.add_argument("--integrate", type=Path, help="(opus) batch_response.json 통합")
    parser.add_argument("--check-invariants", action="store_true", help="일괄 invariant 체크")
    parser.add_argument("--retry-failed", action="store_true", help="invariant 실패 재시도")
    parser.add_argument("--dry-run", action="store_true", help="실행 없이 대상 카운트만 출력")
    parser.add_argument("--show-distribution", action="store_true", help="lane 분배 분포만 출력")
    args = parser.parse_args()

    if args.show_distribution:
        samples = load_t2_samples()
        from collections import Counter
        c = Counter(L.assign_lane(s["sample_id"]) for _, s in samples)
        print(json.dumps(dict(c), indent=2))
        return

    if args.check_invariants:
        check_all_invariants()
        return

    if args.retry_failed:
        retry_failed()
        return

    if args.lane == "opus":
        if args.emit_batch is not None:
            emit_opus_batch(args.emit_batch, args.batch_size)
        elif args.integrate:
            integrate_opus_batch(args.integrate)
        else:
            print("opus lane: --emit-batch <N> 또는 --integrate <path> 중 하나 필요")
            sys.exit(2)
        return

    if args.lane in ("gemma3", "qwen3"):
        process_lane(args.lane, dry_run=args.dry_run)
        return

    parser.print_help()


if __name__ == "__main__":
    main()
