"""Create private reports and publish one explicitly authorized, exact issue comment."""
from __future__ import annotations

from hashlib import sha256
import os
from tempfile import NamedTemporaryFile

from tools import attempt_evidence, attempts, community, improve_publish
from tools.attempts import require


DRAFT = "attempt.json"
INTENT = ".attempt-post.json"


def _create(path, data):
    # Publish a completely written file without replacing an existing draft or intent.
    with NamedTemporaryFile(dir=path.parent) as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
        os.link(stream.name, path)


def _draft(directory, row, state, create):
    evidence = attempt_evidence.extract(directory, row, state)
    require(type(row["started_at"]) is int)
    identity = [row[k] for k in ("task", "base_commit", "run", "started_at")]
    key = "A" + sha256(attempts.encode(identity)).hexdigest()[:20]
    fixed = dict(format=1, attempt_id=key, task=row["task"], base_commit=row["base_commit"],
                 evidence=evidence)
    if not os.path.lexists(directory / DRAFT):
        require(create, "Create a local report first with contribute report RUN")
        if evidence["result"] == "not_measured":
            observations = ["No completed host comparison."]
            limitations = ["No measured outcome. The planned panel was not verified."]
        else:
            observations = [f"Host comparison on {evidence['total_cases']} {evidence['evaluation_tier']} cases."]
            limitations = ["This comparison covers one baseline and one public development panel."]
        record = dict(fixed, status=attempt_evidence.default_status(evidence), parent_attempts=[],
                      hypothesis="", experiments=observations, findings=[], limitations=limitations,
                      next_steps=[])
        if "replay_of" in row:
            record["parent_attempts"] = [row["replay_of"]]
            if evidence["result"] != "invalid":
                record["status"] = "replication"
        attempts.validate(record, draft=True)
        _create(directory / DRAFT, attempts.encode(record))
    record = attempts.decode(attempts.read(directory, DRAFT))
    attempts.validate(record, draft=True)
    if "replay_of" in row:
        require(row["replay_of"] in record["parent_attempts"], "Retain the original replay citation")
    require(all(attempts.encode(record[k]) == attempts.encode(value) for k, value in fixed.items()),
            "The draft identity or evidence differs from this run. Edit only research notes.")
    return record


def report(directory, row, state):
    record = _draft(directory, row, state, True)
    return dict(status="local", file=f"build/contributions/{row['run']}/{DRAFT}",
                editable=sorted(attempts.NOTES), attempt=record,
                incomplete=[k for k in ("hypothesis", *attempts.TEXT_LISTS) if not record[k]])


def _target(row, issue):
    if row["issue"] is not None:
        expected = attempts.number(row["issue"])
        require(issue is None or attempts.number(issue) == expected, "Issue differs from the saved plan")
        return expected
    return attempts.number(issue) if issue is not None else None


def share(directory, row, state, *, issue=None, publish=False, confirm=None):
    record = _draft(directory, row, state, False)
    text = attempts.body(record)
    target = _target(row, issue)
    preview = dict(project=community.PROJECT, issue=target, task=row["task"],
                   attempt_id=record["attempt_id"], written=False, status="preview")
    digest = sha256(attempts.encode([community.PROJECT, target, text])).hexdigest()
    if not publish:
        require(confirm is None, "Use --confirm only with --publish")
        return dict(preview, body=text, confirm=digest if target else None,
                    required_title=community.issue_title(row["task"]))
    require(target is not None and digest == confirm,
            "Preview with --issue NUMBER first. Publishing requires --publish --confirm PREVIEW_SHA256.")
    return _publish(improve_publish.GitHub(), directory, preview, record, text, digest,
                    replay_of=row.get("replay_of"))


def _publish(client, directory, preview, record, text, digest, *, replay_of=None):
    task, target, key = preview["task"], preview["issue"], preview["attempt_id"]
    actor = attempts.number(client.api("user")["id"])
    if replay_of and record["status"] == "replication":
        from tools import replay
        require(replay.source(replay_of)["author_id"] != actor,
                "Self-replay cannot claim independent replication. Report the measured status instead.")
    intent = dict(issue=target, author_id=actor, digest=digest)
    uncertain = os.path.lexists(directory / INTENT)
    if uncertain:
        require(attempts.decode(attempts.read(directory, INTENT)) == intent,
                "A previous publication used different content, author or issue. Check GitHub.")
    _, boards = community._issues(client, {task})
    rows = boards.get(task, [])
    require(len(rows) == 1 and rows[0]["number"] == target and rows[0].get("locked") is False,
            "Need one matching open, unlocked owner issue. Refresh the online brief.")
    path = f"{community.ISSUES}/{target}"
    known = attempts.reviewed()
    parents = {item["attempt_id"] for item in known if item["task"] == task}
    pending = {}
    existing = []
    for comment in community._rows(client, path + "/comments"):
        event = attempts.from_comment(comment, task, target)
        if event:
            pending.setdefault(event["attempt_id"], []).append(event)
        if str(comment.get("body", "")).startswith(attempts.MARK + key):
            require(event and event["author_id"] == actor and comment["body"] == text,
                    "Conflicting or edited attempt. Check the issue before proceeding.")
            existing.append(event)
    if existing:
        require(len(existing) == 1, "Ambiguous publication. Check the issue.")
        return dict(preview, status="already_shared", comment=existing[0]["comment"], author_id=actor)
    require(not uncertain, "Comment unconfirmed. Check the issue. Automatic reposting is disabled.")
    require(key not in attempts.REVIEWED, "Attempt already archived")
    trial = record["evidence"].get("trial_id")
    if trial:
        require(all(item["evidence"].get("trial_id") != trial for item in known),
                "A measured Trial may be credited only once")
        require(all(item["evidence"].get("trial_id") != trial
                    for entries in pending.values() for item in entries),
                "A comment already references this Trial. Inspect the issue.")
    # Only unambiguous, earlier, same-topic parent chains qualify for citation.
    for candidate in sorted((items[0] for items in pending.values() if len(items) == 1),
                            key=attempts.source_order):
        # Web comments acquire their verified sources only during maintainer review.
        if candidate.get("kind") != "static_review" and parents.issuperset(candidate["parent_attempts"]):
            parents.add(candidate["attempt_id"])
    require(parents.issuperset(record["parent_attempts"]), "Unknown or ambiguous parent attempt")
    live = client.api(path)
    require(community._research_title(live) == community.issue_title(task)
            and attempts.number(live["number"]) == target and live["state"] == "open"
            and live.get("locked") is False, "Research issue changed. Refresh the online brief.")
    _create(directory / INTENT, attempts.encode(intent))
    try:
        saved = client.api(path + "/comments", {"body": text})
        event = attempts.from_comment(saved, task, target)
        require(event and event["author_id"] == actor and saved["body"] == text)
    except (ValueError, OSError, TypeError, KeyError, improve_publish.PublishError):
        raise ValueError("Comment unconfirmed. Inspect the issue. A retry will only look up the post.") from None
    return dict(preview, status="published", written=True, comment=event["comment"], author_id=actor)
