"""Read the curated task board and coordinate time-limited, nonexclusive research claims."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools import attempts, improve_publish, trial_links


PROJECT = trial_links.PROJECT
OWNER = PROJECT.split("/")[0]
ISSUES = f"repos/{PROJECT}/issues"
TASKS = ROOT / "records/tasks.json"
TASKS_SHA256 = "21f15778f70c26fb71f04a8f4aba23792e969a062ee6896c30966aee0125c0eb"
TTL = timedelta(hours=1)
RENEW_WINDOW = timedelta(minutes=15)
ACTIONS = {
    "claim": "Working for one hour. Parallel approaches welcome.",
    "renew": "Continuing for one hour. Parallel approaches welcome.",
    "release": "Released my claim.",
}


def _catalog():
    # Treat the pinned file like the task template. Never read instructions from
    # GitHub prose, a candidate's checkout, or a user-supplied repository path.
    if TASKS.resolve(strict=True) != TASKS or not TASKS.is_file() or TASKS.stat().st_size > 65536:
        raise ValueError("Expected a regular task catalog")
    raw = TASKS.read_bytes()
    if hashlib.sha256(raw).hexdigest() != TASKS_SHA256:
        raise ValueError("Unreviewed task catalog")
    return {row["id"]: row for row in json.loads(raw)}


def task_spec(task):
    """Return one reviewed local assignment without dynamic issue data."""
    row = _catalog().get(task)
    if not row:
        raise ValueError("Unknown task. Run hack-af brief to list supported task IDs.")
    return row


def task_prompt(task):
    """Only reviewed local text can be passed to an offline research session."""
    row = task_spec(task)
    return f"{row['id']} — {row['title']}\n{row['prompt']}"


def issue_title(task):
    row = task_spec(task)
    return f"[Research] {row['id']} — {row['title']}"


def issue_body(task):
    """Markdown for an owner to review before opening an issue manually."""
    row = task_spec(task)
    return "\n".join([
        f"## {row['title']}", "", row["prompt"], "",
        "## How to participate", "",
        f"For a browser-only review, see the [task cards](https://github.com/{PROJECT}/blob/dev/docs/browser.md). "
        "Check for duplicates and post one evidence-backed comment here using the static review template. "
        "An agent needs permission to post on your behalf.", "",
        f"Run `bin/hack-af brief --online` to check for other attempts on `{task}`. "
        "Parallel approaches and independent replications are welcome.",
        f"Use `bin/hack-af claim {task}` to preview a coordination comment. "
        f"See the [collaboration guide](https://github.com/{PROJECT}/blob/dev/docs/community.md) "
        "for publishing, renewing and releasing a claim.", "",
        "Record the hypothesis, development baseline, evidence, limitations and next step. "
        "Label unverified observations clearly. Use only public development material. "
        "Keep credentials, private logs and raw traces out of this thread. "
        "Rule proposals go to `dev` for separate evaluation and review.",
    ])


def _number(value):
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError("Invalid GitHub identifier")
    return value


def _rows(client, path):
    separator = "&" if "?" in path else "?"
    for page in range(1, 11):
        rows = client.api(f"{path}{separator}per_page=100&page={page}")
        if not isinstance(rows, list) or len(rows) > 100:
            raise ValueError("Unexpected GitHub page")
        yield from rows
        if len(rows) < 100:
            return
    raise ValueError("Board exceeds pagination limit. Check GitHub before claiming.")


def _research_title(issue):
    user = issue.get("user") or {}
    if ("pull_request" not in issue and user.get("login", "").lower() == OWNER
            and issue.get("repository_url") == f"https://api.github.com/repos/{PROJECT}"):
        return issue.get("title")


def _body(task, action):
    return f"hack-af {task} — {ACTIONS[action]}\n\n<!-- hack-af-claim-v1 {task} {action} -->"


def _event(row, task, issue):
    """GitHub's actor and creation time are authoritative, never fields in free text."""
    if (row.get("issue_url") != f"https://api.github.com/{ISSUES}/{issue}"
            or row.get("updated_at") != row.get("created_at")):
        return None
    for action in ACTIONS:
        if row.get("body") == _body(task, action):
            try:
                created = datetime.strptime(row["created_at"], "%Y-%m-%dT%H:%M:%SZ")
                actor = _number(row["user"]["id"])
                return actor, created.replace(tzinfo=timezone.utc), _number(row["id"]), action
            except (KeyError, TypeError, ValueError):
                return None


def _active(client, task, issue, actor, now, *, pending=None):
    latest = {}
    for row in _rows(client, f"{ISSUES}/{issue}/comments"):
        if pending is not None:
            item = attempts.from_comment(row, task, issue)
            if item and item["attempt_id"] not in attempts.REVIEWED:
                pending.setdefault(item["attempt_id"], []).append(item)
        event = _event(row, task, issue)
        if event:
            who, at, number, action = event
            if who not in latest or (at, number) > latest[who][:2]:
                latest[who] = (at, number, action)
    now = now or datetime.now(timezone.utc)
    claims = []
    for who, (at, number, action) in sorted(latest.items()):
        if action != "release" and at <= now < at + TTL:
            claims.append({"author_id": who, "comment": number, "mine": who == actor,
                           "expires_at": (at + TTL).isoformat()})
    return claims


def _issues(client, tasks):
    # The GitHub issues API includes pull requests. Closed boards retire local
    # seeds for online selection. A new owner issue can reopen the same topic.
    titles = {issue_title(task): task for task in tasks}
    prs, boards = [], {}
    for row in _rows(client, ISSUES + "?state=all"):
        number = _number(row["number"])
        if "pull_request" in row:
            if row["state"] == "open":
                prs.append(number)
            continue
        task = titles.get(_research_title(row))
        if task is not None:
            opened = boards.setdefault(task, [])
            if row["state"] == "open":
                opened.append(row)
    return sorted(prs), boards


def brief(client=None, *, now=None):
    """Return sanitized task data without contacting GitHub unless given a host client."""
    from tools import credits

    tasks = _catalog()
    reviewed = attempts.reviewed()
    directory = credits.build(rows=reviewed)
    prs, boards = None, {}
    if client is not None:
        actor = _number(client.api("user")["id"])
        prs, boards = _issues(client, tasks)
    for task, item in tasks.items():
        item.update(issue=None, claims=[], status="offline" if client is None else "seed")
        # Independent auditors must read the source before consulting earlier conclusions.
        item["reviewed_attempts"] = [attempts.summary(row, pending=item["kind"] == "review")
                                     for row in reviewed if row["task"] == task]
        # Leave independent readers blind to earlier interpretations and decisions.
        if item["kind"] != "review":
            item["research_credits"] = [
                {k: work[k] for k in ("id", "author_id", "contributor", "pr", "roles", "references",
                                      "external_citations", "descendant_prs")}
                for work in directory["works"] if work["task"] == task]
        item["pending_attempts"] = []
        if task not in boards:
            continue
        rows = boards[task]
        if len(rows) != 1 or rows[0].get("locked") is not False:
            item["status"] = "unavailable"
            continue
        issue = rows[0]["number"]
        pending = {}
        claims = _active(client, task, issue, actor, now, pending=pending)
        item["pending_attempts"] = [attempts.summary(entries[0], pending=True)
                                    for entries in pending.values() if len(entries) == 1]
        status = "mine" if any(c["mine"] for c in claims) else "active" if claims else "available"
        item.update(issue=issue, claims=claims, status=status)
    priorities = ("mine", "available", "seed", "offline", "active")
    ranked = [task for status in priorities for task in tasks if tasks[task]["status"] == status]
    submission = next((task for task in ranked if tasks[task]["kind"] != "review"), None)
    # A review needs a live discussion to receive its comment. Keep the usual
    # priority within each group and allow a draft when only seeds remain.
    reviews = [task for task in ranked if tasks[task].get("static_review")]
    review = min(reviews, key=lambda task: tasks[task]["issue"] is None, default=None)
    return {"project": PROJECT, "mode": "offline" if client is None else "online",
            "tasks": list(tasks.values()), "open_prs": prs,
            "suggested_task": ranked[0] if ranked else None, "suggested_submission": submission,
            "suggested_review": review}


def claim(task, *, issue=None, action="claim", client=None, now=None):
    """Preview locally, or coordinate on the fixed project with an explicitly supplied client."""
    title = issue_title(task)
    if issue is not None:
        _number(issue)
    if action not in ACTIONS:
        raise ValueError("Unknown claim action")
    body = _body(task, action)
    result = dict(project=PROJECT, task=task, action=action, issue=issue, written=False)
    if client is None:
        return dict(result, status="preview", body=body, required_title=title)
    actor = _number(client.api("user")["id"])
    _, boards = _issues(client, {task})
    rows = boards.get(task, [])
    if len(rows) != 1 or rows[0].get("locked") is not False:
        raise ValueError(f"Need one open, unlocked owner issue titled '{title}'. "
                         "You can still use the offline brief without posting.")
    target = rows[0]["number"]
    if issue is not None and issue != target:
        raise ValueError("The specified issue does not match this task")
    result.update(issue=target, author_id=actor)
    claims = _active(client, task, target, actor, now)
    current = now or datetime.now(timezone.utc)
    mine = next((c for c in claims if c["mine"]), None)
    if action == "claim" and mine:
        return dict(result, status="already_active", expires_at=mine["expires_at"])
    if action == "release" and not mine:
        return dict(result, status="already_released")
    if action == "renew":
        if not mine:
            raise ValueError("No current claim. Use claim without --renew to start one.")
        if datetime.fromisoformat(mine["expires_at"]) > current + RENEW_WINDOW:
            return dict(result, status="renewal_not_due", expires_at=mine["expires_at"])

    # Revalidate after pagination and before writing. Never follow a server-supplied URL.
    path = f"{ISSUES}/{target}"
    live = client.api(path)
    if (_research_title(live) != title or _number(live["number"]) != target
            or live["state"] != "open" or live.get("locked") is not False):
        raise ValueError("Research issue changed. Refresh the online brief.")
    try:
        saved = client.api(path + "/comments", {"body": body})
        event = _event(saved, task, target)
        if not event or event[0] != actor or event[3] != action:
            raise ValueError
    except (AttributeError, TypeError, ValueError, improve_publish.PublishError):
        raise ValueError("Comment unconfirmed. Check hack-af brief --online before retrying.") from None
    return dict(result, status="published", written=True, comment=event[2],
                expires_at=None if action == "release" else (event[1] + TTL).isoformat())


def main():
    parser = argparse.ArgumentParser(prog="hack-af", description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    read = commands.add_parser("brief", allow_abbrev=False)
    read.add_argument("--online", action="store_true", help="Read the current GitHub board on this host")
    read.add_argument("--branch", default="origin/dev", help="Local dev ref for verified records, e.g. upstream/dev")
    post = commands.add_parser("claim", allow_abbrev=False)
    post.add_argument("task", help="Reviewed task ID, e.g. T001")
    post.add_argument("--issue", type=int, help="Require this issue number")
    action = post.add_mutually_exclusive_group()
    action.add_argument("--renew", dest="action", action="store_const", const="renew")
    action.add_argument("--release", dest="action", action="store_const", const="release")
    post.add_argument("--publish", action="store_true",
                      help="Allow a GitHub coordination comment. Default is an offline preview.")
    args = parser.parse_args()
    try:
        if args.command == "brief":
            from tools import experiment_board
            client = improve_publish.GitHub() if args.online else None
            tasks = brief(client)
            overview = experiment_board.overview(ROOT, args.branch, tasks["open_prs"], client)
            result = {**overview, **tasks}
        else:
            result = claim(args.task, issue=args.issue, action=args.action or "claim",
                           client=improve_publish.GitHub() if args.publish else None)
    except (ValueError, improve_publish.PublishError) as exc:
        parser.error(str(exc))
    except (AttributeError, KeyError, TypeError, OSError, RecursionError):
        parser.error("Cannot verify the task catalog or community board")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
