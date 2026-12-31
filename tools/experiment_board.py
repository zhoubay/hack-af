"""Project trusted measurements and live metadata without ingesting PR prose."""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

from tools import dev_branch, improve_contract, improve_publish, record_board, rounds, trial_links
from tools.attempts import require

NOTES = Path(__file__).resolve().parents[1] / "records/candidates.json"
PIN = "b6c2975af6889ec240f84deda19255a8ce9763a61265cedb93cac133d1aacf1d"
REPO = f"repos/{trial_links.PROJECT}"
LIMIT = 30


def notes():
    if NOTES.resolve(strict=True) != NOTES or not NOTES.is_file() or NOTES.stat().st_size > 65536:
        raise ValueError("Invalid candidate snapshot")
    raw = NOTES.read_bytes()
    require(sha256(raw).hexdigest() == PIN, "Check the candidate snapshot against its reviewed pin")
    return {n["pr"]: n for n in json.loads(raw)}


def _candidate(client, n, tip, note):
    """A bounded, read-only index. Full source verification happens on explicit selection."""
    path = f"{REPO}/pulls/{n}"
    pr = client.api(path)
    if pr["state"] != "open" or pr["base"]["ref"] != "dev":
        return None
    base, head = pr["base"]["sha"], pr["head"]["sha"]
    require(pr["number"] == n and pr["base"]["repo"]["full_name"].lower() == trial_links.PROJECT
            and improve_contract._oid(base) and improve_contract._oid(head), "Invalid PR metadata")
    count = pr["changed_files"]
    require(type(count) is int and 0 < count <= 324, "Inspect large changes separately")
    rows = []
    for page in range(1, (count + 99) // 100 + 1):
        rows.extend(client.api(f"{path}/files?per_page=100&page={page}"))
    require(len(rows) == count, "Incomplete PR file list")
    names = {s[k] for s in rows for k in ("filename", "previous_filename") if k in s}
    nested = {p.split("/")[2] for p in names if p.startswith(rounds.EXPERIMENTS + "/")}
    prefix = ""
    if nested:
        identifier, = nested
        prefix = rounds.experiment_path(identifier) + "/"
        require(all(p.startswith(prefix) for p in names) and prefix + "experiment.json" in names
                and all(row["status"] == "added" for row in rows), "Expected one new experiment")
    paths = {p.removeprefix(prefix) for p in names if p.startswith(prefix + "submission/")}
    latest = client.api(path)
    require(latest["head"]["sha"] == head and latest["base"]["sha"] == base
            and latest["state"] == "open" and latest["base"]["ref"] == "dev", "PR moved")
    if not paths:
        return None
    author = pr["user"]["login"]
    require(re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9-]{0,38}", author), "Invalid login")
    evidence = note if note and (note["base"], note["head"]) == (base, head) else None
    flags = []
    if nested:
        flags.append("experiment_snapshot")
    if base != tip:
        flags.append("check_base")
    if not evidence:
        flags.append("no_reviewed_measurement_for_version")
    available = isinstance(pr["head"].get("repo"), dict)
    if not available:
        flags.append("source_unavailable")
    # Do not export patches, titles, descriptions or arbitrary paths into the agent's brief.
    safe = sorted(p for p in paths if re.fullmatch("submission/[a-zA-Z0-9_./-]{1,128}", p))
    earlier = note if note and note["head"] == head and not evidence else None
    if earlier:
        flags.append("historical_baseline_only")
    return dict(pr=n, base=base, head=head, author=author, files=safe, file_count=len(paths),
                earlier_evidence=earlier,
                evidence=evidence, flags=flags, selector=f"{n}@{head}" if available else None,
                url=f"https://github.com/{trial_links.PROJECT}/pull/{n}", ranked=False)


def overview(repo, branch, numbers, client=None):
    ref = dev_branch.ref(branch, for_pr=True)
    try:
        board = record_board.summary(repo, ref)
    except (OSError, ValueError, subprocess.SubprocessError, RuntimeError):
        # The task list remains usable even in a shallow clone or a downloaded ZIP.
        board = {"status": "unavailable", "hint": "Check the local dev ref and receipts in a full clone."}
    curated = notes()
    result = {"local_branch": branch, "record_board": board,
              "candidates": [], "snapshot_only": client is None}
    if client is None:
        result["candidates"] = [dict(pr=n, head=note["head"], base=note["base"], author=note["author"],
                                      evidence=note, ranked=False, selector=None, flags=["offline_snapshot"])
                                for n, note in curated.items()]
        return result
    tip = client.api(f"{REPO}/git/ref/heads/dev")["object"]["sha"]
    require(improve_contract._oid(tip), "Invalid upstream tip")
    result.update(upstream_tip=tip, checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  local_matches_upstream=board.get("current", {}).get("commit") == tip,
                  not_inspected=numbers[LIMIT:])
    for n in numbers[:LIMIT]:
        try:
            item = _candidate(client, n, tip, curated.get(n))
        except (ValueError, KeyError, TypeError, AttributeError, improve_publish.PublishError):
            result["not_inspected"].append(n)
            continue
        if item:
            result["candidates"].append(item)
    for item in result["candidates"]:
        item["shared_files_with"] = [other["pr"] for other in result["candidates"]
                                     if other is not item and set(other["files"]).intersection(item["files"])]
    return result
