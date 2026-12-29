"""Build the offline research directory from pinned, reviewed sources only."""
from __future__ import annotations

from collections import defaultdict
from graphlib import TopologicalSorter

from tools import attempts, credit_review, open_credit, pr_credit
from tools.attempts import require


def _link_key(record):
    evidence = record.get("evidence", record)
    return (record["author_id"], record["task"], record["base_commit"],
            evidence.get("candidate_commit"), evidence.get("patch_sha256"))


def _works(rows, reviews, prs):
    """Join a PR to a later report by exact authorship and candidate, never by name."""
    by_number = {p["pr"]: p for p in prs}
    by_version = {_link_key(p): p for p in prs}
    works = {}
    linked = {}
    patches = {}
    for record in rows:
        key = record["attempt_id"]
        annotation = reviews.get(key, {})
        evidence = record["evidence"]
        for role in annotation.get("roles", []):
            if role["role"] == "rule_proposal":
                patches[record["author_id"], evidence["patch_sha256"]] = role["proposal"]
        pr = evidence.get("pr")
        match = by_version.get(_link_key(record))
        if pr in by_number or match:
            require(match and pr in (None, match["pr"]), "PR credit does not match the archived version")
            pr = match["pr"]
            # Repeated runs are distinct reports. One report carries the PR's
            # reviewed attribution, and statistics deduplicate by PR below.
            linked.setdefault(pr, key)
        refs = {r["attempt_id"]: r for r in annotation.get("references", [])}
        works[key] = dict(id=key, task=record["task"], author_id=record["author_id"],
                          contributor=record["contributor"], title=record["hypothesis"],
                          status=record["status"], issue=record["issue"], comment=record["comment"],
                          base_commit=record["base_commit"], created_at=record["created_at"],
                          pr=pr, roles=list(annotation.get("roles", [])), references=[
                              refs.get(parent, dict(attempt_id=parent, kind="context", reason=""))
                              for parent in record["parent_attempts"]])
    for row in prs:
        pr = row["pr"]
        key = linked.get(pr, f"P{pr}")
        work = works.setdefault(key, dict(
            id=key, task=row["task"], author_id=row["author_id"], contributor=row["contributor"],
            title=f"Rule change in PR #{pr}", status="linked_pr", issue=None, comment=None,
            base_commit=row["base_commit"], created_at=row["created_at"], pr=pr, roles=[], references=[]))
        refs = {r["attempt_id"]: r for r in work["references"]}
        for ref in row["references"]:
            existing = refs.get(ref["attempt_id"])
            require(not existing or existing["kind"] in ("context", ref["kind"]),
                    "Reconcile conflicting PR and report citations before archiving")
            if not existing or existing["kind"] == "context":
                refs[ref["attempt_id"]] = ref
        work["references"] = list(refs.values())
        if row["proposal"]:
            patch = row["author_id"], row["patch_sha256"]
            proposal_id = row["proposal"]["proposal"]
            require(patches.setdefault(patch, proposal_id) == proposal_id,
                    "Use the same proposal ID for the same author's patch")
            if not any(r["role"] == "rule_proposal" for r in work["roles"]):
                work["roles"].append(dict(role="rule_proposal", **row["proposal"]))
    return works


def _summarize(works):
    """Annotate visible works and count studies separately for each author."""
    stats = defaultdict(lambda: defaultdict(set))
    names = {}
    downstream = defaultdict(set)
    incoming = defaultdict(set)
    authors = {w["id"]: w["author_id"] for w in works}
    for work in reversed(works):
        key, author, pr = work["id"], work["author_id"], work["pr"]
        names[author] = max(names.get(author, ()), (work["created_at"], work["comment"] or 0,
                                                   work["contributor"]))
        counts = stats[author]
        work["external_citations"] = len(incoming[key])
        work["descendant_prs"] = sorted(downstream[key] - {pr})
        counts["descendant_prs"].update(downstream[key])
        if pr:
            counts["linked_prs"].add(pr)
            downstream[key].add(pr)
        for role in work["roles"]:
            name = role["role"]
            counts[name].add(role["proposal"] if name == "rule_proposal" else key)
        for ref in work["references"]:
            if ref["kind"] == "context":
                continue
            downstream[ref["attempt_id"]].update(downstream[key])
            owner = authors[ref["attempt_id"]]
            # A PR, its report and retries may all cite the same author.
            study = pr or key
            if owner == author:
                stats[owner]["self"].add(study)
            else:
                incoming[ref["attempt_id"]].add(study)
                stats[owner]["external"].add(study)
                stats[owner]["authors"].add(author)
    return [dict(author_id=author, contributor=names[author][-1],
                 rule_proposals=len(s["rule_proposal"]),
                 independent_replications=len(s["independent_replication"]),
                 valuable_negatives=len(s["valuable_negative"]),
                 audit_findings=len(s["audit_finding"]),
                 external_citations=len(s["external"]), citing_authors=len(s["authors"]),
                 self_citations=len(s["self"]), linked_prs=sorted(s["linked_prs"]),
                 descendant_prs=sorted(s["descendant_prs"] - s["linked_prs"]),
                 open_roles={role: len(s[role]) for role in sorted(open_credit.ROLES) if s[role]})
            for author, s in sorted(stats.items())]


def build(commits=None, *, rows=None, check=False):
    """Use the same visibility rules for GitHub exports, Harbor and the task brief."""
    if rows is None:
        rows = attempts.reviewed()
    reviews = credit_review.reviewed(rows, check_files=check)
    works = _works(rows, reviews, pr_credit.reviewed(rows, check_files=check))
    open_credit.project(works, check)
    edges = {key: [r["attempt_id"] for r in w["references"]] for key, w in works.items()}
    visible = {}
    line = set(commits) if commits is not None else None
    for key in TopologicalSorter(edges).static_order():
        work = works[key]
        if line is not None and (work["base_commit"] not in line
                                 or not all(parent in visible for parent in edges[key])):
            require(not check, "A credit record lies outside the selected development history")
            continue
        visible[key] = work
    selected = list(visible.values())
    return dict(format=1, base_commit=commits[-1] if commits else None,
                works=selected, contributors=_summarize(selected))
