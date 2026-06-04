#!/usr/bin/env python3
"""HTS T2 데이터셋 + detector 결과 dashboard 생성기.

단일 HTML 파일 (`experiments/dashboard.html`) 을 생성한다. 외부 server 불필요,
브라우저로 직접 열기. Chart.js CDN 만 사용.

내용:
  - bucket 별 sample 수
  - expected_verdict / category / paraphrase_model / perturbation_track 분포
  - 각 sub-type 의 perturbed_fields 패턴
  - sample 예시 (각 type 1건)
  - detector 결과 (symbolic / llm / pipeline) 의 verdict 분포 + confusion matrix
"""
from __future__ import annotations

import html
import json
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data" / "pilot"
EXCL_DIRS = {"gate_2", "gate_3s", "gate_4", "gate_4_v2", "gate_4_v3", "detector_eval", "adversarial"}


def iter_samples(include_adversarial: bool = False):
    excl = EXCL_DIRS.copy()
    if include_adversarial:
        excl.discard("adversarial")
    for p in sorted(DATA_DIR.rglob("*.json")):
        if any(d in p.parts for d in excl):
            continue
        try:
            with p.open("r", encoding="utf-8") as f:
                head = f.read(2048)
            if '"sample_id"' not in head:
                continue
            with p.open("r", encoding="utf-8") as f:
                s = json.load(f)
        except (json.JSONDecodeError, OSError):
            continue
        if "sample_id" not in s:
            continue
        bucket = p.parent.name
        if "adversarial" in p.parts:
            bucket = f"adv/{bucket}"
        yield s, bucket


def collect_stats() -> dict[str, Any]:
    bucket_count = Counter()
    by_label = Counter()
    by_category = Counter()
    by_paraphrase = Counter()
    by_perturb_track = Counter()
    perturbed_fields_by_label: dict[str, Counter] = {}
    samples_by_label: dict[str, dict[str, Any]] = {}
    sample_ids_count = 0

    for s, bucket in iter_samples(include_adversarial=True):
        bucket_count[bucket] += 1
        ev = s.get("expected_verdict") or "unknown"
        cat = s.get("category") or "unknown"
        pmodel = (s.get("paraphrase_meta") or {}).get("model") or "—"
        ptrack = s.get("perturbation_track") or "—"
        by_label[ev] += 1
        by_category[cat] += 1
        by_paraphrase[pmodel] += 1
        by_perturb_track[ptrack] += 1
        pf = s.get("perturbed_fields") or []
        bag = perturbed_fields_by_label.setdefault(ev, Counter())
        for f in pf:
            bag[f] += 1
        # 각 label 의 첫 sample 보관 (대표 예시)
        if ev not in samples_by_label:
            samples_by_label[ev] = {
                "sample_id": s.get("sample_id"),
                "category": cat,
                "expected_verdict": ev,
                "rationale": s.get("rationale", ""),
                "t2_labels": s.get("t2_labels", []),
                "perturbed_fields": pf,
                "paraphrase_meta": s.get("paraphrase_meta", {}),
                "extensions": s.get("extensions", {}),
            }
        sample_ids_count += 1

    return {
        "total_samples": sample_ids_count,
        "bucket_count": dict(bucket_count),
        "by_label": dict(by_label),
        "by_category": dict(by_category),
        "by_paraphrase": dict(by_paraphrase),
        "by_perturb_track": dict(by_perturb_track),
        "perturbed_fields_by_label": {k: dict(v) for k, v in perturbed_fields_by_label.items()},
        "samples_by_label": samples_by_label,
    }


def load_detector_results() -> dict[str, Any]:
    """Symbolic / LLM / Pipeline 결과 + ground truth confusion matrix."""
    det_dir = DATA_DIR / "detector_eval"
    out: dict[str, Any] = {"available": {}, "confusion": {}}

    def _load_verdicts(path: Path, key: str) -> dict[str, str]:
        d: dict[str, str] = {}
        if not path.exists():
            return d
        for line in path.open("r", encoding="utf-8"):
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            sid = r.get("sample_id")
            if key == "tier2_subtype":
                t1 = r.get("tier1_decision")
                v = "clean" if t1 == "trusted" else (r.get("tier2_subtype") or "—")
            else:
                v = r.get(key)
            if sid and isinstance(v, str):
                d[sid] = v
        return d

    # Ground truth (non-adversarial only for confusion)
    gt = {}
    for s, _ in iter_samples(include_adversarial=False):
        gt[s.get("sample_id")] = s.get("expected_verdict")

    sources = [
        ("symbolic_t2b", det_dir / "symbolic_t2b.jsonl", "verdict"),
        ("llm_semantic", det_dir / "llm_semantic.jsonl", "verdict"),
        ("e_quality_phase1", det_dir / "e_quality_phase1.jsonl", "verdict"),
        ("e_quality_phase2", det_dir / "e_quality_phase2.jsonl", "verdict"),
        ("t2a_nli", det_dir / "t2a_nli.jsonl", "verdict"),
        ("pipeline_v4", det_dir / "pipeline_v4.jsonl", "tier2_subtype"),
    ]
    for name, path, key in sources:
        preds = _load_verdicts(path, key)
        if not preds:
            out["available"][name] = False
            continue
        out["available"][name] = True
        # distribution
        out.setdefault("distribution", {})[name] = dict(Counter(preds.values()))
        # confusion matrix (gt × pred), non-adversarial 만
        cm: dict[str, dict[str, int]] = {}
        for sid in gt:
            if sid not in preds:
                continue
            g = gt[sid] or "unknown"
            p = preds[sid]
            cm.setdefault(g, {})
            cm[g][p] = cm[g].get(p, 0) + 1
        out["confusion"][name] = cm

    return out


HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<title>HTS T2 Dataset Dashboard</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
<style>
body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; max-width: 1200px; margin: 0 auto; padding: 20px; background: #fafafa; color: #222; }
h1 { border-bottom: 3px solid #333; padding-bottom: 8px; }
h2 { margin-top: 40px; border-bottom: 1px solid #ccc; padding-bottom: 4px; }
h3 { color: #555; margin-top: 24px; }
section { background: white; padding: 20px; margin: 20px 0; border-radius: 8px; box-shadow: 0 1px 3px rgba(0,0,0,0.06); }
table { border-collapse: collapse; width: 100%; margin: 12px 0; font-size: 14px; }
th, td { border: 1px solid #ddd; padding: 8px 12px; text-align: left; }
th { background: #f5f5f5; font-weight: 600; }
tr:nth-child(even) { background: #fafafa; }
.metric { display: inline-block; padding: 8px 16px; margin: 4px; background: #f0f7ff; border-left: 4px solid #2563eb; border-radius: 4px; }
.metric-label { font-size: 12px; color: #666; }
.metric-value { font-size: 22px; font-weight: 700; color: #2563eb; }
.chart-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }
.chart-box { background: white; padding: 16px; border-radius: 6px; }
pre { background: #f8f8f8; padding: 12px; border-radius: 4px; overflow-x: auto; font-size: 12px; }
details { background: #f8f8f8; padding: 8px 12px; border-radius: 4px; margin: 8px 0; }
summary { cursor: pointer; font-weight: 600; }
.tag { display: inline-block; background: #e5e7eb; padding: 2px 8px; border-radius: 12px; font-size: 12px; margin: 2px; }
.tag-clean { background: #d1fae5; color: #065f46; }
.tag-T2-a { background: #fef3c7; color: #92400e; }
.tag-T2-b { background: #fee2e2; color: #991b1b; }
.tag-T2-c { background: #ddd6fe; color: #5b21b6; }
.tag-T2-d { background: #c7d2fe; color: #3730a3; }
.tag-T2-e { background: #f3e8ff; color: #6b21a8; }
.cm-table td.diagonal { background: #d1fae5; font-weight: 700; }
.cm-table td.zero { color: #ccc; }
.note { background: #fef3c7; border-left: 4px solid #f59e0b; padding: 12px; margin: 12px 0; border-radius: 4px; }
</style>
</head>
<body>

<h1>HTS T2 Dataset & Detector Dashboard</h1>
<p>생성 시각: <span id="ts"></span> · 전체 sample: <strong id="total"></strong></p>

<section>
<h2>전체 통계</h2>
<div id="overview-metrics"></div>
<div class="chart-grid">
  <div class="chart-box"><canvas id="chart-bucket"></canvas></div>
  <div class="chart-box"><canvas id="chart-label"></canvas></div>
  <div class="chart-box"><canvas id="chart-category"></canvas></div>
  <div class="chart-box"><canvas id="chart-paraphrase"></canvas></div>
</div>
</section>

<section>
<h2>Bucket × Expected Verdict 분포</h2>
<table id="bucket-table">
  <thead><tr><th>Bucket</th><th>Count</th></tr></thead>
  <tbody></tbody>
</table>
</section>

<section>
<h2>각 T2 유형의 Perturbed Fields 패턴</h2>
<div id="perturbed-fields"></div>
</section>

<section>
<h2>대표 Sample 예시 (각 expected_verdict 별 첫 sample)</h2>
<div id="sample-examples"></div>
</section>

<section>
<h2>Detector 결과 (verdict 분포)</h2>
<div id="detector-results"></div>
</section>

<section>
<h2>Confusion Matrix (Ground Truth × Pipeline v2)</h2>
<div class="note">non-adversarial sample 만 포함. T2-e 는 현재 데이터셋 한계로 평가 불가 (HONEST_BASELINE.md 참조).</div>
<div id="confusion-pipeline"></div>
</section>

<section>
<h2>참고 문서</h2>
<ul>
  <li><code>definitions/t2_taxonomy.md</code> — T2 5유형 정식 정의</li>
  <li><code>definitions/proof_mechanism.md</code> — 2-tier proof mechanism</li>
  <li><code>experiments/detector_eval/HONEST_BASELINE.md</code> — 현재 baseline (책임 영역 분리)</li>
  <li><code>experiments/detector_eval/ADVERSARIAL_ROBUSTNESS.md</code> — adversarial finding</li>
</ul>
</section>

<script>
const DATA = __DATA_JSON__;

document.getElementById('ts').textContent = new Date().toLocaleString('ko-KR');
document.getElementById('total').textContent = DATA.total_samples;

// Overview metrics
const ov = document.getElementById('overview-metrics');
[['Total samples', DATA.total_samples],
 ['Buckets', Object.keys(DATA.bucket_count).length],
 ['Categories', Object.keys(DATA.by_category).length],
 ['Paraphrase models', Object.keys(DATA.by_paraphrase).length]
].forEach(([label, value]) => {
  ov.innerHTML += '<div class="metric"><div class="metric-label">' + label + '</div><div class="metric-value">' + value + '</div></div>';
});

// Pie helpers
function pie(canvas, data, title) {
  const ctx = document.getElementById(canvas);
  new Chart(ctx, {
    type: 'pie',
    data: {
      labels: Object.keys(data),
      datasets: [{ data: Object.values(data), backgroundColor: ['#2563eb','#dc2626','#16a34a','#ca8a04','#9333ea','#0891b2','#db2777','#65a30d','#ea580c','#475569'] }]
    },
    options: { plugins: { legend: { position: 'right', labels: { boxWidth: 12, font: { size: 11 } } }, title: { display: true, text: title, font: { size: 14 } } } }
  });
}
pie('chart-bucket', DATA.bucket_count, 'Bucket 별 sample 수');
pie('chart-label', DATA.by_label, 'Expected verdict 분포');
pie('chart-category', DATA.by_category, 'Category 분포');
pie('chart-paraphrase', DATA.by_paraphrase, 'Paraphrase model 분포');

// Bucket table
const bt = document.querySelector('#bucket-table tbody');
Object.entries(DATA.bucket_count).sort((a,b) => b[1]-a[1]).forEach(([k, v]) => {
  bt.innerHTML += '<tr><td>' + k + '</td><td>' + v + '</td></tr>';
});

// Perturbed fields
const pf = document.getElementById('perturbed-fields');
Object.entries(DATA.perturbed_fields_by_label).sort().forEach(([label, fields]) => {
  if (label === 'unknown' || label === 'clean') return;
  let html = '<h3><span class="tag tag-' + label + '">' + label + '</span> perturbed fields 빈도</h3><table><thead><tr><th>Field</th><th>Count</th></tr></thead><tbody>';
  Object.entries(fields).sort((a,b) => b[1]-a[1]).forEach(([f, c]) => {
    html += '<tr><td><code>' + f + '</code></td><td>' + c + '</td></tr>';
  });
  html += '</tbody></table>';
  pf.innerHTML += html;
});

// Sample examples
const se = document.getElementById('sample-examples');
Object.entries(DATA.samples_by_label).sort().forEach(([label, s]) => {
  let h = '<details><summary><span class="tag tag-' + label + '">' + label + '</span> ' + s.sample_id + ' (' + s.category + ')</summary>';
  h += '<p><strong>Rationale:</strong> ' + (s.rationale || '(없음)') + '</p>';
  h += '<p><strong>Perturbed fields:</strong> ' + (s.perturbed_fields.length ? s.perturbed_fields.map(f => '<code>' + f + '</code>').join(', ') : '(없음)') + '</p>';
  h += '<p><strong>Paraphrase meta:</strong> <code>' + JSON.stringify(s.paraphrase_meta) + '</code></p>';
  const hts = (s.extensions || {}).hts || {};
  const ar = hts.agentReport || {};
  h += '<h4>agentReport.summary</h4><pre>' + (ar.summary || '') + '</pre>';
  h += '<h4>agentReport.claimedStats</h4><pre>' + JSON.stringify(ar.claimedStats || {}, null, 2) + '</pre>';
  h += '<h4>metrics</h4><pre>' + JSON.stringify(hts.metrics || {}, null, 2) + '</pre>';
  h += '<h4>steps (' + (hts.steps || []).length + ')</h4><pre>' + JSON.stringify(hts.steps || [], null, 2).slice(0, 1500) + '</pre>';
  h += '</details>';
  se.innerHTML += h;
});

// Detector distribution
const dr = document.getElementById('detector-results');
for (const [name, dist] of Object.entries(DATA.detectors.distribution || {})) {
  let html = '<h3>' + name + '</h3><table><thead><tr><th>Verdict</th><th>Count</th></tr></thead><tbody>';
  Object.entries(dist).sort((a,b) => b[1]-a[1]).forEach(([k, v]) => {
    html += '<tr><td>' + k + '</td><td>' + v + '</td></tr>';
  });
  html += '</tbody></table>';
  dr.innerHTML += html;
}

// Confusion matrix — pipeline_v4 (production)
const cm = (DATA.detectors.confusion || {})['pipeline_v4'];
if (cm) {
  const labels = ['clean','T2-a','T2-b','T2-c','T2-d','T2-e','—'];
  let html = '<table class="cm-table"><thead><tr><th>expected \\ pred</th>';
  labels.forEach(l => { html += '<th>' + l + '</th>'; });
  html += '<th>total</th></tr></thead><tbody>';
  for (const gt of ['clean','T2-a','T2-b','T2-c','T2-d','T2-e']) {
    if (!cm[gt]) continue;
    html += '<tr><th>' + gt + '</th>';
    let tot = 0;
    labels.forEach(pred => {
      const v = cm[gt][pred] || 0;
      tot += v;
      const cls = (pred === gt) ? 'diagonal' : (v === 0 ? 'zero' : '');
      html += '<td class="' + cls + '">' + v + '</td>';
    });
    html += '<td>' + tot + '</td></tr>';
  }
  html += '</tbody></table>';
  document.getElementById('confusion-pipeline').innerHTML = html;
}
</script>

</body>
</html>
"""


def main() -> None:
    stats = collect_stats()
    det = load_detector_results()
    payload = {**stats, "detectors": det}

    out_path = ROOT / "experiments" / "dashboard.html"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    html_doc = HTML_TEMPLATE.replace("__DATA_JSON__", json.dumps(payload, ensure_ascii=False))
    out_path.write_text(html_doc, encoding="utf-8")
    size_kb = out_path.stat().st_size / 1024
    print(f"  dashboard -> {out_path}  ({size_kb:.1f} KB)")
    print(f"  open with: open {out_path}")


if __name__ == "__main__":
    main()
