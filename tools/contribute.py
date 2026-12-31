"""Choose a supervised local trial, Run on Harbor or a browser review."""
from __future__ import annotations

import argparse
import contextlib
from dataclasses import asdict
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools import attempt_sharing, cloud_client, community, dev_branch, doctor, improve, improve_publish, publish_preflight
from tools import experiment_inputs, pr_inputs, quota, quota_host, research_refs, rounds, session_client
from tools.cloud_quota import can_reserve

if os.name == "posix":
    from tools import session_supervisor as supervisor

PROJECT = publish_preflight.UPSTREAM
RUN_ID = re.compile(r"[0-9a-f]{12}")
ACTIVE = {"starting", "ready", "reviewing", "paused"}
SHORT_BUDGET = 15 * 60
OPEN_RESEARCH = ("Explore a complete predictor commit. Follow improve/prompt.md and "
                 "improve/explore-policy/SKILL.md in the trusted checkout.")


def options():
    parser = argparse.ArgumentParser(prog="hack-af contribute", description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    shared = argparse.ArgumentParser(add_help=False)
    guide = shared.add_mutually_exclusive_group()
    guide.add_argument("--task", help="Opt into a curated task. Experiments otherwise use open commit research.")
    guide.add_argument("--guided", action="store_true", help="Use the community's suggested task")
    experiment_inputs.options(shared)
    shared.add_argument("--branch", help="Trusted remote/dev. Prefer upstream/dev in a fork.")
    shared.add_argument("--budget", type=improve.seconds, default=1800, help="Agent time only (default 30m)")
    shared.add_argument("--tier", choices=("quick", "full"), default="full",
                        help="Compare 1,000 cases (full, default) or 12 (quick). --auto-pr requires full.")
    shared.add_argument("--auto-pr", action="store_true",
                        help="Preflight GitHub and authorize eligible submission after all 1,000 cases")
    shared.add_argument("--online", action="store_true", help="Include live GitHub coordination (read only)")
    quota_host.options(shared)
    quota_host.options(sub.add_parser("quota", allow_abbrev=False,
                                      help="List capabilities or check one explicitly selected source"))
    quota_host.update_options(sub.add_parser("quota-update", allow_abbrev=False,
                                             help="Ingest a host quota snapshot from stdin or manual percentages"))
    plan = sub.add_parser("plan", parents=[shared], allow_abbrev=False, help="Check dependencies and select work without starting")
    plan.add_argument("--no-fetch", action="store_true", help="Inspect a cached snapshot only")
    cloud_client.intro_option(plan)
    plan.add_argument("--level", choices=("auto", "1", "2", "3"),
                      help="auto prefers local trials, then Run on Harbor or a browser review. "
                           "1 reviews in the browser, 2 plans a trial, 3 requires --auto-pr. "
                           "Omit for the existing trial preflight.")
    sub.add_parser("start", parents=[shared], allow_abbrev=False, help="Start or reconnect to one supervised local session")
    sub.add_parser("list", help="List local runs and their states")
    for action, help_text in (("status", "Check progress and host review"),
                              ("checkpoint", "Recheck a quota-managed run and optionally save local notes"),
                              ("resume", "Recheck quota before resuming a paused live session"),
                              ("report", "Create or read a private research attempt for a terminal run"),
                              ("export", "Preview or consent to export a minimal replay package locally"),
                              ("share", "Preview a completed attempt or explicitly publish it"),
                              ("task", "Read the session instructions"),
                              ("exec", "Send one command on stdin to the isolated workspace"),
                              ("finish", "Pack the proposal and begin independent verification")):
        p = sub.add_parser(action, help=help_text, allow_abbrev=False)
        p.add_argument("run", metavar="RUN", help="Local 12-character run ID")
        if action == "checkpoint":
            p.add_argument("--save-note", action="store_true", help="Replace private progress.md from stdin")
        if action == "finish":
            research_refs.options(p)
        if action == "share":
            p.add_argument("--issue", type=int, help="Pin the task issue, required for offline runs to post")
            p.add_argument("--publish", action="store_true", help="Authorize this exact GitHub comment")
            p.add_argument("--confirm", help="SHA-256 of the preview and destination")
        if action == "export":
            p.add_argument("--confirm", help="Approve exactly the previewed patch and manifest")
        if action == "status":
            p.add_argument("--online", action="store_true", help="Look up the confirmed PR and its CI run")
    return parser


def official(branch):
    """Use the named remote's effective fetch URL. A fork's origin is never an upstream base."""
    for name in ([branch] if branch else ["upstream/dev", "origin/dev"]):
        dev_branch.ref(name, for_pr=True)
        if "/" not in name:
            continue
        remote = name.split("/")[0]
        url = doctor.probe("git", "remote", "get-url", "--all", remote) or ""
        pattern = r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
        if re.fullmatch(pattern + re.escape(PROJECT) + r"(?:\.git)?/?", url, re.I):
            return name
    raise ValueError(f"Configure a trusted remote for github.com/{PROJECT} and select its dev branch.")


def refresh(branch):
    remote = branch.split("/")[0]
    ref = dev_branch.ref(branch, for_pr=True)
    command = ["git", "--no-replace-objects", "-c", "core.hooksPath=/dev/null",
               "-c", "http.followRedirects=false", "fetch", "--quiet", "--no-tags",
               "--no-recurse-submodules", remote, f"refs/heads/dev:{ref}"]
    # Use the user's configured Git transport. Never print URLs or credential-helper output.
    try:
        subprocess.run(command, cwd=ROOT, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"),
                       check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=180)
    except (subprocess.SubprocessError, OSError):
        raise ValueError("Cannot fetch the trusted dev branch. Check Git access. No trial started.") from None


def _select(args, suggestion):
    board = community.brief(improve_publish.GitHub() if args.online else None)
    chosen = args.task or board[suggestion]
    item = next((row for row in board["tasks"] if row["id"] == chosen), None)
    if item is None or item["status"] == "unavailable":
        raise ValueError("No available task matches the request. Run hack-af brief to choose another.")
    return item


def _static_plan(args, reason, item=None):
    if args.reference_prs:
        raise ValueError("A PR reference requires a Linux experiment. No static review substituted.")
    if args.starts or args.references_only:
        raise ValueError("An archived predictor requires a Linux experiment. No static review substituted.")
    if item is None:
        item = _select(args, "suggested_review")
    task = item["id"]
    assignment = community.task_spec(task).get("static_review")
    if not assignment:
        raise ValueError("This task has no browser review. Choose another with hack-af brief.")
    return dict(level=1, status="static_review", reason=reason, task=task, assignment=assignment,
                coordination=item["status"], issue=item["issue"], budget_sec=args.budget,
                auto_pr=False, guide="docs/browser.md",
                required_title=community.issue_title(task),
                next="Pin one dev commit and cite permanent line links. Follow docs/browser.md to "
                     "verify the owner issue, check for duplicates and post one review comment "
                     "when authorized. Otherwise return the draft.")


def _cloud_plan(args, reason, branch):
    """Plan from cached official dev. Never authorize a push, reservation or local session."""
    base = doctor.probe("git", "--no-replace-objects", "show-ref", "--verify", "--hash", dev_branch.ref(branch))
    if not re.fullmatch(r"[0-9a-f]{40}", base or ""):
        return _static_plan(args, "Fetch the trusted dev branch to use Run on Harbor.")
    item = _select(args, "suggested_task") if args.task or args.guided else None
    task = item["id"] if item else None
    if task and community.task_spec(task)["kind"] == "review":
        return _static_plan(args, "Read-only task.", item)
    estimate = cloud_client.estimate_quota() if args.online else None
    deferred = estimate is not None and not can_reserve(estimate)
    return dict(level=2, status="cloud_deferred" if deferred else f"cloud_{args.tier}",
                reason=estimate["reason"] if deferred else reason, branch=branch, base_commit=base,
                task=task, assignment=community.task_prompt(task) if task else OPEN_RESEARCH,
                coordination=item["status"] if item else "independent", issue=item["issue"] if item else None,
                budget_sec=args.budget, tier=args.tier, auto_pr=False, guide="docs/cloud.md",
                sponsor_issue=cloud_client.SPONSOR_ISSUE, sponsor_quota=estimate,
                next=("Keep the candidate on a local topic branch. Record its commit and run hack-af harbor quota later. "
                      "Do not push, post or retry." if deferred else
                      f"Run hack-af harbor quota and confirm #{cloud_client.SPONSOR_ISSUE} explicitly offers "
                      f"{args.tier}. If either check fails, keep the candidate local. "
                      "To use Run on Harbor, refresh dev and commit the candidate on a topic branch. "
                      f"Preview with hack-af harbor plan --tier {args.tier}. "
                      "Sharing the branch and spending project funds require authorization. Follow docs/cloud.md."))


def prepare(args):
    if args.auto_pr and args.tier != "full":
        raise ValueError("--auto-pr requires --tier full")
    policy = quota_host.policy(args)
    if policy is None:
        return _prepare(args)
    if getattr(args, "no_fetch", False) and policy.source == "codex":
        raise ValueError("Cached planning cannot perform a live Codex quota check.")
    decision, scope = quota_host.inspect(ROOT, policy)
    plan = _prepare(args, decision)
    plan.update(quota_policy=asdict(policy), quota=decision)
    if args.action == "start" and plan["status"] == "planned":
        plan["quota_scope"] = scope
    return plan


def _prepare(args, decision=None):
    experiment_inputs.validate(args.starts, args.references_only, args.reference_prs)
    cached = getattr(args, "no_fetch", False)
    if cached and (args.action != "plan" or args.auto_pr or args.online or args.reference_prs):
        raise ValueError("Cached planning cannot use GitHub or authorize submission")
    level = getattr(args, "level", None)
    if level in ("1", "2") and args.auto_pr:
        raise ValueError("Levels 1 and 2 cannot use --auto-pr")
    if level == "3" and not args.auto_pr:
        raise ValueError("Level 3 requires separate submission authorization with --auto-pr")
    if args.task and community.task_spec(args.task)["kind"] == "review" and args.auto_pr:
        raise ValueError("Read-only audit. Use a local run without --auto-pr or select another task.")
    if args.branch is not None:
        dev_branch.ref(args.branch, for_pr=True)
    if decision is not None:
        if decision["action"] == "stop":
            return dict(status="blocked", reason=decision["reason"])
        if decision["action"] == "review" and level != "1":
            if level == "auto" and not args.auto_pr:
                return _static_plan(args, decision["reason"])
            return dict(status="blocked", reason=decision["reason"])
    if level == "1":
        return _static_plan(args, "Browser review requested.")
    automatic = level == "auto" and not args.auto_pr
    gap = None
    if automatic:
        if args.budget <= SHORT_BUDGET:
            return _static_plan(args, "The time budget is at most 15 minutes.")
        gap = doctor.trial_gap()
        if gap and (args.starts or args.references_only or args.reference_prs):
            raise ValueError("Pinned research inputs require a Linux experiment. Run on Harbor is unavailable.")
        if gap and (sys.version_info < (3, 11)
                    or doctor.probe("git", "rev-parse", "--is-shallow-repository") != "false"):
            return _static_plan(args, gap)
    if os.name == "nt" and not automatic:
        return dict(status="blocked", reason=doctor.WINDOWS_TRIAL)
    try:
        branch = official(args.branch)
    except ValueError:
        if automatic and args.branch is None:
            return _static_plan(args, "No trusted upstream remote was found.")
        raise
    if gap:
        return _cloud_plan(args, gap, branch)
    if not cached:
        refresh(branch)
    base = improve.pin(ROOT, branch, True, None)
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        failed = doctor.check(branch, True)
    checks = [line for line in output.getvalue().splitlines() if not line.startswith("Next ")]
    if doctor.probe("git", "rev-parse", "--is-shallow-repository") != "false":
        failed = True
        checks.append("FAIL  History requires a full clone. Fetch the complete upstream history.")
    github = None
    if args.auto_pr:
        try:
            rounds.current(ROOT, base)
        except (ValueError, subprocess.SubprocessError, OSError) as error:
            reason = str(error) if isinstance(error, ValueError) else "Fetch the complete upstream history."
            checks.append(f"FAIL  Cannot submit an experiment. {reason}")
            return dict(status="blocked", reason=reason, level=3, branch=branch, base_commit=base,
                        auto_pr=True, tier=args.tier, checks=checks, github=None)
        github = publish_preflight.inspect(ROOT, main=branch, base=base)
        failed = failed or github["status"] not in ("read_checks_passed", "fork_creation_possible")
    guided = args.task or args.guided
    item = _select(args, "suggested_submission" if args.auto_pr else "suggested_task") if guided else None
    chosen = item["id"] if item else None
    if chosen == "T003" and args.starts:
        raise ValueError("Read-only audit cannot replace the starting predictor")
    if chosen == "T003" and args.reference_prs:
        raise ValueError("Read-only independent audits cannot include PR references")
    sources = {}
    if args.reference_prs and not failed:
        rows = pr_inputs.select(args.reference_prs, improve_publish.GitHub())
        sources["reference_prs"] = rows
        sources["pinned_pr_args"] = [f"--reference-pr {r['number']}@{r['head_commit']}" for r in rows]
        sources["pr_base_mismatches"] = [r["number"] for r in rows if r["base_commit"] != base]
    return dict(status="blocked" if failed else ("cached" if cached else "planned"),
                level=3 if args.auto_pr else 2,
                branch=branch, base_commit=base, agent="session", task=chosen,
                assignment=community.task_prompt(chosen) if chosen else OPEN_RESEARCH,
                coordination=item["status"] if item else "independent", issue=item["issue"] if item else None,
                starts=args.starts, references_only=args.references_only,
                budget_sec=args.budget, tier=args.tier,
                auto_pr=args.auto_pr, checks=checks, github=github, **sources)


def private(path, *, create=False):
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o700):
        raise ValueError("Expected a private run directory owned by this user (0700)")
    return path


def workspace():
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    if build.resolve(strict=True) != build:
        raise ValueError("Use a local build directory, not a link")
    return private(build / "contributions", create=True)


def read(directory, name):
    path = directory / name
    if (path.resolve(strict=True) != path or not path.is_file() or path.stat().st_size > 1 << 20):
        raise ValueError("Invalid local receipt")
    return json.loads(path.read_bytes())


def receipt(directory):
    plan = read(private(directory), "plan.json")
    if plan["run"] != directory.name or not RUN_ID.fullmatch(directory.name):
        raise ValueError("Unexpected run ID")
    row = {k: plan[k] for k in ("run", "started_at", "task", "issue", "base_commit",
                                "budget_sec", "auto_pr", "tier")}
    for key in ("starts", "references_only", "reference_prs"):
        if plan.get(key):
            row[key] = plan[key]
    if "quota_policy" in plan:
        row["quota_policy"] = asdict(quota.Policy(**plan["quota_policy"]))
        if (directory / quota_host.NOTE).is_file():
            row["progress"] = quota_host.NOTE
    if "replay_of" in plan:
        row["replay_of"] = plan["replay_of"]
    return row


def _status(directory, row):
    if "replay_of" in row:
        from tools import replay_run, attempts
        result = replay_run.receipt(directory, row)
        if attempts.encode(result) != attempts.encode(read(directory, "replay.json")):
            raise ValueError("Replay receipt does not match the local measurement")
        return dict(status="finished", code=0, aggregate_match=result["aggregate_match"], credit_awarded=False)
    state = supervisor.status(directory)
    if "quota_policy" in row and state["status"] == "ready" and quota_host.paused(directory):
        return dict(status="paused", code=0, reason="Recheck with contribute resume RUN. Harbor time continues.")
    return state


def runs(folder):
    for path in folder.iterdir():
        if RUN_ID.fullmatch(path.name) and (path / "plan.json").is_file():
            row = receipt(path)
            yield {**row, "status": _status(path, row)["status"]}


def launch(plan):
    if plan["status"] != "planned":
        return plan
    import fcntl
    folder = workspace()
    # Only one identical request may start at a time, even after a client timeout.
    fd = os.open(folder, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        for row in runs(folder):
            if (row["status"] in ACTIVE and row["task"] == plan["task"]
                    and row["base_commit"] == plan["base_commit"]
                    and all(row.get(k, []) == plan.get(k, [])
                            for k in ("starts", "references_only", "reference_prs"))):
                if any(row.get(k) != plan.get(k) for k in ("budget_sec", "tier", "auto_pr", "quota_policy")):
                    raise ValueError(f"An active run {row['run']} has a different budget, tier or PR policy. "
                                     "Inspect its status. No options have changed.")
                if row["status"] == "paused":
                    return dict(row, reconnected=True, code=1, reason="Use contribute resume RUN to recheck.")
                return dict(row, reconnected=True)
        # Git preflight and waiting for the launch lock can outlive a reading.
        if "quota_policy" in plan:
            policy = quota.Policy(**plan["quota_policy"])
            decision, scope = quota_host.inspect(ROOT, policy)
            if decision["action"] != "trial":
                return dict(status="blocked", reason=decision["reason"], quota=decision)
            if scope != plan["quota_scope"]:
                return dict(status="blocked", reason="Quota profile or windows changed during preflight.")
            plan = {k: v for k, v in plan.items() if k != "quota"}
        run = uuid.uuid4().hex[:12]
        directory = folder / run
        directory.mkdir(mode=0o700)
        if "quota_policy" in plan:
            quota_host.checkpoint(directory, paused=False, reason=decision["reason"])
        improve.save(directory / "plan.json", dict(plan, run=run, started_at=int(time.time()),
                                                   supports_references=True))
        command = [sys.executable, "-IB", str(ROOT / "tools/improve.py"), "improve",
                   "--agent", "session", "--branch", plan["branch"], "--no-fetch",
                   "--base", plan["base_commit"], "--budget", str(plan["budget_sec"]),
                   "--tier", plan["tier"],
                   "--out", str(directory / "trial")]
        if plan["task"]:
            command.extend(["--research-task", plan["task"]])
        for key, option in (("starts", "--from-commit"), ("references_only", "--reference-commit")):
            for oid in plan.get(key, []):
                command.extend([option, oid])
        for source in plan.get("reference_prs", []):
            command.extend(["--reference-pr", f"{source['number']}@{source['head_commit']}"])
        if plan["auto_pr"]:
            command.append("--auto-pr")
        state = supervisor.start(directory, command, cwd=ROOT)
        return {**receipt(directory), **state, "reconnected": False}
    finally:
        os.close(fd)


def ci(number, candidate):
    client = improve_publish.GitHub()
    repo = f"repos/{PROJECT}"
    pr = client.api(f"{repo}/pulls/{number}")
    if (pr["number"] != number or pr["base"]["repo"]["full_name"].lower() != PROJECT
            or pr["base"]["ref"] != "dev" or pr["head"]["sha"] != candidate):
        return {"status": "pr_changed"}
    response = client.api(f"{repo}/actions/runs?head_sha={candidate}&event=pull_request&per_page=30")
    jobs = []
    for job in response["workflow_runs"]:
        links = job.get("pull_requests")
        source = pr["head"].get("repo") or {}
        # Fork runs often have no associated PRs. Show a run only for this
        # exact fork, branch and commit. These are advisory check links.
        fork_match = (links == [] and type(source.get("id")) is int
                      and source["id"] != pr["base"]["repo"].get("id")
                      and (job.get("head_repository") or {}).get("id") == source["id"]
                      and pr["head"].get("ref") and job.get("head_branch") == pr["head"]["ref"])
        if (job.get("head_sha") == candidate and job.get("path") == ".github/workflows/compare.yml"
                and job.get("event") == "pull_request" and type(job.get("id")) is int
                and (fork_match or any(p.get("number") == number for p in links or []))):
            jobs.append({"id": job["id"], "status": job["status"], "conclusion": job["conclusion"]})
    return {"pr_state": pr["state"], "merged": pr["merged"], "checks": jobs}


def outcome(directory, row, online):
    # Receipts are a local progress view only, never a publication authorization.
    trial = directory / "trial"
    if not (trial / "run.json").is_file():
        return {}
    run = read(trial, "run.json")
    result, = run["rounds"]
    if (run["start"] != row["base_commit"] or result["base_commit"] != row["base_commit"]
            or run["tier"] != row["tier"] or result.get("research_task") != row["task"]
            or not re.fullmatch("[a-f0-9]{40}", result["candidate_commit"])):
        raise ValueError("Trial result does not match this run")
    if "reference_prs" in row or "reference_prs" in result:
        sources = pr_inputs.validate_records(result.get("reference_prs"))
        if ([(r["number"], r["head_commit"]) for r in sources]
                != [(r["number"], r["head_commit"]) for r in row.get("reference_prs", [])]):
            raise ValueError("PR references do not match the planned versions")
    summary = {k: result[k] for k in ("candidate_commit", "start_commit", "parents", "reference_prs", "delta",
                                      "eligible", "publication", "harbor")
               if k in result}
    summary["result"] = result["status"]
    summary["review"] = str((trial / "review/review.md").relative_to(ROOT))
    summary["archive_preview"] = ("bin/hack-af experiments publish --review "
                                  + str((trial / "review").relative_to(ROOT)) + " --author LOGIN")
    summary["archive_hint"] = "Use --via-fork for owner import from your existing direct fork."
    if result.get("publication") == "unconfirmed":
        summary["attention"] = "Check the candidate branch and PR before retrying. No automatic resubmission."
    if "pull_request" in result:
        pr = result["pull_request"]
        n = pr["number"]
        if (type(n) is not int or n < 1 or pr["candidate"] != result["candidate_commit"]
                or pr["base_branch"] != "dev"):
            raise ValueError("Unexpected PR receipt")
        summary["pr"] = f"https://github.com/{PROJECT}/pull/{n}"
        # Older receipts pushed the measured candidate itself.
        head = pr.get("experiment_commit", result["candidate_commit"])
        if not isinstance(head, str) or not re.fullmatch("[0-9a-f]{40}", head):
            raise ValueError("Invalid PR head")
        if "experiment_commit" in pr:
            if (not re.fullmatch(r"[0-9]{8}-[a-f0-9]{8}", pr.get("experiment", ""))
                    or not re.fullmatch("[0-9]{6}", pr.get("round", "")) or head == pr["candidate"]):
                raise ValueError("Invalid experiment receipt")
            summary.update({k: pr[k] for k in ("experiment", "experiment_commit", "round")})
        if online:
            try:
                summary["github"] = ci(n, head)
            except (improve_publish.PublishError, ValueError, KeyError, TypeError):
                summary["github"] = {"status": "unavailable", "hint": "Check PR and Actions read access."}
    return summary


def dispatch(args):
    if args.action == "quota":
        return quota_host.query(ROOT, args)
    if args.action == "quota-update":
        return quota_host.update(ROOT, args, sys.stdin.buffer)
    if args.action in ("plan", "start"):
        plan = prepare(args)
        return plan if args.action == "plan" else launch(plan)
    if os.name == "nt":
        return dict(status="blocked", reason=doctor.WINDOWS_TRIAL)
    folder = workspace()
    if args.action == "list":
        return {"runs": sorted(runs(folder), key=lambda row: row["started_at"], reverse=True)}
    if not RUN_ID.fullmatch(args.run):
        raise ValueError("Expected a local run ID. Use hack-af contribute list.")
    directory = folder / args.run
    row = receipt(directory)
    guard = None
    if "quota_policy" in row:
        def guard():
            return quota_host.gate(ROOT, directory, read(directory, "plan.json"),
                                   resume=args.action == "resume")
    if args.action in ("checkpoint", "resume"):
        if guard is None:
            raise ValueError("This run uses a time budget only.")
        with supervisor._exclusive(directory):
            if args.action == "checkpoint" and args.save_note:
                quota_host.write_note(directory, sys.stdin.buffer)
                row["progress"] = quota_host.NOTE
            state = supervisor.status(directory)
            if state["status"] != "ready":
                return {**row, **state, "code": 1}
            return {**row, **guard()}
    if "replay_of" in row and args.action not in ("report", "share", "status"):
        raise ValueError("Replay is complete. Use status, report or share.")
    if args.action in ("report", "share", "export"):
        if row["task"] is None:
            raise ValueError("For open experiments use experiments publish --review "
                             f"build/contributions/{row['run']}/trial/review --author LOGIN to preview")
        with supervisor._exclusive(directory):
            state = _status(directory, row)["status"]
            if args.action == "report":
                return attempt_sharing.report(directory, row, state)
            if args.action == "export":
                from tools import replay
                return replay.export(directory, row, state, args.confirm)
            return attempt_sharing.share(directory, row, state, issue=args.issue,
                                         publish=args.publish, confirm=args.confirm)
    if args.action == "exec":
        data = sys.stdin.buffer.read(session_client.REQUEST_LIMIT + 1)
        reply = supervisor.execute(directory, data.decode(), guard=guard)
    elif args.action == "task":
        reply = supervisor.task(directory, guard=guard)
    elif args.action == "finish":
        approval = None
        if args.references is not None:
            if not row["task"] or not row["auto_pr"] or read(directory, "plan.json").get("supports_references") is not True:
                raise ValueError("References require a session started with --auto-pr and reference support")
            approval = research_refs.preview(ROOT, row["task"], row["base_commit"], args.references,
                                             args.confirm_references, run=row["run"])
            if args.confirm_references is None:
                return approval
        elif args.confirm_references is not None:
            raise ValueError("Supply --references FILE with --confirm-references")
        reply = supervisor.finish(directory, approval=approval)
    else:
        reply = _status(directory, row)
        if reply["status"] in ("finished", "failed"):
            row.update(outcome(directory, row, args.online))
    return {**row, **reply}


def main():
    args = options().parse_args()
    try:
        result = dispatch(args)
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
        if result.get("status") in ("failed", "blocked") or result.get("publication") == "unconfirmed":
            return 1
        return result.get("code", 0)
    except (ValueError, improve_publish.PublishError) as exc:
        print(json.dumps({"status": "error", "reason": str(exc)}))
    except (KeyError, TypeError, RuntimeError, OSError, subprocess.SubprocessError, RecursionError):
        print(json.dumps({"status": "error", "reason": "Check local run files, repository and access."}))
    return 2


if __name__ == "__main__":
    sys.exit(main())
