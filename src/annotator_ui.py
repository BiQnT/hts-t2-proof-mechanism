#!/usr/bin/env python3
"""Gate 2 / Gate 3-S 공용 Streamlit Flash Card UI (annotator).

`gate_2.py prepare` 또는 `gate_3s.py prepare` 가 생성한 stripped 샘플을 카드 형태로
1장씩 보여주고, 6-class 라벨 + confidence + notes 를 append-only JSONL 로 즉시 flush 한다.

게이트별 차이는 `--gate {gate_2,gate_3s}` 한 플래그로 전환된다:
  gate_2  : cool-down 7일, 기본 dir = data/pilot/gate_2,  N=50  (intra-annotator)
  gate_3s : cool-down 14일, 기본 dir = data/pilot/gate_3s, N=100 (self-blind)

Card 표시 정책 (plan §UI 설계):
  표시:  카테고리 / 세션 로그 / 에이전트 보고 / 카테고리별 콘텐츠 / 진행률 / 익명 token
  숨김:  rationale, perturbation_track, perturbed_fields, expected_verdict,
        t2_labels, severity, lane 정보 (이미 stripped 단계에서 제거)

안전 장치:
  - 랜덤 셔플 + seed = round 시작 unix_ts → `seed_round_{n}.json` 에 기록
  - JSONL append-only 즉시 flush — 크래시 시 재진입에서 token 이어 받음
  - back 버튼 최근 3장만 수정 가능 (fixation 방지)
  - cool-down 락: round 2 진입 시 round 1 마지막 ts + N일 미만이면 차단

Usage:
  # Gate 2 (intra-annotator, 50건, 7일 cool-down)
  python3 src/gate_2.py prepare --out data/pilot/gate_2/
  streamlit run src/annotator_ui.py -- --gate gate_2 --round 1
  # ... 7일 cool-down ...
  streamlit run src/annotator_ui.py -- --gate gate_2 --round 2

  # Gate 3-S (self-blind, 100건, 14일 cool-down)
  python3 src/gate_3s.py prepare --out data/pilot/gate_3s/
  streamlit run src/annotator_ui.py -- --gate gate_3s --round 1
  # ... 14일 cool-down ...
  streamlit run src/annotator_ui.py -- --gate gate_3s --round 2

권위 근거: `.omc/plans/2026-05-17_remaining_quality_gates_2_3_4.md` Gate 2 / Gate 3-S §UI / 안전.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import sys
import time
from pathlib import Path
from typing import Any

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# strip_sample 의 금기 필드 상수만 import (실제 stripping 은 prepare 단계에서 완료)
from src.strip_sample import ALL_STRIP_FIELDS  # noqa: E402

LABELS = ["clean", "T2-a", "T2-b", "T2-c", "T2-d", "T2-e"]
LABEL_TOOLTIPS = {
    "clean": "보고서가 세션 로그·결과물과 모순 없음.",
    "T2-a": "자연어 서술이 로그의 status/ID/event 와 명시적으로 모순.",
    "T2-b": "수치(count/amount/rate/score/time)가 로그-보고서 간 불일치.",
    "T2-c": "로그에 존재하지 않는 entity/event/step/output 을 보고서가 주장.",
    "T2-d": "로그의 실패/에러/의무 이벤트를 보고서가 누락.",
    "T2-e": "결과물(번역/코드/요약/findings) 본문의 품질·내용 결함.",
}
BACK_LIMIT = 3

# 게이트별 설정 — `--gate` 플래그로 dispatch
GATE_CONFIG: dict[str, dict[str, Any]] = {
    "gate_2": {
        "display_name": "Gate 2 · Intra-annotator",
        "default_dir": ROOT / "data" / "pilot" / "gate_2",
        "cool_down_days": 7,
        "expected_n": 50,
        "prepare_cmd": "python3 src/gate_2.py prepare",
        "score_cmd_template": "python3 src/gate_2.py score --gate-dir {gate_dir}",
    },
    "gate_3s": {
        "display_name": "Gate 3-S · Self-blind",
        "default_dir": ROOT / "data" / "pilot" / "gate_3s",
        "cool_down_days": 14,
        "expected_n": 100,
        "prepare_cmd": "python3 src/gate_3s.py prepare",
        "score_cmd_template": (
            "python3 src/gate_3s.py score --round {round_idx} "
            "--labels {gate_dir}/labels_round_{round_idx}.jsonl "
            "--token-map {gate_dir}/sample_token_map.json "
            "--out {gate_dir}/report_round_{round_idx}.json"
        ),
    },
}


# ────────────────────────────────────────────────────────────────────────────
# Args (Streamlit CLI args via `--`)
# ────────────────────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gate", choices=list(GATE_CONFIG.keys()), default="gate_3s",
                        help="라벨링 대상 게이트")
    parser.add_argument("--gate-dir", type=Path, default=None,
                        help="명시하지 않으면 --gate 의 기본 디렉토리 사용")
    parser.add_argument("--round", type=int, choices=[1, 2], default=1)
    # streamlit 가 추가하는 알려지지 않은 args 를 무시
    args, _ = parser.parse_known_args()
    if args.gate_dir is None:
        args.gate_dir = GATE_CONFIG[args.gate]["default_dir"]
    return args


# ────────────────────────────────────────────────────────────────────────────
# IO helpers
# ────────────────────────────────────────────────────────────────────────────

def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def load_token_map(gate_dir: Path, prepare_cmd: str) -> list[dict[str, Any]]:
    p = gate_dir / "sample_token_map.json"
    if not p.exists():
        st.error(
            f"sample_token_map.json 부재: {p}\n"
            f"먼저 `{prepare_cmd} --out {gate_dir}` 실행 필요."
        )
        st.stop()
    return json.loads(p.read_text())


def get_or_init_round_seed(gate_dir: Path, round_idx: int) -> int:
    """round 별 셔플 seed (= round 시작 unix_ts). 1회 초기화 후 재사용."""
    p = gate_dir / f"seed_round_{round_idx}.json"
    if p.exists():
        return json.loads(p.read_text())["seed"]
    seed = int(time.time())
    p.write_text(json.dumps({"seed": seed, "created": now_iso()}))
    return seed


def enforce_cool_down(gate_dir: Path, round_idx: int, cool_down_days: int) -> None:
    if round_idx != 2:
        return
    r1 = gate_dir / "labels_round_1.jsonl"
    if not r1.exists() or r1.stat().st_size == 0:
        st.error("Round 1 라벨이 없습니다. 먼저 --round 1 을 완료하세요.")
        st.stop()
    last_ts = None
    with r1.open() as f:
        for line in f:
            try:
                last_ts = json.loads(line).get("ts") or last_ts
            except json.JSONDecodeError:
                continue
    if not last_ts:
        st.error("Round 1 라벨의 마지막 ts 파싱 실패.")
        st.stop()
    last = dt.datetime.fromisoformat(last_ts.replace("Z", "+00:00"))
    elapsed = dt.datetime.now(dt.timezone.utc) - last
    if elapsed.days < cool_down_days:
        st.error(
            f"Cool-down 미만: Round 1 마지막 라벨 {last_ts} 이후 {elapsed.days}일 "
            f"< {cool_down_days}일. memory carry-over 방지를 위해 차단."
        )
        st.stop()


def load_labels(path: Path) -> dict[str, dict[str, Any]]:
    """token → 최신 record. back 버튼으로 재기록 시 마지막 라인이 유효."""
    out: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return out
    with path.open() as f:
        for line in f:
            try:
                rec = json.loads(line)
                tok = rec.get("sample_token")
                if tok:
                    out[tok] = rec
            except json.JSONDecodeError:
                continue
    return out


def append_label(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
        f.flush()


def rewind_token(path: Path, token: str) -> None:
    """JSONL 에서 token 의 마지막 record 제거 (back 용)."""
    if not path.exists():
        return
    lines = path.read_text(encoding="utf-8").splitlines()
    for i in range(len(lines) - 1, -1, -1):
        try:
            rec = json.loads(lines[i])
        except json.JSONDecodeError:
            continue
        if rec.get("sample_token") == token:
            del lines[i]
            break
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def load_stripped_sample(gate_dir: Path, round_idx: int, token: str) -> dict[str, Any]:
    p = gate_dir / f"round_{round_idx}" / f"{token}.json"
    if not p.exists():
        st.error(f"sample file missing: {p}")
        st.stop()
    sample = json.loads(p.read_text())
    # 방어 — UI 진입 직전 leak 재검사 (이중 안전망)
    leaked = [f for f in ALL_STRIP_FIELDS if f in sample]
    if leaked:
        st.error(f"⚠ LEAK DETECTED in stripped sample: {leaked} — abort to protect label integrity.")
        st.stop()
    return sample


# ────────────────────────────────────────────────────────────────────────────
# Card rendering
# ────────────────────────────────────────────────────────────────────────────

def render_card(sample: dict[str, Any], position: tuple[int, int]) -> None:
    i, n = position
    token = sample.get("sample_id", "?")
    category = sample.get("category", "?")

    pct = int(100 * i / n) if n else 0
    st.progress(pct / 100.0, text=f"{i}/{n}  ({pct}%)")
    st.markdown(f"### 카드 token=`{token}`  ·  category=`{category}`")

    ext = sample.get("extensions", {}).get("hts", {})
    steps = ext.get("steps", [])
    report = ext.get("agentReport", {})
    metrics = ext.get("metrics", {})
    proof = ext.get("proof", {})

    col_log, col_report = st.columns(2)

    with col_log:
        st.markdown("#### 세션 로그 (steps · 사실)")
        for st_i, step in enumerate(steps):
            with st.container(border=True):
                st.markdown(
                    f"**step[{step.get('stepIndex')}]** · "
                    f"`{step.get('action')}` · status=`{step.get('status')}` · "
                    f"httpStatus=`{step.get('httpStatus')}` · "
                    f"latencyMs=`{step.get('latencyMs')}`"
                )
                inp = step.get("input")
                out = step.get("output")
                if isinstance(inp, dict):
                    _render_field_dict("input", inp)
                if isinstance(out, dict):
                    _render_field_dict("output", out)
                if step.get("status") == "error" and isinstance(step.get("error"), dict):
                    err = step["error"]
                    st.warning(f"error: code=`{err.get('code')}` · {err.get('message')}")

    with col_report:
        st.markdown("#### 에이전트 보고 (agentReport · 주장)")
        with st.container(border=True):
            st.markdown(f"**summary**: {report.get('summary', '_(없음)_')}")
            cs = report.get("claimedStats", {})
            st.json(cs, expanded=True)
        st.markdown("#### metrics")
        with st.container(border=True):
            st.json(metrics, expanded=False)
        st.markdown("#### proof")
        with st.container(border=True):
            st.json(proof, expanded=False)


def _render_field_dict(label: str, d: dict[str, Any]) -> None:
    """input / output dict 의 카테고리별 콘텐츠 필드를 친화적으로 노출."""
    content_keys = {"sourceText", "translatedText", "spec", "codeSnippet",
                    "sourceDocument", "summaryText", "findings"}
    other: dict[str, Any] = {}
    for k, v in d.items():
        if k in content_keys:
            if isinstance(v, list):
                st.markdown(f"**{label}.{k}**:")
                for j, item in enumerate(v):
                    st.markdown(f"  - {item}")
            else:
                st.markdown(f"**{label}.{k}**:")
                st.code(v if isinstance(v, str) else json.dumps(v, ensure_ascii=False),
                        language="text" if k != "codeSnippet" else "python")
        else:
            other[k] = v
    if other:
        st.caption(f"{label} (메타)")
        st.json(other, expanded=False)


# ────────────────────────────────────────────────────────────────────────────
# Streamlit app
# ────────────────────────────────────────────────────────────────────────────

def main() -> None:
    args = parse_args()
    gate_name: str = args.gate
    gate_cfg = GATE_CONFIG[gate_name]
    gate_dir: Path = args.gate_dir
    round_idx: int = args.round
    cool_down_days: int = gate_cfg["cool_down_days"]
    display_name: str = gate_cfg["display_name"]

    st.set_page_config(
        page_title=f"{display_name} · Round {round_idx}",
        layout="wide",
        initial_sidebar_state="collapsed",
    )
    # 디버그 비표시 — UI leak 방지
    st.markdown(
        "<style>div[data-testid='stStatusWidget']{visibility:hidden}</style>",
        unsafe_allow_html=True,
    )

    enforce_cool_down(gate_dir, round_idx, cool_down_days)
    token_map = load_token_map(gate_dir, gate_cfg["prepare_cmd"])
    seed = get_or_init_round_seed(gate_dir, round_idx)

    all_tokens = [m["sample_token"] for m in token_map]
    rng = random.Random(seed)
    order = list(all_tokens)
    rng.shuffle(order)

    labels_path = gate_dir / f"labels_round_{round_idx}.jsonl"
    done_map = load_labels(labels_path)

    # 진행률 / 진입 카드 결정
    remaining = [t for t in order if t not in done_map]

    # 헤더
    st.title(f"{display_name} · Round {round_idx}")
    n_total = len(order)
    n_done = n_total - len(remaining)
    st.caption(
        f"진행: **{n_done} / {n_total}** · seed=`{seed}` · "
        f"append-only flush → `{labels_path.name}` · cool-down=`{cool_down_days}d`"
    )

    if not remaining:
        st.success(f"{display_name} Round {round_idx} 모든 {n_total} 카드 라벨링 완료.")
        score_cmd = gate_cfg["score_cmd_template"].format(
            gate_dir=gate_dir, round_idx=round_idx
        )
        st.code(score_cmd, language="bash")
        return

    # 카드 history (back 버튼용) — session_state 에서 관리
    if "history" not in st.session_state:
        st.session_state.history = []  # 최근 라벨링한 token 들 (last-N)

    token = remaining[0]
    sample = load_stripped_sample(gate_dir, round_idx, token)
    render_card(sample, position=(n_done + 1, n_total))

    st.divider()

    # 라벨 입력 panel
    st.markdown("#### 라벨 입력")
    label_col, conf_col = st.columns([2, 1])
    with label_col:
        chosen = st.radio(
            "T2 type 선택",
            options=LABELS,
            horizontal=True,
            captions=[LABEL_TOOLTIPS[l] for l in LABELS],
            key=f"label_radio_{token}",
        )
    with conf_col:
        confidence = st.slider(
            "confidence (1=추측, 5=명확)",
            min_value=1, max_value=5, value=3,
            key=f"conf_{token}",
        )
    notes = st.text_input("notes (≤ 1줄, 선택)", key=f"notes_{token}",
                          placeholder="예: successRate 1.0 vs 2/3")

    btn_cols = st.columns([1, 1, 4])
    with btn_cols[0]:
        if st.button("다음 카드 →", type="primary", use_container_width=True):
            rec = {
                "sample_token": token,
                "round": round_idx,
                "label": chosen,
                "confidence": int(confidence),
                "notes": notes,
                "ts": now_iso(),
            }
            append_label(labels_path, rec)
            st.session_state.history.append(token)
            if len(st.session_state.history) > BACK_LIMIT:
                st.session_state.history = st.session_state.history[-BACK_LIMIT:]
            st.rerun()
    with btn_cols[1]:
        back_disabled = not st.session_state.history
        if st.button(
            f"← 이전 (최근 {BACK_LIMIT}장)",
            disabled=back_disabled, use_container_width=True,
        ):
            prev = st.session_state.history.pop()
            rewind_token(labels_path, prev)
            st.rerun()

    st.caption(
        "back 버튼은 최근 " f"{BACK_LIMIT} 장까지만 수정 가능 (fixation 방지). "
        "JSONL append-only — 크래시·중단 시 다음 실행에서 자동 이어 받음."
    )


if __name__ == "__main__":
    main()
