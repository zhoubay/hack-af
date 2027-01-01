"""Maintainer-reviewed lineage for exact PR versions, archives and sponsored Quick work."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import re

from tools import attempts, improve_contract, trial_links
from tools.attempts import number, require

ARCHIVE = Path(__file__).resolve().parents[1] / "records/credits/links"
# Reviewers pin each decision independently of the submitter and score receipts.
REVIEWED = {}
ADOPTION = ("uses", "rewrites", "improves")
RELATIONS = (*ADOPTION, "replicates", "challenges", "replaces", "compares")
ROLES = ("idea", "implementation", "integration", "replication", "counterexample")
# Preserve the literal bot login. Stripping the suffix could credit an unrelated user.
INTEGRATION_APP = (375041201, "zhoubay-hack-af-agent[bot]")
PROMOTION_REASON = "Submitted the archived implementation for promotion."


def integration_author(user):
    """Accept human submitters and this repository's dedicated integration App only."""
    if user.get("type") == "User":
        return user.get("id") != INTEGRATION_APP[0] and user.get("login") != INTEGRATION_APP[1]
    return user.get("type") == "Bot" and (user.get("id"), user.get("login")) == INTEGRATION_APP


def _ref(data):
    require(isinstance(data, dict) and set(data) in (
        {"pr", "head", "base"}, {"pr", "head", "base", "merge"}, {"experiment"}, {"quick"}),
        "Provide a versioned PR, archived measurement or Quick request ID")
    if "pr" in data:
        number(data["pr"])
        require(all(improve_contract._oid(data[k]) for k in data if k != "pr")
                and data["base"] != data["head"], "Select full PR base and head commits")
    elif "quick" in data:
        from tools import quick_experiments
        require(quick_experiments.valid_id(data["quick"]), "Expected a Quick request ID")
    else:
        require(isinstance(data["experiment"], str) and re.fullmatch("[a-f0-9]{64}", data["experiment"]),
                "Provide an exact experiment ID")


def _quick(ref, *, client=None, ledger=None, repo=None):
    """Bind the credit to this exact reviewed receipt, including its consent evidence."""
    from tools import quick_experiments
    record = quick_experiments.get(ref["quick"])
    require(record["public_credit"] is True, "Missing permission for public Quick attribution")
    if client is not None or ledger is not None:
        from tools import improve_review
        quick_experiments.recheck_consent(client, record, ledger=ledger)
        # Manual reviews inspect the original code. The post-merge importer
        # verifies the recorded decision bound to this exact patch.
        if client is not None and record["snapshot"] is None:
            patch = improve_review.patch_bytes(repo, record["base_commit"], record["candidate_commit"])
            require(sha256(patch).hexdigest() == record["patch_sha256"], "Verify the original Quick code")
    fields = ("author_id", "contributor", "base_commit", "candidate_commit", "patch_sha256", "created_at")
    return dict(ref=ref, quick_sha256=sha256(attempts.encode(record)).hexdigest(),
                **{k: record[k] for k in fields})


def _verify_change(repo, base, candidate, tip, merged, *, pinned_merge, adoption):
    """Bind credit to the original PR patch and, for archives, the exact accepted tree."""
    from tools import improve_review, rounds

    paths = improve_review._git(repo, "diff", "--name-only", "-z", "--no-renames", "--no-ext-diff",
                                "--no-textconv", base, candidate, "--", "submission/", rounds.EXPERIMENTS)
    require(paths, "Expected a predictor change")
    root = rounds.EXPERIMENTS.encode()
    if any(p == root or p.startswith(root + b"/") for p in paths.split(b"\0")):
        require(not adoption, "Quick adoption requires an integrated official predictor change")
        plan = rounds.experiment_plan(repo, base, candidate)
        require(plan and plan["submission"] != plan["frozen"]["submission"], "Expected a predictor change")
        if merged:
            path = rounds.experiment_path(plan["experiment"])
            require(rounds.experiment_plan(repo, tip, merged) == plan
                    and rounds.trees(repo, merged, path) == rounds.trees(repo, candidate, path),
                    "Verify the exact experiment accepted at integration")
        return
    if pinned_merge:
        require(improve_review._git(repo, "diff", "--name-only", "--no-ext-diff", "--no-textconv",
                                    tip, merged, "--", "submission/"),
                "No predictor change survived integration")


def _identity(repo, client, ref, line, *, ledger=None, submitted=None):
    """Recheck IDs on both preview and acceptance. Never trust names supplied in a draft."""
    from tools import experiment_archive, improve_review
    _ref(ref)
    if "quick" in ref:
        source = _quick(ref, client=client, ledger=ledger, repo=repo)
        require(source["base_commit"] in line, "Unrecognized Quick baseline")
        return source
    if "pr" in ref:
        n, base, candidate = ref["pr"], ref["base"], ref["head"]
        data = client.api(f"repos/{trial_links.PROJECT}/pulls/{n}")
        require(number(data["number"]) == n and data["base"]["ref"] == "dev"
                and data["base"]["repo"]["full_name"].lower() == trial_links.PROJECT
                and data["head"]["sha"] == candidate, "PR head or target changed")
        # A contributor must not attribute earlier dev changes to a later docs-only PR.
        # For a merged PR reconstruct the pre-integration tip from the accepted merge.
        tip, merged = line[-1], None
        if data.get("merged"):
            merged = data["merge_commit_sha"]
            require(merged in line and line.index(merged) > 0, "Fetch the integrated dev history")
            tip = line[line.index(merged) - 1]
            parents = improve_review._git(repo, "rev-list", "--parents", "-1", merged).decode().split()[1:]
            require(parents == [tip, candidate], "Verify the original PR merge parents")
        if "merge" in ref:
            require(data.get("merged") is True and data["merge_commit_sha"] == ref["merge"],
                    "Review the final integrated PR revision")
            require(not submitted or submitted < data["merged_at"], "Quick work must precede the downstream merge")
        require(base in line and improve_review._git(repo, "merge-base", "--all", tip, candidate)
                .decode().split() == [base], "Fetch the exact PR head and use its unique dev merge base")
        _verify_change(repo, base, candidate, tip, merged, pinned_merge="merge" in ref, adoption=bool(submitted))
        digest = sha256(improve_review.patch_bytes(repo, base, candidate)).hexdigest()
        author = data["user"]
        if author.get("type") or author["id"] == INTEGRATION_APP[0]:
            require(integration_author(author), "Unrecognized PR author")
    else:
        source = experiment_archive.fetch(repo, ref["experiment"])
        base, candidate = source["base_commit"], source["candidate_commit"]
        digest = source["patch_sha256"]
        author = client.api("users/" + source["author"])
        require(author["login"].casefold() == source["author"].casefold(), "Verify the archive author")
    require(base in line, "Unrecognized development baseline")
    return dict(ref=ref, author_id=number(author["id"]), contributor=author["login"],
                base_commit=base, candidate_commit=candidate, patch_sha256=digest)


def _check_review(row):
    """Retain manual or automated decision IDs and the exact reviewed integration."""
    from tools import attribution_auto
    review = row["review"]
    require(isinstance(review, dict) and set(review) == {"owner_id", "base", "tree", "comments"}
            and number(review["owner_id"])
            and all(improve_contract._oid(review[k]) for k in ("base", "tree")),
            "Invalid PR review provenance")
    comments = review["comments"]
    sources = _adopted(row["sources"])
    require(sources and sources == row["sources"] and isinstance(comments, dict)
            and set(comments) == {s["source"]["ref"]["quick"] for s in sources},
            "Expected a decision for each adopted Quick source")
    ids = set()
    for source in sources:
        item = comments[source["source"]["ref"]["quick"]]
        require(isinstance(item, dict) and set(item) in ({"id", "binding"}, {"id", "binding", "method"})
                and isinstance(item["binding"], str) and re.fullmatch("[a-f0-9]{64}", item["binding"]),
                "Invalid decision binding")
        if "method" in item:
            require(item["method"] in attribution_auto.METHODS and source["kind"] == "uses",
                    "Unrecognized automatic review")
        else:
            require(review["owner_id"] != row["target"]["author_id"], "No manual self-approval")
        ids.add(number(item["id"]))
    require(len(ids) == len(sources) and max(ids) == row["id"], "Invalid decision IDs")


def _validate(row, *, resolved):
    fields = {"id", "target", "roles", "reason", "sources"}
    if resolved and isinstance(row, dict) and "experiment_merge" in row:
        fields.add("experiment_merge")
    require(isinstance(row, dict) and (set(row) == fields or resolved and set(row) == fields | {"review"}),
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
        require(isinstance(item, dict) and "ref" in item, "Unexpected source fields")
        _ref(item["ref"])
        if "quick" in item["ref"]:
            require(item == _quick(item["ref"]), "Quick evidence changed. Review attribution again.")
        else:
            require(set(item) == {"ref", "author_id", "contributor", "base_commit",
                    "candidate_commit", "patch_sha256"}, "Unexpected source fields")
        number(item["author_id"])
        if item["author_id"] == INTEGRATION_APP[0]:
            require("pr" in item["ref"] and item["contributor"] == INTEGRATION_APP[1],
                    "Invalid integration App identity")
        else:
            require(isinstance(item["contributor"], str)
                    and re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9-]{0,38}", item["contributor"]),
                    "Invalid contributor login")
        require(all(improve_contract._oid(item[k]) for k in ("base_commit", "candidate_commit"))
                and item["base_commit"] != item["candidate_commit"]
                and isinstance(item["patch_sha256"], str) and re.fullmatch("[a-f0-9]{64}", item["patch_sha256"]),
                "Invalid source identity")
        if "pr" in item["ref"]:
            require(item["candidate_commit"] == item["ref"]["head"] and item["base_commit"] == item["ref"]["base"],
                    "Mismatched PR revision")
        require(item["candidate_commit"] not in seen, "Duplicate or self-referencing candidate")
        seen.add(item["candidate_commit"])
    target, *refs = [item["ref"] for item in items] if resolved else items
    require("quick" not in target, "Quick requests are sources only")
    adopted = any("quick" in ref and s["kind"] in ADOPTION for ref, s in zip(refs, sources))
    if "experiment_merge" in row:
        require(adopted and "merge" in target and improve_contract._oid(row["experiment_merge"])
                and row["experiment_merge"] != target["merge"]
                and "integration" in roles and "implementation" not in roles,
                "Bind promotion credit to the original experiment and the integrating PR")
    elif adopted:
        require("merge" in target and "implementation" in roles,
                "Confirm adoption on the final PR merge and describe its implementation")
    if "review" in row:
        _check_review(row)


def _distinct(sources):
    """A Quick submission may also have a PR and a separate archive for the same commit."""
    unique = {}
    for link in sorted(sources, key=lambda s: "quick" not in s["source"]["ref"]):
        item = link["source"]
        key = item["candidate_commit"]
        if key in unique:
            prior = unique[key]
            other = prior["source"]
            require("quick" in other["ref"], "Duplicate candidate")
            require(prior["kind"] == link["kind"] and all(item[k] == other[k] for k in
                    ("author_id", "base_commit", "patch_sha256")), "Reconcile conflicting credit for one candidate")
            continue
        unique[key] = link
    return list(unique.values())


def implementation_commit(repo, merge):
    """A promotion copies code that was already fixed when its archive landed."""
    from tools import lineage, revisions
    return lineage.promotion_archive(repo, merge, revisions.parents(repo, merge)) or merge


def resolve_adoption(repo, row, line):
    """Keep consent and review bound to the PR while identifying a copied implementation."""
    merge = row["target"]["ref"].get("merge")
    if merge and (adopted := _adopted(row["sources"])):
        source = implementation_commit(repo, merge)
        prior = line[:line.index(source)]
        require(all(s["source"]["base_commit"] in prior for s in adopted),
                "Quick work must precede the archived implementation" if source != merge
                else "Quick work must precede the downstream merge")
        if source != merge:
            roles = ["integration" if r == "implementation" else r for r in row["roles"]]
            row = dict(row, experiment_merge=source, roles=list(dict.fromkeys(roles)))
    _validate(row, resolved=True)
    return row


def prepare(repo, client, decision, line):
    _validate(decision, resolved=False)
    ledger = None
    if any("quick" in s["source"] for s in decision["sources"]):
        from tools import cloud_queue, cloud_quota
        ledger = list(cloud_quota.comments(client, cloud_queue.PATH))
    sources = [dict(s, source=_identity(repo, client, s["source"], line, ledger=ledger))
               for s in decision["sources"]]
    submitted = max((s["source"]["created_at"] for s in _adopted(sources)), default=None)
    target = _identity(repo, client, decision["target"], line, submitted=submitted)
    row = resolve_adoption(repo, dict(decision, target=target, sources=_distinct(sources)), line)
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


def _adopted(sources):
    return [s for s in sources if s["kind"] in ADOPTION and "quick" in s["source"]["ref"]]


def attributions(history):
    """Join only reviewed adoptions to their existing paired Full registrations."""
    versions = {v["commit"]: v for v in history["versions"]}
    order = {oid: index for index, oid in enumerate(versions)}
    promotions = {p["commit"]: p for p in history.get("promotions", [])}
    result = {}
    for row in reviewed():
        target = row["target"]
        ref = target["ref"]
        merge = ref.get("merge")
        if merge not in promotions or merge not in versions:
            continue
        promotion = promotions[merge]
        if (promotion["prs"] != [ref["pr"]] or ref["base"] not in versions
                or "review" in row and row["review"]["base"] != promotion["base_commit"]
                or versions[merge]["parents"] != [promotion["base_commit"], ref["head"]]):
            continue
        source = versions[merge].get("experiment_merge")
        adopted = _adopted(row["sources"])
        if not adopted:
            continue
        require(row.get("experiment_merge") == source, "Verify the reviewed implementation source")
        cutoff = order.get(source or merge, -1)
        methods = [dict(quick=s["source"]["ref"]["quick"], contributor=s["source"]["contributor"],
                        reason=s["reason"]) for s in adopted
                   if order.get(s["source"]["base_commit"], order[merge]) < cutoff]
        if methods:
            require(merge not in result, "Use one attribution decision per merge")
            if source:
                result[merge] = dict(methods=methods, implementation=dict(
                    contributor=None, experiment_merge=source, reason=row["reason"]),
                    integration=dict(contributor=target["contributor"], reason=PROMOTION_REASON))
            else:
                result[merge] = dict(methods=methods, implementation=dict(
                    contributor=target["contributor"], reason=row["reason"]))
    return result


def project(works, check=False, commits=None):
    """Extend the existing graph. A citation is not a leaderboard result or an independent replication."""
    targets = set()
    ideas = {}
    if check:
        from tools import quick_experiments
        for record in quick_experiments.reviewed(check=True):
            require(commits is None or record["base_commit"] in commits, "Unknown Quick baseline")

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
        if quick := item["ref"].get("quick"):
            work["created_at"] = item["created_at"]
            if not work["pr"]:
                work.update(title=f"Quick {quick} · {key[1:13]}")
        if pr and not work["pr"]:
            work.update(pr=pr, title=f"{name} · {key[1:13]}")
        return key

    for row in reviewed(check):
        merge = row["target"]["ref"].get("merge")
        if merge and commits is not None and merge not in commits:
            require(not check, "Credit merge lies outside the selected development history")
            continue
        key = node(row["target"])
        require(key not in targets, "Use one credit decision per exact target")
        targets.add(key)
        reasons = {role: row["reason"] for role in row["roles"]}
        if source := row.get("experiment_merge"):
            works[key]["experiment_merge"] = source
            reasons["integration"] = PROMOTION_REASON
        works[key].update(status="reviewed_contribution",
            roles=[dict(role=role, reason=reason) for role, reason in reasons.items()],
            references=[dict(attempt_id=node(s["source"]), kind=s["kind"], reason=s["reason"],
                             version=s["source"]["ref"])
                        for s in row["sources"]])
        for src in _adopted(row["sources"]):
            ideas.setdefault("C" + src["source"]["candidate_commit"], src["reason"])
    for key, reason in ideas.items():
        if not any(role["role"] == "idea" for role in works[key]["roles"]):
            works[key]["roles"].append(dict(role="idea", reason=reason))
