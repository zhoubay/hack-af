"""Render public standings, contributor profiles and PR links from audited results."""
import argparse
from html import escape
import json
from pathlib import Path
import re
from string import Template
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import leaderboard_profiles, trial_links


def _revision(oid):
    return f"<code>{escape(oid[:12])}</code>"


def _contributors(row, profiles):
    # Display names in Git history are neither unique nor necessarily public.
    people = {}
    for profile in profiles.get(row["commit"], []):
        login = profile.get("login")
        name = " ".join((profile.get("name") or "").split())
        if "@" in name:
            name = ""
        if login is None and name:
            people.setdefault((None, name), escape(name))
        elif (isinstance(login, str) and len(login) <= 39
              and re.fullmatch(r"[A-Za-z0-9](?:-?[A-Za-z0-9])*", login)):
            label = escape(name or f"@{login}")
            people.setdefault(login.lower(),
                              f'<a href="https://github.com/{login}" title="@{login}">{label}</a>')
    return ", ".join(people.values())


def _pulls(row):
    numbers = dict.fromkeys(pr for pr in row["prs"] if type(pr) is int and pr > 0)
    return ", ".join(f'<a href="https://github.com/{trial_links.PROJECT}/pull/{pr}">#{pr}</a>'
                     for pr in numbers)


def _promotions(promotions, profiles):
    rows = []
    for row in reversed(promotions):
        rows.append(
            f'<tr><th scope="row">{_pulls(row)}</th>'
            f'<td class="people">{_contributors(row, profiles) or "—"}</td>'
            f'<td class="revision">{_revision(row["commit"])}</td>'
            f'<td data-label="Base">{row["base_score"]:.7f}</td>'
            f'<td data-label="Candidate">{row["score"]:.7f}</td>'
            f'<td data-label="Δ vs base">{row["delta"]:+.7f}</td></tr>'
        )
    return f"""
<h2 id="promotions-title">Full promotions</h2>
<p>Each row compares the base and candidate in the same run, newest first.</p>
<div class="scroll promotions" tabindex="0">
  <table aria-labelledby="promotions-title">
    <thead><tr><th>PR</th><th>Contributors</th><th>Revision</th>
      <th>Base</th><th>Candidate</th><th>Δ vs base</th></tr></thead>
    <tbody>{"".join(rows)}</tbody>
  </table>
</div>
<h2>Rankings by configuration</h2>
<p>Different runner or scorer images can affect scores. Each configuration has its own ranking.</p>"""


def _panel(panel, size, label, profiles):
    name = escape(panel["panel"])
    rows = []
    for row in panel["rows"]:
        rank = row["rank"]
        place = "Unranked" if rank is None else f"#{rank:d}"
        rows.append(
            f'<tr><th scope="row">{place}</th>'
            f'<td class="people">{_contributors(row, profiles) or "—"}</td>'
            f'<td class="prs">{_pulls(row) or "—"}</td>'
            f'<td data-label="Revision">{_revision(row["commit"])}</td>'
            f'<td data-label="Mean TM-score">{row["score"]:.7f}</td>'
            f'<td data-label="Valid cases">{row["valid_cases"]:,} / {size:,}</td></tr>'
        )
    return f"""
    <div class="scroll" tabindex="0">
      <table>
        <caption>{label} <code>{name}</code></caption>
        <thead><tr><th>Rank</th><th>Contributors</th><th>PR</th><th>Revision</th>
          <th>Mean TM-score</th><th>Valid cases</th></tr></thead>
        <tbody>{"".join(rows)}</tbody>
      </table>
    </div>"""


def render(board, *, github=False):
    """Show paired promotions separately from the ranks within each configuration."""
    record = board["record_board"]
    promotions = board.get("promotions", [])
    highlight = promotions[-1] if promotions else record["best"]
    featured = record["panel"]
    profiles = leaderboard_profiles.load(board, github=github)
    labels = {featured: "Featured configuration"}
    credit = _contributors(highlight, profiles) if highlight else ""
    if promotions:
        labels[featured] = "Initial reference"
        featured = highlight["panel"]
        labels[featured] = "Latest promotion"
        revision_label = f'Latest registered Full promotion · {_pulls(highlight)}'
        change = f'<small>Δ {highlight["delta"]:+.7f} vs base in the same run</small>'
    else:
        revision_label, change = "Record revision", ""
        if highlight:
            credit = " · ".join(filter(None, (credit, _pulls(highlight))))
    controls, sections = [], []
    for tier in sorted(board["tiers"], key=lambda item: -item["total_cases"]):
        key, size = escape(tier["tier"]), tier["total_cases"]
        checked = " checked" if key == "full" else ""
        controls.append(
            f'<input type="radio" name="tier" id="{key}"{checked}>'
            f'<label for="{key}">{key.title()} <span>{size:,}</span></label>'
        )
        panels = sorted(tier["panels"], key=lambda panel: panel["panel"] != featured)
        tables = "".join(_panel(panel, size, labels.get(panel["panel"], "Configuration"), profiles)
                         for panel in panels)
        if not tables:
            tables = f'<p class="empty">No results registered for the {size:,}-case tier yet.</p>'
        sections.append(f'<section aria-labelledby="{key}-title" class="{key}">'
                        f'<h2 id="{key}-title">{key.title()} · {size:,} cases</h2>{tables}</section>')

    template = Template(Path(__file__).with_suffix(".html").read_text(encoding="utf-8"))
    return template.substitute(
        snapshot=_revision(board["tip"]) if board["tip"] else "—",
        score_label="Mean TM-score" if promotions else "Best mean TM-score",
        change=change,
        revision_label=revision_label,
        promotions=_promotions(promotions, profiles) if promotions else "",
        cases=f'{record["total_cases"]:,}',
        score=f'{highlight["score"]:.7f}' if highlight else "—",
        winner=_revision(highlight["commit"]) if highlight else "Awaiting a valid result",
        credit=f'<div class="credit">{credit}</div>' if credit else "",
        panel=escape(featured),
        controls="\n".join(controls),
        sections="\n".join(sections),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--github", action="store_true", help="Resolve additional profiles using GitHub")
    args = parser.parse_args()
    board = json.loads(args.report.read_text(encoding="utf-8"))
    sys.stdout.buffer.write(render(board, github=args.github).encode("utf-8"))
