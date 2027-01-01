"""Pin open predictor PRs on the host. Only audited predictor files enter the task."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from tools import dev_branch, experiment_archive, improve_publish, improve_review, rounds, trial_links
from tools.attempts import require
from tools.improve_contract import _oid

PROJECT = trial_links.PROJECT
PREFIX = "refs/hack-af/pr-inputs/"
_git = improve_review._git


def selector(value):
    if not re.fullmatch(r"[1-9][0-9]{0,8}(?:@[0-9a-f]{40})?", value):
        raise argparse.ArgumentTypeError("Use a PR number or NUMBER@FULL_HEAD_SHA")
    return value


def inspect(client, number):
    """Accept only upstream open dev PRs. Discard titles, bodies, fork URLs and branch names."""
    require(type(number) is int and 0 < number < 10**9, "Invalid reference PR number")
    data = client.api(f"repos/{PROJECT}/pulls/{number}")
    try:
        target, head = data["base"], data["head"]
        valid = (type(data["number"]) is int and data["number"] == number
                 and data["state"] == "open" and target["ref"] == dev_branch.TARGET
                 and target["repo"]["full_name"].lower() == PROJECT
                 and isinstance(head["repo"], dict)
                 and _oid(target["sha"]) and _oid(head["sha"]) and head["sha"] != target["sha"])
    except (TypeError, AttributeError, KeyError):
        valid = False
    require(valid, f"PR #{number} must be an accessible open {PROJECT} dev PR")
    return dict(repository=PROJECT, number=number, base_commit=target["sha"], head_commit=head["sha"])


def select(values, client):
    """Resolve selectors for a plan. Pass the resulting heads to the worker by value."""
    rows = []
    for value in values:
        number, _, expected = selector(value).partition("@")
        row = inspect(client, int(number))
        require(not expected or expected == row["head_commit"],
                f"PR #{number} head changed. Review the new head before selecting it.")
        rows.append(row)
    require(len({r["number"] for r in rows}) == len({r["head_commit"] for r in rows}) == len(rows),
            "Choose distinct reference PRs and source commits")
    return rows


def validate_records(rows):
    """Validate the complete, public-safe metadata shape before including it in reports."""
    require(type(rows) is list and 1 <= len(rows) <= 8, "Expected one to eight PR references")
    for row in rows:
        require(type(row) is dict and set(row) == {
            "repository", "number", "base_commit", "head_commit", "merge_base", "submission_sha256"
        } and row["repository"] == PROJECT and type(row["number"]) is int and 0 < row["number"] < 10**9
            and all(_oid(row[key]) for key in ("base_commit", "head_commit", "merge_base"))
            and row["head_commit"] not in (row["base_commit"], row["merge_base"])
            and isinstance(row["submission_sha256"], str)
            and re.fullmatch("[a-f0-9]{64}", row["submission_sha256"]), "Invalid pinned PR source")
    require(len({r["number"] for r in rows}) == len({r["head_commit"] for r in rows}) == len(rows),
            "Duplicate pinned PR source")
    return rows


def _verify(work, base, row):
    number, head = row["number"], row["head_commit"]
    actual = _git(work, "rev-parse", f"refs/heads/pr-{number}").decode().strip()
    require(actual == head, f"PR #{number} moved during fetch. Select the new version explicitly.")
    # GitHub can return an earlier base SHA. Preserve it separately from the common
    # ancestor used to identify the contribution against the current official dev.
    require(_git(work, "merge-base", base, row["base_commit"]).decode().strip() == row["base_commit"],
            f"PR #{number} targets a different development history")
    bases = _git(work, "merge-base", "--all", base, head).decode().split()
    require(len(bases) == 1 and _oid(bases[0]), f"PR #{number} needs a unique merge base")
    ancestor = bases[0]
    require(head != ancestor, f"PR #{number} has no submission/ changes")
    source = rounds.reference(work, ancestor, head)
    require(source != head or rounds.changed(work, ancestor, head, "submission/"),
            f"PR #{number} has no submission/ changes")
    digest = experiment_archive.submission_digest(experiment_archive._files(work, source))
    return dict(row, merge_base=ancestor, submission_sha256=digest)


def _retain(repo, work, row):
    """Create an immutable local pin without writing branches, FETCH_HEAD, index or worktree."""
    head, number = row["head_commit"], row["number"]
    # Fetch objects from our disposable bare repository only. fetch-pack also
    # works on Git versions predating fetch --no-write-fetch-head.
    _git(repo, "fetch-pack", "--no-progress", str(work), f"refs/heads/pr-{number}")
    ref = f"{PREFIX}{number}/{head}"
    try:
        _git(repo, "update-ref", "--no-deref", ref, head, "0" * 40)
    except ValueError:
        require(_git(repo, "rev-parse", ref).decode().strip() == head, "Conflicting local PR pin")


def fetch(repo, base, values, *, client=None, remote=None, archived=()):
    """Read only verified upstream refs. A local bare remote can be injected in tests."""
    require(remote is None or isinstance(remote, Path), "Use only the official PR repository")
    client = client or improve_publish.GitHub()
    rows = select(values, client)
    require(not set(archived).intersection(r["head_commit"] for r in rows),
            "Do not select the same commit as an experiment and PR")
    with TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        _git(work, "init", "--bare", "--quiet", "--template=")
        _git(work, "fetch", "--quiet", "--no-tags", "--no-recurse-submodules",
             str(repo.resolve()), base + ":refs/heads/current")
        refs = [f"refs/pull/{r['number']}/head:refs/heads/pr-{r['number']}" for r in rows]
        experiment_archive._remote(work, remote, "fetch", "refs/heads/dev:refs/heads/official", *refs)
        require(_git(work, "rev-parse", "refs/heads/official").decode().strip() == base,
                "Official dev moved. Refresh the baseline before selecting PRs.")
        records = validate_records([_verify(work, base, row) for row in rows])
        require(rows == select(values, client), "PR metadata changed during fetch. Review and retry.")
        for row in records:
            _retain(repo, work, row)
        return records


def stage(repo, rows, root, temp):
    """Isolate source snapshots from the evaluator, editable predictor and archived seeds."""
    from evaluator.submission import freeze_submission
    from tools import revisions

    for row in validate_records(rows):
        folder = root / "pr" / str(row["number"])
        folder.mkdir(parents=True)
        raw = temp / f"pr-{row['number']}"
        source = rounds.reference(repo, row["merge_base"], row["head_commit"])
        revisions.snapshot(repo, source, raw)
        digest = freeze_submission(raw / "submission", folder / "submission")
        require(digest == row["submission_sha256"], "PR predictor differs from the pinned digest")
