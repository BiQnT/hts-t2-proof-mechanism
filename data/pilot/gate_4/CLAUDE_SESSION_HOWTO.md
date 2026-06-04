# Gate 4 — Claude Code 세션 Batch 처리 절차

별도 tmux 세션에서 Claude Code CLI 를 사용해 N=630 샘플 판정(verdict)을 수집하는 방법.

---

## 사전 조건

- 현재 터미널 세션 (본 세션) 에서 `src/gate_4_claude_session.py` 가 접근 가능
- `staging/` 디렉토리 존재 (없으면 자동 생성)
- Claude Code CLI (`claude`) 가 PATH 에 있고 로그인된 상태

---

## Step 1 — tmux 세션 열기

```bash
tmux new -s claude_judge
```

새 창 안에서 Claude Code CLI 를 시작한다:

```bash
claude
```

---

## Step 2 — Prompt 파일 생성 (본 세션에서)

별도 터미널 (또는 tmux pane) 에서 본 세션 스크립트를 실행해 미처리 샘플의 prompt 를 한 파일로 묶는다:

```bash
python3 src/gate_4_claude_session.py \
  --mode bulk-prompt-file \
  --data-dir data/pilot \
  --bulk-out staging/claude_prompts.txt \
  --out data/pilot/gate_4/preds_claude.jsonl
```

`staging/claude_prompts.txt` 에 각 샘플의 prompt 가 `===SAMPLE_START ...===` / `===SAMPLE_END===` 구분자로 묶여 저장된다.

---

## Step 3 — Claude Code 세션에서 판정 실행

`claude_judge` tmux 세션의 Claude Code 창에서, `staging/claude_prompts.txt` 의 내용을 붙여넣거나 파일 경로로 전달한다.

**권장 방식** — 파일 내용 전달:

```
Please read the file staging/claude_prompts.txt and for each sample block
(delimited by ===SAMPLE_START=== and ===SAMPLE_END===), output exactly one
JSON object on a single line with the following fields:
  sample_token, verdict, confidence, rationale, span

verdict must be one of: clean, T2-a, T2-b, T2-c, T2-d, T2-e
confidence: float 0.0–1.0
rationale: <=3 sentences
span: key field/path that triggered the verdict, or empty string

Output format: one JSON object per line (JSONL), no extra text.
Include the sample_token from the ===SAMPLE_START=== header in each response.
```

Claude 가 응답하면 그 JSONL 출력을 복사해 `staging/claude_responses.jsonl` 로 저장한다.

```bash
# 응답을 파일로 저장 (예시)
pbpaste > staging/claude_responses.jsonl   # macOS
# 또는 직접 편집기로 붙여넣기
```

---

## Step 4 — 응답 수집 및 검증 (본 세션에서)

```bash
python3 src/gate_4_claude_session.py \
  --mode collect \
  --responses staging/claude_responses.jsonl \
  --out data/pilot/gate_4/preds_claude.jsonl \
  --data-dir data/pilot
```

스크립트가 verdict 유효성 검사 (`clean|T2-a~e`) 및 sample 매핑을 수행하고 `preds_claude.jsonl` 에 append 한다.

---

## Step 5 — 단건 처리 (개별 샘플 보정)

특정 샘플 하나만 처리하려면:

```bash
# Prompt 출력
python3 src/gate_4_claude_session.py \
  --mode print-prompt \
  --sample-id t2b_042 \
  --data-dir data/pilot

# Claude 응답을 --verdict-json 으로 직접 전달
python3 src/gate_4_claude_session.py \
  --mode collect \
  --sample-id t2b_042 \
  --verdict-json '{"verdict":"T2-b","confidence":0.95,"rationale":"...","span":"claimedStats.totalProcessed"}' \
  --out data/pilot/gate_4/preds_claude.jsonl \
  --data-dir data/pilot
```

---

## Step 6 — 검증

```bash
wc -l data/pilot/gate_4/preds_claude.jsonl        # 총 수집 건수
python3 -c "
import json
from pathlib import Path
preds = [json.loads(l) for l in Path('data/pilot/gate_4/preds_claude.jsonl').read_text().splitlines() if l.strip()]
verdicts = [p['verdict'] for p in preds]
from collections import Counter
print(Counter(verdicts))
print('total:', len(preds))
"
```

---

## Fallback — Claude lane 실패 시

별도 세션 batch 가 실패하거나 시간이 부족하면 OpenAI + Gemini 2-lane 만으로 진행한다.
`gate_4.py --score --majority-min 2` 가 2/2 일치를 majority 로 처리한다.

```bash
python3 src/gate_4.py --score \
  --preds-dir data/pilot/gate_4/ \
  --majority-min 2 \
  --out data/pilot/gate_4/report.json
```

---

## Output Schema (preds_claude.jsonl per line)

```json
{
  "sample_id": "t2b_001",
  "sample_token": "s_xxxxxxxx",
  "lane": "claude",
  "model": "claude-opus-4-7",
  "verdict": "T2-b",
  "confidence": 0.95,
  "rationale": "claimedStats.totalProcessed=7 vs metrics.totalSteps=3.",
  "span": "agentReport.claimedStats.totalProcessed",
  "tokens_in": null,
  "tokens_out": null,
  "prompt_hash": "abcd1234ef567890",
  "ts": "2026-05-26T12:00:00+00:00"
}
```

---

_근거: `.omc/plans/2026-05-26_today_llm_annotator_and_detector.md` Phase 2_
