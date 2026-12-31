"""Review two pinned predictors locally without applying a patch or running candidate code."""
from __future__ import annotations

import argparse
import ast
from hashlib import sha256
from itertools import combinations
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools import experiment_archive as archive, experiment_inputs, paired, rounds, tiers
from tools.attempts import require
from tools.improve_contract import _oid
from tools.improve_review import _git


def _functions(text):
    """Inspect syntax only. Include methods and count nested changes against the enclosing function."""
    functions = {}
    try:
        tree = ast.parse(text, feature_version=(3, 11))

        def visit(nodes, prefix=""):
            for node in nodes:
                if isinstance(node, ast.ClassDef):
                    visit(node.body, prefix + node.name + ".")
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    digest = sha256(ast.dump(node).encode()).hexdigest()
                    functions.setdefault(prefix + node.name, []).append(digest)

        visit(tree.body)
        return functions
    except (SyntaxError, ValueError, RecursionError):
        return None


def _index(blobs):
    # Parse all distinct modules in one disposable, time-limited interpreter.
    payload = {sha256(b).hexdigest(): b.decode("utf-8-sig") for b in blobs}
    result = subprocess.run([sys.executable, "-ISB", __file__, "--inspect-functions"],
                            env={k: os.environ[k] for k in ("PATH", "SYSTEMROOT") if k in os.environ},
                            input=json.dumps(payload).encode(), capture_output=True, timeout=15)
    require(result.returncode == 0, "Could not inspect Python syntax in isolation")
    return json.loads(result.stdout)


def _change(old, new):
    if old == new:
        return "unchanged"
    if old is None:
        return "added"
    if new is None:
        return "deleted"
    return "modified"


def _trial(name, start, origin, incoming, dev):
    # Inspect one file at a time so a RULES.md conflict cannot hide a clean code merge.
    try:
        data = experiment_inputs._merge_file(name, start, origin, incoming)
    except ValueError:
        return {"text": "conflict"}
    return {"text": "clean", "vs_dev": _change(dev, data),
            "sha256": sha256(data).hexdigest() if data is not None else None}


def _files(dev, left, right, left_base, right_base):
    sources = [dev, left, right, left_base, right_base]
    index = _index({v for source in sources for k, v in source.items()
                    if k.startswith("submission/") and k.endswith(".py")})
    rows = []
    for path in sorted(set().union(*sources)):
        if not path.startswith("submission/"):
            continue
        baseline, a, b, old_a, old_b = [s.get(path) for s in sources]
        if baseline == a == b == old_a == old_b:
            continue
        row = dict(path=path, A=_change(old_a, a), B=_change(old_b, b),
                   A_vs_dev=_change(baseline, a), B_vs_dev=_change(baseline, b),
                   same_result=a == b,
                   A_then_B=_trial(path, a, old_b, b, baseline),
                   B_then_A=_trial(path, b, old_a, a, baseline))
        if path.endswith(".py"):
            funcs = [index[sha256(x).hexdigest()] if x is not None else {}
                     for x in (old_a, a, old_b, b)]
            if None in funcs:
                row["shared_functions"] = None
            else:
                for label, old, new in (("A", *funcs[:2]), ("B", *funcs[2:])):
                    row[label + "_functions"] = sorted(
                        k for k in old.keys() | new.keys() if old.get(k) != new.get(k))
                row["shared_functions"] = sorted(set(row["A_functions"]) & set(row["B_functions"]))
        rows.append(row)
    return rows


def _origin(repo, dev, head, explicit):
    base, integrated = rounds.source_base(repo, dev, head, require_unique=explicit is None)
    if explicit is not None:
        require(_oid(explicit) and _git(repo, "merge-base", explicit, head).decode().strip() == explicit,
                "The supplied diff base must be an ancestor of the source")
    if explicit and explicit != base:
        # With several shared archives, a direct edit needs a base containing
        # the complete inherited set. Otherwise pin the official archive state.
        require(not rounds.changed(repo, base or head, explicit, rounds.EXPERIMENTS),
                "The supplied diff base changes which experiments belong to this source")
    return explicit or base, integrated


def _read_report(repo, path, commits, sources):
    """Bind both sides to local code and recalculate the numbers shown from public case rows."""
    from tools import evidence

    raw = archive._read(Path(os.path.abspath(path)), 8 << 20)
    data = paired._json(raw.decode())
    require(data["mode"] == "development", "Use a scored public comparison.json")
    base = data["sources"]["base"]["commit"]
    candidate = data["sources"]["candidate"]["commit"]
    require(_oid(candidate) and _oid(base), "Comparison uses a different baseline or invalid SHA")
    parents = _git(repo, "rev-list", "--parents", "-1", candidate).decode().split()[1:]
    require(parents == data["candidate_parents"], "Measured commit parents do not match Git history")
    labels = {oid: label for label, oid in commits.items() if label != "dev"}
    label = labels.get(candidate)
    baseline = sources[commits["dev"]]
    measurement_base = base
    if data.get("round", {}).get("kind") == "experiment":
        if "comparison_base" in data:
            # Local comparisons accept a branch head or a test merge. A merge
            # standing in for a head still has to pass the parent and code
            # checks below, even when the report was generated locally.
            require(not {"origin", "archive_passed", "reused"}.intersection(data),
                    "A CI measurement cannot override its PR base with a local comparison base")
            measurement_base = data["comparison_base"]
            require(measurement_base == commits["dev"], "Comparison uses a different baseline")
            plan = rounds.local_experiment(repo, measurement_base, candidate)
        else:
            # Exact PR reports (including pre-existing ones) pin dev as parent one.
            require(parents and parents[0] == commits["dev"], "Comparison uses a different baseline or invalid SHA")
            measurement_base = parents[0]
            plan = rounds.experiment_plan(repo, measurement_base, candidate)
        require(plan and plan == data["round"] and base == plan["frozen"]["base"], "Unverified round comparison")
        baseline = archive._files(repo, base)
    require(measurement_base == commits["dev"], "Comparison uses a different baseline or invalid SHA")
    # A GitHub test merge can stand for a PR head only if it contains precisely the same predictor.
    if label is None and len(parents) == 2 and parents[0] == measurement_base:
        label = labels.get(parents[1])
        tree = rounds.reference(repo, measurement_base, candidate)
        archive._check_source(data["sources"]["candidate"], archive._files(repo, tree))
    require(label, "Comparison must measure A, B or the supplied C")
    scores = data["scores"]
    n = scores["total_cases"]
    require(type(n) is int and data["tier"] in tiers.SIZES and n == tiers.SIZES[data["tier"]]
            and isinstance(scores["cases"], list) and len(scores["cases"]) == n,
            "Use a complete quick, extended or full comparison")
    measured = {}
    for side, key in (("base", "dev"), ("candidate", label)):
        source, summary = data["sources"][side], scores[side]
        archive._check_source(source, baseline if side == "base" else sources[commits[key]])
        rows = [[r["id"], r["length"], r[side + "_status"], r[side + "_score"]] for r in scores["cases"]]
        metrics = evidence._metrics(scores["settings"], rows)
        require(summary["submission_sha256"] == source["submission_sha256"]
                and paired._numeric(summary["reward"]) and metrics["score"] == summary["reward"]
                and paired._numeric(summary["valid_rate"]) and metrics["valid_rate"] == summary["valid_rate"]
                and type(summary["successful_cases"]) is int
                and summary["successful_cases"] == sum(r[2] == "ok" for r in rows)
                and paired._numeric(summary["median_runtime_sec"], paired._MAX_RUNTIME),
                "Reported metrics do not match the public cases or source")
        measured[key] = dict(metrics, cases=rows, median_runtime_sec=summary["median_runtime_sec"])
    return label, scores["settings"], measured, candidate, sha256(raw).hexdigest()


def _table(repo, paths, commits, sources):
    rows, cases, settings, baseline = {}, {}, None, None
    for path in paths:
        try:
            label, config, measured, oid, digest = _read_report(repo, path, commits, sources)
        except (KeyError, TypeError, IndexError) as exc:
            raise ValueError("Incomplete or malformed comparison.json") from exc
        require(label not in rows, "Use only one report per candidate")
        base, candidate = measured["dev"], measured[label]
        if settings is None:
            settings, baseline = config, base["cases"]
            rows["dev"] = {k: base[k] for k in ("score", "valid_rate")}
        require(config == settings and baseline == base["cases"],
                "Settings, panel or case-by-case baseline changed. Rerun on one configuration.")
        cases[label] = candidate.pop("cases")
        pairs = zip(baseline, cases[label], strict=True)
        changes = [b[3] - a[3] for a, b in pairs]
        rows[label] = dict(candidate, measured_commit=oid, comparison_sha256=digest,
                           delta=candidate["score"] - base["score"],
                           base_median_runtime_sec=base["median_runtime_sec"],
                           wins=sum(x > 0 for x in changes), ties=changes.count(0), losses=sum(x < 0 for x in changes))
    # Equal means or win counts against dev can conceal different individual outcomes.
    aligned = []
    for a, b in combinations(sorted(cases), 2):
        pairs = list(zip(cases[a], cases[b], strict=True))
        aligned.append(dict(left=a, right=b, equal_scores=sum(x[3] == y[3] for x, y in pairs),
                            different_statuses=sum(x[2] != y[2] for x, y in pairs)))
    return dict(settings=settings, total_cases=len(baseline) if baseline else None,
                rows=rows, aligned_cases=aligned)


def review(repo, base, left, right, *, left_base=None, right_base=None, combined=None, comparisons=()):
    require(base and not base.startswith("-"), "Provide a local development revision")
    require(_git(repo, "rev-parse", "--is-shallow-repository").strip() == b"false", "Use a full clone")
    dev = _git(repo, "rev-parse", "--verify", base + "^{commit}").decode().strip()
    inputs = {"A": left, "B": right}
    if combined is not None:
        inputs["C"] = combined
    require(all(map(_oid, inputs.values())) and len(set(inputs.values())) == len(inputs),
            "Use distinct full commit SHAs for A, B and optional C")
    commits = {"dev": dev, **inputs}
    origins, integrated = {}, []
    for label, explicit in (("A", left_base), ("B", right_base)):
        origins[label], present = _origin(repo, dev, commits[label], explicit)
        if present:
            integrated.append(label)
    require(_git(repo, "cat-file", "-t", dev).strip() == b"commit", "Expected a commit, not a tag")
    sources = {dev: archive._files(repo, dev)}
    selected = {}
    for label, oid in inputs.items():
        require(_git(repo, "cat-file", "-t", oid).strip() == b"commit", "Expected a commit, not a tag")
        # C needs only a program, not a diff against a single original parent.
        ancestor = origins[label] if label in origins else rounds.source_base(repo, dev, oid)[0]
        source = oid if ancestor is None else rounds.reference(repo, ancestor, oid)
        selected[label] = archive._files(repo, source)
        require(not comparisons or oid != dev, "Choose a separate development baseline for comparison reports")
        sources.setdefault(oid, selected[label])
    rows = _files(sources[dev], selected["A"], selected["B"],
                  archive._files(repo, origins["A"]), archive._files(repo, origins["B"]))
    conflicts = {order: [r["path"] for r in rows if r[order]["text"] == "conflict"]
                 for order in ("A_then_B", "B_then_A")}
    checklist = [
        "For each decision, give an input that distinguishes A from B. Record what C keeps, changes or drops.",
        "Run regression tests in isolation, including cases where a shared helper changes another decision.",
        "Check RULES.md and data provenance against the final implementation. Credit the adopted sources.",
        "Retest C against current dev. Compare C directly with each alternative before claiming an advantage.",
    ]
    for row in rows:
        if row.get("shared_functions") is None and row["path"].endswith(".py"):
            checklist.append(f"Inspect {row['path']} manually. Function analysis was unavailable.")
        for name in row.get("shared_functions") or []:
            checklist.append(f"Specify expected behavior for {row['path']} {name}() under A, B and C.")
            if row["path"] == "submission/predict.py" and name == "rank":
                checklist += [
                    "For the first block, test compactness about the origin versus the candidate centroid.",
                    "Test the first-block tip penalty separately. Trace radius2 with the same compactness.",
                    "With a prefix, test that both terms still use the intended previous-chain center.",
                ]
    return dict(commits=commits, diff_bases=origins, in_dev_history=integrated,
                files=rows, text_conflicts=conflicts, behavior="unverified", checklist=checklist,
                evidence=_table(repo, comparisons, commits, sources))


def markdown(report):
    lines = ["# Predictor combination review", "", "**Behavior requires human review.** "
             "A clean text merge cannot establish compatibility. No predictor ran or changed.", ""]
    for key, oid in report["commits"].items():
        origin = report["diff_bases"].get(key)
        lines.append(f"- {key} `{oid}`" + (f" from `{origin}`" if origin else ""))
    if report["in_dev_history"]:
        lines.append("- The dev history already includes " + ", ".join(report["in_dev_history"])
                     + ". Check for subsequent changes and measure only the remaining gain.")
    lines.extend(["", "## Text only", "",
                  "Each order starts with the first complete predictor and applies the other's own changes. "
                  "Check for lost dev files or logic before porting to the current baseline. "
                  "Shared functions are detected by name and syntax in the same file. "
                  "Review renamed functions, module data and dependencies separately.", "",
                  "| File | A | B | A then B | B then A | Shared functions |",
                  "| --- | --- | --- | --- | --- | --- |"])
    for row in report["files"]:
        cells = [f"`{row['path']}`"]
        for key in ("A", "B"):
            cells.append(f"{row[key]} ({row[key + '_vs_dev']} vs dev)")
        for key in ("A_then_B", "B_then_A"):
            item = row[key]
            cells.append("**conflict**" if item["text"] == "conflict" else f"clean ({item['vs_dev']} vs dev)")
        shared = row.get("shared_functions", [])
        cells.append("unknown" if shared is None else ", ".join(f"`{f}()`" for f in shared) or "-")
        lines.append("| " + " | ".join(cells) + " |")
    for row in report["files"]:
        if row["same_result"] and row["A"] != "unchanged" and row["B"] != "unchanged":
            lines.append(f"\nBoth sources make the same file-level choice for `{row['path']}`.")
        if (row["A_then_B"]["text"] == row["B_then_A"]["text"] == "clean"
                and row["A_then_B"]["sha256"] != row["B_then_A"]["sha256"]):
            lines.append(f"\n**Order changes the result** for `{row['path']}`.")
    if any(report["text_conflicts"].values()):
        lines += ["", "**Stop on conflict.** Keep sources read-only and resolve explicitly in isolation."]
    lines.extend(["", "## Behavior checklist", ""] + ["- [ ] " + task for task in report["checklist"]])
    evidence = report["evidence"]
    lines.extend(["", "## Matched development comparisons", "",
                  "An empty row has no supplied measurement. C is a separate, manually integrated commit. "
                  "Equal scores cannot prove identical behavior. Imported reports require independent review.", ""])
    if evidence["rows"]:
        from tools.evidence import fingerprint
        lines += [f"{evidence['total_cases']} cases. Settings `{fingerprint(evidence['settings'])}`.", ""]
    lines.extend(["| Version | Mean fixed TM | Valid | Change vs dev | Wins / ties / losses | Median s (dev / version) |",
                  "| --- | ---: | ---: | ---: | ---: | ---: |"])
    for key in ("dev", "A", "B", "C"):
        row = evidence["rows"].get(key)
        scores = f"{row['score']:.7f} | {row['valid_rate']:.2%}" if row else "- | -"
        detail = "- | - | -"
        if row and key != "dev":
            detail = (f"{row['delta']:+.7f} | {row['wins']} / {row['ties']} / {row['losses']} | "
                      f"{row['base_median_runtime_sec']:.3f} / {row['median_runtime_sec']:.3f}")
        lines.append(f"| {key} | {scores} | {detail} |")
    if evidence["aligned_cases"]:
        lines += ["", "Case agreement across the supplied reports. No new head-to-head run was performed.", "",
                  "| Versions | Equal fixed scores | Different output statuses |", "| --- | ---: | ---: |"]
        for pair in evidence["aligned_cases"]:
            lines.append(f"| {pair['left']} and {pair['right']} | {pair['equal_scores']} / "
                         f"{evidence['total_cases']} | {pair['different_statuses']} |")
    for key, row in evidence["rows"].items():
        if key != "dev":
            lines.append(f"\n{key} measured `{row['measured_commit']}`, report SHA-256 `{row['comparison_sha256']}`.")
    return "\n".join(lines) + "\n"


def main():
    if sys.argv[1:] == ["--inspect-functions"]:
        if os.name == "posix":
            import resource
            resource.setrlimit(resource.RLIMIT_AS, (512 << 20, 512 << 20))
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        print(json.dumps({k: _functions(v) for k, v in json.load(sys.stdin).items()}))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=ROOT)
    parser.add_argument("--base", default="origin/dev", help="Local baseline (default origin/dev, no fetch)")
    for side in ("left", "right"):
        parser.add_argument("--" + side, required=True, help="Full local commit SHA")
        parser.add_argument("--" + side + "-base", help="Exact diff base SHA (default unique merge base with dev)")
    parser.add_argument("--combined", help="Optional full SHA of a manually integrated C")
    parser.add_argument("--comparison", type=Path, action="append", default=[], help="Repeat for each comparison.json")
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of Markdown")
    args = parser.parse_args()
    try:
        report = review(args.repo, args.base, args.left, args.right, left_base=args.left_base,
                        right_base=args.right_base, combined=args.combined, comparisons=args.comparison)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2) if args.json else markdown(report), end="\n" if args.json else "")


if __name__ == "__main__":
    main()
