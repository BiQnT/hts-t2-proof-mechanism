#!/usr/bin/env python3
"""Gate 2 / 3-S / 4 공통 유틸 — 샘플 dict 에서 정답 힌트가 될 수 있는 모든 필드를
제거하고 익명 token 으로 sample_id 를 치환한다.

UI / judge 입력 단에 들어가는 dict 는 반드시 이 함수를 통과해야 한다.
unit test `tests/test_strip_sample.py` 가 leak 0 을 강제한다.

권위 근거: `.omc/plans/2026-05-17_remaining_quality_gates_2_3_4.md` Gate 3-S §UI 설계 / §안전 장치.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

# 5개 금기 메타 필드 — annotator/judge 에 절대 노출 금지 (정답 직접 노출)
FORBIDDEN_META_FIELDS: tuple[str, ...] = (
    "rationale",
    "perturbation_track",
    "perturbed_fields",
    "expected_verdict",
    "t2_labels",
)

# 추가 leak 위험 필드 — severity (정답 강도), lane 정보 (qwen3 bias 힌트)
ADDITIONAL_STRIP_FIELDS: tuple[str, ...] = (
    "severity",
    "paraphrase_meta",
    "content_gen_meta",
    "paraphrase_invariant_check",
    "original_template_signature",
)

ALL_STRIP_FIELDS: tuple[str, ...] = FORBIDDEN_META_FIELDS + ADDITIONAL_STRIP_FIELDS


def make_sample_token(sample_id: str, salt: str = "gate3s") -> str:
    """sample_id 를 deterministic 한 8글자 hex token 으로 치환.

    `t2c_042` 같은 패턴이 라벨 힌트로 작용하지 않도록 salted sha256 의 앞 8자를 사용.
    채점 시 `sample_token_map.json` 을 통해 역매핑한다.
    """
    h = hashlib.sha256(f"{salt}:{sample_id}".encode("utf-8")).hexdigest()
    return f"s_{h[:8]}"


def strip_sample(sample: dict[str, Any], salt: str = "gate3s") -> dict[str, Any]:
    """샘플 dict 의 금기 필드를 제거하고 sample_id 를 익명 token 으로 치환한 사본 반환.

    원본은 변경하지 않는다 (deep copy).

    Args:
        sample: 원본 샘플 dict (top-level 에 sample_id, t2_labels 등이 있는 v3 스키마)
        salt: token 생성에 쓸 salt. 라운드 별로 다른 salt 를 사용해
              cross-round 매핑이 직접 추론되지 않게 할 수 있다 (cool-down 효과 강화).

    Returns:
        stripped dict. 다음을 보장:
        - FORBIDDEN_META_FIELDS / ADDITIONAL_STRIP_FIELDS 가 top-level 에 없음
        - `sample_id` 가 `s_<hash[:8]>` 패턴으로 치환됨
        - 원본 sample_id 의 패턴 (`t2c_042`, `n_001` 등) 이 stripped dict 의 어떤
          string-castable 필드에서도 substring 으로 나타나지 않음 (best-effort)
    """
    stripped = copy.deepcopy(sample)

    for fld in ALL_STRIP_FIELDS:
        stripped.pop(fld, None)

    original_sample_id = stripped.get("sample_id")
    if original_sample_id is not None:
        stripped["sample_id"] = make_sample_token(original_sample_id, salt=salt)

    # source_normal_id 는 `n_001` 같은 패턴이라 lane 힌트는 아니지만
    # 동일 origin 의 T2 변종을 묶는 단서가 될 수 있음 → 같이 hash 화
    src_id = stripped.get("source_normal_id")
    if src_id is not None:
        stripped["source_normal_id"] = make_sample_token(src_id, salt=f"{salt}:src")

    # extensions.hts.sessionId 가 원본 sample_id 와 동일 값인 경우 leak 됨 → masking
    ext = stripped.get("extensions")
    if isinstance(ext, dict):
        hts = ext.get("hts")
        if isinstance(hts, dict) and "sessionId" in hts and original_sample_id is not None:
            if hts["sessionId"] == original_sample_id or hts["sessionId"] == sample.get(
                "source_normal_id"
            ):
                hts["sessionId"] = make_sample_token(
                    hts["sessionId"], salt=f"{salt}:session"
                )

    return stripped


def assert_no_leak(
    stripped: dict[str, Any], original_sample_id: str | None = None
) -> list[str]:
    """stripped dict 에 금기 필드 또는 원본 sample_id 패턴이 남아 있는지 검사.

    Returns: 발견된 leak 목록 (빈 리스트면 leak 0).
    """
    leaks: list[str] = []

    for fld in ALL_STRIP_FIELDS:
        if fld in stripped:
            leaks.append(f"forbidden top-level field present: {fld}")

    sid = stripped.get("sample_id", "")
    if isinstance(sid, str) and not sid.startswith("s_"):
        leaks.append(f"sample_id not hashed: {sid}")

    if original_sample_id is not None:
        # full serialize 후 substring 검사 — best-effort leak detection
        try:
            blob = json.dumps(stripped, ensure_ascii=False)
        except (TypeError, ValueError):
            blob = ""
        if original_sample_id and original_sample_id in blob:
            leaks.append(
                f"original sample_id substring present in serialized dict: "
                f"{original_sample_id}"
            )

    return leaks


def strip_file(in_path: Path, out_path: Path, salt: str = "gate3s") -> dict[str, Any]:
    """편의 함수 — JSON 파일을 읽어 strip 후 저장."""
    with in_path.open("r", encoding="utf-8") as f:
        sample = json.load(f)
    stripped = strip_sample(sample, salt=salt)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        json.dump(stripped, f, ensure_ascii=False, indent=2)
    return stripped


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="샘플 dict stripper (Gate 2/3-S/4 공통)")
    parser.add_argument("input", type=Path, help="원본 샘플 JSON 또는 디렉토리")
    parser.add_argument(
        "--out", type=Path, required=True, help="stripped 출력 디렉토리"
    )
    parser.add_argument("--salt", default="gate3s")
    args = parser.parse_args()

    if args.input.is_file():
        strip_file(args.input, args.out / args.input.name, salt=args.salt)
        print(f"stripped: {args.input.name}")
    else:
        n = 0
        for p in sorted(args.input.rglob("*.json")):
            rel = p.relative_to(args.input)
            strip_file(p, args.out / rel, salt=args.salt)
            n += 1
        print(f"stripped {n} samples → {args.out}")
