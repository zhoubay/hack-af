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

from tools import leaderboard, leaderboard_profiles, open_credit, trial_links


def _revision(oid):
    return f"<code>{escape(oid[:12])}</code>"


def _account(login, name=""):
    if (isinstance(login, str) and len(login) <= 39
            and re.fullmatch(r"[A-Za-z0-9](?:-?[A-Za-z0-9])*", login)):
        label = escape(name or f"@{login}")
        return f'<a href="https://github.com/{login}" title="@{login}">{label}</a>'


def _contributors(row, profiles):
    # Display names in Git history are neither unique nor necessarily public.
    people = {}
    archive_authors = {}
    for profile in profiles.get(row["commit"], []):
        login = profile.get("login")
        name = " ".join((profile.get("name") or "").split())
        if "@" in name:
            name = ""
        if login is None and name:
            people.setdefault((None, name), escape(name))
        elif account := _account(login, name):
            people.setdefault(login.lower(), account)
            if source := profile.get("experiment_merge"):
                archive_authors[source] = login
    roles = []
    for role, person, url in leaderboard.reviewed_roles(row):
        login = person["contributor"]
        if source := person.get("experiment_merge"):
            login = archive_authors.get(source)
            if not login:
                label, link = leaderboard.experiment_link(row, source)
                roles.append(f'<div><b>{role}</b> <a href="{link}">{label}</a> · {escape(person["reason"])}</div>')
                continue
        if login == open_credit.INTEGRATION_APP[1]:
            roles.append(f'<div><b>{role}</b> {escape(login)} · {escape(person["reason"])}</div>')
        elif account := _account(login):
            profile = people.pop(login.lower(), account)
            link = f' (<a href="{url}">{person["quick"]}</a>)' if url else ""
            roles.append(f'<div><b>{role}</b> {profile} · {escape(person["reason"])}{link}</div>')
    others = ", ".join(people.values())
    if others and roles:
        roles.append(f"<div><b>Other contributors</b> {others}</div>")
    return "".join(roles) or others


def _pulls(row):
    def links(values):
        numbers = dict.fromkeys(pr for pr in values if type(pr) is int and pr > 0)
        return ", ".join(f'<a href="https://github.com/{trial_links.PROJECT}/pull/{pr}">#{pr}</a>'
                         for pr in numbers)
    sources = links(row.get("experiment_prs", []))
    return links(row["prs"]) + (" · experiment " + sources if sources else "")


def _promotions(promotions, profiles, size):
    """Only audited, fully valid pairs are included, newest first."""
    if not promotions:
        return '<p class="empty">No Full promotions have been registered yet.</p>'
    rows = []
    for i, row in enumerate(reversed(promotions)):
        panel = escape(row["panel"])
        latest = '<span class="badge">Latest</span>' if i == 0 else ""
        rows.append(
            f'<tr><th scope="row">{_pulls(row)}{latest}</th>'
            f'<td class="people">{_contributors(row, profiles) or "—"}</td>'
            f'<td data-label="Base">{row["base_score"]:.7f}</td>'
            f'<td data-label="Candidate">{row["score"]:.7f}</td>'
            f'<td data-label="Δ vs base">{row["delta"]:+.7f}</td>'
            f'<td class="end"><button type="button" aria-controls="details-{i}" '
            f'aria-expanded="true" aria-label="Details for revision {escape(row["commit"][:12])}">'
            '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg></button></td></tr>'
            f'<tr class="detail" id="details-{i}"><td colspan="6"><div class="facts">'
            f'<span>Revision {_revision(row["commit"])}</span>'
            f'<span>Configuration <code>{panel}</code></span>'
            f'<span>Valid cases <code>{size:,} / {size:,}</code></span>'
            '</div></td></tr>'
        )
    return f"""
<div class="box">
    <table aria-labelledby="promotions-title">
      <thead><tr><th>Pull request</th><th>Contributors</th><th>Base</th>
        <th>Candidate ↑</th><th>Δ vs base</th><th class="end" aria-label="Details"></th></tr></thead>
      <tbody>{"".join(rows)}</tbody>
    </table>
  </div>
  <p class="note">Each gain compares the candidate with its own base. Runner and scorer versions can differ between runs.</p>
"""


def render(board, *, github=False):
    """Publish one Full promotion history. Keep per-configuration ranks in the offline reports."""
    record = board["record_board"]
    promotions = board.get("promotions", [])
    highlight = promotions[-1] if promotions else record["best"]
    featured = record["panel"]
    profiles = leaderboard_profiles.load(board, github=github)
    credit = _contributors(highlight, profiles) if highlight else ""
    if promotions:
        featured = highlight["panel"]
        revision_label = f'Latest registered Full promotion · {_pulls(highlight)}'
        change = (f'<span><em>Δ {highlight["delta"]:+.7f}</em> vs base'
                  '<span class="extra"> in the same run</span></span>')
    else:
        revision_label, change = "Record revision", ""
        if highlight:
            credit = " · ".join(filter(None, (credit, _pulls(highlight))))
    # Pages publishes only index.html. Inline the local assets, never the private report.
    def asset(suffix):
        return Path(__file__).with_suffix(suffix).read_text(encoding="utf-8")

    return Template(asset(".html")).substitute(
        css=asset(".css"), script=asset(".js"), ribbon=asset(".svg"),
        project=trial_links.PROJECT,
        snapshot=_revision(board["tip"]) if board["tip"] else "—",
        score_label="Mean TM-score" if promotions else "Best mean TM-score",
        change=change,
        revision_label=revision_label,
        promotions=_promotions(promotions, profiles, record["total_cases"]),
        cases=f'{record["total_cases"]:,}',
        score=f'{highlight["score"]:.7f}' if highlight else "—",
        winner=_revision(highlight["commit"]) if highlight else "Awaiting a valid result",
        credit=f'<div class="credit">{credit}</div>' if credit else "",
        panel=escape(featured),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--github", action="store_true", help="Resolve additional profiles using GitHub")
    args = parser.parse_args()
    board = json.loads(args.report.read_text(encoding="utf-8"))
    sys.stdout.buffer.write(render(board, github=args.github).encode("utf-8"))
