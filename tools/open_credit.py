"""Maintainer-reviewed research lineage for exact PR versions and archived candidates."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import re

from tools import attempts, improve_contract, trial_links
from tools.attempts import number, require

ARCHIVE = Path(__file__).resolve().parents[1] / "records/credits/links"
# Reviewers pin each decision independently of the submitter and score receipts.
REVIEWED = {}
RELATIONS = ("uses", "rewrites", "replicates", "challenges", "replaces", "compares")
ROLES = ("idea", "implementation", "integration", "replication", "counterexample")


def _ref(data):
    require(isinstance(data, dict) and set(data) in ({"pr", "head", "base"}, {"experiment"}),
            "Provide a versioned PR or an archived measurement ID")
    if "pr" in data:
        number(data["pr"])
        require(all(improve_contract._oid(data[k]) for k in ("base", "head"))
                and data["base"] != data["head"], "Select full PR base and head commits")
    else:
        require(isinstance(data["experiment"], str) and re.fullmatch("[a-f0-9]{64}", data["experiment"]),
                "Provide an exact experiment ID")


def _identity(repo, client, ref, line):
    """Recheck IDs on both preview and acceptance. Never trust names supplied in a draft."""
    from tools import experiment_archive, improve_review
    _ref(ref)
    if "pr" in ref:
        n, base, candidate = ref["pr"], ref["base"], ref["head"]
        data = client.api(f"repos/{trial_links.PROJECT}/pulls/{n}")
        require(number(data["number"]) == n and data["base"]["ref"] == "dev"
                and data["base"]["repo"]["full_name"].lower() == trial_links.PROJECT
                and data["head"]["sha"] == candidate, "PR head or target changed")
        # A contributor must not attribute earlier dev changes to a later docs-only PR.
        # For a merged PR reconstruct the pre-integration tip from the accepted merge.
        tip = line[-1]
        if data.get("merged"):
            merged = data["merge_commit_sha"]
            require(merged in line and line.index(merged) > 0, "Fetch the integrated dev history")
            tip = line[line.index(merged) - 1]
            parents = improve_review._git(repo, "rev-list", "--parents", "-1", merged).decode().split()[1:]
            require(parents == [tip, candidate], "Verify the original PR merge parents")
        require(base in line and improve_review._git(repo, "merge-base", "--all", tip, candidate)
                .decode().split() == [base], "Fetch the exact PR head and use its unique dev merge base")
        require(improve_review._git(repo, "diff", "--name-only", "--no-ext-diff", "--no-textconv",
                                   base, candidate, "--", "submission/"), "Expected a predictor change")
        digest = sha256(improve_review.patch_bytes(repo, base, candidate)).hexdigest()
        author = data["user"]
    else:
        source = experiment_archive.fetch(repo, ref["experiment"])
        base, candidate = source["base_commit"], source["candidate_commit"]
        digest = source["patch_sha256"]
        author = client.api("users/" + source["author"])
        require(author["login"].casefold() == source["author"].casefold(), "Verify the archive author")
    require(base in line, "Unrecognized development baseline")
    return dict(ref=ref, author_id=number(author["id"]), contributor=author["login"],
                base_commit=base, candidate_commit=candidate, patch_sha256=digest)


def _validate(row, *, resolved):
    require(isinstance(row, dict) and set(row) == {"id", "target", "roles", "reason", "sources"},
            "Supply decision id, target, roles, reason and sources")
    number(row["id"])
    attempts._line(row["reason"])
    roles, sources = row["roles"], row["sources"]
    require(type(roles) is list and 1 <= len(roles) <= len(ROLES)
            and all(r in ROLES for r in roles) and len(set(roles)) == len(roles), "Unknown or repeated role")
    require(type(sources) is list and len(sources) <= 8, "Use at most eight reviewed sources")
    require(sources or not set(roles).intersection({"integration", "replication", "counterexample"}),
            "A derived contribution needs a source")
    items = [row["target"]]
    for src in sources:
        require(isinstance(src, dict) and set(src) == {"source", "kind", "reason"}
                and src["kind"] in RELATIONS, "Describe the actual use of each source")
        attempts._line(src["reason"])
        items.append(src["source"])
    seen = set()
    for item in items:
        if not resolved:
            _ref(item)
            continue
        require(isinstance(item, dict) and set(item) == {"ref", "author_id", "contributor",
                "base_commit", "candidate_commit", "patch_sha256"}, "Unexpected source fields")
        _ref(item["ref"])
        number(item["author_id"])
        require(isinstance(item["contributor"], str)
                and re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9-]{0,38}", item["contributor"])
                and all(improve_contract._oid(item[k]) for k in ("base_commit", "candidate_commit"))
                and item["base_commit"] != item["candidate_commit"]
                and isinstance(item["patch_sha256"], str) and re.fullmatch("[a-f0-9]{64}", item["patch_sha256"]),
                "Invalid source identity")
        if "pr" in item["ref"]:
            require(item["candidate_commit"] == item["ref"]["head"] and item["base_commit"] == item["ref"]["base"],
                    "Mismatched PR revision")
        require(item["candidate_commit"] not in seen, "Duplicate or self-referencing candidate")
        seen.add(item["candidate_commit"])


def prepare(repo, client, decision, line):
    _validate(decision, resolved=False)
    sources = [dict(s, source=_identity(repo, client, s["source"], line)) for s in decision["sources"]]
    row = dict(decision, target=_identity(repo, client, decision["target"], line), sources=sources)
    _validate(row, resolved=True)
    require(len(attempts.encode(row)) <= attempts.LIMIT, "Credit file too large")
    return row


def reviewed(check=False):
    if check:
        require(ARCHIVE.resolve(strict=True) == ARCHIVE and ARCHIVE.is_dir()
                and {p.name for p in ARCHIVE.iterdir()} - {"README.md"}
                == {f"{number(k)}.json" for k in REVIEWED}, "Check open credit files and pins")
    for key, pin in sorted(REVIEWED.items()):
        raw = attempts.read(ARCHIVE, f"{number(key)}.json")
        require(sha256(raw).hexdigest() == pin, "Unreviewed open credit")
        row = attempts.decode(raw)
        _validate(row, resolved=True)
        require(row["id"] == key and attempts.encode(row) == raw, "Inconsistent credit record")
        yield row


def project(works, check=False):
    """Extend the existing graph. A citation is not a leaderboard result or an independent replication."""
    targets = set()

    def node(item):
        key = "C" + item["candidate_commit"]
        pr = item["ref"].get("pr")
        name = f"PR #{pr}" if pr else "Archived experiment"
        work = works.setdefault(key, dict(id=key, task="Open", title=f"{name} · {key[1:13]}",
            contributor=item["contributor"], author_id=item["author_id"], status="reviewed_source",
            base_commit=item["base_commit"], pr=pr, issue=None, comment=None, created_at="",
            candidate_commit=item["candidate_commit"], patch_sha256=item["patch_sha256"],
            sources=[], roles=[], references=[]))
        require(all(work[k] == item[k] for k in ("author_id", "base_commit", "patch_sha256")),
                "Reconcile conflicting credit identities")
        if item["ref"] not in work["sources"]:
            work["sources"].append(item["ref"])
        if pr and not work["pr"]:
            work.update(pr=pr, title=f"{name} · {key[1:13]}")
        return key

    for row in reviewed(check):
        key = node(row["target"])
        require(key not in targets, "Use one credit decision per exact target")
        targets.add(key)
        works[key].update(status="reviewed_contribution",
            roles=[dict(role=role, reason=row["reason"]) for role in row["roles"]],
            references=[dict(attempt_id=node(s["source"]), kind=s["kind"], reason=s["reason"],
                             version=s["source"]["ref"])
                        for s in row["sources"]])
