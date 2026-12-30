"""Replayable automatic decisions. Only the live gate may request a paid review."""
from __future__ import annotations

import re

from tools import attribution_budget as budget, attribution_model as model, attribution_signals as signals
from tools import attempts, cloud_client, cloud_quota, quick_experiments
from tools.attempts import number, require

MARKER = "<!-- hack-af-auto:v1 "
APPEAL = "/hack-af appeal"
NOTE = "Integrated the cited Quick implementation in the reviewed predictor revision."
METHODS = ("rules", model.FLASH, model.PRO)
ISSUES = f"https://api.github.com/repos/{cloud_client.PROJECT}/issues/"


def receipt(qid, binding, method, kind, reason):
    """Canonical, append-only standalone proof, distinct from the editable summary."""
    require(quick_experiments.valid_id(qid) and re.fullmatch("[a-f0-9]{64}", binding)
            and method in METHODS and kind in ("uses", "unrelated"), "Invalid automatic decision")
    attempts._line(reason)
    return (f"{MARKER}{qid} {binding} -->\n"
            f"**Automatic attribution · {qid} · {method} · {kind}**\n\n{reason}\n\n"
            f"To dispute this decision, post `{APPEAL} {qid} {binding}` on this PR.")


def appeal(comments, pr, qid, binding):
    command = f"{APPEAL} {qid} {binding}"
    return max((number(c["id"]) for c in comments if c.get("issue_url") == ISSUES + str(pr["number"])
                and (c.get("user") or {}).get("type") == "User"
                and (c.get("body") or "").strip().split("\n")[0].strip() == command), default=0)


def replay(comments, pr, qid, binding, evidence, cited):
    """Recompute the rule or local evidence floor before trusting a bot receipt."""
    prefix = f"{MARKER}{qid} {binding} "
    rows = [c for c in comments if cloud_quota.actions_bot(c.get("user") or {})
            and (c.get("body") or "").startswith(prefix)]
    if not rows:
        return None
    require(len(rows) == 1, "Conflicting automatic reviews")
    row, = rows
    body = row["body"].replace("\r\n", "\n")
    require(row.get("issue_url") == ISSUES + str(pr["number"]) and row.get("created_at")
            and row["created_at"] == row.get("updated_at"), "Edited or misplaced automatic review")
    _, title, _, reason, *_ = body.split("\n")
    method, kind = title.removesuffix("**").split(" · ")[-2:]
    require(body == receipt(qid, binding, method, kind, reason), "Invalid review format")
    rule = signals.rule(evidence, cited)
    if method == "rules":
        require(rule == (kind, reason), "Rule no longer applies")
    else:
        require(rule is None and model.validate(kind, reason, evidence, cited), "Unverified model decision")
    return dict(method=method, kind=kind, reason=reason, comment=number(row["id"]), binding=binding,
                implementation=NOTE if kind == "uses" else None)


def decide(binding, evidence, cited, key, retry):
    rule = signals.rule(evidence, cited)
    if rule:
        return ("rules", *rule)
    # Do not pay for an outcome that cannot meet the local evidence minimum.
    if not model.eligible(evidence, cited):
        return None
    for name in (model.FLASH, model.PRO):
        kind, reason = budget.review(binding, name, evidence, cited, key, retry=retry)
        if kind != "uncertain":
            return name, kind, reason
    return None
