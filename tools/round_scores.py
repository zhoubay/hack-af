"""Read-only reuse of a verified Full experiment measurement after an unrelated dev merge."""
from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools import compare, evidence, paired, promotion_reports as reports, revisions, rounds, trial_links
from tools.attempts import require

REVIEW = ROOT / "build/review"
WORKFLOW = ".github/workflows/compare.yml"
BAD_RESULT = (KeyError, TypeError, AttributeError, ValueError, OSError, http.client.HTTPException,
              IndexError, subprocess.SubprocessError)


def artifact(plan, number):
    """Stable across PR head, test merge, documentation and unrelated dev changes."""
    require(plan["round"]["kind"] == "experiment" and re.fullmatch("[1-9][0-9]{0,9}", number),
            "Expected an experiment PR")
    return f"hack-af-experiment-{number}-{evidence.fingerprint(plan['round'])}"


def _directory(get, commit, path):
    oid = commit["tree"]["sha"]
    for name in path.split("/"):
        require(re.fullmatch(reports.SHA, oid), "Unexpected Git tree")
        tree = get(f"/git/trees/{oid}")
        require(tree["sha"] == oid and tree["truncated"] is False, "Incomplete workflow tree")
        entry, = [r for r in tree["tree"] if r["path"] == name and r["mode"] == "040000"]
        oid = entry["sha"]
    return oid


def _origin(plan, number, run, attempt):
    base, head = plan["candidate_parents"]
    return dict(repository=trial_links.PROJECT, repository_id=reports.REPO_ID, event="pull_request",
                workflow=WORKFLOW, ref=f"refs/pull/{number}/merge", pr=number, run=run, attempt=attempt,
                base_ref="dev", base=base, head=head, merge=plan["sources"]["candidate"]["commit"],
                round_sha256=evidence.fingerprint(plan["round"]))


def origin(plan, env):
    """Freeze the event at measurement time, before GitHub's associated PRs can change."""
    number, run, attempt = (env[k] for k in ("PR_NUMBER", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"))
    require(all(re.fullmatch("[1-9][0-9]*", s) for s in (number, run, attempt)), "Invalid PR run identity")
    event = _origin(plan, number, int(run), int(attempt))
    for key, field in (("GITHUB_REPOSITORY", "repository"), ("GITHUB_REPOSITORY_ID", "repository_id"),
                       ("GITHUB_EVENT_NAME", "event"), ("GITHUB_REF", "ref"), ("GITHUB_BASE_REF", "base_ref"),
                       ("BASE", "base"), ("HEAD_SHA", "head"), ("GITHUB_SHA", "merge")):
        require(env.get(key) == str(event[field]), "Measurement does not match the PR event")
    return event


def _validate(plan, report):
    require(report["mode"] == "development" and report["tier"] == "full"
            and report["round"] == plan["round"] and report["archive_passed"] is True
            and report["review_required"] is False and "reused" not in report,
            "Different round, predictor, scoring kit or measurement type")
    scores = report["scores"]
    require(compare.promotion_outcome(scores) != "invalid" and not scores["recoveries"],
            "Incomplete Full result")
    for role in ("runner", "scorer"):
        runtime = report["runtime"][role]
        require(runtime["image"] == scores["settings"][role + "_image"]
                and re.fullmatch("[0-9a-f]{64}", runtime["runtime_sha256"]), "Unverified measurement images")
    for side in compare.SIDES:
        digest = plan["sources"][side]["submission_sha256"]
        require(digest == report["sources"][side]["submission_sha256"] == scores[side]["submission_sha256"],
                "Different predictor bytes")
        rows = [[r["id"], r["length"], r[side + "_status"], r[side + "_score"]] for r in scores["cases"]]
        metrics = evidence._metrics(scores["settings"], rows)
        require(metrics["valid_rate"] == 1 and paired._numeric(scores[side]["reward"])
                and paired._numeric(scores[side]["median_runtime_sec"], paired._MAX_RUNTIME)
                and metrics["score"] == scores[side]["reward"],
                "Archived aggregate does not match all 1,000 public pairs")
    require(all(r["delta"] == r["candidate_score"] - r["base_score"] for r in scores["cases"])
            and scores["delta"] == {k: scores["candidate"][k] - scores["base"][k]
                                    for k in ("reward", "valid_rate", "median_runtime_sec")}
            and scores["wins"] == sum(r["delta"] > 0 for r in scores["cases"])
            and scores["losses"] == sum(r["delta"] < 0 for r in scores["cases"])
            and scores["ties"] == sum(r["delta"] == 0 for r in scores["cases"]),
            "Archived deltas disagree with the public pairs")
    return scores


def _recover(repo, plan, item, number, get, download, *, follow=True):
    # The artifact name is only a lookup hint. Verify GitHub's run metadata
    # and both workflow trees independently before reading any score.
    run = item["workflow_run"]
    rid, head = run["id"], run["head_sha"]
    require(type(rid) is int and rid > 0 and re.fullmatch(reports.SHA, head)
            and run["repository_id"] == reports.REPO_ID, "Unexpected run")
    info = get(f"/actions/runs/{rid}")
    require(info["id"] == rid and info["repository"]["id"] == reports.REPO_ID
            and info["event"] == "pull_request" and info["path"] == WORKFLOW
            and info["head_sha"] == head, "Not the trusted comparison")
    # These associations may be empty on forks or point at today's PR head
    # and base. They can contradict the PR number, never attest old revisions.
    require(not info["pull_requests"] or any(
        p["number"] == int(number) and p["base"]["ref"] == "dev"
        and p["base"]["repo"]["id"] == reports.REPO_ID for p in info["pull_requests"]),
        "Different associated pull request")
    report = paired._json(reports._read(item, download).decode())
    if "reused" in report:
        # A cache hit is only a pointer. Reopen the first measurement and
        # recheck every binding there. Never extend its retention via a copy.
        original = report["reused"]
        require(follow and type(original) is int and 0 < original < 10**20 and original != rid,
                "Invalid measurement reference")
        artifacts = get(f"/actions/runs/{original}/artifacts?per_page=100")["artifacts"]
        source, = [a for a in artifacts if a["name"] == item["name"] and not a["expired"]
                   and a["workflow_run"]["id"] == original]
        return _recover(repo, plan, source, number, get, download, follow=False)
    old, measured_head = report["candidate_parents"]
    merge = report["sources"]["candidate"]["commit"]
    attempt = report["origin"]["attempt"]
    require(type(attempt) is int and 1 <= attempt <= info["run_attempt"]
            and report["origin"] == _origin(report, number, rid, attempt)
            and measured_head == head and re.fullmatch(reports.SHA, merge)
            and re.fullmatch(reports.SHA, old)
            and old in revisions._git(repo, "rev-list", "--first-parent",
                                      plan["candidate_parents"][0]).decode().split(),
            "Different pull request or base history")
    if attempt != info["run_attempt"]:
        earlier = get(f"/actions/runs/{rid}/attempts/{attempt}")
        require(earlier["run_attempt"] == attempt and all(earlier[k] == info[k]
                for k in ("id", "head_sha", "event", "path")), "Different measurement attempt")
    # After a rebase neither of these objects need be in the local clone.
    tip, proposed = (get(f"/git/commits/{oid}") for oid in (head, merge))
    require(tip["sha"] == head and proposed["sha"] == merge
            and [p["sha"] for p in proposed["parents"]] == [old, head],
            "Different historical test merge")
    workflow, = rounds.trees(repo, plan["candidate_parents"][0], ".github/workflows").values()
    require(rounds.trees(repo, old, ".github/workflows").get(".github/workflows") == workflow
            and all(_directory(get, obj, ".github/workflows") == workflow for obj in (tip, proposed)),
            "Workflow definitions changed")
    require(rounds.current(repo, old) == (plan["round"]["number"], plan["round"]["frozen"]),
            "Old dev used a different round")
    path = rounds.experiment_path(plan["round"]["experiment"]) + "/submission"
    require(_directory(get, proposed, path) == plan["round"]["submission"]
            and report["sources"]["base"]["commit"] == plan["round"]["frozen"]["base"],
            "Original measurement does not match its PR")
    _validate(plan, report)
    return {"run": rid, "report": report}


def lookup(repo, plan, number, *, get, download):
    name = artifact(plan, number)
    try:
        items = get(f"/actions/artifacts?name={name}&per_page=10")["artifacts"]
        for item in items[:10]:
            if item.get("name") == name and item.get("expired") is False:
                try:
                    return _recover(repo, plan, item, number, get, download)
                except BAD_RESULT:
                    continue
    except BAD_RESULT:
        pass
    # An expired, unverifiable or missing artifact only causes a fresh Full run.
    return None


def verified_result(plan):
    """Consume only the preceding trusted step's file, never a path from the PR."""
    path = REVIEW / "verified.json"
    if os.getenv("GITHUB_ACTIONS") != "true" or not path.is_file():
        plan["fresh_reason"] = "No matching, verifiable Full artifact was available."
        return None
    try:
        previous = paired._json(path.read_text(encoding="utf-8"))
        report = previous["report"]
        scores = _validate(plan, report)
        require(report["origin"]["run"] == previous["run"]
                and report["origin"]["pr"] == plan["origin"]["pr"], "Different measurement identity")
        if not plan["runtime"] or not all(plan["runtime"][role]["runtime_sha256"] ==
                                          report["runtime"][role]["runtime_sha256"]
                                          for role in ("runner", "scorer")):
            plan["fresh_reason"] = "Runner or scorer equivalence could not be verified."
            return None
    except BAD_RESULT:
        plan["fresh_reason"] = "The previous comparison failed revalidation."
        return None
    plan["reused"] = previous["run"]
    plan["measured_runtime"] = report["runtime"]
    return scores


def main():
    number = os.environ["PR_NUMBER"]
    require(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("GITHUB_REPOSITORY") == trial_links.PROJECT
            and os.getenv("GITHUB_EVENT_NAME") == "pull_request" and os.getenv("MODE") == "experiment"
            and os.getenv("GITHUB_REF") == f"refs/pull/{number}/merge" and os.getenv("GH_TOKEN"),
            "Expected a read-only experiment PR job")
    plan = paired._json((REVIEW / "comparison.json").read_text(encoding="utf-8"))
    get = reports._actions_get
    previous = lookup(ROOT.parent / "proposed", plan, number, get=get,
                      download=lambda item: reports._download(item, get=get))
    # The images are built in the next job step. A nominal hit can still
    # require a fresh Full measurement then, which must remain discoverable.
    if previous is None or previous["run"] != int(os.environ["GITHUB_RUN_ID"]):
        print("artifact=" + artifact(plan, number))
    if previous is None:
        return
    with (REVIEW / "verified.json").open("x", encoding="utf-8") as stream:
        json.dump(previous, stream, allow_nan=False)


if __name__ == "__main__":
    main()
