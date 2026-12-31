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


def _workflows(get, head):
    # A previous PR head may no longer be reachable locally after a rebase.
    tree = get(f"/git/commits/{head}")
    require(tree["sha"] == head, "Unexpected workflow commit")
    oid = tree["tree"]["sha"]
    for name in (".github", "workflows"):
        require(re.fullmatch(reports.SHA, oid), "Unexpected Git tree")
        tree = get(f"/git/trees/{oid}")
        require(tree["sha"] == oid and tree["truncated"] is False, "Incomplete workflow tree")
        entry, = [r for r in tree["tree"] if r["path"] == name and r["mode"] == "040000"]
        oid = entry["sha"]
    return oid


def _validate(plan, report):
    require(report["mode"] == "development" and report["tier"] == "full"
            and report["round"] == plan["round"] and report["archive_passed"] is True
            and report["review_required"] is False and "reused" not in report,
            "Different round, predictor, scoring kit or measurement type")
    scores = report["scores"]
    require(compare.promotion_outcome(scores) != "invalid", "Incomplete Full result")
    for side in compare.SIDES:
        digest = plan["sources"][side]["submission_sha256"]
        require(digest == report["sources"][side]["submission_sha256"] == scores[side]["submission_sha256"],
                "Different predictor bytes")
        rows = [[r["id"], r["length"], r[side + "_status"], r[side + "_score"]] for r in scores["cases"]]
        metrics = evidence._metrics(scores["settings"], rows)
        require(metrics["valid_rate"] == 1 and paired._numeric(scores[side]["reward"])
                and metrics["score"] == scores[side]["reward"],
                "Archived aggregate does not match all 1,000 public pairs")
    require(all(r["delta"] == r["candidate_score"] - r["base_score"] for r in scores["cases"])
            and scores["delta"]["reward"] == scores["candidate"]["reward"] - scores["base"]["reward"],
            "Archived deltas disagree with the public pairs")
    return scores


def _recover(repo, plan, item, number, get, download):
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
    pr, = [p for p in info["pull_requests"] if p["number"] == int(number)]
    old = pr["base"]["sha"]
    require(pr["head"]["sha"] == head and pr["base"]["ref"] == "dev"
            and pr["base"]["repo"]["id"] == reports.REPO_ID and re.fullmatch(reports.SHA, old)
            and old in revisions._git(repo, "rev-list", "--first-parent",
                                      plan["candidate_parents"][0]).decode().split(),
            "Different pull request or base history")
    workflow, = rounds.trees(repo, plan["candidate_parents"][0], ".github/workflows").values()
    require(rounds.trees(repo, old, ".github/workflows").get(".github/workflows") == workflow
            and _workflows(get, head) == workflow, "Workflow definitions changed")
    require(rounds.current(repo, old) == (plan["round"]["number"], plan["round"]["frozen"]),
            "Old dev used a different round")
    report = paired._json(reports._read(item, download).decode())
    require(report["candidate_parents"] == [old, head]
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
        return None
    previous = paired._json(path.read_text(encoding="utf-8"))
    scores = _validate(plan, previous["report"])
    plan["reused"] = previous["run"]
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
    if previous is None:
        print("artifact=" + artifact(plan, number))
        return
    with (REVIEW / "verified.json").open("x", encoding="utf-8") as stream:
        json.dump(previous, stream, allow_nan=False)


if __name__ == "__main__":
    main()
