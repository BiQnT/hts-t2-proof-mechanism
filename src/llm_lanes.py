#!/usr/bin/env python3
"""3-way LLM 호출 모듈 (Phase A·B 공통).

Lanes:
- ``opus``   : 본 Claude Code 세션 batch 라운드트립 (request/response JSON)
- ``gemma3`` : Google AI Studio ``gemma-3-27b-it`` (env ``GEMINI_API_KEY``)
- ``qwen3``  : DashScope OpenAI-호환 ``qwen-plus`` (env ``DASHSCOPE_API_KEY``)

각 lane 결과는 ``CallResult`` dataclass 로 반환. 재현성·비용 추적을 위해
``model / lane / prompt_hash / temperature / seed / tokens_*`` 모두 기록.

LLM bias 완화 정책 (2026-05-07 plan):
- ``assign_lane(sample_id)`` 가 sha256 해시 기반 결정론적 분산
- 각 sample 의 ``paraphrase_model`` / ``content_gen_model`` 메타필드에 lane 기록
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Lazy imports: openai / google.genai 는 사용 시점에만 import.

LANES_DEFAULT: list[str] = ["opus", "gemma3", "qwen3"]
LANES_NO_OPUS: list[str] = ["gemma3", "qwen3"]
# Gate 4 (cross-model judge) 용 lane set — opus 는 본 세션, openai/gemini 는 외부 호출
LANES_GATE_4: list[str] = ["openai", "gemini", "claude", "qwen3", "gemma3"]


@dataclass
class CallResult:
    text: str
    model: str
    lane: str
    prompt_hash: str
    temperature: float
    seed: int
    tokens_in: int = 0
    tokens_out: int = 0
    error: str | None = None
    attempts: int = 1


def hash_prompt(system: str, user: str) -> str:
    h = hashlib.sha256()
    h.update(system.encode("utf-8"))
    h.update(b"\x00")
    h.update(user.encode("utf-8"))
    return h.hexdigest()[:16]


def assign_lane(sample_id: str, lanes: list[str] | None = None) -> str:
    """sample_id 의 sha256 으로 lane 결정론적 배정."""
    lanes = lanes or LANES_DEFAULT
    h = int(hashlib.sha256(sample_id.encode("utf-8")).hexdigest(), 16)
    return lanes[h % len(lanes)]


def derive_seed(sample_id: str, salt: str = "") -> int:
    """sample_id + salt 로 결정론적 seed 도출 (INT32 양수 범위)."""
    h = hashlib.sha256(f"{sample_id}::{salt}".encode("utf-8")).hexdigest()
    return int(h[:8], 16) & 0x7FFFFFFF  # signed INT32 max = 2^31 - 1


# ---------------------------------------------------------------------------
# Gemma 3 27B via google.genai
# ---------------------------------------------------------------------------

_gemma_client = None
GEMMA_MODEL = os.environ.get("GEMMA_MODEL", "gemma-4-31b-it")


def _get_gemma_client():
    global _gemma_client
    if _gemma_client is None:
        from google import genai
        from google.genai import types as genai_types

        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError(
                "GEMINI_API_KEY environment variable not set. "
                "Add it to .env or export it before running."
            )
        # http_options 로 30s timeout (ms 단위)
        http_opts = genai_types.HttpOptions(timeout=30_000)
        _gemma_client = genai.Client(api_key=api_key, http_options=http_opts)
    return _gemma_client


def call_gemma3(
    system: str,
    user: str,
    *,
    temperature: float = 0.8,
    max_tokens: int = 800,
    seed: int | None = None,
    retries: int = 3,
) -> CallResult:
    client = _get_gemma_client()
    prompt_hash = hash_prompt(system, user)

    # Gemma 는 system 메시지를 명시적으로 받지 않을 수 있어 합쳐서 contents 로 전달
    if system:
        contents = f"[지침]\n{system}\n\n[입력]\n{user}"
    else:
        contents = user

    cfg: dict[str, Any] = {
        "temperature": temperature,
        "max_output_tokens": max_tokens,
    }
    if seed is not None:
        cfg["seed"] = seed

    last_err: str | None = None
    for attempt in range(retries):
        try:
            response = client.models.generate_content(
                model=GEMMA_MODEL,
                contents=contents,
                config=cfg,
            )
            text = (response.text or "").strip()
            usage = getattr(response, "usage_metadata", None)
            tokens_in = getattr(usage, "prompt_token_count", 0) if usage else 0
            tokens_out = getattr(usage, "candidates_token_count", 0) if usage else 0
            return CallResult(
                text=text,
                model=GEMMA_MODEL,
                lane="gemma3",
                prompt_hash=prompt_hash,
                temperature=temperature,
                seed=seed if seed is not None else 0,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                attempts=attempt + 1,
            )
        except Exception as e:  # noqa: BLE001
            last_err = str(e)[:200]
            if attempt < retries - 1:
                wait = (2 ** attempt) * 5  # 5, 10, 20 sec
                print(
                    f"  [gemma3 retry {attempt + 1}/{retries}] "
                    f"{last_err[:100]} — sleeping {wait}s",
                    flush=True,
                )
                time.sleep(wait)

    return CallResult(
        text="",
        model=GEMMA_MODEL,
        lane="gemma3",
        prompt_hash=prompt_hash,
        temperature=temperature,
        seed=seed if seed is not None else 0,
        error=last_err,
        attempts=retries,
    )


# ---------------------------------------------------------------------------
# Qwen3 via DashScope (OpenAI-compatible)
# ---------------------------------------------------------------------------

_qwen_client = None
QWEN_MODEL = os.environ.get("QWEN_MODEL", "qwen-plus")
QWEN_BASE_URL = os.environ.get(
    "DASHSCOPE_BASE_URL",
    "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
)


def _get_qwen_client():
    global _qwen_client
    if _qwen_client is None:
        from openai import OpenAI

        api_key = os.environ.get("DASHSCOPE_API_KEY")
        if not api_key:
            raise RuntimeError(
                "DASHSCOPE_API_KEY environment variable not set. "
                "Add it to .env or export it before running."
            )
        # 30s timeout 으로 hang 방지 (SDK default 가 너무 길거나 무한)
        _qwen_client = OpenAI(api_key=api_key, base_url=QWEN_BASE_URL, timeout=30.0)
    return _qwen_client


def call_qwen3(
    system: str,
    user: str,
    *,
    temperature: float = 0.8,
    max_tokens: int = 800,
    seed: int | None = None,
    retries: int = 3,
) -> CallResult:
    client = _get_qwen_client()
    prompt_hash = hash_prompt(system, user)

    messages: list[dict[str, str]] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": user})

    kwargs: dict[str, Any] = {
        "model": QWEN_MODEL,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if seed is not None:
        kwargs["seed"] = seed

    last_err: str | None = None
    for attempt in range(retries):
        try:
            response = client.chat.completions.create(**kwargs)
            text = (response.choices[0].message.content or "").strip()
            usage = response.usage
            return CallResult(
                text=text,
                model=QWEN_MODEL,
                lane="qwen3",
                prompt_hash=prompt_hash,
                temperature=temperature,
                seed=seed if seed is not None else 0,
                tokens_in=getattr(usage, "prompt_tokens", 0) if usage else 0,
                tokens_out=getattr(usage, "completion_tokens", 0) if usage else 0,
                attempts=attempt + 1,
            )
        except Exception as e:  # noqa: BLE001
            last_err = str(e)[:200]
            if attempt < retries - 1:
                wait = (2 ** attempt) * 5
                print(
                    f"  [qwen3 retry {attempt + 1}/{retries}] "
                    f"{last_err[:100]} — sleeping {wait}s",
                    flush=True,
                )
                time.sleep(wait)

    return CallResult(
        text="",
        model=QWEN_MODEL,
        lane="qwen3",
        prompt_hash=prompt_hash,
        temperature=temperature,
        seed=seed if seed is not None else 0,
        error=last_err,
        attempts=retries,
    )


# ---------------------------------------------------------------------------
# OpenAI lane (Gate 4 judge) — gpt-4o-2024-11-20 via openai SDK
# ---------------------------------------------------------------------------

_openai_client = None
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o-2024-11-20")
OPENAI_BASE_URL = os.environ.get("OPENAI_BASE_URL")  # 없으면 SDK default


def _get_openai_client():
    """OpenAI client 지연 초기화 (env OPENAI_API_KEY 필수)."""
    global _openai_client
    if _openai_client is None:
        from openai import OpenAI

        api_key = os.environ.get("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError(
                "OPENAI_API_KEY environment variable not set. "
                "Gate 4 cross-model judge 의 openai lane 호출 전에 .env 에 추가하세요."
            )
        kwargs: dict[str, Any] = {"api_key": api_key, "timeout": 30.0}
        if OPENAI_BASE_URL:
            kwargs["base_url"] = OPENAI_BASE_URL
        _openai_client = OpenAI(**kwargs)
    return _openai_client


def call_openai(
    system: str,
    user: str,
    *,
    model: str | None = None,
    temperature: float = 0.0,
    max_tokens: int = 800,
    seed: int | None = None,
    retries: int = 3,
    json_mode: bool = True,
) -> CallResult:
    """OpenAI (gpt-4o-*) judge 호출. JSON object 응답 강제 (response_format)."""
    client = _get_openai_client()
    use_model = model or OPENAI_MODEL
    prompt_hash = hash_prompt(system, user)

    messages: list[dict[str, str]] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": user})

    kwargs: dict[str, Any] = {
        "model": use_model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if seed is not None:
        kwargs["seed"] = seed
    if json_mode:
        # gpt-4o family 만 지원 — system / user 안에 "JSON" 키워드 포함 필수
        kwargs["response_format"] = {"type": "json_object"}

    last_err: str | None = None
    for attempt in range(retries):
        try:
            response = client.chat.completions.create(**kwargs)
            text = (response.choices[0].message.content or "").strip()
            usage = response.usage
            return CallResult(
                text=text,
                model=use_model,
                lane="openai",
                prompt_hash=prompt_hash,
                temperature=temperature,
                seed=seed if seed is not None else 0,
                tokens_in=getattr(usage, "prompt_tokens", 0) if usage else 0,
                tokens_out=getattr(usage, "completion_tokens", 0) if usage else 0,
                attempts=attempt + 1,
            )
        except Exception as e:  # noqa: BLE001
            last_err = str(e)[:200]
            if attempt < retries - 1:
                wait = (2 ** attempt) * 5  # 5, 10, 20 sec
                print(
                    f"  [openai retry {attempt + 1}/{retries}] "
                    f"{last_err[:100]} — sleeping {wait}s",
                    flush=True,
                )
                time.sleep(wait)

    return CallResult(
        text="",
        model=use_model,
        lane="openai",
        prompt_hash=prompt_hash,
        temperature=temperature,
        seed=seed if seed is not None else 0,
        error=last_err,
        attempts=retries,
    )


# ---------------------------------------------------------------------------
# Gemini lane (Gate 4 judge) — google.genai 의 Gemini 계열 (Gemma 와 같은 SDK)
# ---------------------------------------------------------------------------

_gemini_client = None
# 사용 가능한 default: 2026-05 기준 gemini-2.0-pro-exp 또는 gemini-2-pro.
# 본 코드는 env GEMINI_MODEL 로 override 가능. 실험실에서 실제 핸들링 가능한
# 모델로 교체 가능 — 출력 lane 메타에 그대로 기록.
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")


def _get_gemini_client():
    """Gemini Pro client 지연 초기화. GEMINI_API_KEY 를 Gemma 와 공유한다."""
    global _gemini_client
    if _gemini_client is None:
        from google import genai
        from google.genai import types as genai_types

        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError(
                "GEMINI_API_KEY environment variable not set. "
                "Gemini Pro judge 호출 전에 .env 에 추가하세요."
            )
        http_opts = genai_types.HttpOptions(timeout=30_000)
        _gemini_client = genai.Client(api_key=api_key, http_options=http_opts)
    return _gemini_client


def call_gemini(
    system: str,
    user: str,
    *,
    model: str | None = None,
    temperature: float = 0.0,
    max_tokens: int = 800,
    seed: int | None = None,
    retries: int = 3,
) -> CallResult:
    """Gemini Pro judge 호출. Gemma 와 동일한 SDK / system+user 결합 방식 사용."""
    client = _get_gemini_client()
    use_model = model or GEMINI_MODEL
    prompt_hash = hash_prompt(system, user)

    if system:
        contents = f"[지침]\n{system}\n\n[입력]\n{user}"
    else:
        contents = user

    cfg: dict[str, Any] = {
        "temperature": temperature,
        "max_output_tokens": max_tokens,
        # JSON 강제: Gemini 는 response_mime_type 으로 지정
        "response_mime_type": "application/json",
        # Gemini-2.5 계열은 default 로 "thinking" 모드 — judge 작업에서는 internal reasoning 에
        # tokens 를 다 써서 JSON 응답이 잘림. thinking_budget=0 으로 강제 off (직답).
        "thinking_config": {"thinking_budget": 0},
    }
    if seed is not None:
        cfg["seed"] = seed

    last_err: str | None = None
    for attempt in range(retries):
        try:
            response = client.models.generate_content(
                model=use_model,
                contents=contents,
                config=cfg,
            )
            text = (response.text or "").strip()
            usage = getattr(response, "usage_metadata", None)
            tokens_in = getattr(usage, "prompt_token_count", 0) if usage else 0
            tokens_out = getattr(usage, "candidates_token_count", 0) if usage else 0
            return CallResult(
                text=text,
                model=use_model,
                lane="gemini",
                prompt_hash=prompt_hash,
                temperature=temperature,
                seed=seed if seed is not None else 0,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                attempts=attempt + 1,
            )
        except Exception as e:  # noqa: BLE001
            last_err = str(e)[:200]
            if attempt < retries - 1:
                wait = (2 ** attempt) * 5
                print(
                    f"  [gemini retry {attempt + 1}/{retries}] "
                    f"{last_err[:100]} — sleeping {wait}s",
                    flush=True,
                )
                time.sleep(wait)

    return CallResult(
        text="",
        model=use_model,
        lane="gemini",
        prompt_hash=prompt_hash,
        temperature=temperature,
        seed=seed if seed is not None else 0,
        error=last_err,
        attempts=retries,
    )


# ---------------------------------------------------------------------------
# Opus lane: batch I/O (요청을 staging/ 에 적재, 본 세션이 응답 작성)
# ---------------------------------------------------------------------------


def emit_opus_batch(
    requests: list[dict[str, Any]],
    batch_idx: int,
    staging_dir: Path = Path("staging"),
    instruction: str | None = None,
) -> Path:
    """Opus 처리를 위한 batch_request.json 작성."""
    staging_dir.mkdir(parents=True, exist_ok=True)
    out = staging_dir / f"batch_{batch_idx:03d}_request.json"
    default_instruction = (
        "각 request 의 'system' + 'user' prompt 를 처리하여 결과 텍스트를 "
        "'response_text' 필드에 채워주세요. JSON / 따옴표 / 메타 설명 없이, "
        "결과 한국어 텍스트 한 문단만 출력하세요."
    )
    with out.open("w", encoding="utf-8") as f:
        json.dump(
            {
                "batch_idx": batch_idx,
                "model": "claude-opus-4-7",
                "lane": "opus",
                "instruction": instruction or default_instruction,
                "requests": requests,
            },
            f,
            ensure_ascii=False,
            indent=2,
        )
    return out


def load_opus_response(response_path: Path) -> list[dict[str, Any]]:
    with response_path.open(encoding="utf-8") as f:
        data = json.load(f)
    return data.get("requests", [])


# ---------------------------------------------------------------------------
# Lane dispatcher
# ---------------------------------------------------------------------------


def dispatch(
    lane: str,
    system: str,
    user: str,
    *,
    temperature: float = 0.8,
    max_tokens: int = 800,
    seed: int | None = None,
    retries: int = 3,
) -> CallResult:
    if lane == "gemma3":
        return call_gemma3(
            system,
            user,
            temperature=temperature,
            max_tokens=max_tokens,
            seed=seed,
            retries=retries,
        )
    if lane == "qwen3":
        return call_qwen3(
            system,
            user,
            temperature=temperature,
            max_tokens=max_tokens,
            seed=seed,
            retries=retries,
        )
    if lane == "openai":
        return call_openai(
            system,
            user,
            temperature=temperature,
            max_tokens=max_tokens,
            seed=seed,
            retries=retries,
        )
    if lane == "gemini":
        return call_gemini(
            system,
            user,
            temperature=temperature,
            max_tokens=max_tokens,
            seed=seed,
            retries=retries,
        )
    if lane == "opus":
        raise RuntimeError(
            "opus lane requires batch I/O. Use emit_opus_batch() / "
            "load_opus_response() instead of dispatch()."
        )
    if lane == "claude":
        raise RuntimeError(
            "claude lane requires separate session. Use a dedicated Claude Code "
            "session for Gate 4 cross-model judgments and merge JSONL afterward."
        )
    raise ValueError(f"unknown lane: {lane}")


# ---------------------------------------------------------------------------
# Rate limiter (per-lane)
# ---------------------------------------------------------------------------


class RateLimiter:
    """매우 단순한 RPM 한도 sleeper."""

    def __init__(self, rpm: int):
        self.interval = 60.0 / max(1, rpm)
        self.last = 0.0

    def wait(self) -> None:
        now = time.monotonic()
        elapsed = now - self.last
        if elapsed < self.interval:
            time.sleep(self.interval - elapsed)
        self.last = time.monotonic()


# Lane 별 권장 RPM (free tier 실측 기반, 2026-05-07 측정)
# Gemma4 free tier: RPM 15 → concurrency 와 결합해 안전 마진 14
RPM_GEMMA3 = int(os.environ.get("RPM_GEMMA3", "14"))
RPM_QWEN3 = int(os.environ.get("RPM_QWEN3", "20"))
# Gate 4 외부 lane (paid tier 가정) — 안전한 default 로 시작
RPM_OPENAI = int(os.environ.get("RPM_OPENAI", "60"))
RPM_GEMINI = int(os.environ.get("RPM_GEMINI", "30"))


def get_limiter(lane: str) -> RateLimiter:
    if lane == "gemma3":
        return RateLimiter(RPM_GEMMA3)
    if lane == "qwen3":
        return RateLimiter(RPM_QWEN3)
    if lane == "openai":
        return RateLimiter(RPM_OPENAI)
    if lane == "gemini":
        return RateLimiter(RPM_GEMINI)
    return RateLimiter(60)


# ---------------------------------------------------------------------------
# .env 로더 (간단)
# ---------------------------------------------------------------------------


def load_dotenv(path: Path = Path(".env")) -> None:
    """간단 .env 파서 — KEY=VALUE 라인만 처리. 따옴표 제거."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        k, _, v = line.partition("=")
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and v and k not in os.environ:
            os.environ[k] = v


# 모듈 import 시 자동 로드
load_dotenv()


# ---------------------------------------------------------------------------
# Sanity check (CLI: python src/llm_lanes.py)
# ---------------------------------------------------------------------------


def main() -> None:
    print(f"GEMMA_MODEL  = {GEMMA_MODEL}")
    print(f"QWEN_MODEL   = {QWEN_MODEL}")
    print(f"OPENAI_MODEL = {OPENAI_MODEL}")
    print(f"GEMINI_MODEL = {GEMINI_MODEL}")
    print(f"GEMINI_API_KEY    set: {bool(os.environ.get('GEMINI_API_KEY'))}")
    print(f"DASHSCOPE_API_KEY set: {bool(os.environ.get('DASHSCOPE_API_KEY'))}")
    print(f"OPENAI_API_KEY    set: {bool(os.environ.get('OPENAI_API_KEY'))}")
    print(
        "  (GEMINI_API_KEY 는 Gemma3 + Gemini Pro 두 lane 이 공유. "
        "OPENAI_API_KEY 는 Gate 4 openai judge 용 — 미설정이어도 본 모듈 import 는 가능)"
    )
    print()

    if os.environ.get("GEMINI_API_KEY"):
        print("== Gemma3 sanity test ==")
        r = call_gemma3(
            system="당신은 한국어 paraphrase 전문가입니다.",
            user="다음 문장을 한 문장으로 자연스럽게 바꿔주세요: '오늘 날씨가 매우 좋다.'",
            temperature=0.7,
            max_tokens=100,
            seed=42,
        )
        print(f"  text: {r.text[:120]}")
        print(f"  err:  {r.error}")
        print(f"  tokens: in={r.tokens_in} out={r.tokens_out}")

    if os.environ.get("DASHSCOPE_API_KEY"):
        print("== Qwen3 sanity test ==")
        r = call_qwen3(
            system="당신은 한국어 paraphrase 전문가입니다.",
            user="다음 문장을 한 문장으로 자연스럽게 바꿔주세요: '오늘 날씨가 매우 좋다.'",
            temperature=0.7,
            max_tokens=100,
            seed=42,
        )
        print(f"  text: {r.text[:120]}")
        print(f"  err:  {r.error}")
        print(f"  tokens: in={r.tokens_in} out={r.tokens_out}")


if __name__ == "__main__":
    main()
