"""Only for the isolated validation runner. No remote writes or model agent."""
from argparse import Namespace
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

root = Path.cwd()
sys.path.insert(0, str(root))
from tools import (attempt_archive, attempt_evidence, attempts, contribute, improve,
                   improve_review, improve_task, replay, trial_links)

base = os.environ['BASE']
assert improve_review._git(root, "rev-parse", "HEAD").decode().strip() == os.environ["TARGET"]
line = attempt_archive._baseline("origin/dev")
assert base in line
print("Validated source and dev baseline", os.environ["TARGET"], base)
with TemporaryDirectory() as tmp:
    sandbox = Path(tmp)
    for module, name in ((attempts, "attempts"), (replay, "materials")):
        module.ARCHIVE = sandbox / name
        module.ARCHIVE.mkdir()
        module.REVIEWED = {}
    with TemporaryDirectory(dir=sandbox) as author:
        work = Path(author)
        task = work / "hack-af-improve"
        improve_task.build(root, base, task, main="origin/dev")
        solve = task / "solution/solve.sh"
        solve.write_text(solve.read_text().replace("cd /app/repo\n",
            "cd /app/repo\nprintf '\\n# CI replay control\\n' >> submission/predict.py\n"))
        print("Starting isolated author Oracle")
        received, check = improve.launch(Namespace(agent="oracle", model=None, budget=3600, dry_run=False),
                                         work, task, base)
        trial = received.parents[2]
        origin = trial_links.local(trial, base, trial_links.metadata(trial, "result.json"))
        review = improve_review.review(root, base, received, work / "review", tier="quick",
                                      harbor=origin, trial_check=check, research_task="T001")
        assert review["patch_sha256"] != attempt_evidence.EMPTY_PATCH
        evidence = {k: review[k] for k in attempt_evidence.METRICS}
        evidence.update(evaluation_tier="quick", result=review["status"],
                        trial_id=origin["trial_id"], task_digest=origin["task_digest"])
        assert evidence["delta"] == 0 and evidence["ties"] == 12 and evidence["result"] == "no_improvement"
        print("Source Oracle and host comparison complete", review["candidate_commit"], evidence["ties"])
        key = "A" + "1" * 20
        record = dict(format=1, attempt_id=key, task="T001", base_commit=base, evidence=evidence,
                      status="inconclusive", hypothesis="A comment preserves predictions.",
                      experiments=["Public controls."], findings=["The comparison tied."],
                      limitations=["One panel only."], next_steps=["Repeat from the patch."],
                      parent_attempts=[], author_id=1, contributor="synthetic-ci", issue=15, comment=1,
                      created_at="2026-12-28T10:00:00Z")
        raw = attempts.encode(record)
        (attempts.ARCHIVE / (key + ".json")).write_bytes(raw)
        attempts.REVIEWED[key] = sha256(raw).hexdigest()
        patch = (work / "review/changes.patch").read_bytes()
        source = work / key
        replay._write(source, attempts.encode(replay._manifest(record, patch)), patch)
        preview = replay.stage(key, source, line)
        staged = replay.stage(key, source, line, preview["sha256"])
        replay.REVIEWED.update(staged["pin"])
    assert not work.exists()
    assert replay.inspect(key, line)["status"] == "materials_verified"
    print("Author workspace removed. Pinned material inspection passed. Starting real replay.")
    result = replay.inspect(key, line, run=True)
    e = result["evidence"]
    assert e["trial_id"] != evidence["trial_id"]
    assert e["candidate_commit"] == review["candidate_commit"] and e["patch_sha256"] == review["patch_sha256"]
    assert e["total_cases"] == e["ties"] == 12 and e["base_valid_rate"] == e["candidate_valid_rate"] == 1
    assert result["aggregate_match"] and e["delta"] == 0 and not result["credit_awarded"]
    def cli(action):
        return contribute.dispatch(contribute.options().parse_args([action, result["run"]]))
    assert cli("status")["status"] == "finished"
    assert cli("report")["attempt"]["parent_attempts"] == [key]
    print("Replay verified · new Trial · 12 valid ties · identical patch and candidate · delta 0 · no credit")
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
        print("Both local Harbor Oracle trials and Docker comparisons passed for", os.environ['TARGET'], file=summary)
        print("Fresh trial, identical candidate and patch, 12 valid ties, zero delta, no automatic credit.", file=summary)
