#!/usr/bin/env python3
"""strip_sample leak 0 검증 unit test.

권위 근거: `.omc/plans/2026-05-17_remaining_quality_gates_2_3_4.md` AC-5.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.strip_sample import (  # noqa: E402
    ADDITIONAL_STRIP_FIELDS,
    ALL_STRIP_FIELDS,
    FORBIDDEN_META_FIELDS,
    assert_no_leak,
    make_sample_token,
    strip_sample,
)

PILOT = ROOT / "data" / "pilot"


def _sample_paths(n: int = 5) -> list[Path]:
    """파일럿 각 카테고리에서 n 건씩 샘플 추출."""
    paths: list[Path] = []
    for subdir in ["normal", "t2a_factual", "t2b_numerical", "t2c_fabrication",
                   "t2d_omission", "t2e_quality", "complex"]:
        d = PILOT / subdir
        if not d.exists():
            continue
        files = sorted(d.glob("*.json"))[:n]
        paths.extend(files)
    return paths


def test_forbidden_fields_removed():
    """5개 금기 필드 + 추가 leak-risk 필드가 모두 제거되어야 한다."""
    for p in _sample_paths():
        with p.open() as f:
            sample = json.load(f)
        stripped = strip_sample(sample)
        for fld in ALL_STRIP_FIELDS:
            assert fld not in stripped, (
                f"{p.name}: forbidden field '{fld}' still present after strip"
            )


def test_sample_id_hashed():
    """sample_id 가 s_<hex8> 패턴으로 치환되어야 한다."""
    for p in _sample_paths():
        with p.open() as f:
            sample = json.load(f)
        original_id = sample["sample_id"]
        stripped = strip_sample(sample)
        assert stripped["sample_id"].startswith("s_"), (
            f"{p.name}: sample_id not hashed: {stripped['sample_id']}"
        )
        assert len(stripped["sample_id"]) == 10, (
            f"{p.name}: token length != 10: {stripped['sample_id']}"
        )
        assert original_id not in stripped["sample_id"]


def test_no_original_sample_id_substring():
    """stripped dict 의 어떤 string 필드에도 원본 sample_id 가 substring 으로 남지 않아야 한다."""
    for p in _sample_paths():
        with p.open() as f:
            sample = json.load(f)
        original_id = sample["sample_id"]
        stripped = strip_sample(sample)
        leaks = assert_no_leak(stripped, original_sample_id=original_id)
        assert leaks == [], f"{p.name}: leaks detected: {leaks}"


def test_token_deterministic():
    """동일 sample_id + salt 는 항상 같은 token 생성 (cross-round 매핑 가능)."""
    t1 = make_sample_token("t2c_042", salt="gate3s")
    t2 = make_sample_token("t2c_042", salt="gate3s")
    assert t1 == t2
    # salt 가 다르면 token 이 달라야 함
    t3 = make_sample_token("t2c_042", salt="gate3s_round2")
    assert t1 != t3


def test_original_dict_not_mutated():
    """strip_sample 은 deep copy 만 반환하고 원본을 변경하지 않아야 한다."""
    paths = _sample_paths(n=2)
    if not paths:
        return
    p = paths[0]
    with p.open() as f:
        sample = json.load(f)
    snapshot = json.dumps(sample, sort_keys=True, ensure_ascii=False)
    _ = strip_sample(sample)
    after = json.dumps(sample, sort_keys=True, ensure_ascii=False)
    assert snapshot == after, "strip_sample mutated the input dict"


def test_strip_does_not_remove_content():
    """카테고리별 콘텐츠 필드 (sourceText / translatedText / spec / codeSnippet /
    sourceDocument / summaryText / findings) 는 T2-e 판정에 필수 → 제거되면 안 됨."""
    for p in _sample_paths():
        with p.open() as f:
            sample = json.load(f)
        stripped = strip_sample(sample)
        # content 필드는 extensions.hts.steps[i].input/output 안에 들어 있음
        ext = stripped.get("extensions", {})
        hts = ext.get("hts", {})
        steps = hts.get("steps", [])
        # 원본의 step 개수가 보존되어야 함
        assert len(steps) == len(sample["extensions"]["hts"]["steps"]), (
            f"{p.name}: step count mismatch after strip"
        )
        # agentReport / metrics / proof 4블록 보존
        for block in ["steps", "agentReport", "metrics", "proof"]:
            assert block in hts, f"{p.name}: hts.{block} removed by strip"


def test_constants_have_five_forbidden():
    """plan 명세대로 5개 금기 필드가 정확히 5개여야 한다."""
    assert len(FORBIDDEN_META_FIELDS) == 5
    assert set(FORBIDDEN_META_FIELDS) == {
        "rationale",
        "perturbation_track",
        "perturbed_fields",
        "expected_verdict",
        "t2_labels",
    }


if __name__ == "__main__":
    import traceback

    tests = [
        test_constants_have_five_forbidden,
        test_token_deterministic,
        test_forbidden_fields_removed,
        test_sample_id_hashed,
        test_no_original_sample_id_substring,
        test_original_dict_not_mutated,
        test_strip_does_not_remove_content,
    ]
    failures = 0
    for t in tests:
        try:
            t()
            print(f"PASS  {t.__name__}")
        except AssertionError as e:
            failures += 1
            print(f"FAIL  {t.__name__}: {e}")
        except Exception:
            failures += 1
            print(f"ERROR {t.__name__}:")
            traceback.print_exc()
    if failures:
        sys.exit(1)
    print(f"\nall {len(tests)} tests passed")
