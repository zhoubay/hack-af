"""Attach both sides of a successful Full comparison to an integrated predictor merge."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import compare, evidence, lineage, paired, revisions, tiers


LEDGER = Path("records/promotions")
FULL = tiers.SIZES["full"]


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def summarize(note, row, parent, candidate, settings):
    """The candidate is already classified by history. Audit its paired base independently."""
    _require(isinstance(note, dict) and set(note) == {"format", "pr", "run", "attempt", "base"}
             and type(note["format"]) is int and note["format"] == 1
             and all(type(note[k]) is int and 0 < note[k] < 10**19 for k in ("pr", "run", "attempt")),
             "Invalid promotion provenance")
    _require(len(row["parents"]) == 2 and parent and row["parents"][0] == parent["commit"]
             and note["pr"] in row["prs"] and row["submission_sha256"] != parent["submission_sha256"],
             "Expected a predictor merge with matching PR attribution")
    base = note["base"]
    evidence.validate(base, parent["commit"], parent["parents"], {k: parent[k] for k in evidence.DIGESTS})
    _require(base["side"] == "base" and len(base["cases"]) == FULL
             and candidate["side"] == "candidate" and candidate["total_cases"] == FULL
             and candidate["base_commit"] == parent["commit"]
             and candidate["comparison_sha256"] == base["comparison_sha256"]
             and settings == base["settings"],
             "Expected both sides of the same Full comparison")
    _require(base["valid_rate"] == candidate["valid_rate"] == 1 and candidate["score"] > base["score"],
             "Promotion requires a strict gain and all predictions valid")
    return {"commit": row["commit"], "prs": [note["pr"]], "panel": candidate["panel"],
            "score": candidate["score"], "base_score": base["score"],
            "delta": candidate["score"] - base["score"], "base_commit": parent["commit"],
            "run": note["run"], "attempt": note["attempt"], "comparison_sha256": base["comparison_sha256"]}


def _write(root, proposed):
    """Check both paths before creating either. Never replace a different receipt."""
    pending = {}
    for relative, data in proposed.items():
        target = root / relative
        _require(target.resolve() == root.resolve() / relative and not target.is_symlink(),
                 "Unsafe promotion receipt path")
        raw = (json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode()
        _require(len(raw) <= evidence.MAX_RECEIPT, "Receipt too large")
        if target.exists():
            _require(target.is_file() and target.stat().st_size == len(raw) and target.read_bytes() == raw,
                     "Conflicting registration for this revision")
        else:
            pending[target] = raw
    for target, raw in pending.items():
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=target.parent) as tmp:
            path = Path(tmp) / "receipt"
            path.write_bytes(raw)
            os.link(path, target)


def record(repo, report, revision, pr, run, attempt, *, tip="HEAD", out=None):
    """Propose files only. The caller verifies the Actions run and passes a trusted report."""
    from tools import history

    oid = revisions.commit(repo, revision)
    _require(oid in lineage.first_parent(repo, None, tip), "Expected an integrated first-parent revision")
    row = lineage.metadata(repo, oid)
    _require(len(row["parents"]) == 2, "Expected a two-parent merge")
    parent = lineage.metadata(repo, row["parents"][0])
    _require(not report.is_symlink() and report.is_file() and report.stat().st_size <= 2**20,
             "Expected a bounded comparison.json")
    raw = report.read_bytes()
    data = paired._json(raw.decode("utf-8"))
    try:
        _require(data["tier"] == "full" and data["promotion_passed"] is True
                 and data["review_required"] is False and compare.promotion_passes(data["scores"]),
                 "Expected a successful Full promotion report")
    except (KeyError, TypeError) as exc:
        raise ValueError("Incomplete promotion report") from exc
    receipts = {}
    for side, version in (("base", parent), ("candidate", row)):
        source, _ = evidence.inspect(repo, version["commit"])
        version.update(source)
        receipt = evidence.from_comparison(report, side, version["commit"], version["parents"], source)
        _require(receipt["comparison_sha256"] == hashlib.sha256(raw).hexdigest(), "Report changed")
        receipts[side] = receipt
    candidate = history._classify(row, receipts["candidate"], FULL, {})
    note = dict(format=1, pr=pr, run=run, attempt=attempt, base=receipts["base"])
    summary = summarize(note, row, parent, candidate, receipts["candidate"]["settings"])
    _write(repo if out is None else out, {
        history.LEDGER / f"{oid}.{FULL}.json": receipts["candidate"],
        LEDGER / f"{oid}.json": note,
    })
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--tip", default="HEAD")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    for field in ("pr", "run", "attempt"):
        parser.add_argument("--" + field, required=True, type=int)
    args = parser.parse_args()
    try:
        print(json.dumps(record(**vars(args))))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
