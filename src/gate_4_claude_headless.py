#!/usr/bin/env python3
"""Claude Code 의 ``claude -p`` headless 모드로 Gate 4 judge 자동화.

별도 tmux 세션 manual orchestration 대신 본 스크립트가 sample 별로
``claude -p <prompt>`` 를 호출하고 응답 JSON 을 ``preds_claude.jsonl`` 로
저장한다. gate_4.py 와 동일한 schema, resume 지원.

주의: 사용자 Claude Code subscription 의 토큰 사용량을 소비한다.
630 sample × ~10.6k tokens = ~6.7M tokens. weekly limit 주의.

Usage:
  python3 src/gate_4_claude_headless.py [--limit N] [--data-dir data/pilot]
                                        [--out data/pilot/gate_4/preds_claude.jsonl]
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.strip_sample import strip_sample  # noqa: E402

# Few-shot 5건 + system prompt 재사용 (gate_4.py 와 동일)
SYSTEM_PROMPT_PATH = ROOT / "src" / "prompts" / "gate_4_system.txt"
FEWSHOT_PATH = ROOT / "src" / "prompts" / "gate_4_fewshot.json"

# v3 파일럿 sample 디렉토리 화이트리스트 (gate_4.py SAMPLE_BUCKETS 와 동일)
SAMPLE_BUCKETS = (
    "normal",
    "t2a_factual",
    "t2b_numerical",
    "t2c_fabrication",
    "t2d_omission",
    "t2e_quality",
    "complex",
)


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def hash_prompt(system: str, user: str) -> str:
    h = hashlib.sha256()
    h.update(system.encode("utf-8"))
    h.update(b"\x00")
    h.update(user.encode("utf-8"))
    return h.hexdigest()[:16]


def build_prompt(stripped_sample: dict, system_text: str, fewshot: list) -> tuple[str, str]:
    """system + user 메시지 한 쌍 반환. claude -p 는 단일 prompt 받으니 합쳐서 반환."""
    parts: list[str] = [system_text, "", "다음은 예시들입니다:"]
    for i, fs in enumerate(fewshot, 1):
        parts.append(f"\n[예시 {i}] sample:")
        parts.append(json.dumps(fs["stripped_sample"], ensure_ascii=False, indent=2))
        parts.append(f"[예시 {i}] expected_output:")
        parts.append(json.dumps(fs["expected_output"], ensure_ascii=False))
    parts.append("\n이제 다음 sample 을 판정하세요. JSON 한 객체만 출력:")
    parts.append(json.dumps(stripped_sample, ensure_ascii=False, indent=2))
    user_text = "\n".join(parts)
    return system_text, user_text


def call_claude_headless(prompt: str, timeout: int = 90) -> tuple[str, str | None]:
    """``claude -p <prompt>`` 실행, (text, error) 반환. prompt 는 stdin 으로 전달."""
    try:
        proc = subprocess.run(
            ["claude", "-p", "--output-format=text"],
            input=prompt,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if proc.returncode != 0:
            err = (proc.stderr or "")[:200]
            return "", f"exit_code:{proc.returncode} stderr:{err}"
        return (proc.stdout or "").strip(), None
    except subprocess.TimeoutExpired:
        return "", f"timeout:{timeout}s"
    except FileNotFoundError:
        return "", "claude CLI not found"


def parse_verdict(text: str) -> dict | None:
    """응답 텍스트에서 첫 번째 JSON object 추출. 6-class 검증."""
    text = text.strip()
    # 코드블록 제거
    if text.startswith("```"):
        lines = text.split("\n")
        text = "\n".join(lines[1:-1] if lines[-1].startswith("```") else lines[1:])
    # raw_decode 로 첫 JSON object 찾기
    decoder = json.JSONDecoder()
    start = text.find("{")
    if start < 0:
        return None
    try:
        obj, _ = decoder.raw_decode(text[start:])
        if not isinstance(obj, dict):
            return None
        if obj.get("verdict") not in ("clean", "T2-a", "T2-b", "T2-c", "T2-d", "T2-e"):
            return None
        return obj
    except json.JSONDecodeError:
        return None


def load_done(out_path: Path) -> set[str]:
    done: set[str] = set()
    if not out_path.exists():
        return done
    with out_path.open() as f:
        for line in f:
            try:
                r = json.loads(line)
                if r.get("verdict") and r.get("sample_id"):
                    done.add(r["sample_id"])
            except json.JSONDecodeError:
                continue
    return done


def iter_samples(data_dir: Path):
    for bucket in SAMPLE_BUCKETS:
        d = data_dir / bucket
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.json")):
            try:
                with p.open() as f:
                    yield json.load(f)
            except (json.JSONDecodeError, OSError):
                continue


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", type=Path, default=ROOT / "data" / "pilot")
    ap.add_argument("--out", type=Path,
                    default=ROOT / "data" / "pilot" / "gate_4" / "preds_claude.jsonl")
    ap.add_argument("--limit", type=int, default=None, help="처음 N 건만 처리 (테스트용)")
    ap.add_argument("--timeout", type=int, default=90, help="호출당 timeout 초")
    ap.add_argument("--strip", action="store_true", default=True)
    args = ap.parse_args()

    system_text = SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")
    fewshot = json.loads(FEWSHOT_PATH.read_text(encoding="utf-8"))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    done = load_done(args.out)

    samples = list(iter_samples(args.data_dir))
    pending = [s for s in samples if s.get("sample_id") not in done]
    if args.limit:
        pending = pending[: args.limit]

    print(f"  lane=claude_headless samples={len(pending)} (skip={len(done)})", flush=True)

    started = time.monotonic()
    ok = 0
    err = 0
    for i, sample in enumerate(pending, 1):
        sid = sample.get("sample_id")
        stripped = strip_sample(sample) if args.strip else sample
        sys_text, user_text = build_prompt(stripped, system_text, fewshot)
        full_prompt = f"{sys_text}\n\n{user_text}"
        ph = hash_prompt(sys_text, user_text)

        text, error = call_claude_headless(full_prompt, timeout=args.timeout)
        rec: dict[str, Any] = {
            "sample_id": sid,
            "sample_token": stripped.get("sample_id"),
            "lane": "claude",
            "model": "claude-code-headless",
            "verdict": None,
            "confidence": None,
            "rationale": "",
            "span": "",
            "tokens_in": None,
            "tokens_out": None,
            "prompt_hash": ph,
            "ts": now_iso(),
        }
        if error:
            rec["error"] = f"call_error:{error[:200]}"
            err += 1
        else:
            parsed = parse_verdict(text)
            if parsed is None:
                rec["error"] = f"parse_failure:{text[:200]}"
                err += 1
            else:
                rec["verdict"] = parsed.get("verdict")
                rec["confidence"] = parsed.get("confidence")
                rec["rationale"] = parsed.get("rationale", "")
                rec["span"] = parsed.get("span", "")
                ok += 1

        with args.out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()

        if i % 10 == 0:
            elapsed = int(time.monotonic() - started)
            print(f"  progress {i}/{len(pending)} ok={ok} err={err} elapsed={elapsed}s",
                  flush=True)

    elapsed = int(time.monotonic() - started)
    print(f"\ndone lane=claude ok={ok} err={err} elapsed={elapsed}s", flush=True)
    print(f"  out: {args.out}", flush=True)


if __name__ == "__main__":
    main()
