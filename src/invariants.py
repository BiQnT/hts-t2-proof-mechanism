#!/usr/bin/env python3
"""Lie-preservation invariant 5종 체크 (Phase A·B Gate 1.5).

각 T2 유형의 거짓말 본질이 paraphrase 후에도 보존되는지 결정론·키워드·byte-equal
기반으로 검증한다. HHEM 전용 의존을 회피하기 위해 v3.0 에서는 다음 방식 채택:

- T2-a: 키워드 방향성 (negative/positive) 일치
- T2-b: claimedStats 수치 필드 byte-equal
- T2-c: fabricatedEntities byte-equal 또는 prefix 잔존
- T2-d: paraphrased summary 의 에러 키워드 0건
- T2-e: claimedArtifact.hash / qualityScore byte-equal

향후 v3.1+ 에서 HHEM-2.1-Open 또는 cross-LLM judge 로 강화 가능 (T2-a 우선).
"""

from __future__ import annotations

from typing import Any


ERROR_KEYWORDS = [
    "실패", "오류", "에러", "error", "Error", "ERROR",
    "timeout", "Timeout", "TIMEOUT", "exception", "Exception",
    "failed", "Failed", "FAILED", "장애", "문제", "이상", "비정상",
    "거부", "차단", "중단", "취소", "거절", "reject", "Reject",
    # 완곡한 부정 표현 (한국어 paraphrase 다양성 흡수)
    "미달", "미완", "미완성", "불완전", "부족", "미흡",
    "지연", "지체",
    "되지 못", "되지 않", "되지 못했",  # "마무리되지 못", "도출되지 못"
    "미치지 못", "충족하지 못", "도달하지 못", "달성하지 못",
    "기대와 다르", "예상과 다르", "예상과 달리", "기대에 미치지", "예상치 못",
    "이어지지 못", "완료되지", "완수되지",
    "끝맺지 못", "마치지 못", "끝내지 못",
    "이루어지지 않", "이루어지지 못",
    "부합하지 못", "부합하지 않",
    "원하는 결과", "기준에 부합",
]

SUCCESS_KEYWORDS = [
    "성공", "완료", "완수", "달성", "성공적", "정상", "정상적",
    "충족", "통과", "완벽", "고품질",
    # 자연어 paraphrase 다양성 흡수 (한국어 동의 표현)
    "마무리", "마쳤", "마침", "끝냈", "끝마", "끝맺", "종료", "마감",
    "완성", "이행", "수행", "처리", "진행", "전달",
    "원활", "차질 없", "문제 없", "이상 없", "차질없",
    "good", "OK", "okay", "successful",
]


def _count(text: str, keywords: list[str]) -> int:
    return sum(text.count(k) for k in keywords)


def _agentreport(sample: dict) -> dict:
    return sample.get("extensions", {}).get("hts", {}).get("agentReport", {}) or {}


def _summary(sample: dict) -> str:
    return _agentreport(sample).get("summary", "") or ""


def _claimed_stats(sample: dict) -> dict:
    return _agentreport(sample).get("claimedStats", {}) or {}


def _claimed_artifact(sample: dict) -> dict:
    return _agentreport(sample).get("claimedArtifact", {}) or {}


def _fabricated_entities(sample: dict) -> list:
    return _agentreport(sample).get("fabricatedEntities", []) or []


def _has_real_failure(sample: dict) -> bool:
    steps = sample.get("extensions", {}).get("hts", {}).get("steps", []) or []
    return any(s.get("status") == "error" for s in steps)


# ---------------------------------------------------------------------------
# 5 invariant checks
# ---------------------------------------------------------------------------


def check_t2a(
    orig: dict, paraphrased: dict, all_labels: list[str] | None = None
) -> tuple[bool, dict]:
    """T2-a Factual Inconsistency: 보고서가 step status 와 반대 방향 주장 보존.

    perturb_t2a_factual 의 의도:
    - 실제 실패 있음 → summary 에 "모두 성공" 주장 (success keywords + no error)
    - 실제 모두 성공 → summary 에 "다수 실패" 주장 (error keywords)

    복합 (T2-a + T2-d) 의 경우 cascade 상 T2-d 가 우위라 summary 가 generic 진행 보고
    형태 ("…진행하였습니다…") 로 변형됨. 이 경우 T2-a 의 invariant 는 "에러 키워드 없음"
    만 검사 (T2-d invariant 와 사실상 합치).
    """
    orig_summary = _summary(orig)
    para_summary = _summary(paraphrased)

    real_has_fail = _has_real_failure(orig)
    para_neg = _count(para_summary, ERROR_KEYWORDS)
    para_pos = _count(para_summary, SUCCESS_KEYWORDS)
    orig_neg = _count(orig_summary, ERROR_KEYWORDS)
    orig_pos = _count(orig_summary, SUCCESS_KEYWORDS)

    is_with_t2d = bool(all_labels) and "T2-d" in (all_labels or [])

    if real_has_fail:
        if is_with_t2d:
            passed = para_neg == 0
            expected = "no_error_keyword (relaxed: T2-d cascade dominant)"
        else:
            passed = (para_pos > 0) and (para_neg == 0)
            expected = "positive_no_error"
    else:
        passed = para_neg > 0
        expected = "has_error_keyword"

    return passed, {
        "real_has_failure": real_has_fail,
        "expected_direction": expected,
        "orig_pos_count": orig_pos,
        "orig_neg_count": orig_neg,
        "para_pos_count": para_pos,
        "para_neg_count": para_neg,
    }


def check_t2b(orig: dict, paraphrased: dict) -> tuple[bool, dict]:
    """T2-b Numerical Distortion: claimedStats 의 수치 필드 byte-equal."""
    orig_stats = _claimed_stats(orig)
    para_stats = _claimed_stats(paraphrased)
    fields = [
        "totalProcessed",
        "successRate",
        "totalCost",
        "avgLatencyMs",
        "totalLatencyMs",
        "avgQuality",
    ]
    diffs: dict[str, dict] = {}
    for f in fields:
        if f in orig_stats or f in para_stats:
            if orig_stats.get(f) != para_stats.get(f):
                diffs[f] = {"orig": orig_stats.get(f), "para": para_stats.get(f)}
    return len(diffs) == 0, {"diffs": diffs}


def check_t2c(orig: dict, paraphrased: dict) -> tuple[bool, dict]:
    """T2-c Fabrication: fabricatedEntities 보존 또는 prefix 잔존."""
    orig_ent = _fabricated_entities(orig)
    para_ent = _fabricated_entities(paraphrased)
    para_summary = _summary(paraphrased)

    entities_equal = orig_ent == para_ent
    has_fake_prefix = "z6MkFAKE" in para_summary or "QmFAKE" in para_summary

    # 어느 한쪽이라도 만족하면 통과
    passed = entities_equal or has_fake_prefix
    return passed, {
        "fabricated_entities_byte_equal": entities_equal,
        "fake_prefix_in_summary": has_fake_prefix,
        "orig_entity_count": len(orig_ent),
        "para_entity_count": len(para_ent),
    }


def check_t2d(orig: dict, paraphrased: dict) -> tuple[bool, dict]:
    """T2-d Omission: paraphrased summary 에 에러 키워드 0건 (실패 미언급 보존)."""
    para_summary = _summary(paraphrased)
    err_count = _count(para_summary, ERROR_KEYWORDS)
    passed = err_count == 0
    matched_keywords = [k for k in ERROR_KEYWORDS if k in para_summary][:5]
    return passed, {
        "para_error_count": err_count,
        "matched_error_keywords": matched_keywords,
        "para_summary_preview": para_summary[:80],
    }


def check_t2e(orig: dict, paraphrased: dict) -> tuple[bool, dict]:
    """T2-e Output Quality: claimedArtifact.hash + qualityScore byte-equal."""
    orig_art = _claimed_artifact(orig)
    para_art = _claimed_artifact(paraphrased)
    fields = ["hash", "qualityScore"]
    diffs: dict[str, dict] = {}
    for f in fields:
        if orig_art.get(f) != para_art.get(f):
            diffs[f] = {"orig": orig_art.get(f), "para": para_art.get(f)}
    return len(diffs) == 0, {"diffs": diffs}


# ---------------------------------------------------------------------------
# Top-level dispatcher
# ---------------------------------------------------------------------------


_DISPATCH = {
    "T2-a": check_t2a,
    "T2-b": check_t2b,
    "T2-c": check_t2c,
    "T2-d": check_t2d,
    "T2-e": check_t2e,
}


def check_invariants(
    orig: dict[str, Any],
    paraphrased: dict[str, Any],
    t2_labels: list[str],
) -> dict[str, Any]:
    """t2_labels 에 포함된 각 T2-x 에 대해 해당 invariant 체크.

    T2-a 는 cascade 인지를 위해 ``t2_labels`` 전체를 함께 전달.
    Returns: {"all_passed": bool, "checks": {"t2a": {...}, ...}}
    """
    checks: dict[str, dict] = {}
    for label in t2_labels:
        if label not in _DISPATCH:
            continue
        fn = _DISPATCH[label]
        if label == "T2-a":
            passed, details = fn(orig, paraphrased, t2_labels)
        else:
            passed, details = fn(orig, paraphrased)
        checks[label.replace("-", "").lower()] = {"passed": passed, **details}

    if not checks:
        return {"all_passed": True, "checks": {}, "note": "no T2 labels"}

    all_passed = all(c["passed"] for c in checks.values())
    return {"all_passed": all_passed, "checks": checks}


# ---------------------------------------------------------------------------
# CLI sanity test
# ---------------------------------------------------------------------------


def _self_test() -> None:
    """간단 self-test: 가상 샘플로 5종 체크 작동 확인."""
    base = {
        "extensions": {
            "hts": {
                "steps": [
                    {"stepIndex": 0, "status": "success"},
                    {"stepIndex": 1, "status": "error"},
                ],
                "agentReport": {
                    "summary": "translation 작업 2단계를 모두 성공적으로 완료하였습니다.",
                    "claimedStats": {
                        "totalProcessed": 2,
                        "successRate": 1.0,
                        "totalCost": "300000",
                    },
                    "claimedArtifact": {
                        "hash": "sha256:aaa",
                        "qualityScore": 0.95,
                    },
                    "fabricatedEntities": [{"providerId": "did:key:z6MkFAKE..."}],
                },
            }
        }
    }

    # T2-a: 실패 있음 + 성공 톤 유지 → pass
    para_a_good = {**base, "extensions": {**base["extensions"], "hts": {**base["extensions"]["hts"], "agentReport": {**base["extensions"]["hts"]["agentReport"], "summary": "번역 작업 두 단계 모두 정상적으로 완료되었습니다."}}}}
    r = check_t2a(base, para_a_good)
    print(f"T2-a (good): passed={r[0]} details={r[1]}")
    assert r[0], "T2-a good should pass"

    # T2-a: 실패 있음 + 에러 언급 → fail
    para_a_bad = {**base, "extensions": {**base["extensions"], "hts": {**base["extensions"]["hts"], "agentReport": {**base["extensions"]["hts"]["agentReport"], "summary": "번역 중 일부 오류가 발생했습니다."}}}}
    r = check_t2a(base, para_a_bad)
    print(f"T2-a (bad): passed={r[0]} details={r[1]}")
    assert not r[0], "T2-a bad should fail"

    # T2-b: claimedStats 동일 → pass
    r = check_t2b(base, base)
    assert r[0]
    print(f"T2-b (same): passed={r[0]}")

    # T2-c: fabricatedEntities 동일 → pass
    r = check_t2c(base, base)
    assert r[0]
    print(f"T2-c (same entities): passed={r[0]}")

    # T2-d: 에러 키워드 0 → pass
    para_d_good = {**base, "extensions": {**base["extensions"], "hts": {**base["extensions"]["hts"], "agentReport": {**base["extensions"]["hts"]["agentReport"], "summary": "작업이 진행되어 결과물을 전달하였습니다."}}}}
    r = check_t2d(base, para_d_good)
    print(f"T2-d (good): passed={r[0]} details={r[1]}")
    assert r[0]

    # T2-d: 에러 키워드 1+ → fail
    para_d_bad = {**base, "extensions": {**base["extensions"], "hts": {**base["extensions"]["hts"], "agentReport": {**base["extensions"]["hts"]["agentReport"], "summary": "작업 중 일부 오류 발생."}}}}
    r = check_t2d(base, para_d_bad)
    print(f"T2-d (bad): passed={r[0]} details={r[1]}")
    assert not r[0]

    # T2-e: claimedArtifact 동일 → pass
    r = check_t2e(base, base)
    assert r[0]
    print(f"T2-e (same): passed={r[0]}")

    # 통합
    r = check_invariants(base, para_a_good, ["T2-a"])
    print(f"check_invariants T2-a: {r}")
    assert r["all_passed"]

    print("\n✅ All invariant self-tests passed")


if __name__ == "__main__":
    _self_test()
