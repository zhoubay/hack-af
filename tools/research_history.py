"""Prepare a read-only research view of one pinned development history."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import attempts, credits, dev_branch, evidence, history, lineage, milestone, tiers


# Historical notes remain immutable in the experiment namespace. Place every
# additional reviewed study in records/studies/ and pin its exact bytes here.
LEGACY = frozenset({"pr-2.json", "pr-8.json"})
REVIEWED = {
    "pr-2.json": "cbed609bc3a38fe56f186efb5b85a0f0e6fd02b1d6d79c198531aa02e48499d1",
    "pr-8.json": "d9c24505a33d0e99a244df77b3b6b2b09487e463871108e3fefd6133887f36d6",
}


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _project(catalog, seen, commit):
    # Rules are validated by tools.rules before this projection. Never expose
    # arbitrary historical identifiers, paths, free text, or deleted source.
    return {rid: {
        # AST dump encodings vary across Python versions. Use equality only
        # within this run and publish the stable first appearance of the code.
        "code_first_seen": seen.setdefault((rid, rule["code_sha256"]), commit),
        "depends_on": rule["depends_on"],
        "table_sha256": [entry["sha256"] for entry in rule.get("tables", [])],
        "field_sha256": {field: evidence.fingerprint(rule[field]) for field in rule
                         if field not in ("id", "depends_on", "code_sha256")},
    } for rid, rule in catalog.items()}


def _study_path(name):
    _require(re.fullmatch(r"pr-[1-9][0-9]*\.json", name), "Invalid reviewed study name")
    return ROOT / "records" / ("experiments" if name in LEGACY else "studies") / name


def _study(path, commits):
    """Only explicitly curated material from the trusted generator is eligible."""
    _require(path.resolve(strict=True) == path and path.is_file() and path.stat().st_size < 65536,
             "Expected a bounded, regular experiment record")
    raw = path.read_bytes()
    _require(hashlib.sha256(raw).hexdigest() == REVIEWED.get(path.name), "Unreviewed experiment record")
    study = json.loads(raw)
    _require(set(study) == {"pr", "rules", "hypothesis", "predictor_patch", "interpretation", "runs"}
             and type(study["pr"]) is int and study["pr"] > 0 and path.name == f'pr-{study["pr"]}.json'
             and study["rules"] and all(re.fullmatch(r"R[0-9]{3,6}", r) for r in study["rules"])
             and study["runs"], "Invalid reviewed experiment")
    for run in study["runs"]:
        n = run["count"]
        _require(set(run) == {"base", "candidate", "source", "run", "count", "baseline_mean",
                              "candidate_mean", "delta", "valid", "wins", "ties", "losses"}
                 and re.fullmatch("[0-9a-f]{40}", run["candidate"])
                 and re.fullmatch("[0-9a-f]{40}", run["base"])
                 and run["source"] in ("actions", "actions-owner-summary", "local-no-avx512-avx2")
                 and ((run["source"] == "actions" and type(run["run"]) is int and run["run"] > 0)
                      or (run["source"] != "actions" and run["run"] is None))
                 and type(n) is int and n in tiers.SIZES.values()
                 and all(type(run[k]) is int and run[k] >= 0 for k in ("wins", "ties", "losses"))
                 and run["wins"] + run["ties"] + run["losses"] == n
                 and len(run["valid"]) == 2 and all(type(v) is int and 0 <= v <= n for v in run["valid"])
                 and all(type(run[k]) in (int, float) and 0 <= run[k] <= 1
                         for k in ("baseline_mean", "candidate_mean"))
                 and math.isclose(run["candidate_mean"] - run["baseline_mean"], run["delta"], abs_tol=1.5e-6),
                 "Invalid experiment measurement")
    if all(run["base"] in commits for run in study["runs"]):
        return dict(study, ranked=False)


def _attempts(commits, rows=None):
    """Do not expose a branch of the research graph with missing ancestry."""
    from tools import replay
    visible = set()
    records = []
    # reviewed() checks the archive and puts every parent before its children.
    # Project approved credits and summaries separately from raw Git authors,
    # unreviewed Issue comments, and private Harbor identifiers.
    for record in attempts.reviewed() if rows is None else rows:
        if record["base_commit"] not in commits or not visible.issuperset(record["parent_attempts"]):
            continue
        row = {key: record[key] for key in (
            "attempt_id", "task", "base_commit", "contributor", "author_id", "issue", "comment",
            "created_at", "parent_attempts", "status", "hypothesis", "findings",
            "limitations", "next_steps")}
        if record.get("kind") == "static_review":
            # The references point to the review's own baseline. Never copy the
            # source text, follow a link or attribute a cited result to the reader.
            row["kind"] = "static_review"
            row["evidence"] = {"references": [
                {key: ref[key] for key in ("path", "start", "end")}
                for ref in record["evidence"]["references"]]}
        else:
            row["experiments"] = record["experiments"]
            measurements = record["evidence"]
            row["evidence"] = {key: measurements[key] for key in (
                "evaluation_tier", "result", "candidate_commit", "patch_sha256", "task_digest",
                "base_score", "candidate_score", "base_valid_rate", "candidate_valid_rate",
                "delta", "total_cases", "wins", "ties", "losses", "pr") if key in measurements}
            if row["attempt_id"] in replay.REVIEWED:
                row["replay_available"] = True
        records.append(dict(row, ranked=False))
        visible.add(row["attempt_id"])
    return records


def build(repo, base):
    """Project the verified ledger. Neither the checkout nor any other ref supplies history."""
    rows = history.build(repo, base)["versions"]
    versions, catalogs, keys, seen = [], {}, {}, {}
    for row in rows:
        key = (row["submission_sha256"], row["catalog_sha256"])
        if key not in keys:
            _, catalog = evidence.inspect(repo, row["commit"])
            state = _project(catalog, seen, row["commit"])
            keys[key] = evidence.fingerprint(state)
            catalogs[keys[key]] = state
        # Whitelist individual fields. Subjects, names, emails, second parents
        # and arbitrary messages never leave the host.
        versions.append({
            "commit": row["commit"], "parent": versions[-1]["commit"] if versions else None,
            "date": row["date"][:10], "prs": row["prs"], "rules": row["rules"],
            "submission_sha256": key[0], "submission_changed": row["submission_changed"],
            "catalog": keys[key], "catalog_status": row["catalog_status"],
            "evaluations": [{k: item[k] for k in ("panel", "total_cases", "score", "valid_rate",
                                                  "receipt_sha256")} for item in row["evaluations"]],
        })
    return {"format": 1, "base_commit": base, "versions": versions, "catalogs": catalogs,
            **_notes([v["commit"] for v in versions])}


def _notes(line):
    """Reviewed research queries do not need to repackage historical submissions."""
    commits = set(line)
    studies = []
    # These reviewed records are part of the trusted generator, like
    # the instruction template. Never load files from an arbitrary --repo.
    for name in REVIEWED:
        study = _study(_study_path(name), commits)
        if study:
            studies.append(study)
    reviewed = attempts.reviewed()
    directory = credits.build(line, rows=reviewed)
    return {"experiments": studies, "attempts": _attempts(commits, reviewed),
            "credits": directory}


def _viewer():
    # Resolve the same standalone reader that ships inside the task. An
    # ordinary import of improve would also match the tools/improve.py CLI.
    path = ROOT / "improve/history.py"
    _require(path.resolve(strict=True) == path, "Expected the trusted history reader")
    spec = importlib.util.spec_from_file_location("hack_af_history", path)
    viewer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(viewer)
    return viewer


def main():
    viewer = _viewer()
    parser = argparse.ArgumentParser(prog="hack-af history", description=__doc__)
    parser.add_argument("--repo", type=Path, default=ROOT)
    parser.add_argument("--branch", default=dev_branch.DEFAULT,
                        help="Use a locally fetched branch, default origin/dev")
    viewer.add_queries(parser)
    args = parser.parse_args()
    try:
        base = milestone._ref(args.repo, dev_branch.ref(args.branch))
        if sys.platform == "win32":
            if args.rule or args.commit or args.diff:
                parser.error("Rule and revision audits need Linux (WSL2). Try --task or --experiments.")
            line = lineage.first_parent(args.repo, None, base)
            notes = dict(base_commit=base, versions=[], catalogs={}, **_notes(line))
            result = viewer.select(notes, args)
            if "versions" in result:
                del result["versions"]
                result["scope"] = "reviewed research only"
            print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
        else:
            viewer.display(build(args.repo, base), args)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
