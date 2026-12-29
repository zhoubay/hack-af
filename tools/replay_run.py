"""Re-measure a verified patch with a new local Trial and the host comparator."""
from __future__ import annotations

from argparse import Namespace
from pathlib import Path
import shutil
import time
import uuid

from tools import (attempt_evidence, attempts, contribute, credit_review, improve, improve_contract,
                   improve_review, improve_task, replay, trial_links)
from tools.attempts import require


def _task(repo, base, proposal, task):
    # The historical dev ref is local to the temporary bare repository.
    improve_task.build(repo, base, task, main="dev")
    env = task / "environment"
    shutil.copytree(proposal, env / "replay")
    with (env / ".dockerignore").open("a") as file:
        file.write("\n!replay/\n!replay/**\n")
    with (env / "Dockerfile").open("a") as file:
        file.write("\nCOPY --chown=contestant:contestant replay/ /opt/replay/\n")
    # Constant trusted oracle. No user text in commands, no agent/model and no
    # replacement of /opt/base. The separate verifier audits the transferred files.
    (task / "solution/solve.sh").write_text(
        "#!/bin/sh\nset -eu\ncp -R /opt/replay/. /app/proposal/\n")


def _check_evaluator(base):
    # Always use trusted tools. A historical evaluation requires the same kit
    # and comparator inputs even if the current predictor has moved on.
    inputs = credit_review.EVALUATOR_INPUTS
    tree = improve_review._git(replay.ROOT, "ls-tree", "-z", base, "--", *inputs)
    require(tree.count(b"\0") == len(inputs) and not improve_review._git(
        replay.ROOT, "diff", "--no-ext-diff", "--no-textconv", "--name-only", base, "--", *inputs),
        "Evaluator inputs changed since the original baseline. Inspect only.")


def receipt(directory, plan):
    row = replay.source(plan["replay_of"])
    evidence = attempt_evidence.extract(directory, plan, "finished")
    match = replay.compare(row, plan["task"], plan["base_commit"], evidence)
    valid = evidence["result"] != "invalid"
    return dict(run=directory.name, replay_of=row["attempt_id"],
                status="remeasured" if valid else "invalid_replay", evidence=evidence,
                original_delta=row["evidence"]["delta"], aggregate_match=match, credit_awarded=False)


def run(row, repo: Path, proposal: Path):
    key, task, base = row["attempt_id"], row["task"], row["base_commit"]
    tier = row["evidence"]["evaluation_tier"]
    _check_evaluator(base)
    directory = contribute.workspace() / uuid.uuid4().hex[:12]
    directory.mkdir(mode=0o700)
    work = directory / "trial"
    work.mkdir(mode=0o700)
    plan = dict(run=directory.name, started_at=int(time.time()), task=task, issue=None,
                base_commit=base, tier=tier, budget_sec=3600, auto_pr=False, replay_of=key)
    context = work / "hack-af-improve"
    _task(repo, base, proposal, context)
    args = Namespace(agent="oracle", budget=plan["budget_sec"], model=None, dry_run=False)
    received, check = improve.launch(args, work, context, base)
    trial = received.parents[2]
    origin = trial_links.local(trial, base, trial_links.metadata(trial, "result.json"))
    require(all(r["evidence"].get("trial_id") != origin["trial_id"] for r in attempts.reviewed()),
            "Expected a new, unused Harbor Trial")
    require(improve_contract.collect(received, base) == improve_contract.collect(proposal, base),
            "Harbor did not return the archived proposal")
    # Use the immutable input copy after checking the returned artifacts. Only the
    # trusted comparator may run the candidate, always through its Docker runner.
    review = improve_review.review(repo, base, proposal, work / "review", tier=tier,
                                   harbor=origin, trial_check=check, research_task=task)
    result = {k: review[k] for k in ("candidate_commit", "patch_sha256", "status", "eligible", "delta")}
    result.update(base_commit=base, research_task=task, harbor=origin)
    improve.save(work / "run.json", dict(agent="replay", official=False, replay_of=key, start=base,
                                        budget_sec=plan["budget_sec"], tier=tier, rounds=[result]))
    summary = receipt(directory, plan)
    improve.save(directory / "replay.json", summary)
    # Expose this completed run to contribute only after all checks have passed.
    improve.save(directory / "plan.json", plan)
    return summary
