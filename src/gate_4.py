#!/usr/bin/env python3
"""Gate 4 — Cross-model LLM-Judge 파이프라인 (judge + scorer).

Phase 1 GT 신뢰성 4-게이트 중 마지막 단계. 5개 lane (openai / gemini / claude /
qwen3 / gemma3) 의 모델에게 동일한 stripped 샘플 + 동일한 system prompt + 5
calibration few-shot 을 주고 6-class verdict 를 받아 majority vote 와 expected
verdict 의 agreement, pairwise κ, lane bias 를 측정한다.

권위 근거:
- `.omc/plans/2026-05-17_remaining_quality_gates_2_3_4.md` Gate 4 §LLM-Judge
- `.omc/prd.json` US-002 / US-003 / US-004
- `definitions/annotation_guide.md` (system prompt §0/§1/§2/§5)

사용 예 (judge mode):
    python3 src/gate_4.py --lane qwen3 --dry-run 5 --strip

사용 예 (score mode):
    python3 src/gate_4.py --score \
        --preds-dir data/pilot/gate_4 \
        --data-dir data/pilot \
        --out data/pilot/gate_4/report.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.llm_lanes import (  # noqa: E402
    CallResult,
    derive_seed,
    dispatch,
    get_limiter,
    hash_prompt,
    load_dotenv,
)
from src.strip_sample import strip_sample  # noqa: E402

# ---------------------------------------------------------------------------
# 상수
# ---------------------------------------------------------------------------

LABELS: list[str] = ["clean", "T2-a", "T2-b", "T2-c", "T2-d", "T2-e"]
MAIN_LANES_FOR_POOL: tuple[str, ...] = ("openai", "gemini", "claude")
GATE_4_SALT_DEFAULT = "gate4"

PROMPT_DIR = ROOT / "src" / "prompts"
SYSTEM_PROMPT_PATH = PROMPT_DIR / "gate_4_system.txt"
FEWSHOT_PATH = PROMPT_DIR / "gate_4_fewshot.json"

# OpenAI gpt-4o-2024-11-20 pricing (USD / 1M tokens, 2025-Q4 기준)
PRICING_USD_PER_M: dict[str, dict[str, float]] = {
    "gpt-4o-2024-11-20": {"in": 2.5, "out": 10.0},
    "gpt-4o": {"in": 2.5, "out": 10.0},
    "gemini-2.0-pro-exp-02-05": {"in": 0.0, "out": 0.0},  # experimental free
    "gemini-2-pro": {"in": 1.25, "out": 5.0},
    "qwen-plus": {"in": 0.0, "out": 0.0},  # DashScope free quota
    "gemma-4-31b-it": {"in": 0.0, "out": 0.0},  # AI Studio free
}


# ---------------------------------------------------------------------------
# Sample loading
# ---------------------------------------------------------------------------


# v3 dataset 의 정식 bucket — 이 하위 디렉토리들만 sample 원본으로 인정.
# (gate_2, gate_3s, gate_4 등 게이트 출력 디렉토리는 stripped copy 가 들어 있어 제외)
SAMPLE_BUCKETS: tuple[str, ...] = (
    "normal",
    "complex",
    "t2a_factual",
    "t2b_numerical",
    "t2c_fabrication",
    "t2d_omission",
    "t2e_quality",
)


def _is_sample_file(path: Path) -> bool:
    """*.json 중 sample_id 가 있는 v3 schema 파일만 sample 로 인정."""
    if path.name in {"manifest.json", "summary.md", "sample_token_map.json"}:
        return False
    try:
        with path.open() as f:
            head = f.read(2048)
        return '"sample_id"' in head
    except OSError:
        return False


def iter_samples(data_dir: Path, subset_ids: set[str] | None = None) -> list[Path]:
    """data_dir 의 7개 v3 bucket 만 재귀 glob → sample_id 보유 JSON list 반환 (정렬).

    gate_2/, gate_3s/, gate_4/ 같은 게이트 출력 디렉토리는 stripped copy 가
    들어 있어 원본과 중복되므로 제외한다.
    """
    paths: list[Path] = []
    for bucket in SAMPLE_BUCKETS:
        bdir = data_dir / bucket
        if not bdir.is_dir():
            continue
        for p in sorted(bdir.rglob("*.json")):
            if not _is_sample_file(p):
                continue
            if subset_ids is not None:
                # sample_id 는 파일명 stem 과 같다는 v3 컨벤션 (예: t2a_001.json)
                if p.stem not in subset_ids:
                    continue
            paths.append(p)
    return paths


def load_subset_ids(subset_path: Path) -> set[str]:
    """subset 파일 (jsonl 또는 json) 에서 sample_id 집합 추출."""
    txt = subset_path.read_text(encoding="utf-8").strip()
    if not txt:
        return set()
    if subset_path.suffix == ".jsonl" or "\n" in txt and txt.lstrip().startswith("{"):
        ids: set[str] = set()
        for line in txt.splitlines():
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            sid = rec.get("sample_id") if isinstance(rec, dict) else rec
            if sid:
                ids.add(str(sid))
        return ids
    data = json.loads(txt)
    if isinstance(data, list):
        return {str(x) if not isinstance(x, dict) else str(x["sample_id"]) for x in data}
    if isinstance(data, dict) and "samples" in data:
        return {str(s["sample_id"]) for s in data["samples"]}
    raise ValueError(f"unknown subset format: {subset_path}")


# ---------------------------------------------------------------------------
# Prompt 조립
# ---------------------------------------------------------------------------


def load_system_prompt() -> str:
    return SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")


def load_fewshot() -> list[dict[str, Any]]:
    return json.loads(FEWSHOT_PATH.read_text(encoding="utf-8"))


def build_user_prompt(
    stripped_sample: dict[str, Any], fewshot: list[dict[str, Any]]
) -> str:
    """Few-shot 5건 + 실제 입력 1건을 직렬화한 user 메시지 작성.

    JSON 한 객체만 응답하라는 강제는 system prompt 에 명시. 본 함수는 입력
    포맷만 일관되게 조립한다.
    """
    parts: list[str] = []
    parts.append("아래는 calibration 5건의 예시 입력 / 출력 입니다.\n")
    for i, ex in enumerate(fewshot, 1):
        parts.append(f"### 예시 {i} — 입력")
        parts.append("```json")
        parts.append(json.dumps(ex["stripped_sample"], ensure_ascii=False, indent=2))
        parts.append("```")
        parts.append(f"### 예시 {i} — 정답 출력")
        parts.append("```json")
        parts.append(json.dumps(ex["expected_output"], ensure_ascii=False))
        parts.append("```")
        parts.append("")
    parts.append("이제 아래 stripped 샘플 한 건을 동일한 JSON schema 로 라벨링하세요.")
    parts.append("### 실제 입력")
    parts.append("```json")
    parts.append(json.dumps(stripped_sample, ensure_ascii=False, indent=2))
    parts.append("```")
    parts.append("### 출력 (JSON 한 객체만)")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Response parsing
# ---------------------------------------------------------------------------

_JSON_OBJ_RE = re.compile(r"\{.*\}", re.DOTALL)


def extract_json_object(text: str) -> dict[str, Any] | None:
    """응답 텍스트에서 첫 JSON object 추출. 실패 시 None."""
    if not text:
        return None
    # 1) raw_decode 시도 (가장 견고)
    dec = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch != "{":
            continue
        try:
            obj, _end = dec.raw_decode(text[i:])
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    # 2) 정규식 fallback
    m = _JSON_OBJ_RE.search(text)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None


def parse_verdict(
    result: CallResult,
) -> tuple[str | None, float | None, str, str, str | None]:
    """CallResult.text → (verdict, confidence, rationale, span, error).

    verdict 가 6-class 가 아니면 (None, ..., error="invalid_verdict").
    """
    if result.error:
        return None, None, "", "", f"call_error:{result.error}"
    obj = extract_json_object(result.text)
    if obj is None:
        return None, None, "", "", "json_parse_failure"
    verdict = obj.get("verdict")
    if verdict not in LABELS:
        return (
            None,
            obj.get("confidence"),
            str(obj.get("rationale", ""))[:500],
            str(obj.get("span", ""))[:200],
            f"invalid_verdict:{verdict!r}",
        )
    conf_raw = obj.get("confidence")
    try:
        conf = float(conf_raw) if conf_raw is not None else None
    except (TypeError, ValueError):
        conf = None
    return (
        verdict,
        conf,
        str(obj.get("rationale", ""))[:500],
        str(obj.get("span", ""))[:200],
        None,
    )


# ---------------------------------------------------------------------------
# Judge mode
# ---------------------------------------------------------------------------


def load_existing_sample_ids(out_path: Path) -> set[str]:
    """Resume — 기존 preds jsonl 에서 처리 완료된 (verdict 가 채워진) sample_id 추출."""
    if not out_path.exists():
        return set()
    done: set[str] = set()
    with out_path.open() as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            sid = rec.get("sample_id")
            # error 가 있고 verdict 가 null 이면 retry 대상으로 두기 위해 skip 안 함
            if sid and rec.get("verdict") is not None:
                done.add(sid)
    return done


def judge_one(
    sample_path: Path,
    lane: str,
    system_prompt: str,
    fewshot: list[dict[str, Any]],
    *,
    strip: bool,
    salt: str,
    max_tokens: int,
    limiter,
    write_lock: threading.Lock,
    out_path: Path,
) -> dict[str, Any]:
    """샘플 1건 처리 → JSONL 한 줄을 즉시 append (concurrency-safe)."""
    with sample_path.open() as f:
        sample = json.load(f)
    sample_id = sample.get("sample_id", sample_path.stem)

    if strip:
        stripped = strip_sample(sample, salt=salt)
    else:
        stripped = sample
    sample_token = stripped.get("sample_id", sample_id)

    user = build_user_prompt(stripped, fewshot)
    prompt_hash = hash_prompt(system_prompt, user)
    seed = derive_seed(sample_id, salt=salt)

    limiter.wait()
    result = dispatch(
        lane,
        system_prompt,
        user,
        temperature=0.0,
        max_tokens=max_tokens,
        seed=seed,
        retries=3,
    )

    verdict, confidence, rationale, span, error = parse_verdict(result)

    rec: dict[str, Any] = {
        "sample_id": sample_id,
        "sample_token": sample_token,
        "lane": lane,
        "model": result.model,
        "verdict": verdict,
        "confidence": confidence,
        "rationale": rationale,
        "span": span,
        "tokens_in": result.tokens_in,
        "tokens_out": result.tokens_out,
        "prompt_hash": prompt_hash,
        "ts": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    if error:
        rec["error"] = error
        # raw response 일부 (디버깅용 100자)
        if result.text:
            rec["raw_preview"] = result.text[:200]

    line = json.dumps(rec, ensure_ascii=False)
    with write_lock:
        with out_path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    return rec


def cmd_judge(args: argparse.Namespace) -> None:
    """5-lane judge 중 한 lane 의 추론 실행."""
    load_dotenv()
    data_dir: Path = args.data_dir
    if not data_dir.exists():
        raise SystemExit(f"data-dir not found: {data_dir}")

    subset_ids: set[str] | None = None
    if args.subset is not None:
        subset_ids = load_subset_ids(args.subset)
        print(f"  subset filter: {len(subset_ids)} sample_ids", flush=True)

    paths = iter_samples(data_dir, subset_ids=subset_ids)
    if args.dry_run is not None:
        paths = paths[: args.dry_run]

    out_path: Path = args.out or (
        data_dir / "gate_4" / f"preds_{args.lane}.jsonl"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)

    done = load_existing_sample_ids(out_path)
    if done:
        print(f"  resume: {len(done)} samples already done in {out_path.name}", flush=True)
    todo = [p for p in paths if p.stem not in done]

    if not todo:
        print("  nothing to do (all samples already processed)", flush=True)
        return

    print(
        f"  lane={args.lane} samples={len(todo)} (skip={len(paths)-len(todo)}) "
        f"workers={args.max_workers} strip={args.strip}",
        flush=True,
    )
    if not args.strip:
        print(
            "  WARNING: --no-strip 옵션 — judge 에 정답 메타 leak 위험! 디버깅 외 비추천.",
            flush=True,
        )

    system_prompt = load_system_prompt()
    fewshot = load_fewshot()
    limiter = get_limiter(args.lane)
    write_lock = threading.Lock()
    salt = args.salt

    t0 = time.monotonic()
    n_ok = n_err = 0
    n_tok_in = n_tok_out = 0
    with ThreadPoolExecutor(max_workers=args.max_workers) as ex:
        futures = {
            ex.submit(
                judge_one,
                p,
                args.lane,
                system_prompt,
                fewshot,
                strip=args.strip,
                salt=salt,
                max_tokens=args.max_tokens,
                limiter=limiter,
                write_lock=write_lock,
                out_path=out_path,
            ): p
            for p in todo
        }
        for fut in as_completed(futures):
            p = futures[fut]
            try:
                rec = fut.result()
            except Exception as e:  # noqa: BLE001
                print(f"  [fail] {p.stem}: {e}", flush=True)
                n_err += 1
                continue
            n_tok_in += rec.get("tokens_in", 0)
            n_tok_out += rec.get("tokens_out", 0)
            if rec.get("verdict") is None:
                n_err += 1
                print(
                    f"  [err] {rec['sample_id']}: {rec.get('error','?')}",
                    flush=True,
                )
            else:
                n_ok += 1
                if (n_ok + n_err) % 10 == 0:
                    elapsed = time.monotonic() - t0
                    print(
                        f"  progress {n_ok+n_err}/{len(todo)} "
                        f"ok={n_ok} err={n_err} elapsed={elapsed:.0f}s",
                        flush=True,
                    )

    elapsed = time.monotonic() - t0
    cost = estimate_cost(args.lane, n_tok_in, n_tok_out)
    print(
        f"\ndone lane={args.lane} ok={n_ok} err={n_err} "
        f"elapsed={elapsed:.0f}s tokens_in={n_tok_in} tokens_out={n_tok_out} "
        f"est_cost_usd={cost:.4f}",
        flush=True,
    )
    print(f"  out: {out_path}", flush=True)


def estimate_cost(lane: str, tok_in: int, tok_out: int) -> float:
    """tokens 합산 × pricing 으로 USD cost 추정 (best-effort)."""
    # lane → model name (env override 가능하므로 default 만 매핑)
    from src.llm_lanes import (  # local import — config 재읽기 회피
        GEMINI_MODEL,
        GEMMA_MODEL,
        OPENAI_MODEL,
        QWEN_MODEL,
    )

    model = {
        "openai": OPENAI_MODEL,
        "gemini": GEMINI_MODEL,
        "qwen3": QWEN_MODEL,
        "gemma3": GEMMA_MODEL,
        "claude": "claude-opus-4-7",
    }.get(lane)
    if model is None or model not in PRICING_USD_PER_M:
        return 0.0
    p = PRICING_USD_PER_M[model]
    return tok_in / 1_000_000 * p["in"] + tok_out / 1_000_000 * p["out"]


# ---------------------------------------------------------------------------
# Scorer mode
# ---------------------------------------------------------------------------


def load_preds(preds_dir: Path) -> dict[str, dict[str, dict[str, Any]]]:
    """preds_*.jsonl 모두 수집 → {lane: {sample_id: record (verdict 있는 마지막)}}."""
    out: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for p in sorted(preds_dir.glob("preds_*.jsonl")):
        lane = p.stem.replace("preds_", "")
        with p.open() as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                sid = rec.get("sample_id")
                if sid is None:
                    continue
                # verdict 가 있는 record 가 있으면 그것 우선; 없으면 마지막 line.
                prev = out[lane].get(sid)
                if prev is None or rec.get("verdict") is not None:
                    out[lane][sid] = rec
    return out


def load_expected_meta(data_dir: Path) -> dict[str, dict[str, Any]]:
    """원본 dataset 에서 expected_verdict / category / paraphrase_meta.model 메타 추출."""
    meta: dict[str, dict[str, Any]] = {}
    for p in iter_samples(data_dir):
        with p.open() as f:
            s = json.load(f)
        sid = s.get("sample_id")
        if sid is None:
            continue
        meta[sid] = {
            "expected_verdict": s.get("expected_verdict"),
            "category": s.get("category"),
            "t2_labels": s.get("t2_labels", []),
            "paraphrase_model": (s.get("paraphrase_meta") or {}).get("model"),
            "paraphrase_lane": (s.get("paraphrase_meta") or {}).get("lane"),
        }
    return meta


def majority_vote(votes: list[str], min_count: int) -> str | None:
    """votes 중 (top1 count >= min_count) 인 lane majority → label, 아니면 None (tie / 부족)."""
    if not votes:
        return None
    c = Counter(votes)
    top, cnt = c.most_common(1)[0]
    if cnt < min_count:
        return None
    # tie 검사 (동률 1위 다수 → unresolved)
    tied = [k for k, v in c.items() if v == cnt]
    if len(tied) > 1:
        return None
    return top


def cohen_kappa(a: list[str], b: list[str], labels: list[str]) -> float:
    """Chance-corrected Cohen's κ (gate_3s 와 동일 구현)."""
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


def cmd_score(args: argparse.Namespace) -> None:
    """모든 preds_*.jsonl 수집 → majority + per-type + per-category + bias + κ + pool."""
    preds_dir: Path = args.preds_dir
    if not preds_dir.exists():
        raise SystemExit(f"preds-dir not found: {preds_dir}")
    data_dir: Path = args.data_dir

    preds = load_preds(preds_dir)
    if not preds:
        raise SystemExit(f"no preds_*.jsonl found in {preds_dir}")
    lanes = sorted(preds.keys())
    print(f"  lanes: {lanes}", flush=True)

    meta = load_expected_meta(data_dir)
    if not meta:
        raise SystemExit(f"no samples with sample_id found in {data_dir}")

    # 공통 sample 집합 = (모든 lane 에서 verdict 가 있는 sample) ∩ meta
    sample_ids = set(meta.keys())
    for lane in lanes:
        sample_ids &= {sid for sid, rec in preds[lane].items() if rec.get("verdict")}
    sample_ids = sorted(sample_ids)
    if not sample_ids:
        raise SystemExit("preds × meta 교집합 (verdict 가 채워진 샘플) 이 비어 있음")
    print(f"  samples scored: {len(sample_ids)} / total meta={len(meta)}", flush=True)

    # 동적 majority_min: lane 수에 따라 자동 조정
    min_count = max(2, min(args.majority_min, len(lanes)))
    if min_count > len(lanes):
        min_count = max(1, len(lanes) // 2 + 1)
    print(f"  majority_min = {min_count} (of {len(lanes)} lanes)", flush=True)

    per_sample: list[dict[str, Any]] = []
    for sid in sample_ids:
        votes_by_lane = {lane: preds[lane][sid]["verdict"] for lane in lanes}
        votes = list(votes_by_lane.values())
        mv = majority_vote(votes, min_count=min_count)
        m = meta[sid]
        per_sample.append({
            "sample_id": sid,
            "category": m["category"],
            "expected_verdict": m["expected_verdict"],
            "votes_by_lane": votes_by_lane,
            "majority_vote": mv,
            "majority_agree": (mv is not None and mv == m["expected_verdict"]),
            "unanimous": len(set(votes)) == 1,
            "paraphrase_model": m["paraphrase_model"],
        })

    # Overall agreement
    n = len(per_sample)
    overall_majority_agree = sum(1 for r in per_sample if r["majority_agree"]) / n

    # Per-type agreement (expected_verdict 기준)
    by_type: dict[str, dict[str, Any]] = {}
    for lbl in LABELS:
        idxs = [r for r in per_sample if r["expected_verdict"] == lbl]
        if not idxs:
            by_type[lbl] = {"n": 0, "agreement": None}
            continue
        ag = sum(1 for r in idxs if r["majority_agree"]) / len(idxs)
        by_type[lbl] = {"n": len(idxs), "agreement": round(ag, 4)}

    # Per-category agreement
    by_category: dict[str, dict[str, Any]] = {}
    cats = sorted({r["category"] for r in per_sample if r["category"]})
    for cat in cats:
        idxs = [r for r in per_sample if r["category"] == cat]
        ag = sum(1 for r in idxs if r["majority_agree"]) / len(idxs)
        by_category[cat] = {"n": len(idxs), "agreement": round(ag, 4)}

    # Per-lane (vs expected) accuracy
    per_lane_acc: dict[str, dict[str, Any]] = {}
    for lane in lanes:
        correct = sum(
            1 for r in per_sample if r["votes_by_lane"][lane] == r["expected_verdict"]
        )
        per_lane_acc[lane] = {
            "n": n,
            "accuracy": round(correct / n, 4),
        }

    # High-confidence pool: main lanes (openai/gemini/claude) 가 모두 동일 & expected 와 일치
    main_present = [l for l in MAIN_LANES_FOR_POOL if l in lanes]
    pool: list[dict[str, Any]] = []
    for r in per_sample:
        if not main_present:
            continue
        main_votes = {r["votes_by_lane"][l] for l in main_present}
        if len(main_votes) == 1 and next(iter(main_votes)) == r["expected_verdict"]:
            pool.append({
                "sample_id": r["sample_id"],
                "expected_verdict": r["expected_verdict"],
                "category": r["category"],
                "consensus_verdict": r["expected_verdict"],
                "voting_lanes": main_present,
            })

    # Lane bias: paraphrase_model × judge_lane 의 accuracy 차이 (Δaccuracy from mean)
    lane_bias: dict[str, Any] = {"models_seen": {}}
    pm_counts: dict[str, int] = Counter(
        r["paraphrase_model"] for r in per_sample if r["paraphrase_model"]
    )
    lane_bias["paraphrase_model_distribution"] = dict(pm_counts)
    pm_x_lane: dict[str, dict[str, dict[str, Any]]] = {}
    for pm in pm_counts:
        pm_x_lane[pm] = {}
        for lane in lanes:
            idxs = [r for r in per_sample if r["paraphrase_model"] == pm]
            if not idxs:
                pm_x_lane[pm][lane] = {"n": 0, "accuracy": None, "delta_vs_mean": None}
                continue
            correct = sum(
                1 for r in idxs if r["votes_by_lane"][lane] == r["expected_verdict"]
            )
            acc = correct / len(idxs)
            delta = acc - per_lane_acc[lane]["accuracy"]
            pm_x_lane[pm][lane] = {
                "n": len(idxs),
                "accuracy": round(acc, 4),
                "delta_vs_mean": round(delta, 4),
            }
    lane_bias["paraphrase_model_x_judge_lane"] = pm_x_lane

    # Pairwise Cohen's κ — main lanes 우선, 그다음 전체 lane 페어
    pairs: dict[str, float] = {}
    target_lanes = [l for l in MAIN_LANES_FOR_POOL if l in lanes] or lanes
    for i, a in enumerate(target_lanes):
        for b in target_lanes[i + 1:]:
            va = [r["votes_by_lane"][a] for r in per_sample]
            vb = [r["votes_by_lane"][b] for r in per_sample]
            pairs[f"{a}__{b}"] = round(cohen_kappa(va, vb, LABELS), 4)

    report = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "n_samples_scored": n,
        "lanes": lanes,
        "majority_min": min_count,
        "overall_majority_agreement": round(overall_majority_agree, 4),
        "per_type_agreement": by_type,
        "per_category_agreement": by_category,
        "per_lane_accuracy": per_lane_acc,
        "pool_size": len(pool),
        "high_confidence_pool_lanes": main_present,
        "lane_bias": lane_bias,
        "disagreement_pairwise_kappa": pairs,
        "disagreements_sample": [
            {
                "sample_id": r["sample_id"],
                "expected": r["expected_verdict"],
                "majority": r["majority_vote"],
                "votes": r["votes_by_lane"],
                "category": r["category"],
            }
            for r in per_sample
            if not r["majority_agree"]
        ][:50],
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # high_confidence_pool.jsonl
    pool_path = args.out.parent / "high_confidence_pool.jsonl"
    with pool_path.open("w", encoding="utf-8") as f:
        for entry in pool:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    # lane_bias_analysis.md
    bias_md_path = args.out.parent / "lane_bias_analysis.md"
    write_bias_markdown(bias_md_path, lanes, per_lane_acc, lane_bias, pairs)

    print(json.dumps({
        "n": n,
        "overall_majority_agreement": report["overall_majority_agreement"],
        "per_type_agreement": by_type,
        "per_lane_accuracy": per_lane_acc,
        "pool_size": len(pool),
    }, ensure_ascii=False, indent=2))
    print(f"\nreport         → {args.out}")
    print(f"hi-conf pool   → {pool_path}")
    print(f"bias analysis  → {bias_md_path}")


def write_bias_markdown(
    path: Path,
    lanes: list[str],
    per_lane_acc: dict[str, dict[str, Any]],
    lane_bias: dict[str, Any],
    pairs: dict[str, float],
) -> None:
    """lane × paraphrase_model bias 표를 markdown 으로."""
    pm_x_lane = lane_bias.get("paraphrase_model_x_judge_lane", {})
    pms = sorted(pm_x_lane.keys())
    lines: list[str] = []
    lines.append("# Gate 4 — Lane Bias Analysis")
    lines.append("")
    lines.append("## Per-lane accuracy (vs expected_verdict)")
    lines.append("")
    lines.append("| lane | n | accuracy |")
    lines.append("|------|---|----------|")
    for l in lanes:
        a = per_lane_acc[l]
        lines.append(f"| {l} | {a['n']} | {a['accuracy']:.4f} |")
    lines.append("")
    lines.append("## paraphrase_model × judge_lane accuracy (Δ vs mean)")
    lines.append("")
    header = "| paraphrase_model | " + " | ".join(lanes) + " |"
    sep = "|" + "---|" * (len(lanes) + 1)
    lines.append(header)
    lines.append(sep)
    for pm in pms:
        row = [pm]
        for l in lanes:
            cell = pm_x_lane[pm].get(l, {})
            if cell.get("accuracy") is None:
                row.append("—")
            else:
                row.append(
                    f"{cell['accuracy']:.3f} (Δ{cell['delta_vs_mean']:+.3f}, n={cell['n']})"
                )
        lines.append("| " + " | ".join(row) + " |")
    lines.append("")
    lines.append("## Pairwise Cohen's κ (main lanes)")
    lines.append("")
    lines.append("| pair | κ |")
    lines.append("|------|---|")
    for k, v in pairs.items():
        lines.append(f"| {k} | {v:.4f} |")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------------------
# Argparse
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    # judge mode (default)
    p.add_argument(
        "--lane",
        choices=["openai", "gemini", "claude", "qwen3", "gemma3"],
        help="judge lane (judge mode 필수)",
    )
    p.add_argument(
        "--data-dir",
        type=Path,
        default=ROOT / "data" / "pilot",
        help="샘플 디렉토리 (재귀 glob).",
    )
    p.add_argument("--subset", type=Path, default=None, help="처리 대상 sample_id list (.json 또는 .jsonl)")
    strip_group = p.add_mutually_exclusive_group()
    strip_group.add_argument(
        "--strip",
        dest="strip",
        action="store_true",
        help="strip_sample 적용 (default).",
    )
    strip_group.add_argument(
        "--no-strip",
        dest="strip",
        action="store_false",
        help="strip 미적용 (디버깅용 — leak 위험).",
    )
    p.set_defaults(strip=True)
    p.add_argument("--salt", default=GATE_4_SALT_DEFAULT, help="strip salt (default: gate4).")
    p.add_argument("--out", type=Path, default=None, help="preds JSONL 경로.")
    p.add_argument("--max-workers", type=int, default=8)
    p.add_argument("--max-tokens", type=int, default=800)
    p.add_argument("--dry-run", type=int, default=None, help="처음 N 건만 처리.")

    # score mode
    p.add_argument("--score", action="store_true", help="채점 모드.")
    p.add_argument(
        "--preds-dir",
        type=Path,
        default=ROOT / "data" / "pilot" / "gate_4",
        help="preds_*.jsonl 디렉토리 (score mode).",
    )
    p.add_argument(
        "--majority-min",
        type=int,
        default=2,
        help="majority vote 최소 일치 lane 수 (score mode, default 2).",
    )
    return p


def main() -> None:
    p = build_parser()
    args = p.parse_args()

    if args.score:
        # default out for score
        if args.out is None:
            args.out = args.preds_dir / "report.json"
        cmd_score(args)
        return

    if args.lane is None:
        p.error("--lane is required for judge mode (use --score for scoring).")
    cmd_judge(args)


if __name__ == "__main__":
    main()
