"""Rank the validated, integrated evaluations produced by tools.history.build."""
from __future__ import annotations

from tools import record_board, tiers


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
            panels[name]["rows"].append({
                "rank": None, "version_index": index, "commit": version["commit"],
                "contributors": version["contributors"], "prs": version["prs"],
                "score": result["score"], "valid_rate": result["valid_rate"],
                "valid_cases": round(result["valid_rate"] * result["total_cases"]),
                "kind": result["kind"], "measured_commit": result["measured_commit"],
                "submission_sha256": version["submission_sha256"],
                "receipt_sha256": result["receipt_sha256"],
            })
    for panel in panels.values():
        _rank(panel)
    return {"format": 1, "tip": versions[-1]["commit"] if versions else None,
            "revision_count": len(versions),
            "measured_count": sum(bool(row["evaluations"]) for row in versions),
            "tiers": list(boards.values()), "record_board": record_board.build(history),
            "promotions": history.get("promotions", [])}


def markdown(board, escape_cell):
    """Render a portable table with links into the accompanying timeline."""
    lines = ["# hack-af · Public development leaderboard", ""]
    if board.get("promotions"):
        lines += ["## Full promotions · newest first", "",
                  "Each gain compares two fully valid sets of predictions from one 1,000-case run. "
                  "Rankings remain separate for each configuration.", "",
                  "| PR | Revision | Base | Candidate | Paired gain | Run |",
                  "| --- | --- | ---: | ---: | ---: | --- |"]
        for row in reversed(board["promotions"]):
            lines.append(f"| #{row['prs'][0]} | {row['commit'][:12]} | {row['base_score']:.7f} | "
                         f"{row['score']:.7f} | {row['delta']:+.7f} | {row['run']} |")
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
                people = escape_cell(", ".join(row["contributors"])) or "—"
                prs = ", ".join(f"`#{pr}`" for pr in row["prs"]) or "—"
                revision = f"[`{row['commit'][:12]}`](history.html#v{row['version_index']})"
                lines.append(f"| {rank} | {revision} | {row['score']:.6f} | "
                             f"{row['valid_cases']}/{size} | {prs} | {people} |")
    return "\n".join(lines) + "\n"
