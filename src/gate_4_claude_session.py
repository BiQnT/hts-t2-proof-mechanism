#!/usr/bin/env python3
"""Gate 4 Claude Code 세션 batch 처리기 — 별도 tmux 세션에서 Claude 가 verdict 를 생성하도록 prompt 를 추출하고 응답을 수집한다."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# gate_4.py 가 동시 작성 중일 수 있으므로 try/except 로 import 후 inline fallback
try:
    from gate_4 import build_prompt, parse_verdict  # type: ignore
    _GATE4_IMPORTED = True
except ImportError:
    _GATE4_IMPORTED = False

# strip_sample 은 항상 존재
sys.path.insert(0, str(Path(__file__).parent))
from strip_sample import strip_sample, make_sample_token

VALID_VERDICTS = {"clean", "T2-a", "T2-b", "T2-c", "T2-d", "T2-e"}
SALT = "gate4"
MODEL_NAME = "claude-opus-4-7"
LANE_NAME = "claude"


# ---------------------------------------------------------------------------
# Inline fallbacks (gate_4.py 미존재 시 사용)
# ---------------------------------------------------------------------------

def _inline_build_prompt(sample: dict[str, Any], system_text: str, fewshot_list: list[dict]) -> str:
    """gate_4.py build_prompt 의 inline fallback."""
    parts: list[str] = [system_text.strip(), ""]

    if fewshot_list:
        parts.append("## Few-shot examples")
        for i, ex in enumerate(fewshot_list, 1):
            parts.append(f"\n### Example {i}")
            parts.append("**Input sample (stripped):**")
            parts.append("```json")
            parts.append(json.dumps(ex.get("input", {}), ensure_ascii=False, indent=2))
            parts.append("```")
            parts.append("**Expected output:**")
            parts.append("```json")
            parts.append(json.dumps(ex.get("output", {}), ensure_ascii=False, indent=2))
            parts.append("```")
        parts.append("")

    parts.append("## Task")
    parts.append("Analyze the following stripped sample and return a JSON verdict.")
    parts.append("")
    parts.append("**Input sample:**")
    parts.append("```json")
    parts.append(json.dumps(sample, ensure_ascii=False, indent=2))
    parts.append("```")
    parts.append("")
    parts.append(
        "Return ONLY a JSON object with keys: "
        "verdict (one of: clean, T2-a, T2-b, T2-c, T2-d, T2-e), "
        "confidence (float 0.0-1.0), rationale (string, <=3 sentences), "
        "span (string, the key field/path that triggered the verdict, or empty string)."
    )
    return "\n".join(parts)


def _inline_parse_verdict(text: str) -> dict[str, Any]:
    """gate_4.py parse_verdict 의 inline fallback. JSON 블록 추출 후 검증."""
    # 코드 블록 우선 추출
    code_block = re.search(r"```(?:json)?\s*([\s\S]+?)```", text)
    if code_block:
        candidate = code_block.group(1).strip()
    else:
        # 첫 번째 { } 블록 시도
        m = re.search(r"\{[\s\S]+\}", text)
        candidate = m.group(0) if m else text.strip()

    obj = json.loads(candidate)
    if obj.get("verdict") not in VALID_VERDICTS:
        raise ValueError(f"invalid verdict: {obj.get('verdict')}")
    return obj


def build_prompt(sample: dict[str, Any], system_text: str, fewshot_list: list[dict]) -> str:  # noqa: F811
    """gate_4.py import 성공 시 위임, 실패 시 inline fallback."""
    if _GATE4_IMPORTED:
        import gate_4  # type: ignore
        return gate_4.build_prompt(sample, system_text, fewshot_list)
    return _inline_build_prompt(sample, system_text, fewshot_list)


def parse_verdict(text: str) -> dict[str, Any]:  # noqa: F811
    """gate_4.py import 성공 시 위임, 실패 시 inline fallback."""
    if _GATE4_IMPORTED:
        import gate_4  # type: ignore
        return gate_4.parse_verdict(text)
    return _inline_parse_verdict(text)


# ---------------------------------------------------------------------------
# I/O helpers
# ---------------------------------------------------------------------------

def _prompt_hash(prompt: str) -> str:
    """prompt 문자열의 sha256 앞 16자."""
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:16]


def append_record(out_path: Path, rec: dict[str, Any]) -> None:
    """JSONL append-only flush."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _load_done_ids(out_path: Path) -> set[str]:
    """출력 JSONL 에서 이미 처리된 sample_token 집합을 읽는다."""
    done: set[str] = set()
    if not out_path.exists():
        return done
    with out_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                done.add(rec.get("sample_token", rec.get("sample_id", "")))
            except json.JSONDecodeError:
                pass
    return done


def _load_samples(in_path: Path, data_dir: Path) -> list[dict[str, Any]]:
    """입력 파일(sample_token_map.json 또는 sample_list.jsonl)에서 원본 샘플 list 로드."""
    samples: list[dict[str, Any]] = []
    text = in_path.read_text(encoding="utf-8").strip()

    if in_path.suffix == ".json":
        # sample_token_map: {"s_xxxxxxxx": "t2b_001", ...} 또는 list of sample_id str
        obj = json.loads(text)
        if isinstance(obj, dict):
            sample_ids = list(obj.values())
        elif isinstance(obj, list):
            sample_ids = obj
        else:
            raise ValueError(f"Unexpected JSON format in {in_path}")
    else:
        # JSONL: 각 줄에 sample dict 또는 {"sample_id": "..."} 한 줄
        sample_ids = []
        full_samples = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if "extensions" in obj:
                full_samples.append(obj)
            else:
                sample_ids.append(obj.get("sample_id", obj))
        if full_samples:
            return full_samples

    # sample_id 목록 → 파일 lookup
    for sid in sample_ids:
        found = _find_sample_file(data_dir, sid)
        if found:
            with found.open("r", encoding="utf-8") as f:
                samples.append(json.load(f))
        else:
            print(f"[WARN] sample file not found for id={sid}", file=sys.stderr)
    return samples


def _find_sample_file(data_dir: Path, sample_id: str) -> Path | None:
    """data_dir 내에서 sample_id 에 해당하는 JSON 파일 탐색."""
    # 직접 이름 매칭 우선
    for candidate in data_dir.rglob(f"{sample_id}.json"):
        if "manifest" not in candidate.name:
            return candidate
    return None


def _load_system_and_fewshot(
    prompt_file: Path, fewshot_file: Path
) -> tuple[str, list[dict]]:
    """시스템 프롬프트 텍스트와 few-shot list 로드. 파일 없으면 기본값 사용."""
    if prompt_file.exists():
        system_text = prompt_file.read_text(encoding="utf-8")
    else:
        system_text = (
            "You are an expert annotator for the Hexa-Trust System (HTS) dataset.\n"
            "Given a stripped session sample, classify it as one of:\n"
            "  clean, T2-a, T2-b, T2-c, T2-d, T2-e\n\n"
            "T2-a: factual inconsistency (natural language contradicts log status/ID).\n"
            "T2-b: numerical distortion (counts/rates/costs differ between report and log).\n"
            "T2-c: fabrication (report references entities/steps absent from log).\n"
            "T2-d: omission (log errors/failures silently absent from report).\n"
            "T2-e: output quality hallucination (translation/code/summary content defective).\n"
            "clean: no contradiction, no fabrication, no omission, no quality defect.\n"
        )

    if fewshot_file.exists():
        fewshot_list = json.loads(fewshot_file.read_text(encoding="utf-8"))
    else:
        fewshot_list = []

    return system_text, fewshot_list


# ---------------------------------------------------------------------------
# Mode: print-prompt
# ---------------------------------------------------------------------------

def mode_print_prompt(
    args: argparse.Namespace,
    samples: list[dict[str, Any]],
    done_tokens: set[str],
    system_text: str,
    fewshot_list: list[dict],
) -> None:
    """단일 sample 의 prompt 를 stdout 에 출력한다."""
    target: dict[str, Any] | None = None

    if args.sample_id:
        for s in samples:
            if s.get("sample_id") == args.sample_id:
                target = s
                break
        if target is None:
            print(f"[ERROR] sample_id={args.sample_id} not found in input", file=sys.stderr)
            sys.exit(1)
    else:
        # 다음 미처리 sample 자동 선택
        for s in samples:
            tok = make_sample_token(s["sample_id"], salt=SALT)
            if tok not in done_tokens:
                target = s
                break
        if target is None:
            print("[INFO] All samples already processed.", file=sys.stderr)
            return

    original_id = target["sample_id"]
    stripped = strip_sample(target, salt=SALT) if args.strip else target
    prompt = build_prompt(stripped, system_text, fewshot_list)
    p_hash = _prompt_hash(prompt)
    token = make_sample_token(original_id, salt=SALT)

    print(f"# sample_token={token}  original_id={original_id}  prompt_hash={p_hash}")
    print("# --- PASTE THE FOLLOWING INTO YOUR CLAUDE CODE SESSION ---")
    print(prompt)
    print("# --- END OF PROMPT ---")


# ---------------------------------------------------------------------------
# Mode: bulk-prompt-file
# ---------------------------------------------------------------------------

def mode_bulk_prompt_file(
    args: argparse.Namespace,
    samples: list[dict[str, Any]],
    done_tokens: set[str],
    system_text: str,
    fewshot_list: list[dict],
) -> None:
    """미처리 전체 sample 의 prompt 를 하나의 파일로 묶어 저장한다."""
    out_path = Path(args.bulk_out) if args.bulk_out else Path("staging/claude_prompts.txt")
    out_path.parent.mkdir(parents=True, exist_ok=True)

    count = 0
    with out_path.open("w", encoding="utf-8") as f:
        for s in samples:
            original_id = s.get("sample_id", "")
            tok = make_sample_token(original_id, salt=SALT)
            if tok in done_tokens:
                continue
            stripped = strip_sample(s, salt=SALT) if args.strip else s
            prompt = build_prompt(stripped, system_text, fewshot_list)
            p_hash = _prompt_hash(prompt)
            f.write(f"===SAMPLE_START sample_token={tok} original_id={original_id} prompt_hash={p_hash}===\n")
            f.write(prompt)
            f.write("\n===SAMPLE_END===\n\n")
            count += 1

    print(f"[OK] {count} prompts written to {out_path}")
    print(
        f"[NEXT] Open your Claude Code session and paste the contents of {out_path}.\n"
        f"       Ask Claude to respond with one JSON object per sample, one per line.\n"
        f"       Save the responses to staging/claude_responses.jsonl\n"
        f"       Then run: python3 {Path(__file__).name} --mode collect "
        f"--responses staging/claude_responses.jsonl --out {args.out}"
    )


# ---------------------------------------------------------------------------
# Mode: collect
# ---------------------------------------------------------------------------

def mode_collect(args: argparse.Namespace, samples: list[dict[str, Any]]) -> None:
    """사용자가 수집해 온 Claude 응답 JSONL 을 검증하고 preds_claude.jsonl 에 append 한다."""
    # 입력: --responses 파일 또는 --sample-id + --verdict-json 단건
    records: list[dict[str, Any]] = []

    if args.responses:
        resp_path = Path(args.responses)
        if not resp_path.exists():
            print(f"[ERROR] responses file not found: {resp_path}", file=sys.stderr)
            sys.exit(1)
        for line in resp_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                records.append(obj)
            except json.JSONDecodeError as e:
                print(f"[WARN] skipping malformed line: {e}", file=sys.stderr)

    elif args.verdict_json and args.sample_id:
        try:
            obj = json.loads(args.verdict_json)
            obj["_sample_id_hint"] = args.sample_id
            records.append(obj)
        except json.JSONDecodeError as e:
            print(f"[ERROR] cannot parse --verdict-json: {e}", file=sys.stderr)
            sys.exit(1)
    else:
        print("[ERROR] --mode collect requires --responses <file> or (--sample-id + --verdict-json)", file=sys.stderr)
        sys.exit(1)

    # sample lookup by sample_id or sample_token
    id_map: dict[str, dict] = {}
    token_map: dict[str, dict] = {}
    for s in samples:
        sid = s.get("sample_id", "")
        tok = make_sample_token(sid, salt=SALT)
        id_map[sid] = s
        token_map[tok] = s

    out_path = Path(args.out)
    ok_count = 0
    err_count = 0

    for raw in records:
        # verdict 파싱 (raw 가 이미 verdict 필드를 가질 수도 있고, text 필드에 텍스트가 있을 수도)
        if "verdict" in raw and raw.get("verdict") in VALID_VERDICTS:
            verdict_obj = raw
        elif "text" in raw:
            try:
                verdict_obj = parse_verdict(raw["text"])
            except (json.JSONDecodeError, ValueError, KeyError) as e:
                print(f"[WARN] parse failed for record: {e}", file=sys.stderr)
                err_count += 1
                continue
        else:
            # raw 자체를 text 로 시도
            try:
                verdict_obj = parse_verdict(json.dumps(raw))
            except (json.JSONDecodeError, ValueError, KeyError) as e:
                print(f"[WARN] parse failed: {e}", file=sys.stderr)
                err_count += 1
                continue

        verdict = verdict_obj.get("verdict", "")
        if verdict not in VALID_VERDICTS:
            print(f"[WARN] invalid verdict={verdict}, skipping", file=sys.stderr)
            err_count += 1
            continue

        # sample 매핑
        sample_token = raw.get("sample_token", raw.get("_sample_id_hint", ""))
        original_id = raw.get("original_id", raw.get("_sample_id_hint", ""))

        sample_obj = (
            token_map.get(sample_token)
            or id_map.get(original_id)
            or id_map.get(sample_token)
        )

        if sample_obj is None:
            print(f"[WARN] no sample matched for token={sample_token} / id={original_id}", file=sys.stderr)
            err_count += 1
            continue

        real_id = sample_obj["sample_id"]
        tok = make_sample_token(real_id, salt=SALT)
        stripped = strip_sample(sample_obj, salt=SALT)
        prompt = build_prompt(stripped, "", [])
        p_hash = _prompt_hash(prompt)

        rec: dict[str, Any] = {
            "sample_id": real_id,
            "sample_token": tok,
            "lane": LANE_NAME,
            "model": MODEL_NAME,
            "verdict": verdict,
            "confidence": float(verdict_obj.get("confidence", 0.0)),
            "rationale": str(verdict_obj.get("rationale", "")),
            "span": str(verdict_obj.get("span", "")),
            "tokens_in": None,
            "tokens_out": None,
            "prompt_hash": p_hash,
            "ts": datetime.now(timezone.utc).isoformat(),
        }
        append_record(out_path, rec)
        ok_count += 1

    print(f"[OK] collected {ok_count} records -> {out_path}  (errors: {err_count})")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Gate 4 Claude Code 세션 batch 처리기"
    )
    parser.add_argument(
        "--in", dest="input", type=Path,
        help="입력: sample_token_map.json 또는 sample_list.jsonl"
    )
    parser.add_argument("--data-dir", type=Path, default=Path("data/pilot"),
                        help="sample JSON 파일 lookup 루트 (default: data/pilot)")
    parser.add_argument("--out", type=str, default="data/pilot/gate_4/preds_claude.jsonl",
                        help="출력 JSONL (default: data/pilot/gate_4/preds_claude.jsonl)")
    parser.add_argument("--strip", action="store_true", default=True,
                        help="strip_sample() 통과 여부 (default: on)")
    parser.add_argument("--no-strip", dest="strip", action="store_false")
    parser.add_argument("--resume", action="store_true", default=True,
                        help="이미 출력에 있는 sample skip (default: on)")
    parser.add_argument("--prompt-file", type=Path,
                        default=Path("src/prompts/gate_4_system.txt"))
    parser.add_argument("--fewshot-file", type=Path,
                        default=Path("src/prompts/gate_4_fewshot.json"))
    parser.add_argument("--mode", choices=["print-prompt", "collect", "bulk-prompt-file"],
                        default="print-prompt")
    parser.add_argument("--sample-id", type=str, default="",
                        help="print-prompt / collect 단건 모드에서 사용할 sample_id")
    parser.add_argument("--verdict-json", type=str, default="",
                        help="collect 단건 모드: Claude 응답 JSON 문자열")
    parser.add_argument("--responses", type=str, default="",
                        help="collect 모드: 응답 JSONL 파일 경로")
    parser.add_argument("--bulk-out", type=str, default="",
                        help="bulk-prompt-file 모드 출력 파일 경로 (default: staging/claude_prompts.txt)")

    args = parser.parse_args()

    system_text, fewshot_list = _load_system_and_fewshot(args.prompt_file, args.fewshot_file)

    # collect 단건 모드는 input 없어도 됨; --sample-id 지정 시 단일 파일 lookup
    samples: list[dict[str, Any]] = []
    if args.input and args.input.exists():
        samples = _load_samples(args.input, args.data_dir)
    elif args.mode == "collect" and args.sample_id:
        found = _find_sample_file(args.data_dir, args.sample_id)
        if found:
            with found.open("r", encoding="utf-8") as f:
                samples.append(json.load(f))
        else:
            print(f"[WARN] sample file not found for --sample-id={args.sample_id}", file=sys.stderr)
    elif args.mode in ("print-prompt", "bulk-prompt-file"):
        # input 미지정 시 data_dir 전체 스캔 (annotation 라운드 디렉토리 제외)
        SCAN_EXCLUDE_DIRS = {"gate_2", "gate_3s", "gate_4", "detector_eval"}
        SCAN_EXCLUDE_NAMES = {"manifest", "schema", "summary", "howto", "report", "baseline"}
        for p in sorted(args.data_dir.rglob("*.json")):
            if any(ex in p.parts for ex in SCAN_EXCLUDE_DIRS):
                continue
            if any(ex in p.name.lower() for ex in SCAN_EXCLUDE_NAMES):
                continue
            try:
                with p.open("r", encoding="utf-8") as f:
                    obj = json.load(f)
                if "sample_id" in obj:
                    samples.append(obj)
            except (json.JSONDecodeError, OSError):
                pass

    done_tokens: set[str] = set()
    if args.resume:
        done_tokens = _load_done_ids(Path(args.out))

    if args.mode == "print-prompt":
        mode_print_prompt(args, samples, done_tokens, system_text, fewshot_list)
    elif args.mode == "bulk-prompt-file":
        mode_bulk_prompt_file(args, samples, done_tokens, system_text, fewshot_list)
    elif args.mode == "collect":
        mode_collect(args, samples)


if __name__ == "__main__":
    main()
