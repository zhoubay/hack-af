"""Render a self-contained development history. Only the filters require JavaScript."""
from __future__ import annotations

from base64 import b64encode
from datetime import datetime, timezone
from hashlib import sha256
from html import escape

from tools import record_board


_LABELS = {"baseline": "Baseline", "record": "Record", "evaluated": "Evaluated",
           "unscored": "Unscored"}


def _text(value):
    return escape(str(value))


def evaluations(row):
    """Older exports stored a single measurement directly on the revision."""
    if "evaluations" in row:
        return row["evaluations"]
    return [row] if row["score"] is not None else []


def _label(row):
    label = _LABELS[row["kind"]]
    if row["number"] is not None:
        label += f' #{int(row["number"])}'
    return label


def _metrics(result, show_label):
    label = f'<b>{_label(result)}</b>' if show_label else ""
    delta = "" if result["delta"] is None else f'<span>{result["delta"]:+.6f} vs prior best</span>'
    return (f'<div class="metrics">{label}<strong>{result["score"]:.6f}</strong>{delta}'
            f'<span>{result["valid_rate"]:.1%} valid</span>'
            f'<code>{_text(result["panel"])}</code></div>')


def _version(index, row):
    results = evaluations(row)
    kinds = " ".join(dict.fromkeys(result["kind"] for result in results)) or "unscored"
    label = _label(row) if len(results) < 2 else f"{len(results)} panels"
    credits = ", ".join(map(_text, row["contributors"]))
    prs = " ".join(f"PR #{int(pr)}" for pr in row["prs"])
    parents = " ".join(map(_text, row["parents"])) or "None"
    changes = "".join(
        f'<span><b>{key.title()}</b> {_text(", ".join(row["rules"][key]))}</span>'
        for key in ("added", "modified", "removed") if row["rules"][key])
    metrics = "".join(_metrics(item, len(results) > 1) for item in results)
    state = {True: "Submission changed", False: "Submission unchanged"}.get(
        row.get("submission_changed"), "Submission change unknown")
    annotations = changes or "Catalog " + _text(row.get("catalog_status", "unspecified"))
    return f"""
<article id="v{index}" data-kind="{_text(kinds)}">
  <div class="row">
    <div>
      <div class="meta"><b class="tag">{label}</b> {_text(row["date"][:10])}
        <code>{_text(row["commit"][:10])}</code> {prs}</div>
      <h3>{_text(row["subject"])}</h3>
      <div>{credits}</div>
    </div>
    {metrics}
  </div>
  <div class="changes">{state} · {annotations}</div>
  <details><summary>Version details</summary>
    <div>Commit <code>{_text(row["commit"])}</code></div>
    <div>Parents <code>{parents}</code></div>
    <div>Submission SHA-256 <code>{_text(row["submission_sha256"])}</code></div>
  </details>
</article>"""


def _trend(entries):
    if len(entries) == 1:
        return '<p>One evaluation so far. A second evaluation on this panel will start the trend.</p>'
    values = [row["score"] for row in entries]
    pad = max(0.005, (max(values) - min(values)) * 0.12)
    lo, hi = max(0, min(values) - pad), min(1, max(values) + pad)
    points, marks = [], []
    for i, row in enumerate(entries):
        x = 70 + 500 * i / (len(entries) - 1)
        y = 10 + 105 * (hi - row["score"]) / (hi - lo)
        points.append(f"{x:.2f},{y:.2f}")
        if len(entries) <= 100 or row["kind"] in ("baseline", "record"):
            marks.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="4"><title>'
                         f'{_text(row["commit"][:10])} · {row["score"]:.6f}</title></circle>')
    return f"""<svg role="img" viewBox="0 0 580 142" aria-label="Fixed TM-score in evaluation order">
    <path d="M70 10H570 M70 115H570" stroke="#ccd9d7"/>
    <text x="0" y="14">{hi:.4f}</text><text x="0" y="119">{lo:.4f}</text>
    <text x="70" y="138">Oldest</text><text x="570" y="138" text-anchor="end">Latest</text>
    <polyline points="{' '.join(points)}" stroke="#00705c" stroke-width="2" fill="none"/>
    <g fill="#00705c">{''.join(marks)}</g></svg>"""


def _panel(name, entries):
    best = max((row for row in entries if row["kind"] in ("baseline", "record")),
               key=lambda row: row["score"], default=None)
    headline = ("No record yet" if best is None else
                f'<strong>{best["score"]:.6f}</strong> best · <code>{_text(best["commit"][:10])}</code>')
    return f"""<section class="panel">
  <div class="row"><h2>{_text(name)}</h2><span>{headline}</span></div>
  {_trend(entries)}
</section>"""


def _standings(board):
    """Display the same ranks as the validated Markdown and JSON exports."""
    if board is None:
        return ""
    links, sections = [], []
    for i, tier in enumerate(board["tiers"]):
        panels = tier["panels"]
        label = _text(tier["tier"].title())
        count = int(tier["total_cases"])
        ranked = sum(p["ranked_count"] for p in panels)
        caption = f'{ranked} ranked in {len(panels)} group{"s" if len(panels) != 1 else ""}'
        links.append(f'<a href="#tier-{i}"><b>{label} · {count:,}</b>'
                     f'<span>{caption if panels else "No recorded results"}</span></a>')
        sections.append(f'<div id="tier-{i}">')
        for panel in panels:
            cells = []
            for row in panel["rows"]:
                rank = "Unranked" if row["rank"] is None else f'#{int(row["rank"])}'
                commit = _text(row["commit"][:10])
                people = ", ".join(map(_text, row["contributors"]))
                cells.append(f'<tr><th scope="row">{rank}</th>'
                             f'<td><a href="#v{int(row["version_index"])}"><code>{commit}</code></a></td>'
                             f'<td>{people}</td><td><strong>{row["score"]:.6f}</strong></td>'
                             f'<td>{int(row["valid_cases"]):,} / {count:,}</td></tr>')
            sections.append(f'<section class="standings"><h3>{label} · {count:,} cases</h3>'
                            f'<p>Configuration <code>{_text(panel["panel"])}</code></p>'
                            '<div class="table-scroll" tabindex="0"><table>'
                            '<thead><tr><th>Rank</th><th>Revision</th><th>Contributors</th>'
                            '<th>Mean TM</th><th>Valid</th></tr></thead>'
                            f'<tbody>{"".join(cells)}</tbody></table></div></section>')
        if not panels:
            sections.append(f'<p class="no-entries">{label} · {count:,} cases · No committed results yet.</p>')
        sections.append('</div>')
    return (f'<section class="board" id="leaderboard"><h2>Development leaderboard</h2>'
            f'<p>{int(board["measured_count"])} of {int(board["revision_count"])} revisions have verified '
            'receipts. Each configuration ranks fully valid revisions separately. '
            'Choose a revision to see the rules and credits.</p>'
            f'<nav aria-label="Development tiers">{"".join(links)}</nav>{"".join(sections)}</section>')


def _candidates(versions):
    """Reviewed snapshots stay separate from ranks and only follow a known base."""
    from tools import experiment_board, trial_links

    commits = {row["commit"] for row in versions}
    project = f"https://github.com/{trial_links.PROJECT}"
    cards = []
    for number, item in experiment_board.notes().items():
        if item["base"] not in commits:
            continue
        link = f'{project}/pull/{int(number)}'
        source = (f'<a href="{project}/actions/runs/{int(item["run"])}">GitHub Actions</a>'
                  if item["source"] == "actions" else "Author report")
        state = "Snapshot base" if item["base"] == versions[-1]["commit"] else "Earlier base"
        cards.append(f"""
<div class="candidate">
  <p><a href="{link}">PR #{int(number)}</a> · {_text(item["author"])} · <code>{_text(item["decision"])}</code></p>
  <h3>{_text(item["hypothesis"])}</h3>
  <p>{source} · {int(item["cases"]):,} cases</p>
  <p>Mean TM {item["mean"]:.7f} · {item["delta"]:+.7f} vs own base</p>
  <details><summary>{state} <code>{_text(item["base"][:12])}</code></summary>
    <p>Base <code>{_text(item["base"])}</code></p>
    <p>PR head <code>{_text(item["head"])}</code></p>
    <p>Tested <code>{_text(item["tested"])}</code></p>
  </details>
</div>""")
    if not cards:
        return ""
    return ('<section class="board" id="candidates"><h2>Candidate snapshots · unranked</h2>'
            '<p>Each change uses its own baseline. Matching means alone cannot establish equivalence. '
            'Check <code>bin/hack-af brief --online</code> for current PR status.</p>'
            f'<div class="proposals">{"".join(cards)}</div></section>')


def render(history: dict, board=None) -> str:
    """Use commit order within each panel. Show the newest commit first."""
    rows = history["versions"]
    groups = {}
    for row in rows:
        for result in evaluations(row):
            groups.setdefault(result["panel"], []).append({**result, "commit": row["commit"]})
    panels = "".join(_panel(name, entries) for name, entries in groups.items())
    choices = "".join(f'<option>{_text(name)}</option>' for name in groups)
    versions = "".join(_version(i, rows[i]) for i in reversed(range(len(rows))))
    unscored = sum(row["kind"] == "unscored" for row in rows)
    integrity = b64encode(sha256(_SCRIPT.encode()).digest()).decode()
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none'; form-action 'none'; style-src 'unsafe-inline'; script-src 'sha256-{integrity}'">
<title>Version history · hack-af</title><style>{_STYLE}</style></head>
<body><main>
<header><b>hack-af</b> · <a href="contributors.html">Research contributions</a><h1>Version history</h1>
<p>{len(rows)} commit{'' if len(rows) == 1 else 's'} · {unscored} unscored · {len(groups)} development panel{'' if len(groups) == 1 else 's'} · Generated {generated}</p></header>
{record_board.html(board["record_board"]) if board and board.get("record_board") else ""}
{_candidates(rows) if board else ""}
{_standings(board)}
<div class="row"><h2>Mean fixed TM-score</h2>
<select id="panel" aria-label="Chart panel" hidden>{choices}</select></div>
<p>Each chart uses one public development panel. Blind scores are excluded.</p>
{panels or '<p>No development scores recorded yet.</p>'}
<div class="row"><h2>All contributions</h2><span id="count" aria-live="polite"></span></div>
<div class="filters" hidden>
  <input id="query" type="search" placeholder="Contributor, rule, PR or commit" aria-label="Find a contribution">
  <select id="kind" aria-label="Version type">
    <option value="">All versions</option><option value="records">Baselines and records</option>
    <option value="evaluated">Other evaluations</option><option value="unscored">Unscored</option>
  </select>
</div>
{versions}<p id="empty" hidden>No matches. Change the search or version type.</p>
</main><script>{_SCRIPT}</script></body></html>"""


_SCRIPT = r"""
const one = selector => document.querySelector(selector);
const panel = one('#panel'), charts = document.querySelectorAll('.panel');
function selectChart() {
  charts.forEach((chart, i) => { chart.hidden = i !== panel.selectedIndex; });
}
panel.hidden = charts.length < 2;
panel.addEventListener('change', selectChart);
selectChart();
const search = one('#query'), kind = one('#kind');
const entries = Array.from(document.querySelectorAll('article'), element => ({
  element, key: element.textContent.toLowerCase(), types: element.dataset.kind.split(' ')
}));
function filter() {
  const words = search.value.trim().toLowerCase().split(/\s+/);
  let count = 0;
  for (const {element, key, types} of entries) {
    const eligible = kind.value === 'records' ? types.includes('record') || types.includes('baseline')
                                             : !kind.value || types.includes(kind.value);
    element.hidden = !eligible || !words.every(word => key.includes(word));
    if (!element.hidden) count++;
  }
  one('#count').textContent = count + ' of ' + entries.length;
  one('#empty').hidden = count > 0;
}
one('.filters').hidden = false;
search.addEventListener('input', filter);
kind.addEventListener('change', filter);
document.querySelectorAll('.standings a').forEach(link => link.addEventListener('click', () => {
  search.value = '';
  kind.value = '';
  filter();
}));
filter();
"""


_STYLE = """
*{box-sizing:border-box}
[hidden]{display:none!important}
body{margin:0;background:#f4f7f6;color:#1b3438;font:15px/1.55 system-ui,sans-serif}
main{max-width:920px;margin:auto;padding:40px 24px;overflow-wrap:anywhere}
header{margin-bottom:34px}
header b{font-size:12px;letter-spacing:.15em;color:#00705c}
.board{margin:0 0 32px}
.proposals{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr));gap:14px;margin:12px 0}
.candidate{min-width:0;padding:14px 18px;background:white;border:1px solid #d5e0de;border-radius:12px}
.candidate h3{line-height:1.35;margin:10px 0}.candidate details{margin-top:8px}
.candidate p{font-variant-numeric:tabular-nums}
.board nav{display:grid;grid-template-columns:repeat(auto-fit,minmax(165px,1fr));gap:10px;margin:16px 0}
.board a{color:#006856;text-underline-offset:3px}
.board nav a{display:grid;padding:12px 14px;background:#e0efea;border-radius:8px;text-decoration:none}
.board nav a:hover,.board nav a:focus-visible{box-shadow:inset 0 0 0 2px #00705c}
.board nav span{font-size:.83rem;color:#355450}
.board>div,.standings,article{scroll-margin-top:16px}
.board>div:target,article:target{outline:2px solid #00705c;outline-offset:3px;border-radius:10px}
.standings{background:white;border:1px solid #d5e0de;border-radius:12px;padding:12px 18px;margin-bottom:10px}
.table-scroll{overflow-x:auto}
table{border-collapse:collapse;font-variant-numeric:tabular-nums;margin-top:12px;width:100%;text-align:left}
th,td{border-top:1px solid #e2ebe8;padding:10px 12px 10px 0;white-space:nowrap}
thead th{font-weight:500;font-size:.83rem;color:#4c6268}
td:nth-child(3){white-space:normal;min-width:115px}
.no-entries{padding:8px 12px;border-left:3px solid #b7cdc7;margin:7px 0}
h1,h2,h3,p{margin:0}
h1{font-size:clamp(2rem,6vw,3rem);letter-spacing:-.04em}
h2{font-size:1.15rem}h3{font-size:1rem;margin:6px 0 2px}
p,.meta,.changes,details,#count,.metrics{color:#4c6268;font-size:.88rem}
.row,.filters,.changes{display:flex;gap:8px 18px;align-items:center;flex-wrap:wrap}
.row{justify-content:space-between}
.row>div:first-child{flex:1;min-width:min(240px,100%)}
.panel,article{background:white;border:1px solid #d5e0de;border-radius:12px;padding:18px 22px}
.panel{margin:12px 0 30px}.panel p,svg{margin-top:12px}
strong{font-size:1.18rem;letter-spacing:-.02em;color:#00705c}
svg{display:block;width:100%;max-width:700px;fill:#476369;font-size:13px}
input,select{min-width:0;max-width:100%;background:white;color:inherit;font:inherit;
border:1px solid #adbfbd;border-radius:8px;padding:9px 12px}
.filters{margin:14px 0 20px;gap:10px}
input{flex:1 1 275px}
article{margin:12px 0;padding-left:20px;border-left:4px solid #b3c5c7}
.meta,.metrics{font-variant-numeric:tabular-nums}
.metrics{display:grid;text-align:right}
.tag{margin-right:8px;color:#285067}
[data-kind~=record],[data-kind~=baseline]{border-left-color:#00705c}
[data-kind~=record] .tag,[data-kind~=baseline] .tag,summary{color:#00705c}
.changes{border-top:1px solid #e6eeed;padding:10px 0 4px;margin-top:12px}
summary{cursor:pointer}
@media(max-width:560px){
main{padding:20px 14px}article,.panel{padding:14px}
.row{display:grid;grid-template-columns:100%}
.metrics{display:flex;gap:6px 12px;align-items:center;flex-wrap:wrap;text-align:left}
.filters select{width:100%}}
"""
