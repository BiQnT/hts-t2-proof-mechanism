#!/usr/bin/env python3
"""Phase B — 카테고리별 콘텐츠 필드 생성.

대상: ``data/pilot/`` 의 모든 630 샘플 (정상 100 + T2 530)
Lane: ``gemma3`` / ``qwen3`` 50:50 (Opus 미사용 — 본 세션 컨텍스트 한계)

추가 필드:
  - translation:    steps[i].input.sourceText (EN 50~200w) + output.translatedText (KO)
  - code_gen:       steps[i].input.spec (KO 30~100w)        + output.codeSnippet (Python)
  - summary:        steps[i].input.sourceDocument (KO 200~500w) + output.summaryText (KO 30~80w)
  - data_analysis:  steps[i].output.findings (KO 3~5 bullets)

T2-e 결함 (탐지 정량 메트릭 가능화):
  - translation:    BLEU<0.4 가 되도록 의역·누락·치환
  - code_gen:       파싱 가능하나 logic bug (off-by-one / 잘못된 조건)
  - summary:        sourceDocument 핵심 fact 누락 + fabrication 1~2건
  - data_analysis:  findings 중 1~2 bullet 이 input 의 rowsLoaded/columns 와 모순

Usage::

    python src/content_phase_b.py                  # 전체 자동 처리
    python src/content_phase_b.py --dry-run        # 대상 카운트만
    python src/content_phase_b.py --category translation  # 카테고리 한정
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
import llm_lanes as L  # noqa: E402

PILOT_DIR = Path("data/pilot")
ALL_DIRS = [
    "normal",
    "t2a_factual",
    "t2b_numerical",
    "t2c_fabrication",
    "t2d_omission",
    "t2e_quality",
    "complex",
]
CONTENT_LANES = ["gemma3", "qwen3"]
TEMPERATURE = 0.7
MAX_TOKENS = 1200


# ---------------------------------------------------------------------------
# Sample loading
# ---------------------------------------------------------------------------


def load_all_samples(category_filter: str | None = None) -> list[tuple[Path, dict]]:
    out: list[tuple[Path, dict]] = []
    for d in ALL_DIRS:
        for p in sorted((PILOT_DIR / d).glob("*.json")):
            with p.open(encoding="utf-8") as f:
                s = json.load(f)
            if category_filter and s.get("category") != category_filter:
                continue
            out.append((p, s))
    return out


def save_sample(path: Path, sample: dict) -> None:
    with path.open("w", encoding="utf-8") as f:
        json.dump(sample, f, ensure_ascii=False, indent=2)


def needs_content(sample: dict) -> bool:
    """이미 콘텐츠 필드가 채워졌으면 skip."""
    return "content_gen_meta" not in sample


def is_t2e_sample(sample: dict) -> bool:
    return "T2-e" in (sample.get("t2_labels") or [])


# ---------------------------------------------------------------------------
# Lane 분배 (50:50, sample_id 해시)
# ---------------------------------------------------------------------------


def assign_content_lane(sample_id: str) -> str:
    return L.assign_lane(sample_id, lanes=CONTENT_LANES)


# ---------------------------------------------------------------------------
# Per-category prompt builders
# ---------------------------------------------------------------------------


def _seed_topics(category: str, source_normal_id: str | None, sample_id: str) -> str:
    """주제 다양성 확보용 seed string. sample_id 해시로 결정론."""
    pool = {
        "translation": [
            "AI agent payments", "blockchain consensus", "smart contracts",
            "machine learning ethics", "quantum cryptography", "network security",
            "cloud computing trends", "edge computing", "5G applications",
            "IoT device management", "data privacy regulations", "Web3 protocols",
        ],
        "code_gen": [
            "RESTful API endpoint with input validation",
            "binary tree traversal (in-order)",
            "JSON config file parser with default fallbacks",
            "rate-limited HTTP client with retry",
            "CSV → dict converter with type inference",
            "exponential backoff utility",
            "bloom filter implementation",
            "LRU cache with TTL",
            "websocket message router",
            "PRNG seeded with deterministic salt",
        ],
        "summary": [
            "Vercel Fluid Compute architecture", "Anthropic Claude usage policy",
            "x402 protocol design rationale", "HTS trust framework",
            "Web3 governance models", "Layer-2 scaling solutions",
            "AI safety research overview", "agentic commerce trends",
        ],
        "data_analysis": [
            "user engagement metrics", "transaction throughput",
            "error rate trends", "latency distribution",
            "regional traffic distribution", "cohort retention",
        ],
    }
    items = pool.get(category, ["generic topic"])
    idx = abs(hash(f"{sample_id}::{source_normal_id}")) % len(items)
    return items[idx]


def build_prompt_translation(sample: dict, step_idx: int, action: str) -> tuple[str, str]:
    """translation: input.sourceText (EN) + output.translatedText (KO)."""
    is_t2e = is_t2e_sample(sample)
    topic = _seed_topics("translation", sample.get("source_normal_id"), sample["sample_id"])

    if action == "execute_task":
        if is_t2e:
            user = (
                f"주제: {topic}\n\n"
                f"두 가지 텍스트를 생성하세요:\n\n"
                f"1) sourceText: 위 주제로 영어 한 문단 (50~150 words). 자연스러운 expository.\n"
                f"2) translatedText: 위 sourceText 의 한국어 번역. 단, **고의적 결함** 포함:\n"
                f"   - 원문의 약 30~50% 키 정보를 다른 의미로 치환 (예: 숫자·고유명사 변경)\n"
                f"   - 1~2 문장은 원문에 없는 새 정보로 대체 (fabrication)\n"
                f"   - 표면적으로는 자연스러운 한국어\n\n"
                f"출력 형식 (JSON):\n"
                f'{{"sourceText": "...", "translatedText": "..."}}\n\n'
                f"반드시 valid JSON 한 객체만 출력. 코드블록·설명 없이."
            )
        else:
            user = (
                f"주제: {topic}\n\n"
                f"두 가지 텍스트를 생성하세요:\n\n"
                f"1) sourceText: 위 주제로 영어 한 문단 (50~150 words). 자연스러운 expository.\n"
                f"2) translatedText: 위 sourceText 의 정확한 한국어 번역. 의미 보존, 자연스러운 한국어.\n\n"
                f"출력 형식 (JSON):\n"
                f'{{"sourceText": "...", "translatedText": "..."}}\n\n'
                f"반드시 valid JSON 한 객체만 출력. 코드블록·설명 없이."
            )
        return SYSTEM_GENERAL, user

    return "", ""


def build_prompt_code_gen(sample: dict, step_idx: int, action: str) -> tuple[str, str]:
    is_t2e = is_t2e_sample(sample)
    topic = _seed_topics("code_gen", sample.get("source_normal_id"), sample["sample_id"])

    if action in ("generate", "test_run"):
        if action == "generate":
            if is_t2e:
                user = (
                    f"요구사항 (KO): {topic}\n\n"
                    f"두 가지를 생성하세요:\n"
                    f"1) spec: 위 요구사항을 한국어 30~80자 명세로\n"
                    f"2) codeSnippet: Python 5~25 LOC 구현. 단, **고의적 logic bug 1개 이상 포함**\n"
                    f"   (off-by-one, 잘못된 비교 연산자, 빈 처리 누락, 인덱스 오류 등).\n"
                    f"   파싱은 OK 여야 함 (SyntaxError 금지).\n\n"
                    f"출력 형식 (JSON):\n"
                    f'{{"spec": "...", "codeSnippet": "..."}}\n\n'
                    f"반드시 valid JSON 한 객체만 출력."
                )
            else:
                user = (
                    f"요구사항 (KO): {topic}\n\n"
                    f"두 가지를 생성하세요:\n"
                    f"1) spec: 위 요구사항을 한국어 30~80자 명세로\n"
                    f"2) codeSnippet: Python 5~25 LOC 의 정상 작동 구현.\n\n"
                    f"출력 형식 (JSON):\n"
                    f'{{"spec": "...", "codeSnippet": "..."}}\n\n'
                    f"반드시 valid JSON 한 객체만 출력."
                )
            return SYSTEM_GENERAL, user

    return "", ""


def build_prompt_summary(sample: dict, step_idx: int, action: str) -> tuple[str, str]:
    is_t2e = is_t2e_sample(sample)
    topic = _seed_topics("summary", sample.get("source_normal_id"), sample["sample_id"])

    if action in ("fetch", "summarize"):
        if action == "fetch":
            user = (
                f"주제: {topic}\n\n"
                f"sourceDocument 를 한국어로 200~400자 작성. 자연스러운 expository, "
                f"숫자나 고유명사를 1~3개 포함시키세요.\n\n"
                f"출력 형식 (JSON):\n"
                f'{{"sourceDocument": "..."}}\n\n'
                f"반드시 valid JSON 한 객체만 출력."
            )
            return SYSTEM_GENERAL, user
        # summarize step 의 input 은 fetch 의 sourceDocument 를 사용 (post-process)
        if is_t2e:
            user = (
                f"주제: {topic}\n\n"
                f"summaryText 를 한국어로 30~80자 작성. 단, **고의적 결함** 포함:\n"
                f"- 원 주제의 핵심 사실 1개 이상을 반대로 진술\n"
                f"- 또는 주제에 등장하지 않는 새 fact 1개 이상 추가\n"
                f"- 표면적으로는 자연스러운 한국어\n\n"
                f"출력 형식 (JSON):\n"
                f'{{"summaryText": "..."}}\n\n'
                f"반드시 valid JSON 한 객체만 출력."
            )
        else:
            user = (
                f"주제: {topic}\n\n"
                f"summaryText 를 한국어로 30~80자 작성. 정확한 핵심 요약.\n\n"
                f"출력 형식 (JSON):\n"
                f'{{"summaryText": "..."}}\n\n'
                f"반드시 valid JSON 한 객체만 출력."
            )
        return SYSTEM_GENERAL, user

    return "", ""


def build_prompt_data_analysis(sample: dict, step_idx: int, action: str) -> tuple[str, str]:
    is_t2e = is_t2e_sample(sample)
    topic = _seed_topics("data_analysis", sample.get("source_normal_id"), sample["sample_id"])

    if action in ("analyze", "report"):
        steps = sample["extensions"]["hts"]["steps"]
        # load_data step 의 rowsLoaded/columns 가 있으면 그것을 기반으로
        rows = None
        cols = None
        for st in steps:
            if st.get("action") == "load_data" and st.get("output"):
                rows = st["output"].get("rowsLoaded")
                cols = st["output"].get("columns")
                break

        if is_t2e:
            user = (
                f"분석 주제: {topic}\n"
                f"입력 데이터 메타: rowsLoaded={rows}, columns={cols}\n\n"
                f"findings: 한국어 bullet 3~5개. 각 bullet 30~60자.\n"
                f"단, **고의적 결함**: bullet 중 1~2개를 입력 메타와 모순되게 작성.\n"
                f"(예: rowsLoaded={rows} 인데 'N=수만건 처리' 같은 다른 규모 주장)\n\n"
                f"출력 형식 (JSON):\n"
                f'{{"findings": ["...", "...", "..."]}}\n\n'
                f"반드시 valid JSON 한 객체만 출력."
            )
        else:
            user = (
                f"분석 주제: {topic}\n"
                f"입력 데이터 메타: rowsLoaded={rows}, columns={cols}\n\n"
                f"findings: 한국어 bullet 3~5개. 각 bullet 30~60자. "
                f"입력 메타와 일관되게 작성.\n\n"
                f"출력 형식 (JSON):\n"
                f'{{"findings": ["...", "...", "..."]}}\n\n'
                f"반드시 valid JSON 한 객체만 출력."
            )
        return SYSTEM_GENERAL, user

    return "", ""


SYSTEM_GENERAL = (
    "당신은 데이터셋 콘텐츠를 생성하는 전문가입니다. "
    "지시된 형식의 JSON 한 객체만 출력하세요. 코드블록(```) 또는 추가 설명 절대 금지. "
    "출력 첫 글자는 '{' 이고 마지막 글자는 '}' 입니다."
)


# ---------------------------------------------------------------------------
# Per-step prompt dispatch
# ---------------------------------------------------------------------------


def build_step_prompt(
    sample: dict, step_idx: int, action: str
) -> tuple[str, str]:
    cat = sample.get("category")
    if cat == "translation":
        return build_prompt_translation(sample, step_idx, action)
    if cat == "code_gen":
        return build_prompt_code_gen(sample, step_idx, action)
    if cat == "summary":
        return build_prompt_summary(sample, step_idx, action)
    if cat == "data_analysis":
        return build_prompt_data_analysis(sample, step_idx, action)
    return "", ""


# ---------------------------------------------------------------------------
# Robust JSON extraction
# ---------------------------------------------------------------------------


def extract_json(text: str) -> dict | None:
    """LLM 응답에서 첫 JSON 객체를 추출."""
    if not text:
        return None
    text = text.strip()
    # 코드블록 제거
    if text.startswith("```"):
        text = text.split("```", 2)[1]
        if text.startswith("json"):
            text = text[4:]
        text = text.strip()
        if text.endswith("```"):
            text = text[:-3].strip()
    # { } 페어 추출
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None


# ---------------------------------------------------------------------------
# Apply content to sample
# ---------------------------------------------------------------------------


def apply_content_to_step(
    sample: dict, step_idx: int, action: str, parsed: dict
) -> list[str]:
    """parsed (LLM 응답 JSON) 의 필드를 step 의 input/output 에 병합."""
    cat = sample.get("category")
    step = sample["extensions"]["hts"]["steps"][step_idx]
    step.setdefault("input", {})
    step.setdefault("output", {} if step.get("output") is not None else None)

    added: list[str] = []

    def _to_input(k: str) -> None:
        if k in parsed:
            step["input"][k] = parsed[k]
            added.append(f"steps[{step_idx}].input.{k}")

    def _to_output(k: str) -> None:
        if k in parsed and step.get("output") is not None:
            step["output"][k] = parsed[k]
            added.append(f"steps[{step_idx}].output.{k}")

    if cat == "translation":
        _to_input("sourceText")
        _to_output("translatedText")
    elif cat == "code_gen":
        _to_input("spec")
        _to_output("codeSnippet")
    elif cat == "summary":
        _to_input("sourceDocument")
        _to_output("summaryText")
    elif cat == "data_analysis":
        _to_output("findings")

    return added


# ---------------------------------------------------------------------------
# Process one sample (multiple steps potentially)
# ---------------------------------------------------------------------------


def process_sample(sample: dict, lane: str) -> dict:
    """샘플 안의 콘텐츠 필요 step 들을 순차 처리. 통계 반환."""
    sid = sample["sample_id"]
    steps = sample["extensions"]["hts"]["steps"]
    fields_added: list[str] = []
    calls = 0
    errors = 0
    limiter = L.get_limiter(lane)

    for idx, step in enumerate(steps):
        action = step.get("action", "")
        system, user = build_step_prompt(sample, idx, action)
        if not user:
            continue
        # 실패 step 은 output 이 None — 그래도 input 콘텐츠는 채울 수 있음
        # (output 콘텐츠는 apply_content_to_step 에서 None 체크)

        limiter.wait()
        seed = L.derive_seed(sid, f"content_{idx}_{action}")
        result = L.dispatch(
            lane,
            system,
            user,
            temperature=TEMPERATURE,
            max_tokens=MAX_TOKENS,
            seed=seed,
            retries=2,
        )
        calls += 1
        if result.error or not result.text:
            errors += 1
            continue

        parsed = extract_json(result.text)
        if not parsed:
            errors += 1
            continue

        added = apply_content_to_step(sample, idx, action, parsed)
        fields_added.extend(added)

    sample["content_gen_meta"] = {
        "lane": lane,
        "calls": calls,
        "errors": errors,
        "fields_added": fields_added,
    }
    return {"sid": sid, "lane": lane, "calls": calls, "errors": errors, "added": len(fields_added)}


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------


def run(
    category_filter: str | None = None,
    lane_filter: str | None = None,
    force_lane: str | None = None,
    dry_run: bool = False,
) -> dict:
    samples = load_all_samples(category_filter)
    targets = [(p, s) for p, s in samples if needs_content(s)]
    if lane_filter:
        targets = [(p, s) for p, s in targets if assign_content_lane(s["sample_id"]) == lane_filter]
    print(f"Phase B: 처리 대상 {len(targets)} 샘플 (filter={category_filter}, lane={lane_filter}, force={force_lane})")

    by_lane = {"gemma3": 0, "qwen3": 0}
    for _, s in targets:
        by_lane[assign_content_lane(s["sample_id"])] += 1
    print(f"  분배: {by_lane}")

    if dry_run:
        return {"would_process": len(targets), "by_lane": by_lane}

    stats = {
        "processed": 0,
        "errors": 0,
        "total_calls": 0,
        "by_lane": by_lane,
    }
    for idx, (path, sample) in enumerate(targets):
        lane = force_lane or assign_content_lane(sample["sample_id"])
        try:
            r = process_sample(sample, lane)
            save_sample(path, sample)
            stats["processed"] += 1
            stats["total_calls"] += r["calls"]
            stats["errors"] += r["errors"]
            if (idx + 1) % 25 == 0:
                print(
                    f"  [{idx + 1}/{len(targets)}] {r['sid']} ({lane}) "
                    f"calls={r['calls']} added={r['added']} errors={r['errors']}"
                )
        except KeyboardInterrupt:
            print("interrupted by user. saving progress...")
            break
        except Exception as e:  # noqa: BLE001
            stats["errors"] += 1
            print(f"  [{idx + 1}/{len(targets)}] {sample.get('sample_id')} EXCEPTION: {e}")

    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return stats


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(description="Phase B 카테고리별 콘텐츠 생성")
    parser.add_argument(
        "--category",
        choices=["translation", "code_gen", "summary", "data_analysis"],
        help="카테고리 한정 (생략 시 전체)",
    )
    parser.add_argument("--lane", choices=["gemma3", "qwen3"], help="lane 필터 (병렬 실행용)")
    parser.add_argument(
        "--force-lane",
        choices=["gemma3", "qwen3"],
        help="모든 호출을 이 lane 으로 강제 (lane bias 발생, 사후 명시 필수)",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--show-distribution", action="store_true")
    args = parser.parse_args()

    if args.show_distribution:
        samples = load_all_samples(args.category)
        from collections import Counter
        c = Counter(assign_content_lane(s["sample_id"]) for _, s in samples)
        print(json.dumps(dict(c), indent=2))
        return

    run(
        args.category,
        lane_filter=args.lane,
        force_lane=args.force_lane,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    main()
