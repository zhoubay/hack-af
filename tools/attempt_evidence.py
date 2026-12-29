"""Local session measurements for research handoffs. Never authorize a PR from these."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re

from tools import dev_branch, improve_contract as contract, improve_review, tiers, trial_links


EMPTY_PATCH = hashlib.sha256(b"").hexdigest()
METRICS = ("candidate_commit", "patch_sha256", "base_score", "candidate_score",
           "base_valid_rate", "candidate_valid_rate", "delta", "total_cases", "wins", "ties", "losses")


def _require(ok):
    if not ok:
        raise ValueError("Invalid or inconsistent research evidence")


def validate(evidence: dict, *, task=None, base_commit=None) -> None:
    """Accept only the numeric measurements and fixed-format references we can display."""
    e = evidence
    _require(type(e) is dict and type(e.get("evaluation_tier")) is str
             and e["evaluation_tier"] in tiers.SIZES)
    fields = {"evaluation_tier", "result"}
    if e.get("result") == "not_measured":
        _require(set(e) == fields)
        return
    fields.update(METRICS, ("trial_id", "task_digest"))
    _require(set(e) in (fields, fields | {"pr"}))
    _require(type(e["trial_id"]) is str and len(e["trial_id"]) == 36)
    trial_links.identifier(e["trial_id"])
    _require(contract._oid(e["candidate_commit"]) and e["candidate_commit"] != base_commit)
    for key in ("task_digest", "patch_sha256"):
        _require(type(e[key]) is str and re.fullmatch("[0-9a-f]{64}", e[key]))
    n = tiers.SIZES[e["evaluation_tier"]]
    _require(type(e["total_cases"]) is int and e["total_cases"] == n)
    _require(all(type(e[key]) is int and 0 <= e[key] <= n for key in ("wins", "ties", "losses"))
             and e["wins"] + e["ties"] + e["losses"] == n)
    gain = contract.reward(e["base_score"], e["candidate_score"],
                           e["base_valid_rate"], e["candidate_valid_rate"])
    for side in ("base", "candidate"):
        rate = e[side + "_valid_rate"]
        _require(rate == round(rate * n) / n and e[side + "_score"] <= rate + 1e-12)
    delta = e["candidate_score"] - e["base_score"]
    _require(type(e["delta"]) in (int, float) and e["delta"] == delta
             and (delta <= 0 or e["wins"]) and (delta >= 0 or e["losses"])
             and -e["losses"] / n - 1e-12 <= delta <= e["wins"] / n + 1e-12)
    expected = "improved" if gain else "no_improvement"
    if e["base_valid_rate"] != 1 or e["candidate_valid_rate"] != 1:
        expected = "invalid"
    _require(e["result"] == expected)
    if task is not None:
        from tools import community
        _require(type(task) is str)
        if community.task_spec(task)["kind"] == "review":
            _require(e["patch_sha256"] == EMPTY_PATCH)
    if e["patch_sha256"] == EMPTY_PATCH and expected != "invalid":
        _require(delta == 0 and e["ties"] == n)
    if "pr" in e:
        _require(type(e["pr"]) is int and 0 < e["pr"] < 2**63
                 and expected == "improved" and e["evaluation_tier"] in ("extended", "full"))


def default_status(evidence: dict) -> str:
    validate(evidence)
    if evidence["result"] in ("not_measured", "invalid"):
        return "technical_failure"
    if evidence["delta"] == 0:
        return "inconclusive"
    return "positive_result" if evidence["delta"] > 0 else "negative_result"


def _read(directory, name):
    def unique(pairs):
        obj = dict(pairs)
        _require(len(obj) == len(pairs))
        return obj

    fd = os.open(directory, contract._read_flags() | os.O_DIRECTORY)
    try:
        raw = contract._read(fd, name, 1 << 20)
    finally:
        os.close(fd)
    return json.loads(raw, object_pairs_hook=unique)


def _publication(row, result, review, evidence):
    # An interrupted publication is not evidence of either success or failure.
    status = result.get("publication")
    if not row["auto_pr"] or not review["eligible"]:
        _require(status == ("not_eligible" if row["auto_pr"] else None)
                 and "pull_request" not in result)
    elif status == "unconfirmed":
        _require("pull_request" not in result)
    else:
        pr = result["pull_request"]
        number = pr["number"]
        _require(status in ("created", "reused") and pr["created"] is (status == "created")
                 and pr["base"] == row["base_commit"] and pr["base_branch"] == dev_branch.TARGET
                 and pr["candidate"] == review["candidate_commit"]
                 and pr["branch"] == "harbor/" + review["candidate_commit"]
                 and pr["url"] == f"https://github.com/{trial_links.PROJECT}/pull/{number}")
        evidence["pr"] = number


def _extract(directory, row, state):
    base, task, tier = row["base_commit"], row["task"], row["tier"]
    _require(directory.name == row["run"] and contract._oid(base)
             and type(row["auto_pr"]) is bool and type(row["budget_sec"]) is int)
    trial = directory / "trial"
    review_dir = trial / "review"
    _require(trial.resolve() == trial and review_dir.resolve() == review_dir)
    if (state == "failed" and not os.path.lexists(trial / "run.json")
            and not os.path.lexists(review_dir / "review.json")):
        return {"evaluation_tier": tier, "result": "not_measured"}
    run = _read(trial, "run.json")
    review = _read(review_dir, "review.json")
    result, = run["rounds"]
    _require(run["agent"] == ("replay" if "replay_of" in row else "session") and run["official"] is False
             and type(run["budget_sec"]) is int and run["budget_sec"] == row["budget_sec"]
             and run["start"] == result["base_commit"] == review["base_commit"] == base
             and run["tier"] == review["tier"] == tier
             and result["research_task"] == review["research_task"] == task)
    if "sources" in review:
        for side in ("base", "candidate"):
            _require(review["sources"][side]["commit"] == review[side + "_commit"])
    _require(result.get("next_base", base) == base)
    for key in ("candidate_commit", "patch_sha256", "status", "eligible", "delta", "harbor"):
        _require(type(result[key]) is type(review[key]) and result[key] == review[key])
    origin = trial_links.validated(review["harbor"], base)
    # Legacy reviewed sessions can refer to an extended-tier PR. Reading a
    # receipt never authorizes a new submission.
    _require(origin["source"] == "local" and
             (review["eligible"] is improve_review.eligible(review) or
              (tier == "extended" and review["eligible"] is True
               and improve_review.positive_measurement(review))))
    _require(type(review["reward"]) in (int, float) and review["reward"] == contract.reward(
        review["base_score"], review["candidate_score"],
        review["base_valid_rate"], review["candidate_valid_rate"]))
    evidence = {key: review[key] for key in METRICS}
    evidence.update(evaluation_tier=tier, result=review["status"],
                    trial_id=origin["trial_id"], task_digest=origin["task_digest"])
    _publication(row, result, review, evidence)
    if "replay_of" in row:
        from tools import replay
        _require(not row["auto_pr"] and run["replay_of"] == row["replay_of"])
        original = replay.source(row["replay_of"])
        replay.compare(original, task, base, evidence)
    return evidence


def extract(directory: Path, row: dict, state: str) -> dict:
    """Cross-check local receipts, excluding logs, session paths, notes and raw traces."""
    if state not in ("finished", "failed"):
        raise ValueError("Wait for a finished or failed session before generating an attempt")
    try:
        evidence = _extract(directory, row, state)
        validate(evidence, task=row["task"], base_commit=row["base_commit"])
        return evidence
    except (OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        raise ValueError("Missing or inconsistent local session receipts") from None
