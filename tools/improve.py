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
from tools import (dev_branch, experiment_inputs, improve_publish, improve_review, improve_task,
                   milestone, research_refs, revisions, rounds, tiers, trial_links)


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
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument("--repo", type=Path, default=ROOT)
    p.add_argument("--branch", "--main", default=dev_branch.DEFAULT,
                   help="Trusted remote/dev (default origin/dev) or dev. Use main only for replay.")
    p.add_argument("--no-fetch", action="store_true")
    p.add_argument("--base", help="Require this exact baseline SHA")
    p.add_argument("--out", type=Path, help="Fresh run directory")
    p.add_argument("--check-only", action="store_true", help="Inspect the proposal without scoring or publishing")
    p.add_argument("--tier", choices=tiers.SIZES,
                   help="Default full for research, quick for import-trial. --auto-pr requires full.")
    p.add_argument("--runner-image", default="hack-af-runner:rc1")
    p.add_argument("--scorer-image", default="hack-af-scorer:rc1")
    p.add_argument("--auto-pr", action="store_true",
                   help="Submit an eligible Full gain as an experiment PR for the open round on dev")
    remote = sub.add_parser("import-trial", parents=[p],
                            description="Review an authorized Hub trial or an existing local trial on dev.")
    source = remote.add_mutually_exclusive_group(required=True)
    source.add_argument("--trial-id", type=trial_links.identifier, help="Harbor Hub trial UUID")
    source.add_argument("--local-dir", type=Path, help="Local trial directory containing result.json and lock.json")
    remote.add_argument("--archive-base", metavar="SHA",
                        help="Recheck a historical trial on its original dev ancestor for archival only")
    remote.set_defaults(agent=None, rounds=1, budget=None, model=None,
                        proposal=None, prepare_only=False, dry_run=False, importing=True,
                        research_task=None, references=None, confirm_references=None, starts=[], references_only=[],
                        reference_prs=[])
    p = sub.add_parser("improve", parents=[p], description=__doc__)
    p.set_defaults(importing=False, trial_id=None, local_dir=None, archive_base=None)
    experiment_inputs.options(p)
    p.add_argument("--research-task", help="Select a curated assignment for a new local trial")
    research_refs.options(p)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--prepare-only", action="store_true")
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--proposal", type=Path, help="Recheck a previous proposal")
    p.add_argument("--agent", choices=["terminus-2", "oracle", "session"], default="terminus-2")
    p.add_argument("--model", help="Provider/model for the host-side Terminus agent")
    p.add_argument("--budget", type=seconds, default=3600, help="Time per agent, e.g. 2h")
    p.add_argument("--rounds", type=int, default=1, help="Experimental rounds in a local lineage")
    return root


def validate(args):
    dev_branch.ref(args.branch, for_pr=args.auto_pr or args.importing or bool(args.reference_prs))
    experiment_inputs.validate(args.starts, args.references_only, args.reference_prs)
    if (args.starts or args.references_only or args.reference_prs) and (args.proposal or args.rounds != 1):
        raise ValueError("Choose sources for a new single-round experiment")
    if args.reference_prs and args.research_task == "T003":
        raise ValueError("Read-only independent audits cannot include PR references")
    if args.starts and args.research_task == "T003":
        raise ValueError("A read-only audit cannot start from an alternate predictor")
    if args.archive_base and (args.auto_pr or not re.fullmatch("[a-f0-9]{40}", args.archive_base)):
        raise ValueError("--archive-base needs an exact historical dev SHA and cannot publish a PR")
    if args.references is not None and not (args.auto_pr and args.research_task):
        raise ValueError("Use --references with --research-task and --auto-pr")
    if args.confirm_references is not None and args.references is None:
        raise ValueError("Supply --references FILE with --confirm-references")
    if not 1 <= args.rounds <= 20:
        raise ValueError("Use 1 to 20 rounds")
    if args.rounds > 1 and (args.auto_pr or args.proposal or args.prepare_only or args.dry_run):
        raise ValueError("Multiple rounds are local trials only")
    if args.check_only and not (args.proposal or args.importing):
        raise ValueError("--check-only requires --proposal")
    if args.auto_pr and (args.dry_run or args.prepare_only or args.check_only or args.tier not in (None, "full")):
        raise ValueError("Publishing requires a fresh full 1,000-case comparison")
    if args.auto_pr and (args.runner_image, args.scorer_image) != (
            "hack-af-runner:rc1", "hack-af-scorer:rc1"):
        raise ValueError("Use the standard public evaluator images for PRs")
    if args.references is not None and args.confirm_references is None:
        return  # A references preview never starts an agent.
    if not (args.prepare_only or args.proposal or args.importing):
        if args.agent == "terminus-2" and not args.model:
            raise ValueError("Provide --model provider/model or use --agent session or oracle")
        if args.model and (args.agent != "terminus-2" or
                           not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/+-]{0,79}", args.model)):
            raise ValueError("Use a provider/model identifier with terminus-2")
    elif args.model:
        raise ValueError("Use --model only when starting an agent")
    args.tier = args.tier or ("quick" if args.importing and not args.auto_pr else "full")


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
    return completed(jobs, base, tier=args.tier)


def completed(jobs, base, *, tier="full"):
    results = list(jobs.glob("*/*/result.json"))
    if len(results) != 1:
        raise ValueError("Expected a single completed Harbor trial")
    return read_trial(results[0].parent, base, tier=tier)


def read_trial(trial, base, *, run=None, tier=None):
    if run is None:
        run = trial_links.metadata(trial, "result.json")
    if (run["exception_info"] is not None or not run["finished_at"]
            or run["verifier_environment_mode"] != "separate" or run["reward_valid"] is not True):
        raise ValueError(f"Harbor trial failed or was incomplete. Inspect {trial / 'result.json'}")
    check = trial_links.metadata(trial, "verifier/improvement.json")
    reward = run["verifier_result"]["rewards"]["reward"]
    if check.get("base_commit") != base:
        raise ValueError("The trial uses a different baseline. Rerun the experiment on the selected dev commit.")
    # Imported trials may predate the selected host review tier. Newly launched
    # trials must match the panel we requested, even for a zero reward.
    count = check.get("total_cases")
    if (check.get("official") is not False
            or type(count) is not int or count not in tiers.SIZES.values()
            or (tier is not None and count != tiers.SIZES[tier])
            or type(reward) not in (int, float) or not 0 <= reward <= 1
            or type(check.get("reward")) not in (int, float) or reward != check["reward"]):
        raise ValueError("Incomplete, rejected or mismatched Harbor trial")
    proposal = trial / "artifacts/app/proposal"
    if proposal.resolve(strict=True) != proposal:
        raise ValueError("Unexpected link in Harbor artifact path")
    return proposal, check


def local_seed(repo, review_dir, result, dest):
    """Expose the previous winner as input while keeping every bundle based on pinned dev."""
    candidate, base = result["candidate_commit"], result["base_commit"]
    dest.mkdir()
    improve_publish._verify_bundle(repo, review_dir / "candidate.bundle", dest, result)
    ref = dev_branch.ref(dev_branch.TARGET)
    improve_review._git(dest, "update-ref", ref, base)
    # When sharing, resolve the earlier round only after the contributor has
    # authorized its own archive record. No implicit publication of private inputs.
    return dict(start_commit=candidate, parents=[candidate], combined_commits=[candidate],
                bases=[base], parent_experiments=None)


def _assign(path, task_id, base):
    """Apply reviewed goals to this local task, keeping isolation and packaging requirements."""
    from tools import community

    assignment = community.task_prompt(task_id)
    kind = community.task_spec(task_id)["kind"]
    instructions = path.read_text()
    if kind == "review":
        # The standard improvement goal asks for an edit and reads RULES.md first.
        # A read-back needs the opposite order and an unchanged control.
        _, marker, handoff = instructions.partition("## Review prior experiments")
        if not marker:
            raise ValueError("Missing research and handoff instructions")
        instructions = f"""# Independent review of hack-af at `{base}`

Work offline in /app/repo. Leave credentials, Git, GitHub and publishing to the host.
Keep the predictor, catalog and tests unchanged. Write your independent reading
of the source before opening RULES.md, the catalog or historical explanations.
Record the comparison and any discrepancies in proposal.md. Give actual
observations in experiments.json. In ablation.json explain why there was no
intervention. No invented measurements. A tie is expected.

{marker}{handoff}"""
    elif kind == "replication":
        _, marker, rest = instructions.partition("## Workspace")
        if not marker:
            raise ValueError("Missing workspace instructions")
        instructions = (f"Reproduce the selected experiment against `{base}`. "
                        "Give credit to the original work and report the result even on a loss. "
                        "Separate any new hypothesis from the replication.\n\n" + marker + rest)
    path.write_text("## Selected community task\n\n" + assignment + "\n\n" + instructions)


def run(args, *, supervised=False):
    validate(args)
    if args.research_task is not None:
        if args.proposal:
            raise ValueError("Select a research task when starting the trial, not after export")
        from tools import community
        if community.task_spec(args.research_task)["kind"] == "review" and args.auto_pr:
            raise ValueError("Read-only audit. Omit --auto-pr.")
    if supervised and args.references is not None:
        raise ValueError("Add supervised references with contribute finish")
    # Check for a host credential before a paid run. Only explicitly selected
    # sources are fetched before evaluation. The session never sees the client.
    preview_only = args.references is not None and args.confirm_references is None
    publisher = improve_publish.GitHub() if args.auto_pr and not preview_only else None
    repo, branch = args.repo.resolve(strict=True), args.branch
    base = pin(repo, branch, args.no_fetch, args.base)
    if args.archive_base:
        if args.archive_base not in revisions._git(repo, "rev-list", "--first-parent", base).decode().split():
            raise ValueError("Archive base must be on the official development history")
        base = args.archive_base
    references = None
    if args.references is not None:
        approval = research_refs.preview(repo, args.research_task, base, args.references, args.confirm_references)
        if preview_only:
            return approval
        references = approval["references"]
    if args.auto_pr:
        # Fail before importing a trial or starting a paid run. The publisher
        # checks the round again inside the independently verified bundle.
        rounds.current(repo, base)
    lineage = experiment_inputs.resolve(repo, base, args.starts, args.references_only, prs=args.reference_prs)
    if __name__ == "__main__" and (args.agent == "session" or lineage):
        # Source reads are finished. Only the host publisher retains a credential.
        for key in ("GH_TOKEN", "GITHUB_TOKEN"):
            os.environ.pop(key, None)
    out = (args.out or ROOT / "build" / ("i-" + uuid.uuid4().hex[:10])).absolute()
    if out.exists() or out.is_symlink() or out.resolve().is_relative_to((repo / "submission").resolve()):
        raise ValueError("Use a new output directory outside submission/")
    out.mkdir(parents=True, mode=0o700)
    out = out.resolve()
    print("Run directory", out, flush=True)
    label = "exported proposal" if args.proposal else args.agent
    if args.importing:
        label = "Hub trial" if args.trial_id else "local trial"
    if args.model:
        label += " / " + args.model
    records = []
    summary = {"start": base, "agent": label, "budget_sec": args.budget,
               "tier": args.tier, "rounds": records, "official": False}
    if lineage:
        summary["exploration"] = lineage
    best_delta = 0
    with TemporaryDirectory(prefix="relay-", dir=out) as tmp:
        for index in range(1, args.rounds + 1):
            work = out if args.rounds == 1 else out / f"round-{index:02d}"
            task = work / "hack-af-improve"
            row = {"base_commit": base}
            if lineage:
                row.update(start_commit=lineage["start_commit"], parents=lineage["parents"])
                if lineage.get("reference_prs"):
                    row["reference_prs"] = lineage["reference_prs"]
            if args.research_task:
                row["research_task"] = args.research_task
            records.append(row)
            proposal = args.proposal
            check, origin = None, None
            if args.importing:
                local_run = None
                if args.trial_id:
                    from tools import hub_trial
                    trial_dir = work / "trial"
                    proof = hub_trial.import_trial(args.trial_id, base, trial_dir)
                    origin = trial_links.validated(proof, base)
                    if origin["trial_id"] != args.trial_id or origin["source"] == "local":
                        raise ValueError("Unexpected remote trial identity")
                else:
                    trial_dir = args.local_dir.absolute()
                    if trial_dir.resolve(strict=True) != trial_dir:
                        raise ValueError("Unexpected link in local trial path")
                    local_run = trial_links.metadata(trial_dir, "result.json")
                    origin = trial_links.local(trial_dir, base, local_run)
                proposal, check = read_trial(trial_dir, base, run=local_run)
            elif not proposal:
                improve_task.build(repo, base, task, main=branch, lineage=lineage, tier=args.tier)
                if args.research_task:
                    _assign(task / "instruction.md", args.research_task, base)
                if index > 1:
                    last = records[-2]
                    summary_keys = ("base_commit", "candidate_commit", "status", "delta", "next_start")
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
                if proposal.is_relative_to(work / "jobs"):
                    trial_dir = proposal.parents[2]
                    origin = trial_links.local(trial_dir, base, trial_links.metadata(trial_dir, "result.json"))
            if check is not None:
                row["harbor_reward"] = check["reward"]
            if origin is not None:
                row["harbor"] = origin
            print(f"Reviewing {base} on {args.tier}", flush=True)
            evidence = work / "review"
            result = improve_review.review(
                repo, base, proposal, evidence, tier=args.tier, check_only=args.check_only,
                runner_image=args.runner_image, scorer_image=args.scorer_image,
                harbor=origin, trial_check=check, research_task=args.research_task, round_submission=args.auto_pr,
                **({"lineage": lineage} if lineage else {}),
                **({"archive_only": True} if args.archive_base else {}))
            row.update({key: result[key] for key in
                        ("candidate_commit", "status", "eligible", "delta", "patch_sha256")})
            row["next_base"] = base
            row["next_start"] = lineage["start_commit"] if lineage else base
            if args.auto_pr:
                row["publication"] = "unconfirmed" if result["eligible"] else "not_eligible"
            if (index < args.rounds and result["status"] == "improved"
                    and result["delta"] > best_delta):
                dest = Path(tmp) / str(index)
                lineage = local_seed(repo, evidence, result, dest)
                repo, branch = dest, dev_branch.TARGET
                best_delta = result["delta"]
                row["next_start"] = lineage["start_commit"]
            save(work / "round.json", row)
    save(out / "run.json", summary)
    # An interrupted API call may already have created a branch or PR.
    # Keep the score and the candidate SHA even on a timeout or interruption.
    if args.auto_pr and result["eligible"]:
        if supervised and args.research_task:
            references = research_refs.session(repo, out.parent, args.research_task, base)
        pr = improve_publish.publish(repo, result, bundle=evidence / "candidate.bundle",
                                     agent=label, client=publisher, references=references)
        row.update(pull_request=pr, publication="created" if pr["created"] else "reused")
        replace_record(out / "round.json", row)
        replace_record(out / "run.json", summary)
    return summary


def main():
    os.umask(0o077)
    parser = options()
    args = parser.parse_args()
    if os.name == "nt":
        from tools.doctor import WINDOWS_TRIAL
        parser.error(WINDOWS_TRIAL)
    try:
        print(json.dumps(run(args, supervised=globals().get("_SUPERVISED", False)), indent=2, allow_nan=False))
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError, RuntimeError, OSError, subprocess.SubprocessError) as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()
