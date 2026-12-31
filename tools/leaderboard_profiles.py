"""Resolve public GitHub profiles for measured revisions, without publishing Git identities."""
import json
from pathlib import Path
import re
import sys

from tools import improve_publish, lineage, revisions, trial_links


ROOT = Path(__file__).resolve().parents[1]
PROFILES = ROOT / "records/leaderboard-profiles.json"


def _sources(oid, archives=None):
    """For merges, credit the introduced work without adding the person who clicked Merge."""
    if not re.fullmatch("[0-9a-f]{40}", oid):
        raise ValueError("Expected a full commit ID")
    parents = revisions.parents(ROOT, oid)
    if source := lineage.promotion_archive(ROOT, oid, parents):
        if archives is not None:
            archives[oid] = source
        oid = source
        parents = revisions.parents(ROOT, oid)
    if len(parents) < 2:
        return [oid]
    return revisions._git(ROOT, "rev-list", "--no-merges", "--reverse",
                          oid, "^" + parents[0]).decode("ascii").splitlines()


def _accounts(client, commits):
    """Batch exact commit IDs. Request only public account fields, including co-authors."""
    owner, repo = trial_links.PROJECT.split("/")
    accounts = {}
    for start in range(0, len(commits), 25):
        batch = commits[start:start + 25]
        fields = " ".join(
            f'c{i}: object(oid: "{oid}") {{ ... on Commit {{ oid authors(first: 100) '
            '{ nodes { user { login name } } } } }' for i, oid in enumerate(batch))
        query = f'{{ repository(owner: "{owner}", name: "{repo}") {{ {fields} }} }}'
        try:
            result = client.api("graphql", {"query": query})
        except improve_publish.PublishError:
            print("Warning: GitHub profile lookup stopped. Keeping available credits.", file=sys.stderr)
            break
        repository = (result.get("data") or {}).get("repository") or {}
        if result.get("errors") or not repository:
            print("Warning: some GitHub contributor profiles are unavailable.", file=sys.stderr)
        for i, oid in enumerate(batch):
            commit = repository.get(f"c{i}")
            if commit and commit.get("oid") == oid:
                nodes = (commit.get("authors") or {}).get("nodes") or []
                accounts[oid] = [node["user"] for node in nodes
                                 if node and (node.get("user") or {}).get("login")]
    return accounts


def _archive_author(client, source):
    """Automatic archive commits have a synthetic Git author. Check the integrated PR itself."""
    try:
        pulls = client.api(f"repos/{trial_links.PROJECT}/commits/{source}/pulls?per_page=100")
    except improve_publish.PublishError:
        print("Warning: archive PR author unavailable. Keeping Git profiles.", file=sys.stderr)
        return []
    matches = [p for p in pulls if p.get("merged_at") and p.get("merge_commit_sha") == source
               and p["base"]["ref"] == "dev" and p["base"]["repo"]["full_name"].lower() == trial_links.PROJECT]
    if len(matches) == 1:
        user = matches[0].get("user") or {}
        if user.get("type") == "User" and re.fullmatch(improve_publish._LOGIN, user.get("login") or ""):
            return [{"login": user["login"]}]
    return []


def load(board, *, github=False):
    """A reviewed override applies to one revision only. Offline builds never need a token."""
    profiles = json.loads(PROFILES.read_text(encoding="utf-8"))
    if not github:
        return profiles
    measured = {row["commit"] for tier in board["tiers"] for panel in tier["panels"]
                for row in panel["rows"]}
    archives = {}
    sources = {oid: _sources(oid, archives) for oid in sorted(measured - profiles.keys())}
    if not sources:
        return profiles
    commits = sorted({commit for group in sources.values() for commit in group})
    try:
        client = improve_publish.GitHub()
    except improve_publish.PublishError:
        print("Warning: no GitHub token. Using reviewed credits.", file=sys.stderr)
        return profiles
    authors = _accounts(client, commits)
    for oid, group in sources.items():
        profiles[oid] = [user for commit in group for user in authors.get(commit, [])]
        if oid in archives:
            profiles[oid].extend(dict(user, experiment_merge=archives[oid])
                                 for user in _archive_author(client, archives[oid]))
    return profiles
