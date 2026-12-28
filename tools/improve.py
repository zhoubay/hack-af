"""Run a public Harbor improvement trial from a pinned community branch."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import uuid

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
from tools import dev_branch, improve_publish, improve_review, improve_task, milestone, tiers


def seconds(value):
    match = re.fullmatch(r"([1-9][0-9]{0,5})([smh]?)", value)
    if match:
        amount = int(match[1]) * {"": 1, "s": 1, "m": 60, "h": 3600}[match[2]]
        if amount <= 86400:
            return amount
    raise argparse.ArgumentTypeError("Use a budget from 1s to 24h, e.g. 30m")


def options():
    root = argparse.ArgumentParser(prog="hack-af")
    sub = root.add_subparsers(required=True)
    p = sub.add_parser("improve", description=__doc__)
    p.add_argument("--repo", type=Path, default=ROOT)
    p.add_argument("--branch", "--main", default=dev_branch.DEFAULT,
                   help="Trusted remote/dev (default origin/dev) or dev. Use main only for replay.")
    p.add_argument("--no-fetch", action="store_true")
    p.add_argument("--base", help="Require this exact baseline SHA")
    p.add_argument("--out", type=Path, help="Fresh run directory")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--prepare-only", action="store_true")
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--proposal", type=Path, help="Recheck a previous proposal")
    p.add_argument("--agent", choices=["terminus-2", "oracle", "session"], default="terminus-2")
    p.add_argument("--model", help="Provider/model for the host-side Terminus agent")
    p.add_argument("--budget", type=seconds, default=3600, help="Time per agent, e.g. 2h")
    p.add_argument("--rounds", type=int, default=1, help="Experimental rounds in a local lineage")
    p.add_argument("--check-only", action="store_true")
    p.add_argument("--tier", choices=tiers.SIZES, help="Default quick, or extended with --auto-pr")
    p.add_argument("--runner-image", default="hack-af-runner:rc1")
    p.add_argument("--scorer-image", default="hack-af-scorer:rc1")
    p.add_argument("--auto-pr", action="store_true", help="Publish a qualifying PR to zhoubay/hack-af dev")
    return root


def validate(args):
    dev_branch.ref(args.branch, for_pr=args.auto_pr)
    if not 1 <= args.rounds <= 20:
        raise ValueError("Use 1 to 20 rounds")
    if args.rounds > 1 and (args.auto_pr or args.proposal or args.prepare_only or args.dry_run):
        raise ValueError("Multiple rounds are local trials only")
    if args.check_only and not args.proposal:
        raise ValueError("--check-only requires --proposal")
    if args.auto_pr and (args.dry_run or args.prepare_only or args.check_only or args.tier == "quick"):
        raise ValueError("Publishing requires a fresh extended or full comparison")
    if args.auto_pr and (args.runner_image, args.scorer_image) != (
            "hack-af-runner:rc1", "hack-af-scorer:rc1"):
        raise ValueError("Use the standard public evaluator images for PRs")
    if not (args.prepare_only or args.proposal):
        if args.agent == "terminus-2" and not args.model:
            raise ValueError("Provide --model provider/model or use --agent session or oracle")
        if args.model and (args.agent != "terminus-2" or
                           not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/+-]{0,79}", args.model)):
            raise ValueError("Use a provider/model identifier with terminus-2")
    elif args.model:
        raise ValueError("Use --model only when starting an agent")
    args.tier = args.tier or ("extended" if args.auto_pr else "quick")


def pin(repo, branch, no_fetch, expected):
    ref = dev_branch.ref(branch)
    if "/" in branch and not no_fetch:
        remote, name = branch.split("/")
        subprocess.run(["git", "-C", str(repo), "-c", "core.hooksPath=/dev/null",
                        "fetch", "--no-tags", "--no-recurse-submodules", remote,
                        f"refs/heads/{name}:{ref}"], check=True, timeout=180,
                       stdin=subprocess.DEVNULL)
    oid = milestone._ref(repo, ref)
    if expected is not None and oid != expected:
        raise ValueError("The requested baseline commit has changed")
    return oid


def save(path, data):
    with path.open("x", encoding="utf8") as f:
        json.dump(data, f, indent=2, allow_nan=False)
        f.write("\n")


def replace_record(path, data):
    """Replace one of this run's local receipts after a confirmed GitHub response."""
    draft = path.with_name(f".{path.name}.{uuid.uuid4().hex}")
    save(draft, data)
    draft.replace(path)


def launch(args, work, task, base):
    agent = {"override_timeout_sec": args.budget}
    if args.agent == "session":
        session = work / "session"
        agent.update(import_path="tools.improve_session:LocalSessionAgent",
                     kwargs={"session_dir": str(session)})
        print("Session directory", session, flush=True)
    else:
        agent.update(name=args.agent)
        if args.model:
            agent.update(model_name=args.model, kwargs={"record_terminal_session": False})
    jobs = work / "jobs"
    config = work / "job.yaml"
    save(config, {"jobs_dir": str(jobs), "tasks": [{"path": str(task)}],
                  "agents": [agent], "n_concurrent_trials": 1,
                  "environment": {"type": "docker", "force_build": True}})
    # Only the host model client and Docker transport need provider settings.
    allow = {"PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "DOCKER_HOST", "DOCKER_CONTEXT",
             "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH", "DOCKER_CONFIG", "XDG_RUNTIME_DIR",
             "NO_PROXY", "HTTPS_PROXY", "HTTP_PROXY", "SSL_CERT_FILE"}
    if args.agent == "terminus-2":
        allow.update({"OPENAI_API_KEY", "OPENAI_BASE_URL", "ANTHROPIC_API_KEY",
                      "GEMINI_API_KEY", "OPENROUTER_API_KEY", "OPENAI_API_BASE"})
    env = {k: v for k, v in os.environ.items() if k in allow}
    env.update(HARBOR_TELEMETRY="0", LITELLM_LOCAL_MODEL_COST_MAP="True",
               PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1")
    subprocess.run(["harbor", "run", "--config", str(config)] +
                   (["--dry-run", "--skip-credential-checks"] if args.dry_run else []), check=True,
                   cwd=work, env=env, stdin=subprocess.DEVNULL)
    if args.dry_run:
        return None
    return completed(jobs, base)


def completed(jobs, base):
    results = list(jobs.glob("*/*/result.json"))
    if len(results) != 1:
        raise ValueError("Expected a single completed Harbor trial")
    return read_trial(results[0].parent, base)


def read_trial(trial, base):
    run = json.loads((trial / "result.json").read_text())
    if (run["exception_info"] is not None or not run["finished_at"]
            or run["verifier_environment_mode"] != "separate" or run["reward_valid"] is not True):
        raise ValueError(f"Harbor trial failed or was incomplete. Inspect {trial / 'result.json'}")
    check = json.loads((trial / "verifier/improvement.json").read_text())
    if (check.get("base_commit") != base or check.get("official") is not False
            or check.get("total_cases") != tiers.SIZES["quick"]
            or run["verifier_result"]["rewards"]["reward"] != check["reward"]):
        raise ValueError("Incomplete, rejected or mismatched Harbor trial")
    proposal = trial / "artifacts/app/proposal"
    if proposal.resolve(strict=True) != proposal:
        raise ValueError("Unexpected link in Harbor artifact path")
    return proposal, check


def advance(repo, review_dir, result, dest):
    """Rebuild an experimental dev branch without touching the contributor's Git index."""
    candidate = result["candidate_commit"]
    dest.mkdir()
    improve_publish._verify_bundle(repo, review_dir / "candidate.bundle", dest, result)
    ref = dev_branch.ref(dev_branch.TARGET)
    improve_review._git(dest, "update-ref", ref, candidate)
    if milestone._ref(dest, ref) != candidate:
        raise ValueError("Failed to advance the temporary baseline")
    return candidate


def run(args):
    validate(args)
    # Check for a host credential before a paid run. No GitHub request until
    # the independent comparison qualifies. The session never sees this client.
    publisher = improve_publish.GitHub() if args.auto_pr else None
    repo, branch = args.repo.resolve(strict=True), args.branch
    base = pin(repo, branch, args.no_fetch, args.base)
    out = (args.out or ROOT / "build" / ("i-" + uuid.uuid4().hex[:10])).absolute()
    if out.exists() or out.is_symlink() or out.resolve().is_relative_to((repo / "submission").resolve()):
        raise ValueError("Use a new output directory outside submission/")
    out.mkdir(parents=True, mode=0o700)
    out = out.resolve()
    print("Run directory", out, flush=True)
    label = "exported proposal" if args.proposal else args.agent
    if args.model:
        label += " / " + args.model
    records = []
    summary = {"start": base, "agent": label, "budget_sec": args.budget,
               "tier": args.tier, "rounds": records, "official": False}
    with TemporaryDirectory(prefix="relay-", dir=out) as tmp:
        for index in range(1, args.rounds + 1):
            work = out if args.rounds == 1 else out / f"round-{index:02d}"
            task = work / "hack-af-improve"
            row = {"base_commit": base}
            records.append(row)
            proposal = args.proposal
            check = None
            if not proposal:
                improve_task.build(repo, base, task, main=branch)
                if index > 1:
                    last = records[-2]
                    summary_keys = ("base_commit", "candidate_commit", "status", "delta", "next_base")
                    outcome = {k: last[k] for k in summary_keys}
                    with (task / "instruction.md").open("a") as instructions:
                        instructions.write("\n## Last local experiment\n\n")
                        instructions.write("Host result on the " + args.tier + " development panel.\n\n")
                        instructions.write(json.dumps(outcome, allow_nan=False) + "\n")
                        instructions.write("Build on the pinned version. Try a distinct change.\n")
                if not args.prepare_only:
                    trial = launch(args, work, task, base)
                if args.prepare_only or args.dry_run:
                    row["status"] = "prepared" if args.prepare_only else "dry_run"
                    break
                proposal, check = trial
                row["harbor_reward"] = check["reward"]
            print(f"Reviewing {base} on {args.tier}", flush=True)
            evidence = work / "review"
            result = improve_review.review(
                repo, base, proposal, evidence, tier=args.tier, check_only=args.check_only,
                runner_image=args.runner_image, scorer_image=args.scorer_image)
            if check:
                for side in ("base", "candidate"):
                    if check[side]["submission_sha256"] != result["sources"][side]["submission_sha256"]:
                        raise ValueError("Agent submission changed after the Harbor trial")
            row.update({key: result[key] for key in
                        ("candidate_commit", "status", "eligible", "delta", "patch_sha256")})
            row["next_base"] = base
            if args.auto_pr:
                row["publication"] = "unconfirmed" if result["eligible"] else "not_eligible"
            if index < args.rounds and result["status"] == "improved":
                dest = Path(tmp) / str(index)
                base = advance(repo, evidence, result, dest)
                repo, branch = dest, dev_branch.TARGET
                row["next_base"] = base
            save(work / "round.json", row)
    save(out / "run.json", summary)
    # An interrupted API call may already have created a branch or PR.
    # Keep the score and the candidate SHA even on a timeout or interruption.
    if args.auto_pr and result["eligible"]:
        pr = improve_publish.publish(repo, result, bundle=evidence / "candidate.bundle",
                                     agent=label, client=publisher)
        row.update(pull_request=pr, publication="created" if pr["created"] else "reused")
        replace_record(out / "round.json", row)
        replace_record(out / "run.json", summary)
    return summary


def main():
    os.umask(0o077)
    parser = options()
    args = parser.parse_args()
    try:
        print(json.dumps(run(args), indent=2, allow_nan=False))
    except (ValueError, KeyError, TypeError, RuntimeError, OSError, subprocess.SubprocessError) as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()
