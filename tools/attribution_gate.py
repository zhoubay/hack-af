"""Trusted PR attribution review. Never check out or execute a proposed revision."""
from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools import (attempts, attribution_auto as auto, attribution_review, attribution_signals,
                   cloud_queue, cloud_quota, cloud_task, experiment_archive,
                   improve_publish, improve_review, open_credit, quick_experiments, revisions, rounds)
from tools.attempts import number, require
from tools.cloud_client import PROJECT
from tools.improve_contract import _oid
from tools.improve_review import _git

API = f"repos/{PROJECT}"
CONTEXT = "Contribution attribution"
MARKER = "<!-- hack-af-attribution:v1 -->"
COMMAND = "/hack-af attribution"
KINDS = (*open_credit.ADOPTION, "independent", "unrelated")


def _integration(repo, base, merge):
    """Return an exact patch digest and any verified archive path independently."""
    paths = ()
    archive = None
    try:
        require(_oid(base) and _oid(merge), "Expected full commit IDs")
        if rounds.changed(repo, base, merge, rounds.ROUNDS):
            require(revisions.parents(repo, merge)[:1] == [base], "Expected the exact integration base")
            plan = rounds.review(repo, base, merge, require_promotion=True)
            require(plan and plan["kind"] == "promotion", "Expected a verified promotion")
            archive = rounds.experiment_path(plan["experiment"])
            cloud_task.validate_program(repo, cloud_task._tree(repo, merge).get(b"submission"))
            # Only the validated promotion marker is outside the original Quick patch.
            paths = ("submission",)
        else:
            cloud_task.validate(repo, base, merge)
    except (ValueError, subprocess.CalledProcessError):
        # Outside the bounded Quick file scope. Keep all cross-version matches for review.
        return None, archive
    return sha256(improve_review.patch_bytes(repo, base, merge, *paths)).hexdigest(), archive


def integration_patch(repo, base, merge):
    """A dev sync can change the head without changing a single byte of the Quick patch."""
    return _integration(repo, base, merge)[0]


def _same_submission(pr, row):
    return (row["candidate_commit"] == pr["head"]["sha"] or
            row["patch_sha256"] == pr.get("attribution_patch"))


def identify_own(client, pr, records):
    """Resolve a withheld account only for an exact head or patch. Never store or print names."""
    result = []
    for row in records:
        if row["id"] in pr.get("attribution_late", ()):
            continue
        if _same_submission(pr, row) and not row["author_id"]:
            cid = int(row["id"][1:])
            request = client.api(f"{API}/issues/comments/{cid}")
            require(request["id"] == cid and request["issue_url"] == "https://api.github.com/" + cloud_queue.THREAD
                    and request["created_at"] == request["updated_at"] == row["created_at"]
                    and request["user"]["type"] == "User"
                    and cloud_queue.fingerprint(request) == row["request_sha256"], "Recheck Quick submitter")
            row = dict(row, requester_id=number(request["user"]["id"]))
        result.append(row)
    return result


def _declarations(body):
    lines = [s.strip() for s in (body or "").splitlines() if s.strip().lower().startswith("attribution:")]
    if lines == ["Attribution: independent"]:
        return lines, set(), True
    cited = set()
    for line in lines:
        match = re.fullmatch(r"Attribution: (Q[0-9]+) (.+)", line)
        if (not match or not quick_experiments.valid_id(match[1]) or match[1] in cited
                or not any(c.isalnum() for c in match[2])):
            return lines, cited, False
        cited.add(match[1])
    return lines, cited, bool(cited)


def _binding(pr, row, lines):
    # Later consent may unlock public display without changing the already-reviewed method.
    source = {k: row[k] for k in ("id", "base_commit", "candidate_commit", "patch_sha256",
                                  "request_sha256", "result", "result_sha256")}
    claim = dict(version=1, project=PROJECT, pr=number(pr["number"]), author=number(pr["user"]["id"]),
                 base=pr["base"]["sha"], head=pr["head"]["sha"], tree=pr["attribution_tree"],
                 source=source, declarations=lines)
    return sha256(attempts.encode(claim)).hexdigest()


def _decision(comments, pr, owner_id, qid, binding):
    """Only the owner's latest command for this request counts. Never fall back after an edit."""
    prefix = f"{COMMAND} {qid} "
    owner = [c for c in comments if (c.get("user") or {}).get("id") == owner_id
             and (c.get("body") or "").startswith(prefix)]
    if not owner or owner_id == pr["user"]["id"]:
        return None
    c = max(owner, key=lambda row: number(row["id"]))
    if (c["user"]["type"] != "User" or c["user"]["login"] != PROJECT.split("/")[0]
            or c["issue_url"] != f"https://api.github.com/{API}/issues/{pr['number']}"
            or c["created_at"] != c["updated_at"]):
        return None
    text = c["body"][len(prefix):].replace("\r\n", "\n").removesuffix("\n")
    match = re.fullmatch(r"([a-f0-9]{64}) ([a-z]+) ([^\n]+)(?:\nImplementation: ([^\n]+))?", text)
    if not match or match[1] != binding or match[2] not in KINDS:
        return None
    _, kind, reason, implementation = match.groups()
    if (kind in open_credit.ADOPTION) != bool(implementation):
        return None
    try:
        attempts._line(reason)
        if implementation:
            attempts._line(implementation)
    except ValueError:
        return None
    return dict(kind=kind, reason=reason, implementation=implementation, comment=c["id"], binding=binding)


def evaluate(pr, comments, records, matches, owner_id):
    """Pure policy shared with post-merge verification. Comments and sources must come from trusted reads."""
    number(owner_id)
    head = pr["head"]["sha"]
    require(all(_oid(s) for s in (pr["base"]["sha"], head, pr["attribution_tree"])), "Invalid PR revisions")
    lines, cited, valid = _declarations(pr.get("body"))
    indexed = {r["id"]: r for r in records}
    require(set(matches) <= indexed.keys(), "Missing Quick evidence")
    pending, awaiting, bindings, decisions, tasks = [], [], {}, {}, {}
    if not valid:
        pending.append("Add a complete attribution declaration to the PR description.")
    for qid in sorted(set(matches) | cited):
        if qid in pr.get("attribution_late", ()):
            pending.append(f"{qid} used a dev revision that already contained the submitted experiment.")
            continue
        row = indexed.get(qid)
        if row is None:
            pending.append(f"{qid} needs a verified Quick record. Check the ID or request an import.")
            continue
        if _same_submission(pr, row) and (row["author_id"] or row.get("requester_id")) == pr["user"]["id"]:
            continue
        bindings[qid] = _binding(pr, row, lines)
        decision = _decision(comments, pr, owner_id, qid, bindings[qid])
        appealed = auto.appeal(comments, pr, qid, bindings[qid])
        if appealed and (not decision or decision["comment"] < appealed):
            pending.append(f"{qid} has an appeal. A new independent owner decision is required.")
            continue
        # Never fall back to a model after an edited/invalid human override.
        override = any((c.get("user") or {}).get("id") == owner_id
                       and (c.get("body") or "").startswith(f"{COMMAND} {qid} ") for c in comments)
        signals = pr.get("attribution_signals", {}).get(qid)
        if not decision and not override and valid and signals is not None:
            evidence = dict(signals, exact=_same_submission(pr, row))
            decision = auto.replay(comments, pr, qid, bindings[qid], evidence, qid in cited)
            if not decision:
                tasks[qid] = (evidence, qid in cited)
                continue
        if not decision:
            pending.append(f"{qid} needs an independent owner decision for this revision.")
            continue
        if decision["kind"] in open_credit.ADOPTION:
            if qid not in cited:
                pending.append(f"Explain the use of {qid} in the PR description before approval.")
                continue
            if not row["public_credit"]:
                awaiting.append(qid)
        decisions[qid] = decision
    manual = {d["implementation"] for d in decisions.values() if d["implementation"] and "method" not in d}
    if len(manual) == 1:
        for decision in decisions.values():
            if decision.get("method") and decision["implementation"]:
                decision["implementation"] = next(iter(manual))
    implementations = [d["implementation"] for d in decisions.values() if d["implementation"]]
    if len(set(implementations)) > 1 or len(implementations) > 8:
        pending.append("Use one consistent implementation description across at most eight adopted sources.")
    return dict(ready=not pending and not tasks, decisions=decisions, bindings=bindings,
                tasks=tasks, pending=pending, awaiting_consent=awaiting)


def _report(pr, count, matches, result, mode, notes=None):
    verdict = "Complete" if result["ready"] else "Review needed"
    lines = [MARKER, f"## {CONTEXT} · {verdict}", "",
             f"Mode **{mode}** · base `{pr['base']['sha']}` · head `{pr['head']['sha']}`",
             f"Checked {count} verified Quick records. A rewrite can escape detection."]
    if not _declarations(pr.get("body"))[2]:
        lines += ["", "Author — add a standalone line `Attribution: independent` or one "
                  "`Attribution: Q123 explain what you used or rewrote` per source to the PR description."]
    if result["ready"]:
        lines += ["", "No owner action needed. See the linked receipts to appeal a decision."]
    elif result["bindings"]:
        lines += ["", "Only disputes need an owner decision. To resolve or override one, "
                  "post a new, unedited comment for that source. Replace KIND with "
                  "`uses`, `rewrites`, `improves`, `independent` or `unrelated`. "
                  "For the first three, add a second line `Implementation: describe the PR contribution` "
                  "using the same wording across sources. Use short plain text. "
                  "The PR author cannot approve their own work."]
    lines.extend(f"- {message}" for message in result["pending"][:40])
    lines.extend(f"- {qid} · {note}" for qid, note in list((notes or {}).items())[:40])
    used = len("\n".join(lines).encode())
    # Keep unresolved commands actionable even with a long history of repeated experiments.
    for qid in sorted(result["bindings"], key=lambda q: (q in result["decisions"], q)):
        binding = result["bindings"][qid]
        decision = result["decisions"].get(qid)
        detail = matches.get(qid, "Declared by author.")
        item = ["", f"**[{qid}]({attribution_review.THREAD}{qid[1:]})** · {detail}"]
        if decision:
            item.append(f"Decision [{decision['kind']}](#issuecomment-{decision['comment']}). "
                        f"Source · {decision.get('method', 'owner')}.")
            if decision.get("method"):
                item.append(decision["reason"])
                item.append(f"[Override instructions](https://github.com/{PROJECT}/blob/"
                            f"{pr['base']['sha']}/docs/collaboration.md#quick-attribution) · "
                            f"`{COMMAND} {qid} {binding} KIND reason`")
        else:
            item.append(f"`{COMMAND} {qid} {binding} KIND reason`")
        if qid in result["awaiting_consent"]:
            item.append("Awaiting public credit consent. No public name will be displayed.")
        used += len("\n".join(item).encode()) + 1
        if used > 63000:
            lines.append("\nMore matches omitted. Resolve pending items to refresh this list.")
            break
        lines.extend(item)
    return "\n".join(lines)


def _context(env, event):
    repo = event["repository"]
    require(repo["full_name"] == env["GITHUB_REPOSITORY"] == PROJECT and repo["default_branch"] == "dev"
            and repo["owner"]["login"] == PROJECT.split("/")[0] and env["GITHUB_REF"] == "refs/heads/dev"
            and _oid(env["GITHUB_SHA"]), "Untrusted attribution context")
    name = env["GITHUB_EVENT_NAME"]
    if name == "pull_request_target":
        pr = event["pull_request"]
        require(pr["base"]["ref"] == "dev" and pr["base"]["repo"]["full_name"] == PROJECT
                and pr["number"] == event["number"], "Unexpected PR")
        n = number(event["number"])
    elif name == "issue_comment":
        require("pull_request" in event["issue"], "Expected a PR comment")
        n = number(event["issue"]["number"])
    else:
        require(name in ("push", "workflow_dispatch") and re.fullmatch("[1-9][0-9]{0,9}", env["PR_NUMBER"]),
                "Expected a trusted dev refresh")
        n = int(env["PR_NUMBER"])
    mode = env.get("ATTRIBUTION_MODE") or "strict"
    require(mode in ("advisory", "strict"), "Invalid attribution mode")
    return n, number(repo["owner"]["id"]), mode


def _live(client, n, base, pr=None):
    for delay in (0, 2, 4, 8):
        time.sleep(delay)
        if pr is None or delay:
            pr = client.api(f"{API}/pulls/{n}")
        require(pr["number"] == n and pr["state"] == "open" and pr["base"]["repo"]["full_name"] == PROJECT
                and pr["base"]["ref"] == "dev" and _oid(pr["base"]["sha"]) and _oid(pr["head"]["sha"]),
                "PR changed")
        if pr["mergeable"] is not None:
            break
    require(pr["mergeable"] is True and _oid(pr["merge_commit_sha"])
            and improve_publish._tip(client, PROJECT, "dev") == base, "Refresh the proposed merge")
    # A PR's REST base SHA can lag behind the actual test merge after a dev push.
    # Bind to the verified dev tip. _inspect also requires parents [base, head].
    return dict(pr, base=dict(pr["base"], sha=base))


def _unique_head(client, n, head):
    # A commit status is shared across PRs, even when their declarations and approvals differ.
    same = []
    for page in range(1, 101):
        rows = client.api(f"{API}/pulls?state=open&base=dev&per_page=100&page={page}")
        require(type(rows) is list and len(rows) <= 100, "Incomplete PR list")
        same.extend(p["number"] for p in rows if p["head"]["sha"] == head)
        if len(rows) < 100:
            require(same == [n], "Use a unique PR head for attribution review")
            return
    raise ValueError("Too many open PRs to verify the head")


class _StaleMerge(ValueError):
    """GitHub has not yet published a matching test merge for the current dev."""


def _later_sources(work, archive, records, relevant, present):
    """A reviewed Quick base that contains this immutable archive cannot be its source."""
    bases = {r["base_commit"] for r in records if r["id"] in relevant}
    require(all(_oid(oid) for oid in bases), "Verify the reviewed Quick bases")
    # Batch only cited or matching bases. Never take fetch targets from PR text.
    if missing := bases - present:
        experiment_archive._remote(work, None, "fetch", "--depth=1", *sorted(missing))
    late = {oid for oid in bases if rounds.trees(work, oid, archive)}
    return {r["id"] for r in records if r["base_commit"] in late}


def _inspect(work, pr, records):
    """Inspect the upstream test merge and trusted baseline pins in a disposable bare repo."""
    base, head, merge = pr["base"]["sha"], pr["head"]["sha"], pr["merge_commit_sha"]
    _git(work, "init", "--bare", "--quiet", "--template=")
    experiment_archive._remote(work, None, "fetch", "--depth=2", f"refs/pull/{pr['number']}/merge")
    if _git(work, "rev-parse", "FETCH_HEAD").decode().strip() != merge:
        raise _StaleMerge("Test merge ref changed")
    parents = _git(work, "rev-list", "--parents", "-1", merge).decode().split()
    require(len(parents) == 3 and parents[0] == merge and parents[2] == head, "Verify exact merge parents")
    if parents[1] != base:
        raise _StaleMerge("Verify exact merge parents")
    pr["attribution_tree"] = _git(work, "rev-parse", merge + "^{tree}").decode().strip()
    trees = [_git(work, "rev-parse", oid + ":submission") for oid in (base, merge)]
    if trees[0] == trees[1]:
        return None
    present = {base}
    if rounds.changed(work, base, merge, rounds.ROUNDS):
        # A depth-two merge lacks the opening commit. Fetch only the pin from
        # the trusted base, never a ref or revision supplied by the candidate.
        _, frozen = rounds.open_record(work, base)
        experiment_archive._remote(work, None, "fetch", "--depth=1", frozen["base"])
        require(_git(work, "rev-parse", "FETCH_HEAD").decode().strip() == frozen["base"],
                "Verify the round opening commit")
        present.add(frozen["base"])
    pr["attribution_patch"], archive = _integration(work, base, merge)
    cited = _declarations(pr.get("body"))[1]
    hits = attribution_review.matches(work, base, merge, records)
    if archive:
        late = _later_sources(work, archive, records, set(hits) | cited, present)
        pr["attribution_late"] = sorted(late)
        hits = {qid: evidence for qid, evidence in hits.items() if qid not in late}
        records = [r for r in records if r["id"] not in late]
    pr["attribution_signals"] = attribution_signals.collect(work, base, merge, records, cited=cited)
    return hits


def _same_proposal(pr, other):
    return (other["head"]["sha"] == pr["head"]["sha"] and other["body"] == pr["body"]
            and other["user"]["id"] == pr["user"]["id"])


def _inspect_current(client, pr, records, *, refresh):
    # On push, GitHub can still advertise a merge built on the previous dev.
    # Wait only before decisions, comments or paid calls. Never reuse a stale tree.
    for delay in ((0, 5, 15, 30, 60, 90) if refresh else (0,)):
        if delay:
            time.sleep(delay)
            latest = _live(client, pr["number"], pr["base"]["sha"])
            require(_same_proposal(pr, latest), "PR changed")
            pr = latest
        try:
            with TemporaryDirectory() as directory:
                return pr, _inspect(Path(directory), pr, records)
        except _StaleMerge:
            continue
    raise _StaleMerge("Refresh the proposed merge")


def _comment(client, n, comments, body):
    previous = [c for c in comments if cloud_quota.actions_bot(c.get("user") or {})
                and (c.get("body") or "").replace("\r\n", "\n").startswith(MARKER + "\n")]
    require(len(previous) <= 1, "Ambiguous attribution report")
    if previous:
        row = previous[0]
        body = body or MARKER + "\nNo predictor change remains. Previous attribution hints no longer apply."
        if row["body"].replace("\r\n", "\n") != body:
            client.api(f"{API}/issues/comments/{number(row['id'])}", dict(body=body), method="PATCH")
    elif body:
        client.api(f"{API}/issues/{n}/comments", dict(body=body))


def _resolve(client, env, event, path, pr, records, hits, comments, owner_id):
    """Publish receipts only for decisions that can be independently replayed."""
    initial = evaluate(pr, comments, records, hits, owner_id)
    notes, failed, posted = {}, False, {}
    retry = (env["GITHUB_EVENT_NAME"] == "workflow_dispatch"
             and (event.get("sender") or {}).get("id") == owner_id
             and env.get("GITHUB_ACTOR") == PROJECT.split("/")[0])
    for qid, (evidence, cited) in initial["tasks"].items():
        binding = initial["bindings"][qid]
        if len(initial["tasks"]) > 24:
            notes[qid] = "Too many overlapping sources for automatic review."
            continue
        try:
            verdict = auto.decide(binding, evidence, cited, env.get("DEEPSEEK_API_KEY"), retry)
        except auto.budget.Unavailable as exc:
            notes[qid] = str(exc)
            failed = True
            continue
        except (ValueError, OSError, improve_publish.PublishError):
            notes[qid] = "Budget or provider verification failed. No automatic approval."
            failed = True
            break
        if verdict is None:
            notes[qid] = "Conflicting or insufficient evidence. Owner review required."
            continue
        body = auto.receipt(qid, binding, *verdict)
        comment = client.api(path, dict(body=body))
        posted[qid] = number(comment["id"])
    if posted:
        comments = list(cloud_quota.comments(client, path))
    result = evaluate(pr, comments, records, hits, owner_id)
    require(all(result["decisions"].get(qid, {}).get("comment") == cid for qid, cid in posted.items()),
            "Could not verify published decisions")
    return result, notes, failed


def run(client, env, event):
    n, owner_id, mode = _context(env, event)
    base = env["GITHUB_SHA"]
    pr = client.api(f"{API}/pulls/{n}")
    if env["GITHUB_EVENT_NAME"] == "issue_comment" and (pr["state"] != "open" or pr["base"]["ref"] != "dev"):
        return True
    head = pr["head"]["sha"]
    require(pr["number"] == n and pr["state"] == "open" and pr["base"]["ref"] == "dev" and _oid(head)
            and pr["base"]["repo"]["full_name"] == PROJECT, "Expected an open dev PR")

    def status(state, description):
        client.api(f"{API}/statuses/{head}", dict(context=CONTEXT, state=state, description=description))

    status("pending", "Checking the current merge, Quick sources and owner decisions")
    try:
        require(_git(ROOT, "rev-parse", "HEAD").decode().strip() == base, "Use the trusted dev revision")
        pr = _live(client, n, base, pr)
        require(pr["head"]["sha"] == head, "PR changed")
        rows = [dict(r, snapshot=None) for r in quick_experiments.reviewed(check=True)]
        pr, hits = _inspect_current(client, pr, rows, refresh=env["GITHUB_EVENT_NAME"] == "push")
        ready, failed = True, False
        path = f"{API}/issues/{n}/comments"
        comments = list(cloud_quota.comments(client, path))
        if hits is not None:
            rows = identify_own(client, pr, rows)
            result, notes, failed = _resolve(client, env, event, path, pr, rows, hits, comments, owner_id)
            _comment(client, n, comments, _report(pr, len(rows), hits, result, mode, notes))
            require(evaluate(pr, list(cloud_quota.comments(client, path)), rows, hits, owner_id) == result,
                    "Owner decisions changed")
            ready = result["ready"]
        else:
            _comment(client, n, comments, None)
        _unique_head(client, n, head)
        fresh = _live(client, n, base)
        require(_same_proposal(pr, fresh) and fresh["merge_commit_sha"] == pr["merge_commit_sha"], "PR changed")
    except _StaleMerge:
        status("failure", "Test merge is out of date. Refresh the PR and retry attribution.")
        raise
    except Exception:
        status("failure", "Could not verify sources or the current PR. Refresh and retry.")
        raise
    allowed = not failed and (ready or mode == "advisory")
    status("success" if allowed else "failure",
           "No predictor change" if hits is None else "Attribution review complete" if ready
           else "Review service unavailable. See PR comment." if failed
           else "Advisory only. Review the PR comment." if allowed else "Resolve attribution in the PR comment.")
    return allowed


if __name__ == "__main__":
    try:
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
        env = dict(os.environ)
        os.environ.pop("DEEPSEEK_API_KEY", None)
        passed = run(improve_publish.GitHub(), env, event)
    except Exception:
        sys.exit("Unable to verify the trusted attribution context, current merge or review. Refresh the PR.")
    if not passed:
        sys.exit("Resolve the attribution review in the PR comment.")
