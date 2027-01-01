"""Compare two Git revisions using only the public practice evaluator bundled with hack-af."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "benchmark"
sys.path[:0] = [str(KIT), str(ROOT)]
import install_dev
from evaluator import contest, package, public
from tools import paired, revisions, rounds, rules, tiers

SIDES = ("base", "candidate")
SEED = 42
TIMEOUT = 120


def image_id(name):
    if not name or name.startswith("-") or any(c.isspace() for c in name):
        raise ValueError("Invalid image reference")
    found = subprocess.check_output(["docker", "image", "inspect", "--format", "{{.Id}}", name],
                                    text=True, timeout=30).strip()
    if not re.fullmatch("sha256:[0-9a-f]{64}", found):
        raise ValueError("Expected an immutable local Docker image ID")
    return found


def prepare(repo, base, candidate, temp, head=None, measurement=False):
    commits = {key: revisions.commit(repo, ref) for key, ref in zip(SIDES, (base, candidate))}
    parents = revisions.parents(repo, commits["candidate"])
    if head is not None and (commits != {"base": base, "candidate": candidate}
                             or parents != [base, head]):
        raise ValueError("The proposed merge does not match this PR base and head")
    # An exact PR review always checks the entire proposed merge against dev.
    # Locally, an older research branch may simply lack newer archives on dev.
    dev, tip = commits["base"], commits["candidate"]
    if head is not None:
        plan = rounds.review(repo, dev, tip, require_promotion=measurement)
    else:
        plan = rounds.local_experiment(repo, dev, tip)
    snapshots = commits.copy()
    if plan and plan["kind"] == "experiment":
        # Keep the real merge parents for the PR gate, independently of the
        # immutable public baseline and the nested program being measured.
        commits["base"] = snapshots["base"] = plan["frozen"]["base"]
        snapshots["candidate"] = commits["candidate"] + ":" + rounds.experiment_path(plan["experiment"])
    sources = {}
    for side, oid in commits.items():
        folder = temp / side
        revisions.snapshot(repo, snapshots[side], folder)
        receipt = package.pack(folder / "submission", temp / (side + ".zip"))
        sources[side] = {"commit": oid, "catalog_sha256": rules.catalog_digest(folder),
                         "submission_sha256": receipt["submission_sha256"],
                         "archive_sha256": receipt["archive_sha256"]}
    inherited = False
    if (plan and plan["kind"] == "experiment" and sources["candidate"]["catalog_sha256"]
            and sources["candidate"]["catalog_sha256"] != sources["base"]["catalog_sha256"]):
        inherited = rounds.inherited_catalog(repo, dev, snapshots["candidate"], commits["base"])
    result = {"sources": sources, "candidate_parents": parents,
              "rules": rules.diff(temp / "base", temp / "candidate", inherited_catalog=inherited)}
    if plan:
        result["round"] = plan
        if head is None:
            result["comparison_base"] = dev
    return result


def experiment_tests(repo, data, folder, runner):
    """Run any author tests in isolation. The official suite and Full checks are independent."""
    plan = data["round"]
    files = rounds.package(repo, data["sources"]["candidate"]["commit"],
                           plan["experiment"], plan["number"])
    tests = {k: v for k, v in files.items() if rounds.TEST.fullmatch(k)}
    if not tests:
        return 0
    (folder / "tests").mkdir()
    for name, blob in tests.items():
        (folder / name).write_bytes(revisions._git(repo, "cat-file", "blob", blob.oid))
    (folder / "predictor_tests.py").write_bytes((ROOT / "tools/predictor_tests.py").read_bytes())
    for path in (folder, *folder.rglob("*")):
        path.chmod(0o755 if path.is_dir() else 0o644)
    process = subprocess.run([
        "docker", "run", "--rm", "--init", "--network", "none", "--read-only", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges", "--user", "65534:65534", "--pids-limit", "256",
        "--cpus", "2", "--memory", "2g", "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=128m",
        "--mount", f"type=bind,src={folder},dst=/repo,readonly", "--workdir", "/repo",
        "--entrypoint", "timeout", runner, "300", "python", "-IB", "predictor_tests.py",
    ], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=330)
    if process.returncode:
        raise ValueError("Isolated experiment regressions failed. Check the archived predictor tests.")
    return len(tests)


def grade(plan, temp, out, limit, runner, scorer):
    dev = ROOT / "build" / "dev"
    install_dev.install(KIT / "dev.tar.gz", dev)
    meta, cases = public.development_sample(dev, limit)
    if len(cases) != limit:
        raise ValueError("Incomplete public comparison panel")
    for side in SIDES:
        contest.evaluate(temp / side / "submission", meta, cases, out / side, image=runner,
                         scorer=scorer, seed=SEED, timeout=TIMEOUT)
    result = paired.compare(out / "base", out / "candidate")
    expected = {"split": "development", "dataset_version": meta["version"],
                "index_sha256": install_dev.INDEX, "runner_image": runner, "scorer_image": scorer,
                "seed": SEED, "timeout_sec": TIMEOUT, "evaluator_version": "0.1.0"}
    if (result["settings"] != expected or result["total_cases"] != limit or
            [(row["id"], row["length"]) for row in result["cases"]] !=
            [(case.id, len(case.sequence)) for case in cases] or
            any(result[k]["submission_sha256"] != plan["sources"][k]["submission_sha256"]
                for k in SIDES)):
        raise ValueError("Evidence does not match the frozen inputs")
    return result


def promotion_outcome(scores):
    """Classify a fresh grade() result using the unrounded paired means."""
    n = tiers.SIZES["full"]
    a, b = scores["base"], scores["candidate"]
    if (scores["total_cases"] != n or len(scores["cases"]) != n or scores["regressions"]
            or any(side["successful_cases"] != n or side["valid_rate"] != 1
                   or not 0 <= side["reward"] <= 1 for side in (a, b))):
        return "invalid"
    if b["reward"] == a["reward"]:
        return "tie"
    return "improved" if b["reward"] > a["reward"] else "regressed"


def promotion_passes(scores):
    """Only strict gains qualify automatically or for registration as gains."""
    return promotion_outcome(scores) == "improved"


def _change_label(delta):
    # Even when both rounded means look identical, keep the sign and magnitude.
    return f"{delta:+.7f}" if delta == 0 or abs(delta) >= 1e-7 else f"{delta:+.3g}"


def score_label(data):
    """One Actions check name from the same validated numbers as the Full report."""
    scores = data["scores"]
    a, b = scores["base"], scores["candidate"]
    change = _change_label(b["reward"] - a["reward"])
    prefix = "Round " + data["round"]["number"] + " · " if "round" in data else ""
    return (f"{prefix}Full {scores['total_cases']} · TM {a['reward']:.7f} → {b['reward']:.7f} ({change})"
            f" · valid {a['successful_cases']} → {b['successful_cases']}"
            f" · dev {data['sources']['base']['commit'][:7]}")


def promotion_summary(data):
    """Compact PR summary from the same validated pairs as the full comparison."""
    plan = data.get("round", {})
    outcome = promotion_outcome(data["scores"])
    if plan.get("kind") == "experiment":
        note = ("Both predictors need 1,000 valid predictions. Archive blocked." if outcome == "invalid"
                else "Valid for archival after review, regardless of the score change. The official predictor stays unchanged.")
        scores = data["scores"]
        lines = [f"**Experiment {plan['experiment']} · {outcome}.** {note}", "",
                 score_label(data), "",
                 f"Unrounded mean fixed TM-score {scores['base']['reward']} → {scores['candidate']['reward']}.",
                 f"Frozen baseline `{plan['frozen']['base']}`. Public development data only."]
        if "author_test_files" in data:
            count = data["author_test_files"]
            lines.append(f"Author tests passed in isolation ({count} file{'s' if count != 1 else ''})."
                         if count else "No author tests supplied (optional).")
        if "reused" in data:
            lines.append(f"Reused the verified Full result from Actions run {data['reused']}.")
        elif "fresh_reason" in data:
            lines.append("Fresh Full measurement. " + data["fresh_reason"])
        return "\n".join(lines) + "\n"
    title, note = {
        "improved": ("Improved", "Maintainer review is still required."),
        "tie": ("Tie", "See `Public paired evaluation` for the maintainer confirmation command and status."),
        "regressed": ("Regression", "Merge blocked. The mean fixed TM-score decreased."),
        "invalid": ("Invalid predictions", "Merge blocked. Both sides need 1,000/1,000 valid predictions."),
    }[outcome]
    if plan and outcome == "tie":
        note = "Round promotions require a strict gain. Merge blocked."
    lines = [
        f"**Full 1,000 · {title}.** {note}", "",
        "The check compares unrounded mean fixed TM-scores when both sides have 1,000 valid predictions. "
        "The first 12 and 100 cases come from the same public development run and are for reference.", "",
        "| Cases | dev | Proposed merge | Change | Valid dev | Valid merge |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in data["breakdown"]["cumulative"]:
        n = row["total_cases"]
        label = "**Full 1,000**" if n == tiers.SIZES["full"] else f"First {n}"
        lines.append(f"| {label} | {row['base']:.7f} | {row['candidate']:.7f} | "
                     f"{_change_label(row['delta'])} | {row['base_valid']}/{n} | "
                     f"{row['candidate_valid']}/{n} |")
    if parents := data.get("candidate_parents"):
        repo = os.environ.get("GITHUB_REPOSITORY", "")
        run = os.environ.get("GITHUB_RUN_ID", "")
        attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "")
        links = []
        commits = (*parents, data["sources"]["candidate"]["commit"])
        if re.fullmatch(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+", repo):
            url = f"https://github.com/{repo}"
            for name, sha in zip(("dev", "PR head", "Merge"), commits):
                links.append(f"[{name} `{sha[:12]}`]({url}/commit/{sha})")
            if all(re.fullmatch(r"[1-9][0-9]*", value) for value in (run, attempt)):
                links.append(f"[Evaluation {run}.{attempt}]({url}/actions/runs/{run}/attempts/{attempt})")
        else:
            links.append(f"PR head `{parents[1]}`")
        lines += ["", " · ".join(links)]
    if plan:
        lines += ["", f"Selected experiment {plan['experiment']} · round {plan['number']}. Fresh comparison against dev."]
        lines.append("Official tests and rules stay on dev. Review attribution and any test adoption separately.")
    return "\n".join(lines) + "\n"


def summary(data):
    lines = ["# hack-af", ""]
    decision = "promotion_passed" in data or "archive_passed" in data
    if decision:
        lines.extend([promotion_summary(data), "<details><summary>Comparison details</summary>", ""])
    elif data.get("round", {}).get("kind") == "experiment":
        lines.extend([f"Experiment `{data['round']['experiment']}` · round {data['round']['number']} "
                      "against its frozen baseline.", ""])
    for label, record in data["sources"].items():
        lines.append(f'- {label.title()} commit `{record["commit"]}`')
        lines.append(f'  - Submission SHA-256 `{record["submission_sha256"]}`')
    lines.extend(["", "### Catalog changes (optional)", "",
                  "An empty list does not establish unchanged behavior.", ""])
    for change, ids in data["rules"].items():
        lines.append(f"- {change.title()} rules  " + (", ".join(ids) or "none"))
    if "scores" in data:
        lines.extend(["", f"Public tier **{data['tier']}** · {data['scores']['total_cases']} cases "
                      "in ID order · candidate minus base", "",
                      paired.markdown(data["scores"])])
        if details := tiers.markdown(data["breakdown"]):
            lines.append(details)
        if decision:
            lines.append("</details>")
        elif data["review_required"]:
            lines.append("**Check failed.** Review lost validity or a run with no valid outputs.")
        else:
            lines.append("Score changes are advisory. A maintainer reviews every merge.")
    else:
        lines.extend(["", "Static comparison only. No scores were calculated."])
    return "\n".join(lines) + "\n"


def run(args):
    measurement = getattr(args, "pr_measurement", False)
    promotion = getattr(args, "promotion", False) or measurement
    output = getattr(args, "score_output", None)
    if measurement and output is None:
        raise ValueError("PR measurement requires an Actions score output")
    if output is not None and not promotion:
        raise ValueError("A score check requires a Full PR promotion")
    if promotion and (args.check_only or not args.require_head or args.limit != tiers.SIZES["full"]):
        raise ValueError("Promotion requires the exact PR merge and a fresh full comparison")
    if not 1 <= args.limit <= tiers.SIZES["full"]:
        raise ValueError("Choose between 1 and 1,000 development cases")
    if args.out.exists() or args.out.is_symlink():
        raise ValueError("Choose a new output directory")
    with TemporaryDirectory(prefix="hack-af-") as tmp:
        temp = Path(tmp)
        data = prepare(args.repo, args.base, args.candidate, temp, args.require_head, measurement)
        experiment = data.get("round", {}).get("kind") == "experiment"
        if experiment and getattr(args, "promotion", False):
            raise ValueError("An experiment cannot be promoted directly. Compare the separate promotion PR.")
        if experiment and os.environ.get("MODE") == "maintenance" and os.getenv("GITHUB_ACTIONS") == "true":
            raise ValueError("Experiment PRs require the round-aware Full workflow")
        if measurement and "round" in data and os.environ.get("MODE", data["round"]["kind"]) != data["round"]["kind"]:
            raise ValueError("Workflow and reviewed change disagree on the PR type")
        data["mode"] = "check" if args.check_only else "development"
        args.out.mkdir(parents=True)
        if not args.check_only:
            runner = image_id(args.runner_image)
            scorer = image_id(args.scorer_image)
            result = None
            if experiment and measurement:
                from tools import round_runtime, round_scores
                data["author_test_files"] = experiment_tests(args.repo, data, temp / "candidate", runner)
                data["origin"] = round_scores.origin(data, os.environ)
                data["runtime"] = round_runtime.measure(runner, scorer)
                result = round_scores.verified_result(data)
            if result is None:
                result = grade(data, temp, args.out, args.limit, runner, scorer)
            data["tier"] = tiers.name_for_count(args.limit)
            data["breakdown"] = tiers.breakdown(result["cases"])
            data["scores"] = result
            data["review_required"] = bool(result["regressions"] or
                                           any(result[k]["successful_cases"] == 0 for k in SIDES))
            if experiment and measurement:
                data["archive_passed"] = promotion_outcome(result) != "invalid"
                data["review_required"] = not data["archive_passed"]
            elif promotion:
                data["promotion_passed"] = promotion_passes(result)
                data["review_required"] = not data["promotion_passed"]
        report = summary(data)
        if promotion and not experiment:
            # Only the Markdown review gets hints. Never change scores, receipts or the gate.
            from tools import attribution_review
            report += attribution_review.summary(args.repo, args.base, args.candidate, data["scores"])
        (args.out / "comparison.json").write_text(json.dumps(data, allow_nan=False, indent=2) + "\n")
        (args.out / "comparison.md").write_text(report)
        if output is not None:
            # A measured tie, regression or loss of validity must remain visible on failure.
            with output.open("a", encoding="utf-8") as stream:
                print("score=" + score_label(data), file=stream)
                if measurement:
                    from tools import pr_gate
                    result = pr_gate.measurement(os.environ, data, promotion_outcome(data["scores"]),
                                                 promotion_summary(data), args.out / "comparison.json")
                    print("measurement=" + json.dumps(result, allow_nan=False), file=stream)
        print(report, end="")
    # Only the dedicated Actions measurement defers the verdict to the required job.
    return 0 if measurement else int(data.get("review_required", False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=ROOT)
    parser.add_argument("--base", required=True)
    parser.add_argument("--candidate", default="HEAD")
    parser.add_argument("--require-head", help="Verify the exact two parents of a GitHub PR merge")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--promotion", action="store_true",
                      help="Require a strict gain with both revisions fully valid on all 1,000 cases")
    mode.add_argument("--pr-measurement", action="store_true",
                      help="Measure the exact Full PR pair for the separate required Actions check")
    parser.add_argument("--score-output", type=Path,
                        help="Append the measured Full score to the Actions step output file")
    size = parser.add_mutually_exclusive_group()
    size.add_argument("--tier", choices=tiers.SIZES, default="quick",
                      help="Public panel in ID order (default: quick)")
    size.add_argument("--limit", type=int, help="First N public cases by ID, for local experiments")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--runner-image", default="hack-af-runner:rc1")
    parser.add_argument("--scorer-image", default="hack-af-scorer:rc1")
    args = parser.parse_args()
    if args.limit is None:
        args.limit = tiers.SIZES[args.tier]
    try:
        return run(args)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(main())
