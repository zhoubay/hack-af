"""Maintain reviewed development evidence and reconstruct a branch's evolution."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import evidence, leaderboard, lineage, paired, promotions, revisions, rules, tiers, timeline

LEDGER = Path("records/evidence")
LEDGERS = (LEDGER.as_posix(), promotions.LEDGER.as_posix())
# Keep the original 12-case filenames and use one canonical path per size.
SUFFIX = {size: "" if tier == "quick" else f".{size}" for tier, size in tiers.SIZES.items()}
SIZE_FOR_SUFFIX = {suffix: size for size, suffix in SUFFIX.items()}


def _encoded(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n"


def record(repo: Path, report: Path, revision: str, side: str):
    """Only create the proposed evidence file. A maintainer commits it separately."""
    oid = revisions.commit(repo, revision)
    if oid not in lineage.first_parent(repo, None, "HEAD"):
        raise ValueError("Only integrated first-parent revisions may be recorded")
    source, _ = evidence.inspect(repo, oid)
    receipt = evidence.from_comparison(report, side, oid, revisions.parents(repo, oid), source)
    evidence.validate(receipt, oid, revisions.parents(repo, oid), source)
    folder = repo / LEDGER
    if folder.resolve() != repo.resolve() / LEDGER:
        raise ValueError("The evidence directory cannot be a symlink")
    folder.mkdir(exist_ok=True, parents=True)
    name = folder / (oid + SUFFIX[len(receipt["cases"])] + ".json")
    raw = _encoded(receipt).encode()
    if len(raw) > evidence.MAX_RECEIPT:
        raise ValueError("Evidence exceeds the receipt size limit")
    if name.is_file() and not name.is_symlink() and name.read_bytes() == raw:
        return name, False
    if name.exists() or name.is_symlink():
        raise ValueError("A different result is already recorded for this revision and tier")
    with TemporaryDirectory(dir=folder) as tmp:
        staged = Path(tmp) / "receipt"
        staged.write_bytes(raw)
        os.link(staged, name)
    return name, True


def _tree(repo, oid):
    """Return object IDs so changes outside the predictor do not trigger a re-audit."""
    tree = revisions._git(repo, "ls-tree", "-z", oid, "--", "submission",
                          "rules/catalog.json", *LEDGERS)
    entries = {}
    for item in tree.split(b"\0"):
        if item:
            meta, path = item.split(b"\t", 1)
            entries[path.decode("ascii")] = meta
    return (entries.get("submission"), entries.get("rules/catalog.json")), tuple(entries.get(p) for p in LEDGERS)


def _entries(repo, oid):
    data = revisions._git(repo, "ls-tree", "-r", "-l", "-z", oid, "--", *LEDGERS)
    entries = {}
    for entry in data.split(b"\0"):
        if not entry:
            continue
        meta, path = entry.split(b"\t", 1)
        mode, kind, blob, size = meta.split()
        name = path.decode("ascii")
        match = re.fullmatch(r"records/evidence/(" + evidence.OID + r")(\.[0-9]+)?\.json", name)
        promotion = re.fullmatch(r"records/promotions/(" + evidence.OID + r")\.json", name)
        if mode != b"100644" or kind != b"blob" or int(size) > evidence.MAX_RECEIPT:
            raise ValueError("Expected a bounded, regular evidence file")
        if promotion:
            entries[promotion[1], "promotion"] = blob.decode("ascii")
        elif match and (match[2] or "") in SIZE_FOR_SUFFIX:
            entries[match[1], SIZE_FOR_SUFFIX[match[2] or ""]] = blob.decode("ascii")
        else:
            raise ValueError("Expected regular, bounded evidence JSON named by revision and tier")
    if any((rev, promotions.FULL) not in entries for rev, tier in entries if tier == "promotion"):
        raise ValueError("Missing corresponding Full candidate receipt")
    return entries


def _classify(row, receipt, size, panels):
    metrics = evidence.validate(receipt, row["commit"], row["parents"],
                                {k: row[k] for k in evidence.DIGESTS})
    if len(receipt["cases"]) != size:
        raise ValueError("Receipt filename does not match the measured panel")
    settings = receipt["settings"]
    key = f"dev{size}-" + evidence.fingerprint(settings)[:12]
    track = panels.setdefault(key, {"settings": settings, "best": None, "records": []})
    if track["settings"] != settings:
        raise ValueError("Configuration key collision")
    result = {**metrics, "panel": key, "tier": tiers.name_for_count(size), "total_cases": size,
              "kind": "evaluated", "number": None, "delta": None,
              "measured_commit": receipt["measured_commit"], "receipt_sha256": receipt["receipt_sha256"],
              "side": receipt["side"], "base_commit": receipt["base_commit"],
              "comparison_sha256": receipt["comparison_sha256"]}
    old = track["best"]
    if old is not None:
        result["delta"] = result["score"] - old
    if result["valid_rate"] == 1 and (old is None or result["score"] > old + leaderboard.TIE_TOLERANCE):
        result["kind"] = "baseline" if old is None else "record"
        result["number"] = len(track["records"])
        track["records"].append(row["commit"])
        track["best"] = result["score"]
    return result


def build(repo: Path, tip="HEAD"):
    rows = {}
    known, catalog, cache = {}, {}, {}
    prior_catalog, prior_submission = None, None
    previous = None
    for oid in lineage.first_parent(repo, None, tip):
        inputs, ledger = _tree(repo, oid)
        if ledger != previous:
            current = _entries(repo, oid)
            if any(current.get(key) != value for key, value in known.items()):
                raise ValueError("Committed evidence cannot be replaced or removed")
            if any(rev not in rows for rev, _ in current):
                raise ValueError("Evidence must reference an earlier first-parent revision")
            known, previous = current, ledger
        # A stale index can only be inherited. Reintroducing the same stale
        # bytes after removing them must pass through the first-parent check.
        key = inputs, prior_catalog == inputs[1]
        if key not in cache:
            cache[key] = evidence.inspect(repo, oid)
        source, updated = cache[key]
        status = rules.catalog_status(source["catalog_sha256"], updated)
        rows[oid] = {**lineage.metadata(repo, oid), **source,
                     "submission_changed": source["submission_sha256"] != prior_submission,
                     "catalog_status": status,
                     "rules": rules.changes(catalog, updated), "kind": "unscored",
                     "number": None, "panel": None, "score": None, "delta": None,
                     "valid_rate": None}
        catalog = updated or None
        prior_catalog, prior_submission = inputs[1], source["submission_sha256"]
    panels, promoted = {}, []
    for oid, row in rows.items():
        row["evaluations"] = []
        for size in sorted(SUFFIX):
            blob = known.get((oid, size))
            if blob is not None:
                receipt = paired._json(revisions._git(repo, "cat-file", "blob", blob).decode())
                result = _classify(row, receipt, size, panels)
                row["evaluations"].append(result)
                if size == promotions.FULL and (oid, "promotion") in known:
                    raw = revisions._git(repo, "cat-file", "blob", known[oid, "promotion"])
                    note = paired._json(raw.decode("utf-8"))
                    parent = rows[row["parents"][0]] if row["parents"] else None
                    promoted.append(promotions.summarize(note, row, parent, result, receipt["settings"]))
        if row["evaluations"]:
            # Legacy readers see the first available size, quick first.
            row.update(row["evaluations"][0])
    return {"format": 1, "panels": panels, "versions": list(rows.values()), "promotions": promoted}


def _escape(text):
    # Escape table syntax, HTML, links, mentions and formatting in Git-provided text.
    return "".join(f"&#{ord(c)};" if c in "\\|`_*~&<>[]!:$@#" else c for c in text)


def markdown(history):
    lines = ["# hack-af · Development history", "",
             "Each panel has its own best score. Only fully valid results can set a record.",
             "Unscored revisions retain their credits and rule changes. Scores are public development results.",
             "", "## Records", "",
             "| Panel | Record | Commit | Mean fixed TM | Δ vs previous best | Contributors |",
             "| --- | ---: | --- | ---: | ---: | --- |"]
    for row in history["versions"]:
        people = _escape(", ".join(row["contributors"]))
        for result in timeline.evaluations(row):
            if result["number"] is None:
                continue
            delta = "—" if result["delta"] is None else f"{result['delta']:+.6f}"
            lines.append(f"| {result['panel']} | {result['number']} | `{row['commit'][:12]}` | "
                         f"{result['score']:.6f} | {delta} | {people} |")
    lines += ["", "## All integrated revisions", "",
              "Submission changes cover all packaged files. Optional annotations use + for new, "
              "~ for modified and − for removed. Missing or stale annotations give no rule diff.", "",
              "| Date | Commit | Contribution | Authors | PRs | Submission | Catalog | Result |",
              "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for row in reversed(history["versions"]):
        changes = [prefix + key for category, prefix in
                   (("added", "+"), ("modified", "~"), ("removed", "−"))
                   for key in row["rules"][category]]
        people = _escape(", ".join(row["contributors"]))
        prs = ", ".join(f"#{pr}" for pr in row["prs"]) or "—"
        score = "<br>".join(
            f"{item['score']:.6f} · {item['valid_rate']:.1%} valid · {item['panel']}"
            for item in timeline.evaluations(row)) or "Unscored"
        state = {True: "changed", False: "unchanged"}.get(row.get("submission_changed"), "—")
        annotations = ", ".join(changes) or row.get("catalog_status", "—")
        lines.append(f"| {row['date'][:10]} | `{row['commit'][:12]}` | {_escape(row['subject'])} "
                     f"| {people} | {prs} | {state} | {annotations} | {score} |")
    return "\n".join(lines) + "\n"


def export(history, out):
    from tools import credit_page, credits

    if out.is_symlink() or out.exists() and not out.is_dir():
        raise ValueError("Expected a directory for generated reports")
    out.mkdir(parents=True, exist_ok=True)
    board = leaderboard.build(history)
    research = credits.build([row["commit"] for row in history["versions"]])
    files = {"history.json": _encoded(history), "history.md": markdown(history),
             "history.html": timeline.render(history, board),
             "contributors.html": credit_page.render(research),
             "contributors.json": _encoded(research),
             "leaderboard.json": _encoded(board),
             "leaderboard.md": leaderboard.markdown(board, _escape)}
    with TemporaryDirectory(dir=out) as tmp:
        for name, content in files.items():
            (Path(tmp) / name).write_text(content, encoding="utf-8")
        for name in files:
            (Path(tmp) / name).replace(out / name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=ROOT, help="Complete project checkout")
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("record", help="Propose one reviewed score from comparison.json")
    add.add_argument("--report", type=Path, required=True)
    add.add_argument("--revision", required=True)
    add.add_argument("--side", choices=("base", "candidate"), default="candidate")
    generate = sub.add_parser("build", help="Rebuild from committed files only")
    generate.add_argument("--tip", default="HEAD")
    generate.add_argument("--out", type=Path, default=ROOT / "build/history")
    args = parser.parse_args()
    try:
        if args.command == "record":
            path, created = record(args.repo, args.report, args.revision, args.side)
            print("Proposed" if created else "Unchanged", path)
        else:
            data = build(args.repo, args.tip)
            export(data, args.out)
            print(f"Revisions {len(data['versions'])} · Panels {len(data['panels'])}")
            print(args.out / "history.html")
            print(args.out / "contributors.html")
            print(args.out / "leaderboard.md")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
