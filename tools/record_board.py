"""One reviewed full panel, projected from integrated first-parent measurements."""
from __future__ import annotations

from html import escape
from pathlib import Path

from tools import evidence, lineage, paired, revisions, tiers


FULL = tiers.SIZES["full"]
PIN = Path(__file__).resolve().parents[1] / "records/full-panel.json"
SETTINGS_SHA256 = "c11379833b6dc90f4660fcdfea9eacad12c9b43ab02bef706abfdfd8acc88dfc"


def settings():
    """Use the trusted tool's pin even when reviewing another working tree."""
    if PIN.resolve(strict=True) != PIN or not PIN.is_file() or PIN.stat().st_size > 4096:
        raise ValueError("Expected a bounded full-panel configuration")
    data = paired._json(PIN.read_text(encoding="utf-8"))
    if paired._settings(data) != data or evidence.fingerprint(data) != SETTINGS_SHA256:
        raise ValueError("Unreviewed full-panel configuration")
    return data


def build(history, configuration=None):
    """Reuse history._classify decisions, including its tie tolerance and record order."""
    config = settings() if configuration is None else configuration
    panel = f"dev{FULL}-{evidence.fingerprint(config)[:12]}"
    group = history["panels"].get(panel)
    if group is not None and group["settings"] != config:
        raise ValueError("Full-panel configuration mismatch")
    current, records, by_commit, latest = None, [], {}, {}
    for index, row in enumerate(history["versions"]):
        submission = row["submission_sha256"]
        current = {"commit": row["commit"], "submission_sha256": submission, "score": None,
                   "status": "pending", "same_source_commit": latest.get(submission)}
        # Per-version compatibility fields can contain the quick score even on a full run.
        for result in row["evaluations"]:
            if result["panel"] != panel or result["tier"] != "full" or result["total_cases"] != FULL:
                continue
            if group is None:
                raise ValueError("Missing full-panel configuration")
            if result["valid_rate"] != 1:
                current["status"] = "invalid"
                continue
            current.update(score=result["score"], status="recorded", same_source_commit=None)
            latest[submission] = row["commit"]
            parent = by_commit.get(row["parents"][0]) if row["parents"] else None
            by_commit[row["commit"]] = result
            if result["kind"] not in ("baseline", "record"):
                continue
            # A registered parent can have a different receipt from the paired PR run.
            # Never manufacture a paired improvement from two independent reports.
            paired_parent = (parent is not None and result.get("side") == "candidate"
                             and result.get("base_commit") == row["parents"][0]
                             and parent.get("side") == "base" and result.get("comparison_sha256") is not None
                             and result["comparison_sha256"] == parent.get("comparison_sha256"))
            records.append({
                "commit": row["commit"], "version_index": index, "submission_sha256": submission,
                "date": row["date"], "contributors": row["contributors"], "prs": row["prs"],
                "number": result["number"], "score": result["score"],
                "receipt_sha256": result["receipt_sha256"], "measured_commit": result["measured_commit"],
                "parent_commit": row["parents"][0] if row["parents"] else None,
                "delta_vs_parent": result["score"] - parent["score"] if parent else None,
                "paired_parent": paired_parent, "delta_vs_prior_best": result["delta"],
            })
    return {"panel": panel, "settings": config, "total_cases": FULL, "current": current,
            "latest_promotion": history["promotions"][-1] if history.get("promotions") else None,
            "baseline": records[0] if records else None, "best": records[-1] if records else None,
            "record_count": max(0, len(records) - 1), "records": records}


def _summary_rows(repo, line):
    """Read only the tip and full receipts for brief. No checkout or candidate execution.

    The portable view verifies the ledger, case evidence and source bytes. The Linux
    history build additionally audits and repackages every historical submission.
    """
    from tools import experiment_archive, history, promotions

    def bind(row, receipt, files):
        source = receipt.get("source") if isinstance(receipt, dict) else None
        if (not isinstance(source, dict) or set(source) != set(evidence.DIGESTS)
                or not paired._matches(evidence.HASH, source["archive_sha256"])):
            raise ValueError("Missing full-panel source hashes")
        experiment_archive._check_source(source, files)
        row.update(source)

    positions = {oid: i for i, oid in enumerate(line)}
    ledger = {}
    changed = revisions._git(repo, "rev-list", "--first-parent", "--reverse", line[-1],
                             "--", *history.LEDGERS).decode().splitlines()
    for oid in changed:
        entries = history._entries(repo, oid)
        if any(entries.get(key) != obj for key, obj in ledger.items()):
            raise ValueError("Committed evidence cannot be replaced or removed")
        if any(positions.get(commit, len(line)) >= positions[oid] for commit, _ in entries):
            raise ValueError("Evidence must reference an earlier first-parent revision")
        ledger = entries
    rows, panels, promoted = [], {}, []
    for oid in line:
        blob = ledger.get((oid, FULL))
        if not blob and oid != line[-1]:
            continue
        row = lineage.metadata(repo, oid)
        files = experiment_archive._files(repo, oid)
        row["evaluations"] = []
        if blob:
            receipt = paired._json(revisions._git(repo, "cat-file", "blob", blob).decode())
            bind(row, receipt, files)
            result = history._classify(row, receipt, FULL, panels)
            row["evaluations"].append(result)
            if (oid, "promotion") in ledger:
                raw = revisions._git(repo, "cat-file", "blob", ledger[oid, "promotion"])
                note = paired._json(raw.decode("utf-8"))
                if not row["parents"] or not isinstance(note, dict):
                    raise ValueError("Invalid promotion")
                parent = lineage.metadata(repo, row["parents"][0])
                bind(parent, note.get("base"), experiment_archive._files(repo, parent["commit"]))
                promoted.append(promotions.summarize(note, row, parent, result, receipt["settings"]))
        else:
            row["submission_sha256"] = experiment_archive.submission_digest(files)
        rows.append(row)
    return {"versions": rows, "panels": panels, "promotions": promoted}


def summary(repo, tip):
    """Compact offline view at one exact ref. Require complete history for ranking."""
    line = lineage.first_parent(repo, None, tip)
    board = build(_summary_rows(repo, line))
    for row in board.pop("records"):
        row.pop("version_index")
    return board


def _status(board):
    row = board["current"]
    if not row:
        return "No integrated revision."
    if row["status"] == "recorded":
        return f"Registered mean TM-score {row['score']:.7f}."
    if row["status"] == "invalid":
        return "Incomplete validity. This revision is unranked."
    same = row["same_source_commit"]
    return "Receipt pending." + (f" Same predictor as measured revision {same[:12]}." if same else "")


def _delta(value):
    return "—" if value is None else f"{value:+.7f}"


def markdown(board, escape_cell):
    lines = ["## Reference configuration · 1,000 cases", "",
             f"Selected configuration `{board['panel']}` · [Configuration](leaderboard.json)", ""]
    tip = board["current"]
    if tip:
        lines.extend([f"Snapshot `{tip['commit']}` · {_status(board)}",
                      f"Submission SHA-256 `{tip['submission_sha256']}`", ""])
    best = board["best"]
    if not best:
        return "\n".join(lines + ["Awaiting the first fully valid, registered baseline."])
    lines.extend([f"**Best mean TM-score {best['score']:.7f}** · `{best['commit']}`", "",
                  "| Record | Revision | Mean TM | Δ vs registered parent | Δ vs prior best | Contributors |",
                  "| ---: | --- | ---: | ---: | ---: | --- |"])
    for entry in reversed(board["records"]):
        lines.append(f"| {entry['number']} | [`{entry['commit'][:12]}`](history.html#v{entry['version_index']}) "
                     f"| {entry['score']:.7f} | {_delta(entry['delta_vs_parent'])} "
                     f"| {_delta(entry['delta_vs_prior_best'])} | {escape_cell(', '.join(entry['contributors']))} |")
    return "\n".join(lines + ["", "Record 0 is the baseline. Parent differences use registered "
                              "scores and can span separate runs. Cite the commit and configuration."])


def html(board):
    panel = escape(board["panel"])
    tip, best = board["current"], board["best"]
    heading = '<section class="board standings" id="full-record">'
    if latest := board.get("latest_promotion"):
        heading += (f'<h2>Latest registered Full promotion · #{latest["prs"][0]}</h2>'
                    f'<p>Mean TM-score <strong>{latest["score"]:.7f}</strong> · '
                    f'{latest["delta"]:+.7f} vs base in the same run · '
                    f'<code>{escape(latest["panel"])}</code></p>')
    heading += f'<h2>Reference configuration · 1,000 cases</h2><p><code>{panel}</code></p>'
    if tip:
        heading += (f'<h3>Snapshot <code>{escape(tip["commit"][:12])}</code></h3>'
                    f'<p>{escape(_status(board))}</p><details><summary>Predictor and panel</summary>'
                    f'<p>Commit <code>{escape(tip["commit"])}</code></p>'
                    f'<p>Submission SHA-256 <code>{escape(tip["submission_sha256"])}</code></p>'
                    + "".join(f"<p>{escape(key)} <code>{escape(str(value))}</code></p>"
                              for key, value in board["settings"].items()) + '</details>')
    if not best:
        return heading + '<p>Awaiting the first fully valid, registered baseline.</p></section>'
    rows = []
    for entry in reversed(board["records"]):
        people = escape(", ".join(entry["contributors"]))
        rows.append(f'<tr><th scope="row">{int(entry["number"])}</th>'
                    f'<td><a href="#v{int(entry["version_index"])}"><code>{escape(entry["commit"][:12])}</code></a></td>'
                    f'<td>{people}</td><td>{entry["score"]:.7f}</td>'
                    f'<td>{_delta(entry["delta_vs_parent"])}</td>'
                    f'<td>{_delta(entry["delta_vs_prior_best"])}</td></tr>')
    return (heading + f'<h3>Best mean TM-score <strong>{best["score"]:.7f}</strong></h3>'
            '<div class="table-scroll" tabindex="0"><table><thead><tr>'
            '<th>Record</th><th>Revision</th><th>Contributors</th><th>Mean TM</th>'
            '<th>Δ vs registered parent</th><th>Δ vs prior best</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>'
            '<p>Record 0 is the baseline. Parent differences use registered scores and can span '
            'separate runs. Cite the commit and configuration.</p></section>')
