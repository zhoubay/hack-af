"""Query the offline development history. All revisions belong to the pinned first-parent line."""
import argparse
import hashlib
import json
from pathlib import Path
import re


def add_queries(parser):
    query = parser.add_mutually_exclusive_group()
    query.add_argument("--rule", metavar="R005", help="Show changes and experiments for a rule ID")
    query.add_argument("--commit", metavar="SHA", help="Inspect one integrated revision")
    query.add_argument("--diff", nargs=2, metavar=("A", "B"), help="Compare submissions and available rule annotations")
    query.add_argument("--experiments", nargs="?", type=int, const=0, metavar="PR",
                       help="Read unranked experiment notes, optionally for one PR")
    query.add_argument("--task", metavar="T001", help="Read reviewed attempts and credits for a task")
    query.add_argument("--attempt", metavar="ID", help="Read one attempt with its direct parent and child IDs")
    query.add_argument("--contributors", action="store_true", help="List research credits across tasks")
    query.add_argument("--contributor", metavar="LOGIN", help="Follow a reviewed author by login or id:NUMBER")


def _profile(directory, query):
    people = [person for person in directory["contributors"]
              if person["contributor"].casefold() == query.casefold()
              or query == f'id:{person["author_id"]}']
    if len(people) != 1:
        raise ValueError("Unknown or ambiguous contributor. Try --contributors and use id:NUMBER")
    author = people[0]["author_id"]
    works = directory["works"]
    own = {w["id"] for w in works if w["author_id"] == author}
    # Include reasons on incoming citations as well as the author's own work.
    citing = [dict(source=w["id"], contributor=w["contributor"], author_id=w["author_id"],
                   pr=w["pr"], **ref) for w in works for ref in w["references"]
              if ref["attempt_id"] in own]
    return dict(contributor=people[0], works=[w for w in works if w["id"] in own], incoming=citing)


def resolve(versions, ref):
    if not re.fullmatch(r"[0-9a-f]{7,40}", ref):
        raise ValueError("Provide at least seven lowercase commit digits")
    matches = [row for row in versions if row["commit"].startswith(ref)]
    if len(matches) != 1:
        raise ValueError("Unknown or ambiguous first-parent revision")
    return matches[0]


def patch(states, before, after):
    """Describe exact catalog and implementation changes without exporting old source files."""
    if any(row and row.get("catalog_status", "indexed") != "indexed" for row in (before, after)):
        return {}
    a = states[before["catalog"]] if before else {}
    b = states[after["catalog"]]
    return {key: {"before": a.get(key), "after": b.get(key)}
            for key in sorted(a.keys() | b.keys()) if a.get(key) != b.get(key)}


def _graph(attempts):
    rows = {}
    for row in attempts:
        key = row["attempt_id"]
        rows[key] = dict(row, child_attempts=[])
        for parent in row["parent_attempts"]:
            rows[parent]["child_attempts"].append(key)
    return rows


def _credits(graph):
    """Count direct citations separately from PR links along any path."""
    downstream = {}
    credits = {}
    # A PR may be reachable via multiple parents. Count it once per author.
    for key, row in reversed(graph.items()):
        descendants = set()
        for child in row["child_attempts"]:
            descendants.update(downstream[child])
        static = row.get("kind") == "static_review"
        linked = {row["evidence"]["pr"]} if not static and "pr" in row["evidence"] else set()
        downstream[key] = descendants | linked
        author = row["author_id"]
        credit = credits.setdefault(author, dict(
            author_id=author, contributor=row["contributor"], attempts=0, static_reviews=0, negative_results=0,
            replications=0, cited_attempts=0, citations=0, linked_prs=set(), descendant_prs=set()))
        if static:
            credit["static_reviews"] += 1
        else:
            credit["attempts"] += 1
            credit["negative_results"] += row["status"] == "negative_result"
            credit["replications"] += row["status"] == "replication"
        credit["cited_attempts"] += bool(row["child_attempts"])
        credit["citations"] += len(row["child_attempts"])
        credit["linked_prs"].update(linked)
        credit["descendant_prs"].update(descendants)
    return [dict(row, linked_prs=sorted(row["linked_prs"]), descendant_prs=sorted(row["descendant_prs"]))
            for _, row in sorted(credits.items())]


def select(data, args):
    versions = data["versions"]
    states = data["catalogs"]
    studies = data["experiments"]
    attempts = data.get("attempts", [])
    result = {"base_commit": data["base_commit"]}
    directory = data.get("credits", {"contributors": [], "works": []})
    if getattr(args, "contributors", False):
        return dict(result, contributors=directory["contributors"])
    if getattr(args, "contributor", None) is not None:
        return dict(result, **_profile(directory, args.contributor))
    if args.task is not None:
        if not re.fullmatch(r"T[0-9]{3}", args.task):
            raise ValueError("Provide a task ID such as T001")
        graph = _graph(row for row in attempts if row["task"] == args.task)
        return dict(result, task=args.task, attempts=list(graph.values()), contributors=_credits(graph),
                    reviewed_works=[w for w in directory["works"] if w["task"] == args.task])
    if args.attempt is not None:
        row = _graph(attempts).get(args.attempt)
        if row is None:
            raise ValueError("No reviewed attempt with this ID at this baseline")
        return dict(result, attempt=row, credit=next((w for w in directory["works"]
                                                     if w["id"] == args.attempt), None),
                    incoming=[dict(source=w["id"], pr=w["pr"], **ref) for w in directory["works"]
                              for ref in w["references"] if ref["attempt_id"] == args.attempt])
    if args.experiments is not None:
        if args.experiments:
            studies = [row for row in studies if row["pr"] == args.experiments]
        if args.experiments and not studies:
            raise ValueError("No reviewed experiment for this PR at this baseline")
        return dict(result, experiments=studies)
    if args.diff:
        a, b = (resolve(versions, ref) for ref in args.diff)
        return dict(result, before=a, after=b,
                    submission_changed=a["submission_sha256"] != b["submission_sha256"],
                    rule_patch=patch(states, a, b))
    if args.commit:
        row = resolve(versions, args.commit)
        old = resolve(versions, row["parent"]) if row["parent"] else None
        return dict(result, version=row, rule_patch=patch(states, old, row))
    if args.rule:
        if not re.fullmatch("R[0-9]{3,6}", args.rule):
            raise ValueError("Provide a rule ID such as R005")
        changes, resumed = [], []
        previous = None
        for row in versions:
            if any(args.rule in ids for ids in row["rules"].values()):
                changes.append(dict(row, change=patch(states, previous, row)[args.rule]))
            elif (previous and previous.get("catalog_status", "indexed") != "indexed"
                  and args.rule in states[row["catalog"]]):
                # Restored annotations make a rule discoverable again without
                # claiming that the unindexed predictor lacked its behavior.
                resumed.append(dict(row, annotation=states[row["catalog"]][args.rule]))
            previous = row
        studies = [row for row in studies if args.rule in row["rules"]]
        if not changes and not studies and not resumed:
            raise ValueError("Unknown rule")
        return dict(result, rule=args.rule, changes=changes, experiments=studies, reindexed=resumed)
    index = [{key: study[key] for key in ("pr", "rules", "hypothesis", "ranked")} for study in studies]
    fields = ("attempt_id", "task", "status", "parent_attempts", "ranked", "kind")
    summaries = [{key: row[key] for key in fields if key in row} for row in attempts]
    return dict(result, versions=versions, experiments=index, attempts=summaries)


def display(data, args):
    print(json.dumps(select(data, args), indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    add_queries(parser)
    options = parser.parse_args()
    try:
        path = Path(__file__).resolve()
        raw = path.with_suffix(".json").read_bytes()
        manifest = json.loads(path.with_name("base.json").read_text())
        if hashlib.sha256(raw).hexdigest() != manifest["history_sha256"]:
            raise ValueError("History differs from the task manifest")
        study = json.loads(raw)
        if study["base_commit"] != manifest["base_commit"]:
            raise ValueError("Unexpected history baseline")
        display(study, options)
    except (OSError, KeyError, ValueError) as exc:
        parser.error(str(exc))
