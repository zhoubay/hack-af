"""Offline contributor directory and navigable research references."""
from __future__ import annotations

from base64 import b64encode
from collections import defaultdict
from hashlib import sha256
from html import escape


_REPO = "https://github.com/zhoubay/hack-af"
_COLUMNS = {
    "rule_proposals": "Rule proposals",
    "independent_replications": "Independent replications",
    "valuable_negatives": "Valuable negatives",
    "audit_findings": "Audit findings",
    "external_citations": "Citing works",
    "citing_authors": "Citing authors",
}


def _text(value):
    return escape(str(value))


def _count(value, label):
    return f'{int(value):,} {label}{"" if value == 1 else "s"}'


def _pr(number):
    n = int(number)
    return f'<a href="{_REPO}/pull/{n}">PR #{n}</a>'


def _person(person):
    return f'person-{int(person["author_id"])}'


def _name(person):
    return '@' + _text(person["contributor"])


def _directory(people):
    headers = "".join(f'<th scope="col">{title}</th>' for title in _COLUMNS.values())
    rows = []
    for person in people:
        cells = "".join(f'<td data-label="{label}">{int(person[key]):,}</td>'
                        for key, label in _COLUMNS.items())
        rows.append(f'<tr><th scope="row"><a href="#{_person(person)}">{_name(person)}</a></th>'
                    f'{cells}<td data-label="Downstream PRs">{len(person["descendant_prs"]):,}</td></tr>')
    return f"""
<section id="directory" class="panel">
  <div class="row"><h2>Research contributions</h2>
    <input type="search" id="search" aria-label="Find a contributor" placeholder="Find a contributor" hidden>
  </div>
  <div class="scroll" tabindex="0" role="region" aria-label="Contributions by author">
    <table><thead><tr><th scope="col">Contributor</th>{headers}<th scope="col">Downstream PRs</th>
    </tr></thead><tbody>{''.join(rows)}</tbody></table>
  </div>
  <p id="missing" role="status" hidden>No matching contributor. Try another name.</p>
  <p>Citing works count distinct studies by others with a documented use. Repeated references in
  one study count once per cited author. Self-citations and context links are shown separately.</p>
  <p>Follow a name to explore the evidence. PR links show related work regardless of merge
  status or score change.</p>
</section>"""


def _node(work, ref, author):
    kind = ref["kind"]
    labels = {"context": "Context only", "uses": "Use", "replicates": "Replication",
              "explains": "Explanation", "challenges": "Challenge", "rewrites": "Reimplementation",
              "improves": "Improvement", "replaces": "Replacement", "compares": "Comparison"}
    label = labels.get(kind, kind)
    if author == work["author_id"]:
        label += " · Same author"
    wid = _text(work["id"])
    return f"""<a class="node" href="#work-{wid}">
        <span class="tag">{_text(label)}</span>
        <b>{_name(work)} · {_text(work['task'])}</b>
        <span>{_text(work['title'])}</span><code>{wid}</code>
        <small>{_text(ref.get('reason') or '')}</small></a>"""


def _role(role):
    label = role["role"].replace("_", " ").capitalize()
    if "outcome" in role:
        label += " · " + role["outcome"].replace("_", " ")
    for key in ("proposal", "finding"):
        if key in role:
            label += " · " + role[key]
    return f'<p><b>{_text(label)}</b><br>{_text(role["reason"])}</p>'


def _graph(work, by_id, children):
    author = work["author_id"]
    before = "".join(_node(by_id[ref["attempt_id"]], ref, author) for ref in work["references"])
    after = "".join(_node(child, ref, author) for child, ref in children[work["id"]])
    evidence = []
    if work.get("issue") and work.get("comment"):
        issue, comment = int(work["issue"]), int(work["comment"])
        evidence.append(f'<a href="{_REPO}/issues/{issue}#issuecomment-{comment}">Issue #{issue} report</a>')
    if work.get("pr"):
        evidence.append(_pr(work["pr"]))
    if work.get("experiment_merge"):
        source = _text(work["experiment_merge"])
        evidence.append(f'<a href="{_REPO}/commit/{source}">Archived implementation {source[:12]}</a>')
    if work.get("candidate_commit"):
        oid = _text(work["candidate_commit"])
        evidence.append(f'<a href="{_REPO}/commit/{oid}">Version {oid[:12]}</a>')
        for source in work["sources"]:
            if "quick" in source:
                cid = int(source["quick"][1:])
                evidence.append(f'<a href="{_REPO}/issues/32#issuecomment-{cid}">Quick Q{cid}</a>')
            elif "experiment" in source:
                evidence.append("<code>Measurement " + _text(source["experiment"]) + "</code>")
            elif source["pr"] != work["pr"]:
                evidence.append(_pr(source["pr"]))
    if "external_citations" in work:
        evidence.append(_count(work["external_citations"], "citing work"))
    if work.get("descendant_prs"):
        evidence.append("Follow-up " + " · ".join(_pr(n) for n in work["descendant_prs"]))
    roles = "".join(_role(role) for role in work["roles"])
    wid = _text(work["id"])
    return f"""
<article id="work-{wid}" aria-label="References for {wid}">
  <div class="side"><h4>Earlier work</h4>{before or '<p>No earlier references.</p>'}</div>
  <div class="focus"><span class="tag">{_text(work["task"])} · {_text(work["status"].replace("_", " "))}</span>
    <h3>{_text(work["title"])}</h3><code>{wid}</code>{roles}
    <div class="links">{' '.join(evidence)}</div>
  </div>
  <div class="side"><h4>Later work</h4>{after or '<p>No follow-up recorded.</p>'}</div>
</article>"""


def _profile(person, works, by_id, children):
    pr_groups = []
    if person.get("open_roles"):
        labels = " · ".join(f'{_text(k.capitalize())} {int(v)}' for k, v in person["open_roles"].items())
        pr_groups.append(f'<p><b>Open research</b> · {labels}</p>')
    for key, label in (("linked_prs", "Own PRs"), ("descendant_prs", "Downstream PRs")):
        if person[key]:
            pr_groups.append(f'<div class="links"><b>{label}</b>'
                             + " ".join(_pr(n) for n in person[key]) + "</div>")
    tabs = "".join(f'<a href="#work-{_text(w["id"])}">{_text(w["task"])} · {_text(w["title"])}</a>'
                   for w in works)
    graphs = "".join(_graph(w, by_id, children) for w in works)
    return f"""
<section class="profile panel" id="{_person(person)}" tabindex="-1">
  <div class="row"><h2>{_name(person)}</h2><a href="#directory">↑ All contributors</a></div>
  <p>{_count(len(works), "reviewed work")} · {_count(person["external_citations"], "citing work")} ·
  {_count(person["citing_authors"], "citing author")} · {_count(person["self_citations"], "self-citation")}</p>
  {''.join(pr_groups)}
  <nav aria-label="Works by {_name(person)}">{tabs}</nav>
  {graphs}
</section>"""


def render(data: dict) -> str:
    """Render the public projection only. No raw records or scripts from the archive."""
    people = sorted(data["contributors"], key=lambda p: p["contributor"].casefold())
    works = data["works"]
    if people:
        authors, children = defaultdict(list), defaultdict(list)
        by_id = {w["id"]: w for w in works}
        for work in works:
            authors[work["author_id"]].append(work)
            for ref in work["references"]:
                children[ref["attempt_id"]].append((work, ref))
        body = _directory(people) + "".join(
            _profile(p, authors[p["author_id"]], by_id, children) for p in people)
        subtitle = _count(len(people), "contributor") + " · " + _count(len(works), "reviewed work")
    else:
        subtitle = "Research archive"
        body = """<section class="panel empty">
        <h2>No reviewed contributions yet</h2>
        <p>Once a maintainer archives the first report, its author and evidence will appear here.
        This view includes only reviewed research at the selected baseline.</p>
        <p>Explore open research questions with <code>bin/hack-af brief</code>.</p></section>"""
    baseline = "Baseline · " + _text(data["base_commit"][:12]) if data["base_commit"] else "Reviewed archive"
    integrity = b64encode(sha256(_SCRIPT.encode()).digest()).decode()
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none'; form-action 'none'; style-src 'unsafe-inline'; script-src 'sha256-{integrity}'">
<title>Contributors · hack-af</title><style>{_STYLE}</style></head>
<body><main>
<header>
  <div class="row"><strong>hack-af</strong><code>{baseline}</code></div>
  <h1>Contributors</h1><div>{subtitle}</div>
</header>
{body}
</main><script>{_SCRIPT}</script></body></html>
"""


# Profiles and work IDs are stable fragment links. Keep numeric IDs as strings.
_SCRIPT = """
const profiles = Array.from(document.querySelectorAll('.profile'));
function selectWork() {
  const target = document.getElementById(location.hash.slice(1));
  const profile = target?.closest('.profile') || profiles[0];
  const current = target?.matches('article') ? target : profile.querySelector('article');
  for (const item of profiles) item.hidden = item !== profile;
  for (const item of profile.querySelectorAll('article')) item.hidden = item !== current;
  for (const link of profile.querySelectorAll('nav a')) {
    link.setAttribute('aria-current', link.hash === '#' + current.id ? 'true' : 'false');
  }
  if (target?.closest('.profile')) {
    profile.focus({preventScroll:true});
    profile.scrollIntoView();
  }
}
if (profiles.length) {
  const search = document.getElementById('search');
  search.hidden = false;
  search.addEventListener('input', () => {
    const query = search.value.trim().toLowerCase();
    let any = false;
    for (const row of document.querySelectorAll('tbody tr')) {
      row.hidden = !row.cells[0].textContent.toLowerCase().includes(query);
      if (!row.hidden) any = true;
    }
    document.getElementById('missing').hidden = any;
  });
  window.addEventListener('hashchange', selectWork);
  selectWork();
}
"""


_STYLE = """
*{box-sizing:border-box}
[hidden]{display:none!important}
body{margin:0;background:#eff4f1;color:#173433;font:15px/1.5 system-ui,sans-serif}
main{max-width:1190px;margin:auto;padding:36px 24px;overflow-wrap:anywhere}
h1,h2,h3,h4,p{margin:0}
h1{font-size:clamp(2rem,6vw,3.6rem);letter-spacing:-.055em;line-height:1.12;margin:24px 0 6px}
h2{font-size:1.35rem;letter-spacing:-.025em}
h3{font-size:1.14rem;line-height:1.35}
p,small{color:#4c6363;font-size:.9rem}
p{margin-top:10px}
code{font-size:.82rem}
a{color:#006958;text-underline-offset:3px}
:focus-visible{outline:3px solid #bc670c;outline-offset:2px}
.row,.links,nav{display:flex;align-items:center;flex-wrap:wrap;gap:8px 14px}
.row{justify-content:space-between}
.links{margin-top:12px;font-size:.9rem}
header,.panel{border-radius:16px;padding:clamp(16px,3vw,30px)}
header{color:white;background:linear-gradient(113deg,#103c37,#08584a)}
header strong{letter-spacing:-.03em;font-size:1.25rem}
header code{color:#b6edd6}
.panel{margin-top:18px;background:white;border:1px solid #d5e2dc;scroll-margin-top:16px}
.empty p{max-width:660px}
input{font:inherit;border:1px solid #afc0b9;padding:8px 12px;border-radius:8px;max-width:100%;min-width:0}
.scroll{overflow-x:auto;margin:16px 0}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums;text-align:right;overflow-wrap:normal}
th,td{padding:12px;vertical-align:bottom;border-bottom:1px solid #dce6e2}
th{text-align:left}
thead th{font-size:.81rem;font-weight:500;color:#405a53}
thead th:not(:first-child){text-align:right}
tbody th{white-space:nowrap}
tbody tr:hover{background:#fafbf7}
th:nth-child(6),td:nth-child(6){background:#e7f6eb;color:#075642;font-weight:700}
nav{padding:14px 0;margin:16px 0 22px;border-block:1px solid #dce6e2}
nav a{background:#edf5f1;padding:7px 12px;border-radius:8px;text-decoration:none;font-size:.87rem}
nav a[aria-current=true]{background:#105449;color:white}
article{display:grid;grid-template-columns:1fr 1.2fr 1fr;gap:38px;align-items:start;margin:16px 0}
.side{display:grid;gap:10px}
.node,.focus{display:grid;gap:6px;padding:15px;border:1px solid #cbdad5;border-radius:12px}
.node{text-decoration:none;font-size:.88rem}
.node code,.focus code{color:#516865}
.node:hover,nav a:hover{box-shadow:inset 0 0 0 2px #238371}
.focus{background:#eff8f2;border-color:#77af97;position:relative}
.focus:before,.focus:after{content:'→';position:absolute;top:12px;color:#40745e;font-size:1.4rem}
.focus:before{left:-29px}
.focus:after{right:-29px}
h4,.tag{font-size:.74rem;font-weight:650;letter-spacing:.08em;text-transform:uppercase;color:#326954}
.tag{color:#885817}
@media(min-width:761px) and (max-width:900px){th,td{padding:10px 6px}}
@media(max-width:760px){
 main{padding:12px}
 table,tbody{display:block}
 thead{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}
 tbody tr{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:5px;padding:8px 0;border-top:1px solid #cbdad5}
 tbody th,tbody td{border:none;padding:4px 6px;overflow-wrap:anywhere;text-align:left;white-space:normal}
 tbody th{grid-column:1/-1;font-size:1.06rem}
 tbody td{display:flex;flex-direction:column;justify-content:space-between;background:#f7f9f7}
 tbody td:before{content:attr(data-label);font-size:.76rem;color:#405a53}
 tbody td:nth-child(6){grid-column:1/-1;flex-direction:row;align-items:center}
 article{grid-template-columns:100%;gap:32px}
 .focus:before,.focus:after{content:'↓';left:20px;top:-36px}
 .focus:after{top:auto;bottom:-32px}
}
"""
