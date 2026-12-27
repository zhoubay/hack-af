"""Named prefixes of the fixed public ID order and their disjoint increments."""
from __future__ import annotations

from statistics import fmean


SIZES = {"quick": 12, "extended": 100, "full": 1000}


def name_for_count(n):
    return next((name for name, count in SIZES.items() if n == count), "custom")


def _summary(rows, start, stop):
    sample = rows[start:stop]
    base = fmean(row["base_score"] for row in sample)
    candidate = fmean(row["candidate_score"] for row in sample)
    return {
        "first": start + 1, "last": stop, "total_cases": len(sample),
        "base": base, "candidate": candidate, "delta": candidate - base,
        "base_valid": sum(row["base_status"] == "ok" for row in sample),
        "candidate_valid": sum(row["candidate_status"] == "ok" for row in sample),
        "wins": sum(row["delta"] > 0 for row in sample),
        "ties": sum(row["delta"] == 0 for row in sample),
        "losses": sum(row["delta"] < 0 for row in sample),
    }


def breakdown(rows):
    """Compute all views from the same pairs. Row bounds are one-based and inclusive."""
    n = len(rows)
    if not 1 <= n <= SIZES["full"] or any(
            rows[i]["id"] <= rows[i - 1]["id"] for i in range(1, n)):
        raise ValueError("Expected unique public cases in increasing ID order")
    stops = [size for size in SIZES.values() if size < n] + [n]
    cumulative = [_summary(rows, 0, stop) for stop in stops]
    increments = [_summary(rows, start, stop) for start, stop in zip([0] + stops[:-1], stops)]
    deltas = [entry["delta"] for entry in increments]
    return {"cumulative": cumulative, "increments": increments,
            "mixed_direction": min(deltas) < -1e-12 and max(deltas) > 1e-12}


def markdown(groups):
    """Render only metrics. Never include untrusted case names or diagnostics."""
    if len(groups["increments"]) == 1:
        return ""
    lines = [
        "## Where the change comes from", "",
        "Prefixes overlap. Added rows isolate the cases beyond the previous prefix.",
        "Valid counts and scores include all cases in each row. Failed predictions score zero.",
        "",
        "| View | ID ranks | Base | Candidate | Change | Valid (base / candidate) | Wins / ties / losses |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for label, entries in (("Prefix", groups["cumulative"]), ("Added", groups["increments"][1:])):
        for row in entries:
            lines.append(
                f"| {label} | {row['first']}–{row['last']} | {row['base']:.6f} | "
                f"{row['candidate']:.6f} | {row['delta']:+.6f} | "
                f"{row['base_valid']} / {row['candidate_valid']} | "
                f"{row['wins']} / {row['ties']} / {row['losses']} |")
    if groups["mixed_direction"]:
        lines += ["", "**Mixed results.** Some groups gained and others lost. "
                  "Check the added cases before drawing conclusions from a smaller panel."]
    return "\n".join(lines) + "\n"
