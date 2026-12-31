"""Summarize Quick overlaps from Git objects without exporting code or contributor data."""
from __future__ import annotations

from collections import Counter
import re

from tools import attribution_review, quick_experiments

# Replacing this dispatch happens in many unrelated whole-chain selectors. Keep
# the exception narrow: a removed constraint, literal or alternative call can
# itself be the method (e.g. removing the old secondary structure length cap).
_DISPATCH = re.compile(rb"coords\s*=\s*build\(\s*sequence\s*,\s*labels\s*,\s*rng\s*\)")
_PREDICTOR = "submission/predict.py"


def _strong(e):
    # Count shared lines and functions against the source's combined index.
    # A full index might be truncated. A sync can change a few fingerprints.
    shared = e["added"] + e["removed"] + e["functions"]
    return (e["source_fingerprints"] < quick_experiments.MAX_FINGERPRINTS
            and e["added"] >= 6 and e["unique_added"] >= 4 and e["functions"] > 0
            and 10 * shared >= 9 * e["source_fingerprints"])


def collect(repo, base, merge, records, cited=()):
    """Return aggregate signals for every reviewed source, including zero hits.

    The caller sets exact only after checking the commit or whole-patch digest.
    No fingerprint list, path, function name or untrusted text goes in the evidence.
    """
    before, edits, functions = attribution_review._changes(repo, base, merge)
    sources = {row["id"]: set(row["fingerprints"]) for row in records}
    additions = {key for key, (_, kind, _) in edits.items() if kind == "added"}
    counts = Counter(k for source in sources.values() for k in source & additions)
    lines = before[_PREDICTOR].splitlines()
    evidence, explained = {}, set()
    for qid, source in sources.items():
        added = source & additions
        removed = (source & edits.keys()) - added
        names = source & functions.keys()
        simple = False
        if not added and len(removed) == 1 and len(names) == 1:
            path, _, n = edits[next(iter(removed))]
            simple = (path == _PREDICTOR and functions[next(iter(names))] == (path, "predict")
                      and bool(_DISPATCH.fullmatch(lines[n - 1].strip())))
        e = dict(added=len(added), removed=len(removed), functions=len(names),
                 source_fingerprints=len(source), candidate_edits=len(edits),
                 unique_added=sum(counts[k] == 1 for k in added),
                 simple_call=simple, alternative=False, exact=False)
        evidence[qid] = e
        if (qid in cited and _strong(e) and len(added) + len(removed) == len(edits)
                and len(names) == len(functions)):
            explained.add(qid)
    for qid, e in evidence.items():
        e["alternative"] = bool(explained - {qid})
    return evidence


def rule(evidence, cited):
    """Return only well-supported outcomes. Defer ambiguous and conflicting evidence."""
    e = evidence
    if e["exact"]:
        return ("uses", "The cited candidate commit or complete patch matches.") if cited else None
    if cited and _strong(e):
        return ("uses", f"The cited source shares {e['added']} added lines, including "
                f"{e['unique_added']} unique to that source, and at least 90% of its fingerprints.")
    if (not cited and e["simple_call"] and e["alternative"]
            and 8 <= e["source_fingerprints"] < quick_experiments.MAX_FINGERPRINTS):
        return ("unrelated", "Only the baseline build call removal overlaps. A different cited "
                "source accounts for all indexed changes.")
    return None
