"""Propose adoption credits from a trusted GitHub App snapshot, without network or score writes."""
from __future__ import annotations

import argparse
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools import (attempts, attribution_auto as auto, attribution_gate as gate, attribution_review,
                   attribution_signals, cloud_quota, experiment_archive, lineage, open_credit,
                   paired, quick_experiments)
from tools.attempts import number, require
from tools.improve_contract import _oid
from tools.improve_review import _git
from tools.trial_links import PROJECT


class Snapshot:
    """The broker supplies unmodified API objects, including all pages of both threads."""
    def __init__(self, prs, ledger):
        self.prs = {number(pr["number"]): pr for pr in prs}
        self.responses = {f"repos/{PROJECT}/pulls/{n}": pr for n, pr in self.prs.items()}
        self.responses.update({f"repos/{PROJECT}/issues/comments/{number(c['id'])}": c for c in ledger})
        require(len(self.prs) == len(prs) and len(self.responses) == len(prs) + len(ledger),
                "Duplicate PR or comment in broker input")

    def api(self, path):
        return self.responses[path]


def _prepare(repo, client, line, pr, comments, records, ledger):
    """Replay the gate against the actual integration. GitHub's current base can have advanced."""
    n, merge, head = pr["number"], pr["merge_commit_sha"], pr["head"]["sha"]
    owner = pr["base"]["repo"]["owner"]
    require(pr["merged"] is True and pr["state"] == "closed" and open_credit.integration_author(pr["user"])
            and owner["login"].lower() == PROJECT.split("/")[0] and owner["type"] == "User"
            and merge in line and line.index(merge) > 0 and _oid(head), "Expected an integrated PR")
    base = line[line.index(merge) - 1]
    tree = _git(repo, "rev-parse", merge + "^{tree}").decode().strip()
    reviewed_pr = dict(pr, base=dict(pr["base"], sha=base), attribution_tree=tree,
                       attribution_patch=gate.integration_patch(repo, base, merge))
    datetime.strptime(pr["merged_at"], "%Y-%m-%dT%H:%M:%SZ")
    require(type(comments) is list and len(comments) == pr["comments"]
            and len({number(c["id"]) for c in comments}) == len(comments), "Incomplete PR discussion")
    later = [c for c in comments if c["created_at"] >= pr["merged_at"]]
    if any((c.get("user") or {}).get("id") == owner["id"]
           and (c.get("body") or "").startswith(gate.COMMAND + " ") for c in later):
        return None, "post-merge-review"
    earlier = [c for c in comments if c["created_at"] < pr["merged_at"]]
    # Future experiments, even identical rewrites on a later dev, cannot
    # retroactively create unresolved matches for the reviewed version.
    prior = line[:line.index(open_credit.implementation_commit(repo, merge))]
    records = [r for r in records if r["created_at"] < pr["merged_at"] and r["base_commit"] in prior]
    records = gate.identify_own(client, reviewed_pr, records)
    matches = attribution_review.matches(repo, base, merge, records)
    # Replay only pre-merge evidence. A missing decision must never trigger a new paid review.
    if any(cloud_quota.actions_bot(c.get("user") or {}) and (c.get("body") or "").startswith(auto.MARKER)
           for c in earlier):
        reviewed_pr["attribution_signals"] = attribution_signals.collect(
            repo, base, merge, records, cited=gate._declarations(pr.get("body"))[1])
    result = gate.evaluate(reviewed_pr, earlier, records, matches, number(owner["id"]))
    if not result["ready"]:
        return None, "missing-or-stale-review"
    if any(auto.appeal(later, reviewed_pr, qid, binding) for qid, binding in result["bindings"].items()):
        return None, "post-merge-review"
    adopted = {qid: d for qid, d in result["decisions"].items() if d["kind"] in open_credit.ADOPTION}
    if not adopted:
        return None, "no-adoption"
    if result["awaiting_consent"]:
        return None, "awaiting-consent"

    # A grant can arrive after the merge. Verify the current account, comment,
    # official receipt and permission, while retaining the reviewed source digest.
    sources = []
    for qid, decision in sorted(adopted.items()):
        source = open_credit._quick({"quick": qid}, ledger=ledger)
        require(source["base_commit"] in prior and source["created_at"] < pr["merged_at"],
                "Quick source must precede integration")
        sources.append(dict(source=source, kind=decision["kind"], reason=decision["reason"]))
    sources = open_credit._distinct(sources)
    notes = {d["implementation"] for d in adopted.values()}
    require(len(notes) == 1, "Conflicting implementation notes")
    proof = {}
    for link in sources:
        qid = link["source"]["ref"]["quick"]
        proof[qid] = dict(id=number(adopted[qid]["comment"]), binding=result["bindings"][qid])
        if "method" in adopted[qid]:
            proof[qid]["method"] = adopted[qid]["method"]
    fork, = _git(repo, "merge-base", "--all", base, head).decode().split()
    ref = dict(pr=n, base=fork, head=head, merge=merge)
    submitted = max(s["source"]["created_at"] for s in sources)
    target = open_credit._identity(repo, client, ref, line, submitted=submitted)
    review = dict(owner_id=owner["id"], base=base, tree=tree, comments=proof)
    row = dict(id=max(c["id"] for c in proof.values()), target=target, roles=["implementation"],
               reason=notes.pop(), sources=sources, review=review)
    row = open_credit.resolve_adoption(repo, row, line)
    require(len(attempts.encode(row)) <= attempts.LIMIT, "Credit file too large")
    return row, None


def stage(repo, data, *, write=False, pin=False):
    require(_oid(data["dev"]) and (write or not pin), "Supply full dev SHA and use --write with --pin")
    line = lineage.first_parent(repo, None, data["dev"])
    client = Snapshot(data["prs"], data["ledger"])
    existing = [r["target"] for r in open_credit.reviewed()]
    heads = {item["candidate_commit"] for item in existing}
    merges = {item["ref"]["merge"] for item in existing if "merge" in item["ref"]}
    records = [dict(r, snapshot=None, cases=None) for r in quick_experiments.reviewed()]
    archive = open_credit.ARCHIVE
    require(archive.resolve(strict=True) == archive and archive.is_dir(), "Unexpected credit archive")
    pins, skipped, imported, pending = {}, {}, {}, {}
    for n, pr in sorted(client.prs.items()):
        key = str(n)
        try:
            if pr["head"]["sha"] in heads or pr["merge_commit_sha"] in merges:
                skipped[key] = "already-reviewed"
                continue
            row, reason = _prepare(repo, client, line, pr, data["comments"][key], records, data["ledger"])
            if row is None:
                skipped[key] = reason
                continue
            cid, raw = row["id"], attempts.encode(row)
            path = archive / f"{cid}.json"
            require(cid not in open_credit.REVIEWED and cid not in pins, "Conflicting decision ID")
            if os.path.lexists(path):
                require(attempts.read(archive, path.name) == raw, "Conflicting credit file")
            else:
                pending[path] = raw
            pins[cid] = sha256(raw).hexdigest()
            imported[key] = cid
            heads.add(pr["head"]["sha"])
            merges.add(pr["merge_commit_sha"])
        except (KeyError, ValueError, TypeError, AttributeError, OSError, subprocess.SubprocessError):
            skipped[key] = "cannot-verify"
    if write:
        for path, raw in pending.items():
            with path.open("xb") as stream:
                stream.write(raw)
        if pin and pins:
            from tools.quick_batch import write_pins
            write_pins(Path(open_credit.__file__), open_credit.REVIEWED, pins)
    return dict(pins=pins, imported=imported, skipped=skipped)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--input", required=True, type=Path, help="Trusted broker JSON snapshot")
    parser.add_argument("--repo", type=Path, default=ROOT, help="Local Git object database")
    parser.add_argument("--write", action="store_true", help="Create new proposed credit records")
    parser.add_argument("--pin", action="store_true", help="Also add pins to the proposed registration PR")
    args = parser.parse_args()
    try:
        payload = paired._json(experiment_archive._read(args.input, 256 << 20).decode("utf-8-sig"))
        print(json.dumps(stage(args.repo, payload, write=args.write, pin=args.pin), sort_keys=True))
    except (KeyError, ValueError, TypeError, AttributeError, OSError, subprocess.SubprocessError):
        parser.error("Check the trusted broker snapshot, Git history and reviewed records.")
