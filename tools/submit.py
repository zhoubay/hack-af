"""Prepare independent experiment, round-opening and promotion PRs without switching branches."""
from __future__ import annotations

import argparse
from datetime import date
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools import dev_branch, improve_publish, improve_review, replay, revisions, rounds, trial_links
from tools.attempts import encode, require
from tools.rounds import Blob

_git = revisions._git


def check_content(raw):
    raw.decode("utf-8")
    require(b"\0" not in raw and not replay.SENSITIVE.search(raw),
            "Possible credential or binary data. Inspect the files before submitting.")


def _blob(repo, raw, mode="100644"):
    check_content(raw)
    oid = improve_review._git(repo, "hash-object", "-w", "--stdin", data=raw).decode().strip()
    return Blob(mode, oid, len(raw))


def _inherited_tests(repo, base, *, working=False):
    """Do not turn shared tests into author tests when dev moves during research."""
    revisions_to_check = {base}
    if working:
        try:
            revisions_to_check.add(_git(repo, "merge-base", "HEAD", base).decode().strip())
        except subprocess.CalledProcessError as exc:
            if exc.returncode != 1:  # No common ancestor in a shallow checkout.
                raise
    return {(name, item.oid) for rev in revisions_to_check
            for name, item in rounds.entries(repo, rev, "tests").items() if rounds.TEST.fullmatch(name)}


def _snapshot(repo, base, *, include_tests=True):
    """Read the working program and any author's tests without hooks or clean filters."""
    files = {}
    tests = ["tests/test_predictor_*.py"] if include_tests else []
    inherited = _inherited_tests(repo, base, working=True) if include_tests else set()
    names = _git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard",
                 "--", "submission/", *rounds.RULES, *tests)
    original = rounds.official(repo, "HEAD")
    budget = 2 << 20
    for name in names.split(b"\0")[:-1]:
        key = name.decode()
        path = repo / key
        require(rounds.package_path(key) and path.resolve() == path and not path.is_symlink(),
                "Use ordinary submission files, rules and standalone predictor tests only. "
                f"Use Windows-compatible names and paths of at most {rounds.MAX_PACKAGE_PATH} "
                "characters within the experiment.")
        if not path.exists():  # Unstaged deletion
            continue
        info = path.lstat()
        limit = 2 << 20 if rounds.TEST.fullmatch(key) else budget
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= limit,
                "Oversized or linked experiment file")
        with path.open("rb") as stream:
            require(os.path.samestat(info, os.fstat(stream.fileno())), "File changed during submission")
            raw = stream.read(limit + 1)
        require(len(raw) <= limit, "Experiment file grew during submission")
        mode = "100755" if info.st_mode & stat.S_IXUSR else "100644"
        if os.name == "nt":
            mode = original[key].mode if key in original else "100644"
        item = _blob(repo, raw, mode)
        if (key, item.oid) in inherited:
            continue
        budget -= item.size
        require(budget >= 0, "Experiment exceeds 2 MiB")
        files[key] = item
    return files


def _tree(repo, base, additions, remove=()):
    """Assemble a Git tree without touching the contributor's index or checkout."""
    with TemporaryDirectory() as tmp:
        index = Path(tmp).resolve() / "index"
        improve_review._git(repo, "read-tree", base, index=index)
        records = [f"0 {'0' * 40}\t{path}\0" for path in remove]
        records += [f"{item.mode} {item.oid}\t{path}\0" for path, item in additions.items()]
        improve_review._git(repo, "update-index", "-z", "--index-info",
                            data="".join(records).encode(), index=index)
        return improve_review._git(repo, "write-tree", index=index).decode().strip()


def _branch(repo, base, branch, message, additions, remove=(), previous=None):
    """Build against dev in a private index and publish only the validated local ref."""
    ref = "refs/heads/" + branch
    active = _git(repo, "worktree", "list", "--porcelain").splitlines()
    require(b"branch " + ref.encode() not in active, "The proposal branch is already checked out")
    tree = _tree(repo, base, additions, remove)
    parents = ["-p", base]
    if previous:
        parents += ["-p", previous]
    commit = _git(repo, "commit-tree", tree, *parents, "-m", message).decode().strip()
    rounds.review(repo, base, commit, require_promotion=True)
    _git(repo, "update-ref", "--no-deref", ref, commit, previous or "0" * 40)
    return branch, commit


def new_identifier():
    return f"{date.today():%Y%m%d}-{secrets.token_hex(4)}"


def _experiment(repo, identifier, files, note):
    prefix = rounds.experiment_path(identifier) + "/"
    additions = {prefix + k: v for k, v in files.items()}
    additions[prefix + "experiment.json"] = _blob(repo, encode(note))
    return additions


def from_review(repo, review, identifier, number, frozen):
    """Build a reproducible archive from an already verified Git bundle, never the working tree."""
    base, candidate = review["base_commit"], review["candidate_commit"]
    require(all(rounds.TEST.fullmatch(p) for p in rounds.changed(repo, base, candidate, "tests")),
            "Re-review for round submission before publishing a bundle with engineering tests")
    inherited = _inherited_tests(repo, base)
    files = {p: item for p, item in rounds.official(repo, candidate).items()
             if (p, item.oid) not in inherited}
    require(all(rounds.package_path(k) for k in files) and sum(v.size for v in files.values()) <= 2 << 20,
            "Unexpected or oversized experiment package")
    for item in files.values():
        check_content(improve_review._git(repo, "cat-file", "blob", item.oid))
    note = dict(round=number, method="See submission/RULES.md.",
                sources=[f"Official baseline {frozen['base']}", f"Reviewed candidate {candidate}",
                         f"Patch SHA-256 {review['patch_sha256']}"])
    tree = _tree(repo, base, _experiment(repo, identifier, files, note))
    message = f"Archive experiment {identifier} for round {number}\n\n" + "\n".join(note["sources"][1:])
    # Rebuild the same object after a lost push response, even on another day.
    stamp = int(improve_review._git(repo, "show", "-s", "--format=%ct", candidate))
    head = improve_review._git(repo, "commit-tree", tree, "-p", base, "-m", message,
                               timestamp=stamp).decode().strip()
    plan = rounds.review(repo, base, head)
    require(plan and plan["kind"] == "experiment" and plan["experiment"] == identifier
            and rounds.package(repo, head, identifier, number) == files,
            "Archive does not match the reviewed candidate")
    return head


def _migrate(repo, base, number, commit, separate):
    """Copy Git blobs only. Never check out an old predictor PR or import its history."""
    require(isinstance(number, str) and re.fullmatch(r"[1-9][0-9]{0,9}", number)
            and isinstance(commit, str) and re.fullmatch("[a-f0-9]{40}", commit)
            and revisions.commit(repo, commit) == commit,
            "Provide --from-pr NUMBER and --from-commit FULL_SHA together")
    ancestor, = _git(repo, "merge-base", "--all", base, commit).decode().split()
    changes = rounds.changed(repo, ancestor, commit)
    require(any(p.startswith("submission/") for p in changes), "No direct predictor change to migrate")
    files = {name: blob for name, blob in rounds.official(repo, commit).items()
             if not rounds.TEST.fullmatch(name) or name in changes}
    extras = {p for p in changes if not rounds.package_path(p) or (rounds.TEST.fullmatch(p) and p not in files)}
    require(extras == set(separate or ()), "Review these paths separately and acknowledge each with "
            "--separate PATH: " + ", ".join(sorted(extras)))
    require(sum(b.size for b in files.values()) <= 2 << 20, "Experiment exceeds 2 MiB")
    for item in files.values():
        check_content(_git(repo, "cat-file", "blob", item.oid))
    origin = [f"https://github.com/{trial_links.PROJECT}/pull/{number}", f"Source commit {commit}",
              f"Original merge base {ancestor}", *(f"Separate review: {p}" for p in sorted(extras))]
    return files, origin


def submit(repo, base, *, method=None, sources=None, update=None, include_tests=True,
           from_pr=None, from_commit=None, separate=None):
    number, frozen = rounds.current(repo, base)
    identifier = update or new_identifier()
    prefix = rounds.experiment_path(identifier) + "/"
    branch = "experiment/" + identifier
    previous = None
    old_note = {}
    if update:
        previous = revisions.commit(repo, "refs/heads/" + branch)
        old_note = rounds._json(repo, rounds.entries(repo, previous, prefix).get(prefix + "experiment.json"))
        require(old_note.get("round") == number, "Submit a new experiment for a new round")
    if from_pr is not None or from_commit is not None:
        require(include_tests, "Migrate predictor regressions with the original program")
        files, origin = _migrate(repo, base, from_pr, from_commit, separate)
        sources = [*origin, *(sources or [])]
    else:
        require(not separate, "Use --separate only with --from-pr and --from-commit")
        files = _snapshot(repo, base, include_tests=include_tests)
    note = dict(round=number, method=method or old_note.get("method") or "See submission/RULES.md.",
                sources=sources or old_note.get("sources") or [f"Official baseline {frozen['base']}"])
    return _branch(repo, base, branch, f"Archive experiment {identifier} for round {number}",
                   _experiment(repo, identifier, files, note), previous=previous)


def open_round(repo, base):
    path, data = rounds.next_round(repo, base)
    number = path.split("/")[-2]
    return _branch(repo, base, f"round/open-{number}-{base[:8]}", f"Open round {number}",
                   {path: _blob(repo, data)})


def promote(repo, base, identifier):
    marker, note, program = rounds.selection(repo, base, identifier)
    remove = rounds.entries(repo, base, "submission").keys() - program.keys()
    return _branch(repo, base, f"round/promote-{identifier}-{base[:8]}", f"Promote {identifier}",
                   {**program, marker: _blob(repo, note)}, remove)


def history_only(repo, base, commit, identifier, *, published=None):
    """Find omitted files still reachable through local previews that a push would publish."""
    prefix = rounds.experiment_path(identifier) + "/"
    current = rounds.entries(repo, commit, prefix)
    excluded = ["^" + base] + (["^" + published] if published else [])
    prior = _git(repo, "rev-list", commit, *excluded).decode().split()
    return sorted({p.removeprefix(prefix) for oid in prior if oid != commit
                   for p in rounds.entries(repo, oid, prefix) if p not in current})


def _preview_history(repo, base, commit, plan):
    """Walk only verified same-round previews and unchanged merges of official dev."""
    identifier = plan["experiment"]
    path = rounds.experiment_path(identifier)
    # A preview has dev first. A normal 'git merge dev' on the proposal has
    # dev second. Side branches reachable through dev are not official tips.
    official = {oid: i for i, oid in enumerate(_git(repo, "rev-list", "--first-parent", base).decode().split())}
    history = set()
    tip, newest = commit, 0
    while True:
        history.add(tip)
        parents = revisions.parents(repo, tip)
        require(len(parents) in (1, 2) and (tip != commit or parents[0] == base),
                "Refresh the preview against the current dev")
        anchors = [p for p in parents if p in official]
        require(len(anchors) == 1 and official[anchors[0]] >= newest, "Unexpected dev history on the experiment branch")
        anchor, = anchors
        newest = official[anchor]
        prior = rounds.review(repo, anchor, tip)
        require(prior and prior["kind"] == "experiment" and prior["experiment"] == identifier
                and prior["number"] == plan["number"] and prior["frozen"] == plan["frozen"],
                "Unexpected history on the experiment branch")
        if len(parents) == 1:
            return history
        if parents[1] == anchor:
            require(rounds.trees(repo, parents[0], path) == rounds.trees(repo, tip, path),
                    "A dev sync must preserve the entire experiment")
            tip = parents[0]
        else:
            tip = parents[1]


def publish(repo, base, commit, *, fork=None, client=None):
    """Explicit opt-in. Only publish the exact reviewed branch and its packaging history."""
    require(re.fullmatch("[a-f0-9]{40}", commit) and revisions.commit(repo, commit) == commit,
            "Confirm the full preview commit")
    plan = rounds.review(repo, base, commit)
    require(plan and plan["kind"] == "experiment", "Expected a single experiment preview")
    identifier = plan["experiment"]
    branch = "experiment/" + identifier
    require(revisions.commit(repo, "refs/heads/" + branch) == commit, "Preview changed. Review again.")
    history = _preview_history(repo, base, commit, plan)
    project = trial_links.PROJECT
    target = project
    client = client or improve_publish.GitHub()
    if fork:
        require(re.fullmatch(improve_publish._LOGIN, fork), "Expected your fork owner")
        target = f"{fork}/hack-af"
        improve_publish._validate_fork(client.api("repos/" + target), target, project)
    require(improve_publish._tip(client, project, "dev") == base, "Fetch dev, update and preview again")
    head = target.split("/")[0] + ":" + branch
    api = f"repos/{project}/pulls"
    query = urlencode(dict(head=head, state="all", per_page=2))
    previous = client.api(f"{api}?{query}")
    require(isinstance(previous, list) and len(previous) <= 1, "Ambiguous proposal history")
    remote = improve_publish._tip(client, target, branch, missing=True)

    def verify(pr, expected):
        require(pr["state"] == "open" and pr["base"]["repo"]["full_name"].lower() == project
                and pr["base"]["ref"] == "dev" and pr["head"]["repo"]["full_name"].lower() == target.lower()
                and pr["head"]["ref"] == branch and pr["head"]["sha"] == expected
                and type(pr["number"]) is int and pr["number"] > 0, "Closed, retargeted or stale proposal")

    if previous:
        verify(previous[0], remote)
    require(remote in history or (remote is None and not previous), "Branch changed. Inspect the remote first.")
    if remote != commit:
        omitted = history_only(repo, base, commit, identifier, published=remote)
        require(not omitted, "Earlier unpublished previews would expose omitted files. Prepare a fresh "
                "experiment without --update: " + ", ".join(omitted))
        client.push(repo, target, branch, commit)
    require(improve_publish._tip(client, target, branch) == commit, "Remote head changed")
    require(improve_publish._tip(client, project, "dev") == base, "Dev moved. Refresh the proposal.")
    path = rounds.experiment_path(identifier)
    if previous:
        pr = client.api(f"{api}/{previous[0]['number']}")
    else:
        pr = client.api(api, dict(
            base="dev", head=head if fork else branch, maintainer_can_modify=False,
            title=f"Round {plan['number']} experiment {identifier}",
            body=f"Method and sources in [{path}](https://github.com/{target}/tree/{branch}/{path})."
                 "\n\nFull public comparison pending. No official predictor change."))
    verify(pr, commit)
    return f"https://github.com/{project}/pull/{pr['number']}"


def main():
    parser = argparse.ArgumentParser(prog="hack-af", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    send = commands.add_parser("submit", help="Prepare an experiment branch for review")
    send.add_argument("--method", help="Short method description (default: reference submission/RULES.md)")
    send.add_argument("--source", action="append", help="Credit an input or reference. Repeat for more.")
    send.add_argument("--update", metavar="ID", help="Revise your local proposal, preserving its original ID")
    send.add_argument("--no-tests", action="store_true", help="Keep new or modified predictor tests local")
    send.add_argument("--from-pr", metavar="NUMBER", help="Credit the original direct predictor PR")
    send.add_argument("--from-commit", metavar="SHA", help="Migrate a fetched, reviewed PR head by full SHA")
    send.add_argument("--separate", action="append", metavar="PATH",
                      help="Acknowledge a migration file left for separate review. Repeat per path.")
    send.add_argument("--confirm", metavar="SHA", help="Push the reviewed preview and open or update its dev PR")
    send.add_argument("--fork", metavar="OWNER", help="Existing direct fork to use with --confirm")
    maintain = commands.add_parser("round", help="Prepare a maintainer PR")
    actions = maintain.add_subparsers(dest="action", required=True)
    opening = actions.add_parser("open", help="Pin the next official baseline and public evaluation")
    promotion = actions.add_parser("promote", help="Install only the submission from an archived experiment")
    promotion.add_argument("experiment", metavar="ID")
    for command in (send, opening, promotion):
        command.add_argument("--base", default=dev_branch.DEFAULT, help="Fetched dev branch (default: origin/dev)")
    args = parser.parse_args()
    try:
        base = revisions.commit(ROOT, dev_branch.ref(args.base, for_pr=True))
        if args.command == "submit":
            if args.confirm:
                require(not (args.method or args.source or args.update or args.no_tests or
                             args.from_pr is not None or args.from_commit is not None or args.separate),
                        "Confirm the preview separately")
                print(publish(ROOT, base, args.confirm, fork=args.fork))
                return
            require(not args.fork, "Select a fork only when publishing")
            branch, commit = submit(ROOT, base, method=args.method, sources=args.source, update=args.update,
                                    include_tests=not args.no_tests, from_pr=args.from_pr,
                                    from_commit=args.from_commit, separate=args.separate)
        elif args.action == "open":
            branch, commit = open_round(ROOT, base)
        else:
            branch, commit = promote(ROOT, base, args.experiment)
        print(f"Local preview only · {branch}\nBase {base}\nCommit {commit}")
        print(_git(ROOT, "diff", "--stat", base, commit).decode())
        print(f"Review: git diff {base} {commit}")
        if len(revisions.parents(ROOT, commit)) > 1:
            print(f"Includes earlier previews. Review history: git log --stat {base}..{commit}")
        if args.command == "submit":
            if args.update and (omitted := history_only(ROOT, base, commit, args.update)):
                print("WARNING: A push includes earlier versions of these omitted files:")
                print("\n".join(omitted))
                print("For private files, start a new preview without --update. Do not push this branch.")
            print(f"Publish after review: bin/hack-af submit --base {args.base} --confirm {commit}")
        else:
            if args.action == "promote":
                path = rounds.experiment_path(args.experiment)
                print("Keep current tests/ and rules/. Review sources and proposed tests separately.")
                print(f"git show {base}:{path}/experiment.json")
                print(f"git ls-tree -r --name-only {base} -- {path}/tests {path}/rules")
            print(f"After review, push {branch} and open a PR into dev.")
    except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError, improve_publish.PublishError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
