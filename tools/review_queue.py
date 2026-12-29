"""Read the board, preview archive changes and check the source again before publishing."""
from __future__ import annotations

import argparse
import ast
from collections import Counter
from difflib import unified_diff
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools import attempt_archive as archive, attempts, community, improve_publish, static_review
from tools.attempts import require


def keys(record):
    """Same identity rules as attempts.ordered, also applied across unpinned comments."""
    yield ("attempt", record["attempt_id"])
    if record.get("kind") == "static_review":
        content = {k: v for k, v in record.items() if k not in attempts.SOURCE | {"attempt_id"}}
        yield ("static", record["author_id"], sha256(attempts.encode(content)).digest())
    if "trial_id" in record["evidence"]:
        yield ("trial", record["evidence"]["trial_id"])


def boards(client):
    tasks = community._catalog()
    _, found = community._issues(client, tasks)
    for task in tasks:
        opened = found.get(task, [])
        if len(opened) != 1 or opened[0].get("locked") is not False:
            yield task, None, []
            continue
        issue = attempts.number(opened[0]["number"])
        comments = community._rows(client, f"{community.ISSUES}/{issue}/comments")
        yield task, issue, comments


def scan(client, baselines, reviewed):
    """Only trusted task IDs, identifiers, digests and fixed reasons leave this function."""
    previous = {x["comment"]: x for x in reviewed}
    seen = {k: x["comment"] for x in reviewed for k in keys(x)}
    valid, entries, unavailable = [], [], []
    seen_ids = set()
    for task, issue, comments in boards(client):
        if issue is None:
            unavailable.append(task)
            continue
        for comment in comments:
            cid = attempts.number(comment["id"])
            require(cid not in seen_ids, "Board changed during pagination. Refresh the queue.")
            seen_ids.add(cid)
            if community._event(comment, task, issue):
                continue
            body = comment.get("body") or ""
            row = attempts.from_comment(comment, task, issue)
            if not row and cid not in previous and not body.lstrip().startswith(
                    (attempts.MARK, "### hack-af static review", "## " + task + " ")):
                continue  # A normal discussion is not a failed submission.
            entry = dict(task=task, issue=issue, comment=cid)
            entries.append(entry)
            if cid in previous:
                entry.update(status="archived" if row == previous[cid] else "source-changed")
            elif not row:
                edited = comment.get("updated_at") != comment.get("created_at")
                entry.update(status="needs-format", reason="edited" if edited else "template")
            elif row["base_commit"] not in baselines:
                entry.update(status="needs-evidence", reason="baseline")
            elif any(k in seen for k in keys(row)):
                entry.update(status="duplicate", original=next(seen[k] for k in keys(row) if k in seen))
            else:
                try:
                    # Parent records must already be pinned, even in a multi-comment batch.
                    attempts.ordered([*reviewed, row])
                except ValueError:
                    entry.update(status="needs-evidence", reason="parent")
                    continue
                try:
                    if row.get("kind") == "static_review":
                        static_review.verify_sources(ROOT, row)
                    else:
                        archive._verify_pr(client, row)
                except ValueError:
                    entry.update(status="needs-evidence", reason="reference")
                    continue
                valid.append((row, entry))

    # Collisions in a batch cannot choose the winner by the order of API responses.
    counts = Counter(k for row, _ in valid for k in keys(row))
    for row, entry in valid:
        if any(counts[k] > 1 for k in keys(row)):
            entry.update(status="conflict", reason="duplicate-in-queue")
        else:
            entry.update(status="pending", attempt=row["attempt_id"],
                         digest=sha256(attempts.encode(row)).hexdigest())
    entries.sort(key=lambda e: (e["status"] != "pending", e["task"], e["comment"]))
    return dict(entries=entries, unavailable=unavailable)


def markdown(queue):
    lines = ["# Research review queue", "",
             "Pending means the automated checks passed. Review the linked evidence before approval.",
             "", "| Task | Source | State | Check |", "|---|---|---|---|"]
    details = []
    for item in queue["entries"]:
        task, issue, cid = (item[k] for k in ("task", "issue", "comment"))
        url = f"https://github.com/{community.PROJECT}/issues/{issue}#issuecomment-{cid}"
        info = item.get("reason", item.get("attempt", item.get("original", "—")))
        lines.append(f"| {task} | [#{issue} / {cid}]({url}) | {item['status']} | {info} |")
        if item["status"] == "pending":
            details.append(f"- {cid} → `{item['digest']}`")
    if queue["unavailable"]:
        lines += ["", "No unique open, unlocked board for " + ", ".join(queue["unavailable"])]
    if details:
        lines += ["", "## Digests for manual review", ""] + details
    return "\n".join(lines) + "\n"


def pin_source(source, existing, key, digest):
    """Only rewrite the single literal REVIEWED mapping, never interpolate comment prose."""
    matches = [x for x in ast.parse(source).body if isinstance(x, ast.Assign)
               and len(x.targets) == 1 and isinstance(x.targets[0], ast.Name)
               and x.targets[0].id == "REVIEWED"]
    require(len(matches) == 1, "Inspect the pin declaration")
    node = matches[0]
    require(isinstance(node.value, ast.Dict) and ast.literal_eval(node.value) == existing
            and key not in existing and attempts.valid_id(key) and re.fullmatch("[a-f0-9]{64}", digest),
            "Unexpected pin or declaration")
    lines = source.splitlines(True)
    data = json.dumps({**existing, key: digest}, sort_keys=True, indent=4)
    lines[node.lineno - 1:node.end_lineno] = ["REVIEWED = " + data + "\n"]
    return "".join(lines)


def prepare(client, queue, comment, digest):
    require(re.fullmatch("[a-f0-9]{64}", digest), "Expected a preview digest")
    selected = [e for e in queue["entries"] if e["comment"] == comment
                and e["status"] == "pending" and e["digest"] == digest]
    require(len(selected) == 1, "Not a unique pending comment with this digest")
    item = selected[0]
    # Re-read the issue, author, evidence and comment. stage() is in preview mode.
    live = archive.stage(client, item["task"], item["issue"], comment)
    row, key = live["record"], item["attempt"]
    raw = attempts.encode(row)
    require(live["sha256"] == digest == sha256(raw).hexdigest() and row["attempt_id"] == key,
            "Source changed. Repeat review.")
    original = (ROOT / "tools/attempts.py").read_text(encoding="utf-8")
    updated = pin_source(original, attempts.REVIEWED, key, digest)
    pins = unified_diff(original.splitlines(True), updated.splitlines(True),
                        "a/tools/attempts.py", "b/tools/attempts.py")
    record = unified_diff([], raw.decode().splitlines(True), "/dev/null", f"b/records/attempts/{key}.json")
    return "".join(pins) + "".join(record)


def rehearse(client, queue):
    """Exercise the ordinary preview on one pending entry in a disposable checkout."""
    item = next((row for row in queue["entries"] if row["status"] == "pending"), None)
    if item is None:
        print("No pending entries to rehearse.", file=sys.stderr)
        return ""
    print(f"Rehearsing {item['task']} comment {item['comment']} ({item['attempt']}).",
          file=sys.stderr)
    return prepare(client, queue, item["comment"], item["digest"])


def verify_pinned(queue, reviewed, comment, digest):
    """After patching, require both a matching archive and an unchanged online source."""
    require(any(e["comment"] == comment and e["status"] == "archived" for e in queue["entries"]),
            "Comment edited, missing or no longer on an available board")
    require(any(r["comment"] == comment and sha256(attempts.encode(r)).hexdigest() == digest
                for r in reviewed), "Unexpected archived digest")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--json", action="store_true")
    group.add_argument("--rehearse", action="store_true",
                       help="Write the first pending preview patch to stdout for an isolated test")
    group.add_argument("--prepare", nargs=2, metavar=("COMMENT_ID", "REVIEWED_SHA256"))
    group.add_argument("--verify-pinned", nargs=2, metavar=("COMMENT_ID", "REVIEWED_SHA256"))
    args = parser.parse_args()
    client = improve_publish.GitHub()
    reviewed = attempts.reviewed()
    queue = scan(client, set(archive._baseline("origin/dev")), reviewed)
    if args.rehearse:
        output = rehearse(client, queue)
    elif args.prepare or args.verify_pinned:
        cid, digest = args.prepare or args.verify_pinned
        require(re.fullmatch("[1-9][0-9]{0,18}", cid), "Invalid comment ID")
        if args.verify_pinned:
            return verify_pinned(queue, reviewed, attempts.number(int(cid)), digest)
        output = prepare(client, queue, attempts.number(int(cid)), digest)
    else:
        output = json.dumps(queue, indent=2) + "\n" if args.json else markdown(queue)
    sys.stdout.buffer.write(output.encode())


if __name__ == "__main__":
    main()
