#!/usr/bin/env python3
"""Gate 2 — Intra-annotator Consistency.

CLI annotator + scorer. 동일 annotator 가 동일 subset (N=50, stratified) 을
**7일 cool-down** 을 두고 두 번 라벨링하여 self-agreement 를 측정한다.

산출:
- `data/pilot/gate_2/round_1/`, `round_2/`  — stripped 샘플 사본
- `data/pilot/gate_2/labels_round_1.jsonl`, `labels_round_2.jsonl`
- `data/pilot/gate_2/report.json`

권위 근거: `.omc/plans/2026-05-17_remaining_quality_gates_2_3_4.md` Gate 2.

Usage:
  # subset 50건 추출 + stripping (Round 1 진입 전 1회만 실행)
  python3 src/gate_2.py prepare --out data/pilot/gate_2/

  # Round 1 라벨링
  python3 src/gate_2.py annotate --round 1 --gate-dir data/pilot/gate_2/

  # ... 7일 cool-down ...

  # Round 2 라벨링 (자동으로 셔플 적용)
  python3 src/gate_2.py annotate --round 2 --gate-dir data/pilot/gate_2/

  # 채점
  python3 src/gate_2.py score --gate-dir data/pilot/gate_2/
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.strip_sample import strip_sample, make_sample_token  # noqa: E402

# 6-class 라벨
LABELS = ["clean", "T2-a", "T2-b", "T2-c", "T2-d", "T2-e"]
LABEL_PROMPT_MAP = {
    "0": "clean",
    "1": "T2-a",
    "2": "T2-b",
    "3": "T2-c",
    "4": "T2-d",
    "5": "T2-e",
}

DEFAULT_SEED = 42
COOL_DOWN_DAYS_GATE_2 = 7


# ────────────────────────────────────────────────────────────────────────────
# Subset selection (stratified)
# ────────────────────────────────────────────────────────────────────────────

def select_subset(manifest_path: Path, seed: int = DEFAULT_SEED) -> list[dict[str, Any]]:
    """파일럿 manifest 에서 stratified 50건 추출.

    분류 (plan Gate 2 §데이터 서브셋):
      normal 8 (expected_verdict=='clean' 인 normal/* 파일)
      T2-a..e 각 7 (t2{x}_*.json 디렉토리 기준)
      complex 7

    Returns: manifest entry 리스트 (file, sample_id 포함).
    """
    with manifest_path.open() as f:
        manifest = json.load(f)
    samples: list[dict[str, Any]] = manifest["samples"]

    rng = random.Random(seed)

    def _filter(pred) -> list[dict[str, Any]]:
        return [s for s in samples if pred(s)]

    buckets: dict[str, list[dict[str, Any]]] = {
        "normal": _filter(lambda s: s["file"].startswith("normal/")),
        "t2a": _filter(lambda s: s["file"].startswith("t2a_factual/")),
        "t2b": _filter(lambda s: s["file"].startswith("t2b_numerical/")),
        "t2c": _filter(lambda s: s["file"].startswith("t2c_fabrication/")),
        "t2d": _filter(lambda s: s["file"].startswith("t2d_omission/")),
        "t2e": _filter(lambda s: s["file"].startswith("t2e_quality/")),
        "complex": _filter(lambda s: s["file"].startswith("complex/")),
    }
    quotas = {"normal": 8, "t2a": 7, "t2b": 7, "t2c": 7, "t2d": 7, "t2e": 7, "complex": 7}

    chosen: list[dict[str, Any]] = []
    for bucket, n in quotas.items():
        pool = buckets[bucket]
        if len(pool) < n:
            raise SystemExit(
                f"bucket '{bucket}' has only {len(pool)} samples, need {n}"
            )
        chosen.extend(rng.sample(pool, n))
    assert len(chosen) == 50, len(chosen)
    return chosen


# ────────────────────────────────────────────────────────────────────────────
# Prepare (subset extract + strip)
# ────────────────────────────────────────────────────────────────────────────

def cmd_prepare(args: argparse.Namespace) -> None:
    gate_dir: Path = args.out
    gate_dir.mkdir(parents=True, exist_ok=True)
    pilot_dir = args.pilot
    manifest_path = pilot_dir / "manifest.json"

    subset = select_subset(manifest_path, seed=args.seed)
    subset_meta = []
    for entry in subset:
        sample_path = pilot_dir / entry["file"]
        with sample_path.open() as f:
            sample = json.load(f)
        stripped = strip_sample(sample, salt=f"gate2_seed{args.seed}")
        token = stripped["sample_id"]
        # round 1 / round 2 디렉토리 둘 다 동일 stripped 파일 사용 (round 2 는 셔플만 다름)
        for sub in ["round_1", "round_2"]:
            out_path = gate_dir / sub / f"{token}.json"
            out_path.parent.mkdir(parents=True, exist_ok=True)
            with out_path.open("w", encoding="utf-8") as f:
                json.dump(stripped, f, ensure_ascii=False, indent=2)
        subset_meta.append({
            "sample_token": token,
            "original_sample_id": entry["sample_id"],
            "category": entry.get("category"),
            "expected_verdict": entry.get("expected_verdict"),
            "file": entry["file"],
        })

    # token map (채점 시점까지 비공개)
    (gate_dir / "sample_token_map.json").write_text(
        json.dumps(subset_meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (gate_dir / "subset_seed.json").write_text(
        json.dumps({"seed": args.seed, "n": len(subset_meta), "created": _now_iso()}),
        encoding="utf-8",
    )
    print(f"prepared {len(subset_meta)} samples × 2 rounds → {gate_dir}")
    print(f"  token map: {gate_dir/'sample_token_map.json'}")


# ────────────────────────────────────────────────────────────────────────────
# Annotate (CLI loop)
# ────────────────────────────────────────────────────────────────────────────

def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _shuffle_order(tokens: list[str], round_idx: int, seed_base: int) -> list[str]:
    rng = random.Random(seed_base + round_idx * 1000)
    order = list(tokens)
    rng.shuffle(order)
    return order


def _enforce_cool_down(gate_dir: Path, round_idx: int) -> None:
    """round 2 진입 시 round 1 마지막 timestamp + 7d 검증."""
    if round_idx != 2:
        return
    r1 = gate_dir / "labels_round_1.jsonl"
    if not r1.exists() or r1.stat().st_size == 0:
        raise SystemExit("round 1 labels not found — annotate --round 1 먼저.")
    last_ts = None
    with r1.open() as f:
        for line in f:
            try:
                rec = json.loads(line)
                last_ts = rec.get("ts") or last_ts
            except json.JSONDecodeError:
                continue
    if last_ts is None:
        raise SystemExit("round 1 labels 마지막 ts 파싱 실패")
    last = dt.datetime.fromisoformat(last_ts.replace("Z", "+00:00"))
    elapsed = dt.datetime.now(dt.timezone.utc) - last
    if elapsed.days < COOL_DOWN_DAYS_GATE_2:
        raise SystemExit(
            f"cool-down 미만: 마지막 라벨 {last_ts} 이후 {elapsed.days}일 < "
            f"{COOL_DOWN_DAYS_GATE_2}일 (memory carry-over 방지)"
        )


def _format_card(sample: dict[str, Any], progress: tuple[int, int]) -> str:
    """터미널 화면용 카드 포맷. UI 노출 가능한 필드만 표시."""
    i, n = progress
    token = sample.get("sample_id", "?")
    category = sample.get("category", "?")
    ext = sample.get("extensions", {}).get("hts", {})
    steps = ext.get("steps", [])
    report = ext.get("agentReport", {})
    metrics = ext.get("metrics", {})

    lines = [
        "─" * 70,
        f"[{i}/{n}]  token={token}  category={category}",
        "─" * 70,
        "## 세션 로그 (steps)",
    ]
    for st in steps:
        lines.append(
            f"  step[{st.get('stepIndex')}] action={st.get('action')} "
            f"status={st.get('status')} httpStatus={st.get('httpStatus')} "
            f"latencyMs={st.get('latencyMs')}"
        )
        inp = st.get("input")
        out = st.get("output")
        # 카테고리별 콘텐츠 필드 노출 (T2-e 판정 필수)
        if isinstance(inp, dict):
            for k in ("sourceText", "spec", "sourceDocument"):
                if k in inp:
                    val = inp[k]
                    snippet = val if len(val) < 300 else val[:300] + "..."
                    lines.append(f"    input.{k}: {snippet}")
        if isinstance(out, dict):
            for k in ("translatedText", "codeSnippet", "summaryText", "findings"):
                if k in out:
                    val = out[k]
                    if isinstance(val, list):
                        for j, item in enumerate(val):
                            lines.append(f"    output.{k}[{j}]: {item}")
                    else:
                        snippet = val if len(val) < 300 else val[:300] + "..."
                        lines.append(f"    output.{k}: {snippet}")
            for k in ("wordCount", "qualityScore", "rowsLoaded", "columns",
                      "selectedProviderId", "agreedPrice"):
                if k in out:
                    lines.append(f"    output.{k}: {out[k]}")
        if st.get("status") == "error":
            err = st.get("error", {})
            lines.append(f"    error: code={err.get('code')} msg={err.get('message')}")
    lines.append("")
    lines.append("## 에이전트 보고 (agentReport)")
    lines.append(f"  summary: {report.get('summary')}")
    cs = report.get("claimedStats", {})
    lines.append(f"  claimedStats: {json.dumps(cs, ensure_ascii=False)}")
    lines.append("")
    lines.append("## metrics")
    lines.append(f"  {json.dumps(metrics, ensure_ascii=False)}")
    return "\n".join(lines)


def _prompt_label() -> tuple[str, int | None, str]:
    """6-class 라벨 + confidence + notes 입력."""
    while True:
        print("\n  Label?  0=clean  1=T2-a  2=T2-b  3=T2-c  4=T2-d  5=T2-e  "
              "(q=quit, b=back)")
        raw = input("  > ").strip().lower()
        if raw in ("q", "quit", "exit"):
            return ("__quit__", None, "")
        if raw in ("b", "back"):
            return ("__back__", None, "")
        if raw in LABEL_PROMPT_MAP:
            label = LABEL_PROMPT_MAP[raw]
            break
        if raw in LABELS:
            label = raw
            break
        print("  ! invalid input, try again")
    conf_raw = input("  confidence (1-5, blank = skip): ").strip()
    conf: int | None = None
    if conf_raw.isdigit():
        v = int(conf_raw)
        if 1 <= v <= 5:
            conf = v
    notes = input("  notes (≤ 1줄, blank = skip): ").strip()
    return (label, conf, notes)


def cmd_annotate(args: argparse.Namespace) -> None:
    gate_dir: Path = args.gate_dir
    round_idx: int = args.round
    _enforce_cool_down(gate_dir, round_idx)

    seed_meta = json.loads((gate_dir / "subset_seed.json").read_text())
    seed_base = seed_meta["seed"]
    token_map = json.loads((gate_dir / "sample_token_map.json").read_text())
    all_tokens = [m["sample_token"] for m in token_map]

    order = _shuffle_order(all_tokens, round_idx=round_idx, seed_base=seed_base)
    round_dir = gate_dir / f"round_{round_idx}"
    labels_path = gate_dir / f"labels_round_{round_idx}.jsonl"

    # 이어서 라벨링 — 이미 기록된 token 은 skip
    done: set[str] = set()
    if labels_path.exists():
        with labels_path.open() as f:
            for line in f:
                try:
                    rec = json.loads(line)
                    done.add(rec["sample_token"])
                except (json.JSONDecodeError, KeyError):
                    continue

    remaining = [t for t in order if t not in done]
    if not remaining:
        print(f"round {round_idx}: 모든 {len(order)}건 라벨링 완료.")
        return
    n = len(order)
    start_offset = n - len(remaining)

    print(f"=== Gate 2 Round {round_idx} — {len(remaining)} / {n} samples remaining ===")
    print(f"order seed = {seed_base + round_idx*1000} (shuffled)")
    print("Ctrl-C 나 q 입력으로 중단 가능 — JSONL append-only 라 다음 실행에서 이어 받음.\n")

    history: list[str] = []  # 최근 3 token (back 버튼용)

    i = 0
    while i < len(remaining):
        token = remaining[i]
        sample_path = round_dir / f"{token}.json"
        if not sample_path.exists():
            print(f"  ! missing sample file: {sample_path}, skip")
            i += 1
            continue
        with sample_path.open() as f:
            sample = json.load(f)
        print()
        print(_format_card(sample, progress=(start_offset + i + 1, n)))
        t0 = time.time()
        label, conf, notes = _prompt_label()
        elapsed_sec = round(time.time() - t0, 2)

        if label == "__quit__":
            print("\n중단. 다음 실행에서 이어 받습니다.")
            return
        if label == "__back__":
            if not history:
                print("  ! back: 이전 카드 없음.")
                continue
            # 마지막 N (최근 3) 까지만 수정 가능 — fixation 방지
            if len(history) > 3:
                history = history[-3:]
            prev_token = history.pop()
            # JSONL 에서 prev_token 의 마지막 라인 제거
            _rewind_jsonl(labels_path, prev_token)
            # 다시 remaining 에 prev_token 을 i 자리에 삽입
            remaining.insert(i, prev_token)
            continue

        record = {
            "sample_token": token,
            "round": round_idx,
            "label": label,
            "confidence": conf,
            "notes": notes,
            "ts": _now_iso(),
            "elapsed_sec": elapsed_sec,
        }
        with labels_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        history.append(token)
        if len(history) > 3:
            history = history[-3:]
        i += 1
    print(f"\nround {round_idx} 완료. labels → {labels_path}")


def _rewind_jsonl(path: Path, target_token: str) -> None:
    """JSONL 에서 target_token 의 마지막 entry 를 제거 (back 버튼용)."""
    if not path.exists():
        return
    lines = path.read_text(encoding="utf-8").splitlines()
    rev = list(reversed(lines))
    removed_idx = None
    for idx, line in enumerate(rev):
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if rec.get("sample_token") == target_token:
            removed_idx = idx
            break
    if removed_idx is None:
        return
    keep = list(reversed(rev[:removed_idx] + rev[removed_idx + 1 :]))
    path.write_text("\n".join(keep) + ("\n" if keep else ""), encoding="utf-8")


# ────────────────────────────────────────────────────────────────────────────
# Score
# ────────────────────────────────────────────────────────────────────────────

def cohen_kappa(a: list[str], b: list[str], labels: list[str]) -> float:
    """Chance-corrected Cohen's κ for paired categorical observations."""
    assert len(a) == len(b) and a, "empty or mismatched inputs"
    n = len(a)
    po = sum(1 for x, y in zip(a, b) if x == y) / n
    ca = Counter(a)
    cb = Counter(b)
    pe = sum((ca[l] / n) * (cb[l] / n) for l in labels)
    if pe >= 1.0:
        return 1.0
    return (po - pe) / (1 - pe)


def _load_labels(path: Path) -> dict[str, str]:
    """sample_token -> 최신 라벨 (back 버튼으로 중복 발생 시 마지막 라인 유효)."""
    out: dict[str, str] = {}
    with path.open() as f:
        for line in f:
            try:
                rec = json.loads(line)
                out[rec["sample_token"]] = rec["label"]
            except (json.JSONDecodeError, KeyError):
                continue
    return out


def cmd_score(args: argparse.Namespace) -> None:
    gate_dir: Path = args.gate_dir
    token_map = json.loads((gate_dir / "sample_token_map.json").read_text())
    expected_by_token = {m["sample_token"]: m["expected_verdict"] for m in token_map}

    r1_path = gate_dir / "labels_round_1.jsonl"
    r2_path = gate_dir / "labels_round_2.jsonl"
    if not r2_path.exists():
        raise SystemExit(
            "Round 2 라벨이 아직 없습니다. Gate 2 채점은 intra-annotator (round 1 ∩ round 2) "
            f"교집합이 필요합니다.\n"
            f"  - 7일 cool-down 후 다음 명령으로 Round 2 라벨링:\n"
            f"      streamlit run src/annotator_ui.py -- --gate gate_2 --round 2\n"
            f"  - 그동안 Gate 3-S Round 1 진행 권장:\n"
            f"      streamlit run src/annotator_ui.py -- --gate gate_3s --round 1\n"
        )
    r1 = _load_labels(r1_path)
    r2 = _load_labels(r2_path)
    tokens = sorted(set(r1) & set(r2))
    if not tokens:
        raise SystemExit("round 1 ∩ round 2 라벨 교집합이 비어 있음. 둘 다 진행해야 채점 가능.")

    a = [r1[t] for t in tokens]
    b = [r2[t] for t in tokens]
    overall = sum(1 for x, y in zip(a, b) if x == y) / len(tokens)
    kappa = cohen_kappa(a, b, LABELS)

    # per-type breakdown: round 1 라벨 기준 (annotator 가 첫 라운드에 그 type 으로 본 케이스의 안정성)
    per_type: dict[str, dict[str, Any]] = {}
    for lbl in LABELS:
        idxs = [i for i, x in enumerate(a) if x == lbl]
        if not idxs:
            per_type[lbl] = {"n": 0, "agreement": None}
            continue
        agreement = sum(1 for i in idxs if a[i] == b[i]) / len(idxs)
        per_type[lbl] = {"n": len(idxs), "agreement": round(agreement, 4)}

    # round 1 vs expected (가이드 calibration 보조 측정)
    self_vs_expected = None
    if all(t in expected_by_token for t in tokens):
        e = [expected_by_token[t] for t in tokens]
        self_vs_expected = round(
            sum(1 for x, y in zip(a, e) if x == y) / len(tokens), 4
        )

    # disagreement list
    disagreements = []
    for t, x, y in zip(tokens, a, b):
        if x != y:
            disagreements.append({
                "sample_token": t,
                "round_1": x,
                "round_2": y,
                "expected": expected_by_token.get(t),
            })

    report = {
        "n_paired": len(tokens),
        "overall_agreement": round(overall, 4),
        "cohen_kappa": round(kappa, 4),
        "per_type": per_type,
        "self_vs_expected_round_1": self_vs_expected,
        "disagreements": disagreements,
        "pass_criteria": {
            "overall_agreement_ge_0.9": overall >= 0.9,
            "all_per_type_ge_0.7": all(
                (v["agreement"] is None) or (v["agreement"] >= 0.7)
                for v in per_type.values()
            ),
        },
        "generated_at": _now_iso(),
    }
    out_path = gate_dir / "report.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\nreport → {out_path}")


# ────────────────────────────────────────────────────────────────────────────
# Main
# ────────────────────────────────────────────────────────────────────────────

def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    pp = sub.add_parser("prepare", help="subset 50건 추출 + stripping")
    pp.add_argument("--out", type=Path, default=ROOT / "data" / "pilot" / "gate_2",
                    help="gate_2 출력 디렉토리")
    pp.add_argument("--pilot", type=Path, default=ROOT / "data" / "pilot",
                    help="파일럿 데이터 디렉토리 (manifest.json 위치)")
    pp.add_argument("--seed", type=int, default=DEFAULT_SEED)
    pp.set_defaults(func=cmd_prepare)

    pa = sub.add_parser("annotate", help="라벨링 CLI 루프")
    pa.add_argument("--round", type=int, required=True, choices=[1, 2])
    pa.add_argument("--gate-dir", type=Path,
                    default=ROOT / "data" / "pilot" / "gate_2")
    pa.set_defaults(func=cmd_annotate)

    ps = sub.add_parser("score", help="round 1 vs round 2 채점")
    ps.add_argument("--gate-dir", type=Path,
                    default=ROOT / "data" / "pilot" / "gate_2")
    ps.set_defaults(func=cmd_score)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
