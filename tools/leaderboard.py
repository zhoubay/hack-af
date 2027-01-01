"""Rank the validated, integrated evaluations produced by tools.history.build."""
from __future__ import annotations

import re

from tools import open_credit, record_board, tiers
from tools.cloud_client import PROJECT, SPONSOR_ISSUE


TIE_TOLERANCE = 1e-12


def _rank(panel):
    """Use competition ranks (1, 1, 3). Preserve integration order for equal scores."""
    rows = panel["rows"]
    rows.sort(key=lambda row: (row["valid_rate"] != 1, -row["score"]))
    ranked = 0
    anchor = None
    for row in rows:
        if row["valid_rate"] != 1:
            break
        ranked += 1
        # Compare to the highest score at this rank to avoid chaining near ties.
        if anchor is None or anchor["score"] > row["score"] + TIE_TOLERANCE:
            anchor = row
            row["rank"] = ranked
        else:
            row["rank"] = anchor["rank"]
    panel["ranked_count"] = ranked
    panel["best_score"] = rows[0]["score"] if ranked else None


def build(history):
    """Keep every validated receipt on its own panel, including failed predictions."""
    versions = history["versions"]
    # Decorate only the existing promotion and its matching panel row. A Quick
    # experiment is never a measurement here, even if the scores happen to match.
    promotions = [dict(row) for row in history.get("promotions", [])]
    credits = open_credit.attributions(history) if promotions else {}
    archives = {v["commit"]: v["experiment_prs"] for v in versions if v.get("experiment_prs")}
    promoted = {}
    for row in promotions:
        if row["commit"] in archives:
            row["experiment_prs"] = archives[row["commit"]]
        if row["commit"] in credits:
            row["attribution"] = credits[row["commit"]]
            promoted[row["commit"], row["panel"]] = row["attribution"]
    boards = {name: {"tier": name, "total_cases": count, "panels": []}
              for name, count in tiers.SIZES.items()}
    panels = {}
    for index, version in enumerate(versions):
        for result in version["evaluations"]:
            name = result["panel"]
            if name not in panels:
                # History has checked the settings digest and rejected collisions.
                panel = {"panel": name, "settings": history["panels"][name]["settings"], "rows": []}
                boards[result["tier"]]["panels"].append(panel)
                panels[name] = panel
            entry = {
                "rank": None, "version_index": index, "commit": version["commit"],
                "contributors": version["contributors"], "prs": version["prs"],
                "score": result["score"], "valid_rate": result["valid_rate"],
                "valid_cases": round(result["valid_rate"] * result["total_cases"]),
                "kind": result["kind"], "measured_commit": result["measured_commit"],
                "submission_sha256": version["submission_sha256"],
                "receipt_sha256": result["receipt_sha256"],
            }
            if version["commit"] in archives:
                entry["experiment_prs"] = archives[version["commit"]]
            if result["tier"] == "full" and (version["commit"], name) in promoted:
                entry["attribution"] = promoted[version["commit"], name]
            panels[name]["rows"].append(entry)
    for panel in panels.values():
        _rank(panel)
    return {"format": 1, "tip": versions[-1]["commit"] if versions else None,
            "revision_count": len(versions),
            "measured_count": sum(bool(row["evaluations"]) for row in versions),
            "tiers": list(boards.values()), "record_board": record_board.build(dict(history, promotions=promotions)),
            "promotions": promotions}


def reviewed_roles(row):
    """Share role labels and fixed-host experiment URLs between both renderers."""
    if credit := row.get("attribution"):
        for method in credit["methods"]:
            quick = method["quick"]
            if re.fullmatch(r"Q[1-9][0-9]{0,18}", quick):
                yield "Method source", method, f"https://github.com/{PROJECT}/issues/{SPONSOR_ISSUE}#issuecomment-{quick[1:]}"
        yield "Implementation", credit["implementation"], None
        if "integration" in credit:
            yield "Integration", credit["integration"], None


def experiment_link(row, source):
    """Offline builds can identify the implementation without guessing a GitHub login."""
    prs = row.get("experiment_prs", [])
    if len(prs) == 1 and type(prs[0]) is int and prs[0] > 0:
        return f"experiment #{prs[0]}", f"https://github.com/{PROJECT}/pull/{prs[0]}"
    if not re.fullmatch("[0-9a-f]{40}", source):
        raise ValueError("Expected a verified experiment commit")
    return f"experiment {source[:12]}", f"https://github.com/{PROJECT}/commit/{source}"


def _people(row, escape_cell):
    lines, credited = [], set()
    for role, person, url in reviewed_roles(row):
        if source := person.get("experiment_merge"):
            label, link = experiment_link(row, source)
            lines.append(f"**{role}** [{label}]({link}) · {escape_cell(person['reason'])}")
            continue
        credited.add(person["contributor"].casefold())
        link = f" ([{person['quick']}]({url}))" if url else ""
        lines.append(f"**{role}** {escape_cell(person['contributor'])} · {escape_cell(person['reason'])}{link}")
    others = [name for name in row.get("contributors", []) if name.lstrip("@").casefold() not in credited]
    if others:
        lines.append(("**Other contributors** " if lines else "") + escape_cell(", ".join(others)))
    return "<br>".join(lines) or "—"


def markdown(board, escape_cell):
    """Render a portable table with links into the accompanying timeline."""
    lines = ["# hack-af · Public development leaderboard", ""]
    if board.get("promotions"):
        lines += ["## Full promotions · newest first", "",
                  "Each gain compares two fully valid sets of predictions from one 1,000-case run. "
                  "Rankings remain separate for each configuration.", "",
                  "| PR | Revision | Base | Candidate | Paired gain | Run | Reviewed roles |",
                  "| --- | --- | ---: | ---: | ---: | --- | --- |"]
        for row in reversed(board["promotions"]):
            sources = "".join(f" · experiment #{pr}" for pr in row.get("experiment_prs", []))
            lines.append(f"| #{row['prs'][0]}{sources} | {row['commit'][:12]} | {row['base_score']:.7f} | "
                         f"{row['score']:.7f} | {row['delta']:+.7f} | {row['run']} | {_people(row, escape_cell)} |")
        lines.append("")
    lines += [
        record_board.markdown(board["record_board"], escape_cell), "",
        "## All panels", "",
        f"Revisions with committed measurements · {board['measured_count']} of {board['revision_count']}",
        "",
        "A revision ranks only when all cases are valid. Ties share a rank within each panel.",
        "Time limits are per prediction. Receipts omit measured runtimes.", "",
        "[Version history](history.html) · [Settings and evidence digests](leaderboard.json)",
    ]
    for tier in board["tiers"]:
        size = tier["total_cases"]
        lines.extend(["", f"## {tier['tier'].title()} · {size:,} cases"])
        if not tier["panels"]:
            lines.extend(["", "No committed measurements for this tier yet."])
        for panel in tier["panels"]:
            best = panel["best_score"]
            label = "No eligible score" if best is None else f"Best mean fixed TM-score **{best:.6f}**"
            settings = panel["settings"]
            lines.extend([
                "", f"### `{panel['panel']}`", "",
                f"{label} · {panel['ranked_count']} of {len(panel['rows'])} ranked "
                f"· {settings['timeout_sec']} s limit per prediction · seed {settings['seed']}", "",
                "| Rank | Revision | Mean fixed TM-score | Valid cases | PRs | Contributors |",
                "| ---: | --- | ---: | ---: | --- | --- |",
            ])
            for row in panel["rows"]:
                rank = row["rank"] if row["rank"] is not None else "Unranked"
                people = _people(row, escape_cell)
                prs = ", ".join(f"`#{pr}`" for pr in row["prs"]) or "—"
                revision = f"[`{row['commit'][:12]}`](history.html#v{row['version_index']})"
                lines.append(f"| {rank} | {revision} | {row['score']:.6f} | "
                             f"{row['valid_cases']}/{size} | {prs} | {people} |")
    return "\n".join(lines) + "\n"
