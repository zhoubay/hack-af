"""Independently measure public gains on the trusted host after a trial stops."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from tools.improve_contract import CATALOG, PIN, REPORTS, _oid, collect, reward
from tools.tiers import SIZES
from tools import trial_links


def _git(repo, *args, data=b"", timestamp=None, index=None):
    # Object operations never check out a tree, invoke a filter or write to
    # the user's index. No SSH, GitHub credentials or ambient git settings.
    env = {
        "PATH": os.environ["PATH"], "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ALLOW_PROTOCOL": "file",
        "GIT_TERMINAL_PROMPT": "0",
    }
    if index is not None:
        env["GIT_INDEX_FILE"] = str(index)
    if timestamp is not None:
        for role in ("AUTHOR", "COMMITTER"):
            env[f"GIT_{role}_NAME"] = "hack-af proposal"
            env[f"GIT_{role}_EMAIL"] = "proposal@hack-af.invalid"
            env[f"GIT_{role}_DATE"] = f"@{timestamp} +0000"
    result = subprocess.run(
        ["git", "--no-replace-objects", "-C", str(repo), "-c", "core.hooksPath=/dev/null", *args],
        env=env, input=data, capture_output=True, timeout=120)
    if result.returncode:
        raise ValueError(f"Local Git operation failed during proposal review ({args[0]})")
    return result.stdout


def patch_bytes(repo: Path, base_commit: str, candidate_commit: str, *paths: str) -> bytes:
    if not all(map(_oid, (base_commit, candidate_commit))):
        raise ValueError("Expected two full GitHub commit IDs")
    return _git(repo, "diff", "--no-ext-diff", "--no-textconv", "--full-index",
                "--binary", "--no-renames", base_commit, candidate_commit, "--", *paths)


def _complexity(files):
    submission = {key: data for key, data in files.items() if key.startswith("submission/")}
    return {
        "files": len(submission),
        "bytes": sum(map(len, submission.values())),
        "python_lines": sum(1 for key, data in submission.items() if key.endswith(".py")
                            for line in data.splitlines() if line.strip()),
    }


def _candidate(repo, base, files, work, *, include_engineering=False):
    """Build a single-parent Git object from captured bytes in a disposable index."""
    from tools import rounds

    work.mkdir()
    _git(work, "init", "--quiet", "--bare", "--template=")
    _git(work, "fetch", "--quiet", "--no-tags", str(repo.resolve()), base)
    _git(work, "read-tree", base)
    index = _git(work, "ls-files", "--stage", "-z", "--", "submission/", CATALOG, "tests/")
    modes, old, records = {}, {}, []
    for line in index.rstrip(b"\0").split(b"\0"):
        if not line:
            continue
        meta, name = line.split(b"\t", 1)
        mode, blob, _ = meta.split()
        modes[name] = mode
        if name.startswith(b"submission/") or name == CATALOG.encode():
            key = name.decode("ascii")
            old[key] = _git(work, "cat-file", "blob", blob.decode())
            if key not in files:  # Complete replacement of submission, overlay tests.
                records.append(b"0 " + b"0" * 40 + b"\t" + name + b"\0")
    tests = {name.split(b"/")[1].lower() for name in modes if name.startswith(b"tests/")}
    # Round credit reconstructs this exact commit and patch from the published
    # package. Keep local-only tests outside both hashes, never rename them.
    archive_tests = not include_engineering and _git(work, "ls-tree", base, "--", rounds.ROUNDS)
    for key, data in sorted(files.items()):
        if key != CATALOG and not key.startswith(("submission/", "tests/")):
            continue
        name = key.encode("ascii")
        if name.startswith(b"tests/"):
            test = name.split(b"/")[1].lower()
            if test in tests:
                raise ValueError("Proposals may only add new test files")
            tests.add(test)
            if archive_tests and not rounds.TEST.fullmatch(key):
                continue
        mode = modes.get(name, b"100644")
        if mode not in (b"100644", b"100755"):
            raise ValueError("Expected regular base files")
        digest = _git(work, "hash-object", "-w", "--stdin", data=data).strip()
        records.append(mode + b" " + digest + b"\t" + name + b"\0")
    _git(work, "update-index", "-z", "--index-info", data=b"".join(records))
    tree = _git(work, "write-tree").decode().strip()
    # Repeated reviews of the same bytes must yield the same candidate ID.
    timestamp = int(_git(work, "show", "-s", "--format=%ct", base)) + 1
    # Keep the original message bytes so legacy reviews retain their SHA.
    candidate = _git(work, "commit-tree", tree, "-p", base, "-m",
                     "Propose a Harbor rule experiment", timestamp=timestamp).decode().strip()
    _git(work, "update-ref", "refs/heads/proposal", candidate)
    return candidate, {"base": _complexity(old), "candidate": _complexity(files)}


def _compare(repo, base, candidate, out, tier, check_only, runner_image, scorer_image):
    # Run the host's trusted comparator. Candidate files stay in Git objects
    # until the comparator snapshots the audited submission and catalog.
    command = [sys.executable, "-IB", str(Path(__file__).resolve().with_name("compare.py")),
               "--repo", str(repo), "--base", base, "--candidate", candidate,
               "--out", str(out), "--tier", tier,
               "--runner-image", runner_image, "--scorer-image", scorer_image]
    if check_only:
        command.append("--check-only")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GH_", "GITHUB_", "HARBOR_"))}
    process = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, env=env)
    # Exit 1 can still be a completed comparison with validity regressions.
    report = out / "comparison.json"
    if process.returncode not in (0, 1) or not report.is_file():
        raise ValueError("Trusted comparison failed. Check the catalog, submission audit and evaluator setup.")
    data = json.loads(report.read_text())
    if (data["mode"] != ("check" if check_only else "development")
            or data["sources"]["base"]["commit"] != base
            or data["sources"]["candidate"]["commit"] != candidate
            or data["candidate_parents"] != [base]
            or process.returncode != int(data.get("review_required", False))):
        raise ValueError("Comparison does not match the reconstructed proposal")
    return data


def eligible(review: dict) -> bool:
    """Only a fresh full panel can authorize publication, never an archived score."""
    return (review.get("tier") == "full" and not review.get("archive_only")
            and positive_measurement(review))


def positive_measurement(review: dict) -> bool:
    """Also understand legacy 100-case reports for reading old evidence only."""
    try:
        gain = reward(review["base_score"], review["candidate_score"],
                      review["base_valid_rate"], review["candidate_valid_rate"])
        return (review["status"] == "improved" and review["tier"] in ("extended", "full")
                and type(review["total_cases"]) is int and review["total_cases"] == SIZES[review["tier"]]
                and _oid(review["base_commit"]) and _oid(review["candidate_commit"])
                and review["base_commit"] != review["candidate_commit"]
                and re.fullmatch(r"[a-f0-9]{64}", review["patch_sha256"]) is not None
                and review["patch_sha256"] != hashlib.sha256(b"").hexdigest()
                and type(review["delta"]) in (int, float) and type(review["reward"]) in (int, float)
                and gain > 0 and gain == review["delta"] == review["reward"])
    except (KeyError, ValueError, TypeError):
        return False


def _measure(data, tier):
    scores = data["scores"]
    if data["tier"] != tier or scores["total_cases"] != SIZES[tier]:
        raise ValueError("Comparison does not cover the requested public panel")
    a, b = scores["base"], scores["candidate"]
    delta = b["reward"] - a["reward"]
    gain = reward(a["reward"], b["reward"], a["valid_rate"], b["valid_rate"])
    status = "improved" if gain > 0 else "no_improvement"
    if data["review_required"] or a["valid_rate"] != 1 or b["valid_rate"] != 1:
        status, gain = "invalid", 0.0
    if (a["submission_sha256"] == b["submission_sha256"] and delta != 0
            and status != "invalid"):
        raise ValueError("Identical submissions produced different scores")
    return {
        "status": status, "delta": delta, "reward": gain,
        "base_score": a["reward"], "candidate_score": b["reward"],
        "base_valid_rate": a["valid_rate"], "candidate_valid_rate": b["valid_rate"],
        "base_median_runtime_sec": a["median_runtime_sec"],
        "candidate_median_runtime_sec": b["median_runtime_sec"],
        "total_cases": scores["total_cases"], "wins": scores["wins"],
        "ties": scores["ties"], "losses": scores["losses"],
    }


def _markdown(result):
    a, b = (result["complexity"][key] for key in ("base", "candidate"))
    lines = [
        "# Harbor proposal review", "",
        f"Base `{result['base_commit']}` · candidate `{result['candidate_commit']}`",
        f"Patch SHA-256 `{result['patch_sha256']}`", "",
        f"Status **{result['status']}** · PR gate **{'passed' if result['eligible'] else 'closed'}**",
        "",
    ]
    if "research_task" in result:
        lines.extend([f"Research task `{result['research_task']}`", ""])
    if result["status"] == "checked":
        lines.append("Only static checks ran. This review has no measured reward.")
    else:
        lines.append(f"Public {result['tier']} · {result['total_cases']} cases · "
                     f"fixed TM-score change {result['delta']:+.6f} · reward {result['reward']:.6f}.")
    lines.extend([
        "", "| Submission | Base | Candidate |", "| --- | ---: | ---: |",
        f"| Files | {a['files']} | {b['files']} |",
        f"| Bytes | {a['bytes']} | {b['bytes']} |",
        f"| Nonblank Python lines | {a['python_lines']} | {b['python_lines']} |",
    ])
    if result["status"] != "checked":
        lines.extend([
            f"| Mean fixed TM-score | {result['base_score']:.6f} | {result['candidate_score']:.6f} |",
            f"| Valid outputs | {result['base_valid_rate']:.2%} | {result['candidate_valid_rate']:.2%} |",
            f"| Median runtime (s) | {result['base_median_runtime_sec']:.3f} | "
            f"{result['candidate_median_runtime_sec']:.3f} |",
        ])
    lines.extend([
        "", "See [paired evidence](comparison/comparison.md) for rule changes and case statistics.",
        "Automatic submission requires a Full gain with 1,000 valid predictions on each side.",
        "Agent notes, experiments and ablations are unverified. Proposed tests have not run.",
        "A maintainer still reviews white-box eligibility and provenance.", "",
    ])
    if "parents" in result:
        lines.extend(["Exploration start: `" + result["start_commit"] + "`",
                      "Archived inputs: " + ", ".join(result["parents"]), ""])
    if "reference_prs" in result:
        lines.extend(["## Read-only PR sources", "", "No PR was applied automatically.", ""])
        for row in result["reference_prs"]:
            project = row["repository"]
            number, head = row["number"], row["head_commit"]
            stale = " (older than this experiment's dev)" if row["base_commit"] != result["base_commit"] else ""
            lines.extend([f"- [#{number}](https://github.com/{project}/pull/{number}) at "
                          f"[`{head}`](https://github.com/{project}/commit/{head})",
                          f"  PR base `{row['base_commit']}`{stale}, merge base `{row['merge_base']}`, "
                          f"submission SHA-256 `{row['submission_sha256']}`"])
        lines.append("")
    if "harbor" in result:
        lines.extend([trial_links.markdown(result), ""])
    return "\n".join(lines)


def review(repo: Path, base_commit: str, proposal: Path, out: Path, *, tier="quick",
           lineage=None, archive_only=False, round_submission=False,
           check_only=False, harbor=None, trial_check=None, research_task=None,
           runner_image="hack-af-runner:rc1", scorer_image="hack-af-scorer:rc1") -> dict:
    """Independently score a candidate, leaving the source repository untouched."""
    if tier not in SIZES:
        raise ValueError("Expected a named public tier")
    if out.exists() or out.is_symlink():
        raise ValueError("Use a new review output directory")
    files = collect(proposal, base_commit)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent, prefix=".review-") as tmp:
        work, evidence = Path(tmp) / "repo.git", Path(tmp) / "evidence"
        evidence.mkdir(mode=0o700)
        candidate, complexity = _candidate(repo, base_commit, files, work,
                                            include_engineering=not round_submission)
        patch = patch_bytes(work, base_commit, candidate)
        if research_task is not None:
            from tools import community
            if community.task_spec(research_task)["kind"] == "review" and patch:
                raise ValueError("Read-only audit requires an unchanged proposal")
        data = _compare(work, base_commit, candidate, evidence / "comparison", tier, check_only,
                        runner_image, scorer_image)
        result = {
            "base_commit": base_commit, "candidate_commit": candidate,
            "patch_sha256": hashlib.sha256(patch).hexdigest(), "tier": tier,
            "status": "checked", "delta": None, "reward": None, "total_cases": 0,
            "complexity": complexity, "rules": data["rules"], "sources": data["sources"],
            "whitebox_review": "pending",
        }
        if research_task is not None:
            result["research_task"] = research_task
        if lineage and lineage.get("parents"):
            result.update(start_commit=lineage["start_commit"], parents=lineage["parents"],
                          parent_experiments=lineage["parent_experiments"],
                          combined_commits=lineage["combined_commits"])
        if lineage and lineage.get("reference_prs"):
            from tools import pr_inputs
            result["reference_prs"] = pr_inputs.validate_records(lineage["reference_prs"])
        if archive_only:
            result["archive_only"] = True
        if trial_check is not None:
            for side in ("base", "candidate"):
                if trial_check[side]["submission_sha256"] != data["sources"][side]["submission_sha256"]:
                    raise ValueError("Agent submission changed after the Harbor trial")
        if harbor is not None:
            result["harbor"] = trial_links.validated(harbor, base_commit)
        if not check_only:
            result.update(_measure(data, tier))
        result["eligible"] = eligible(result)
        _git(work, "bundle", "create", str((evidence / "candidate.bundle").resolve()),
             "refs/heads/proposal", "^" + base_commit)
        (evidence / "changes.patch").write_bytes(patch)
        for name in (*REPORTS, PIN):
            (evidence / name).write_bytes(files[name])
        (evidence / "review.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
        note = ("\nRound submission includes only new predictor tests. "
                "Engineering tests stay in the local export.\n" if round_submission else "")
        (evidence / "review.md").write_text(_markdown(result) + note)
        evidence.rename(out)
    return result
