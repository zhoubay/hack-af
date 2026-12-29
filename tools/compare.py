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
from tools import paired, revisions, rules, tiers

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


def prepare(repo, base, candidate, temp, head=None):
    commits = {key: revisions.commit(repo, ref) for key, ref in zip(SIDES, (base, candidate))}
    parents = revisions.parents(repo, commits["candidate"])
    if head is not None and (commits != {"base": base, "candidate": candidate}
                             or parents != [base, head]):
        raise ValueError("The proposed merge does not match this PR base and head")
    sources = {}
    for side, oid in commits.items():
        folder = temp / side
        revisions.snapshot(repo, oid, folder)
        receipt = package.pack(folder / "submission", temp / (side + ".zip"))
        sources[side] = {"commit": oid, "catalog_sha256": rules.catalog_digest(folder),
                         "submission_sha256": receipt["submission_sha256"],
                         "archive_sha256": receipt["archive_sha256"]}
    return {"sources": sources, "candidate_parents": parents,
            "rules": rules.diff(temp / "base", temp / "candidate")}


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


def promotion_passes(scores):
    """Accept only freshly measured paired results returned by grade()."""
    n = tiers.SIZES["full"]
    a, b = scores["base"], scores["candidate"]
    return (scores["total_cases"] == len(scores["cases"]) == n
            and all(side["successful_cases"] == n and side["valid_rate"] == 1 for side in (a, b))
            and not scores["regressions"] and 0 <= a["reward"] < b["reward"] <= 1)


def summary(data):
    lines = ["# hack-af", ""]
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
        if "promotion_passed" in data:
            lines.append("**Full development gate passed.** Maintainer review is still required."
                         if data["promotion_passed"] else
                         "**Check failed.** Require 1,000 valid predictions on both sides and a "
                         "strict increase in mean fixed TM-score over dev.")
        elif data["review_required"]:
            lines.append("**Check failed.** Review lost validity or a run with no valid outputs.")
        else:
            lines.append("Score changes are advisory. A maintainer reviews every merge.")
    else:
        lines.extend(["", "Static comparison only. No scores were calculated."])
    return "\n".join(lines) + "\n"


def run(args):
    promotion = getattr(args, "promotion", False)
    if promotion and (args.check_only or not args.require_head or args.limit != tiers.SIZES["full"]):
        raise ValueError("Promotion requires the exact PR merge and a fresh full comparison")
    if not 1 <= args.limit <= tiers.SIZES["full"]:
        raise ValueError("Choose between 1 and 1,000 development cases")
    if args.out.exists() or args.out.is_symlink():
        raise ValueError("Choose a new output directory")
    with TemporaryDirectory(prefix="hack-af-") as tmp:
        temp = Path(tmp)
        data = prepare(args.repo, args.base, args.candidate, temp, args.require_head)
        data["mode"] = "check" if args.check_only else "development"
        args.out.mkdir(parents=True)
        if not args.check_only:
            result = grade(data, temp, args.out, args.limit,
                           image_id(args.runner_image), image_id(args.scorer_image))
            data["tier"] = tiers.name_for_count(args.limit)
            data["breakdown"] = tiers.breakdown(result["cases"])
            data["scores"] = result
            data["review_required"] = bool(result["regressions"] or
                                           any(result[k]["successful_cases"] == 0 for k in SIDES))
            if promotion:
                data["promotion_passed"] = promotion_passes(result)
                data["review_required"] = not data["promotion_passed"]
        report = summary(data)
        (args.out / "comparison.json").write_text(json.dumps(data, allow_nan=False, indent=2) + "\n")
        (args.out / "comparison.md").write_text(report)
        print(report, end="")
    return int(data.get("review_required", False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=ROOT)
    parser.add_argument("--base", required=True)
    parser.add_argument("--candidate", default="HEAD")
    parser.add_argument("--require-head", help="Verify the exact two parents of a GitHub PR merge")
    parser.add_argument("--promotion", action="store_true",
                        help="Require a strict gain with both revisions fully valid on all 1,000 cases")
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
