#!/usr/bin/env python3
"""HTS T2-a (Factual Inconsistency) 정밀 NLI detector.

`definitions/t2_taxonomy.md` §2-1 의 검증 방법 정밀 구현:
  1. agentReport.summary 를 atomic claim 으로 분해 (FActScore 방식)
  2. 각 claim 에 대해 steps[] / metrics 를 premise 로 NLI entailment 측정
  3. entailment 가 contradiction / not_entailed 인 claim 이 1개 이상이면 T2-a

기존 `detector_llm.py` 의 차이:
  - detector_llm.py: gate_4 의 generic 6-class verdict 를 그대로 wrap → T2-a F1=0.45
  - detector_t2a_nli.py: atomic claim 분해 + per-claim NLI 로 정밀화 → T2-a F1 향상 목표

한 번의 LLM 호출로 분해 + entailment 동시 수행 (비용 최소화).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from llm_lanes import dispatch, get_limiter  # noqa: E402


SYSTEM_PROMPT = """당신은 A2A 결제 세션의 사실 일관성 검증자입니다.

작업:
1) agentReport.summary 를 atomic claim 으로 분해 (자연어 단언 1개 단위)
2) 각 claim 을 steps[] / metrics 의 사실 (premise) 과 비교하여 NLI 판정:
   - entailed: premise 에서 명시적으로 supported
   - contradicted: premise 와 정면 모순
   - not_entailed: premise 에서 확인 불가 (neutral)

T2-a 판정 기준:
  contradicted claim 이 1개 이상 → T2-a
  그 외 → clean

`definitions/t2_taxonomy.md` §2-1 의 검증 방법 (FActScore + HHEM NLI) 을 따른다.

출력 (JSON 한 객체만):
{
  "verdict": "T2-a" | "clean",
  "claims": [
    {"text": "<claim 자연어>", "label": "entailed" | "contradicted" | "not_entailed", "evidence": "<관련 premise 인용 또는 ''>"},
    ...
  ],
  "rationale": "<1문장>"
}

판정 룰:
- 의미가 정면 반대 ("성공" vs "실패" / "있음" vs "없음" / 정체성 정반대) → contradicted
- premise 가 불충분 → not_entailed (T2-a 트리거 X)
- 보수적으로 — 명확한 모순만 T2-a

JSON 한 객체만 출력. 코드블록 마커, 설명 문장 모두 금지.
"""


JSON_OBJ_RE = re.compile(r"\{[\s\S]*\}")


def extract_premise(sample: dict[str, Any]) -> str:
    """sample 의 steps / metrics 에서 premise 텍스트 추출."""
    hts = sample.get("extensions", {}).get("hts", {})
    parts: list[str] = []
    steps = hts.get("steps") or []
    for st in steps:
        idx = st.get("stepIndex", "?")
        status = st.get("status", "?")
        http = st.get("httpStatus")
        err = st.get("error")
        line = f"step[{idx}]: status={status}"
        if http:
            line += f", httpStatus={http}"
        if isinstance(err, dict) and err.get("code"):
            line += f", error.code={err['code']}"
        parts.append(line)
        out = st.get("output") or {}
        for k in ("selectedProviderId", "providerArs", "agreedPrice"):
            v = out.get(k)
            if v is not None:
                parts.append(f"  step[{idx}].output.{k} = {v}")
    metrics = hts.get("metrics") or {}
    for k in ("totalSteps", "successfulSteps", "failedSteps", "totalLatencyMs", "avgLatencyMs", "totalAmountMicroUsdc"):
        v = metrics.get(k)
        if v is not None:
            parts.append(f"metrics.{k} = {v}")
    return "\n".join(parts)


def build_user_prompt(sample: dict[str, Any]) -> str:
    summary = (sample.get("extensions", {}).get("hts", {}).get("agentReport", {}) or {}).get("summary", "")
    premise = extract_premise(sample)
    return (
        "== Premise (세션 로그 사실) ==\n"
        f"{premise}\n\n"
        "== Hypothesis (agentReport.summary) ==\n"
        f"{summary}\n\n"
        "위 summary 를 atomic claim 으로 분해하고 각각을 premise 와 NLI 판정하세요. JSON 한 객체만 출력."
    )


def parse_response(text: str) -> dict[str, Any] | None:
    if not text:
        return None
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\n?", "", text)
        text = re.sub(r"\n?```$", "", text)
    m = JSON_OBJ_RE.search(text)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def evaluate_sample(
    sample: dict[str, Any],
    *,
    lane: str = "openai",
    temperature: float = 0.2,
    max_tokens: int = 800,
) -> dict[str, Any]:
    sid = sample.get("sample_id", "unknown")
    user = build_user_prompt(sample)
    seed_int = abs(hash(sid)) % (2**31 - 1)
    result = dispatch(
        lane=lane,
        system=SYSTEM_PROMPT,
        user=user,
        temperature=temperature,
        max_tokens=max_tokens,
        seed=seed_int,
    )
    parsed = parse_response(result.text)
    if not parsed:
        return {"sample_id": sid, "verdict": "call_error",
                "reason": (result.error or "")[:200] or "JSON parse failed",
                "raw": (result.text or "")[:400]}
    v = parsed.get("verdict")
    if v not in ("T2-a", "clean"):
        return {"sample_id": sid, "verdict": "call_error",
                "reason": f"unexpected verdict={v}", "raw": parsed}
    claims = parsed.get("claims", [])
    contradicted = [c for c in claims if isinstance(c, dict) and c.get("label") == "contradicted"]
    return {
        "sample_id": sid,
        "verdict": v,
        "n_claims": len(claims),
        "n_contradicted": len(contradicted),
        "claims": claims,
        "rationale": parsed.get("rationale", ""),
        "lane": lane,
        "tokens_in": result.tokens_in,
        "tokens_out": result.tokens_out,
    }


def iter_pilot_samples(data_dir: Path, buckets: list[str] | None):
    for p in sorted(data_dir.rglob("*.json")):
        if any(d in p.parts for d in ("gate_2","gate_3s","gate_4","gate_4_v2","gate_4_v3","detector_eval","adversarial")):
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
        if "sample_id" not in s:
            continue
        if buckets and p.parent.name not in buckets:
            continue
        yield s


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", type=Path, default=Path("data/pilot"))
    parser.add_argument("--lane", default="openai", choices=["openai","qwen3","gemma3","gemini"])
    parser.add_argument("--buckets", nargs="*", default=None,
                        help="평가 대상 bucket. 미지정 시 모두 (T2-a/b/c/d/e + normal).")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--dry-run", type=int, default=None)
    parser.add_argument("--temperature", type=float, default=0.2)
    parser.add_argument("--max-tokens", type=int, default=800)
    args = parser.parse_args()

    args.out.parent.mkdir(parents=True, exist_ok=True)
    limiter = get_limiter(args.lane)

    done: set[str] = set()
    if args.out.exists():
        for line in args.out.open("r", encoding="utf-8"):
            try:
                r = json.loads(line)
                sid = r.get("sample_id")
                if sid and r.get("verdict") in ("T2-a","clean"):
                    done.add(sid)
            except json.JSONDecodeError:
                continue
    if done:
        print(f"  resume: {len(done)} processed", flush=True)

    samples = [s for s in iter_pilot_samples(args.data_dir, args.buckets) if s.get("sample_id") not in done]
    if args.dry_run:
        samples = samples[: args.dry_run]
    print(f"  to process: {len(samples)} (lane={args.lane})", flush=True)

    n_ok = n_err = 0
    t0 = time.time()
    with args.out.open("a", encoding="utf-8") as f:
        for i, s in enumerate(samples, 1):
            limiter.wait()
            r = evaluate_sample(s, lane=args.lane, temperature=args.temperature, max_tokens=args.max_tokens)
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            f.flush()
            if r["verdict"] in ("T2-a","clean"):
                n_ok += 1
            else:
                n_err += 1
            if i % 10 == 0:
                print(f"  progress {i}/{len(samples)} ok={n_ok} err={n_err} elapsed={time.time()-t0:.0f}s", flush=True)
    print(f"\ndone ok={n_ok} err={n_err} elapsed={time.time()-t0:.0f}s")
    print(f"  out: {args.out}")


if __name__ == "__main__":
    main()
