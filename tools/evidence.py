"""Keep a small, validated public result for a specific integrated Git revision."""
from __future__ import annotations

from contextlib import closing
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import sqlite3
import statistics
import tarfile
from tempfile import TemporaryDirectory

from tools import compare, paired, revisions, rules, tiers

PANEL_SIZE = tiers.SIZES["quick"]
MAX_RECEIPT = 256 * 1024
HASH = r"[0-9a-f]{64}"
OID = r"(?:[0-9a-f]{40}|[0-9a-f]{64})"
DIGESTS = ("submission_sha256", "archive_sha256", "catalog_sha256")


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def fingerprint(data):
    raw = json.dumps(data, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


@lru_cache(maxsize=len(tiers.SIZES) + 1)
def panel(size=PANEL_SIZE):
    """Verify the exact public IDs and lengths without installing the structures."""
    _require(type(size) is int and size in tiers.SIZES.values(), "Unknown public panel size")
    pins = compare.install_dev
    required = {"index.sqlite": pins.INDEX, "metadata.json": pins.META}
    contents = {}
    with (compare.KIT / "dev.tar.gz").open("rb") as stream:
        _require(hashlib.file_digest(stream, "sha256").hexdigest() == pins.ARCHIVE,
                 "Unexpected public archive")
        stream.seek(0)
        with tarfile.open(fileobj=stream, mode="r|gz") as archive:
            for item in archive:
                name = Path(item.name).as_posix()
                if name in required:
                    raw = archive.extractfile(item).read()
                    _require(hashlib.sha256(raw).hexdigest() == required[name], "Wrong public index or metadata")
                    contents[name] = raw
                    if contents.keys() == required.keys():
                        break
    _require(contents.keys() == required.keys(), "Incomplete development archive")
    meta = json.loads(contents["metadata.json"])
    _require(meta["split"] == "development" and meta["index_sha256"] == pins.INDEX,
             "Unexpected public split")
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(contents["index.sqlite"])
        rows = db.execute("SELECT id, length(sequence) FROM cases ORDER BY id LIMIT ?",
                          (size,)).fetchall()
    _require(len(rows) == size, "Incomplete public panel")
    return meta["version"], rows


def inspect(repo: Path, oid: str):
    """Only run the trusted packer and isolated static parser on committed files."""
    with TemporaryDirectory() as folder:
        root = Path(folder)
        source = root / "version"
        revisions.snapshot(repo, oid, source)
        receipt = compare.package.pack(source / "submission", root / "version.zip")
        hashes = {k: receipt[k] for k in DIGESTS[:2]}
        hashes["catalog_sha256"] = compare.digest(source / "rules/catalog.json")
        return hashes, rules.validate(source)


def _metrics(settings, rows):
    _require(isinstance(rows, list) and len(rows) in tiers.SIZES.values(),
             "Unsupported public panel size")
    version, expected = panel(len(rows))
    _require(isinstance(settings, dict) and settings == paired._settings(settings)
             and settings["dataset_version"] == version
             and settings["index_sha256"] == compare.install_dev.INDEX
             and settings["evaluator_version"] == "0.1.0"
             and settings["seed"] == compare.SEED and settings["timeout_sec"] == compare.TIMEOUT,
             "Unexpected evaluator settings or public development snapshot")
    _require(len(rows) == len(expected), "Wrong public panel size")
    scores = []
    valid = 0
    for row, (name, length) in zip(rows, expected):
        _require(isinstance(row, list) and len(row) == 4 and row[0] == name
                 and type(row[1]) is int and row[1] == length, "Wrong case ID, order or length")
        _, _, status, score = row
        _require(paired._numeric(score) and isinstance(status, str)
                 and (status == "ok" or (status in paired._FAILURES and score == 0)),
                 "Invalid status or score")
        scores.append(score)
        valid += status == "ok"
    return {"score": statistics.fmean(scores), "valid_rate": valid / len(rows)}


def _binding(record, oid, parents, hashes):
    _require(record["revision"] == oid and record["source"] == hashes,
             "Revision, submission, archive or rule catalog mismatch")
    measured = record["measured_commit"]
    _require(paired._matches(OID, measured), "Invalid measured Git commit")
    if record["side"] == "base":
        _require(measured == oid and record["base_commit"] == oid, "Base commit mismatch")
    else:
        # The GitHub test merge and the final merge can have different IDs.
        _require(record["side"] == "candidate" and parents and parents[0] == record["base_commit"],
                 "Candidate was not compared to its integrated first parent")
        tested = record.get("measured_parents")
        _require(isinstance(tested, list) and tested[:1] == parents[:1]
                 and all(paired._matches(OID, p) for p in tested),
                 "Missing or malformed comparison parents")
        if measured == oid:
            _require(tested == parents, "Unexpected comparison parents")
        else:
            # A final two-parent merge must integrate the same branch. A squash
            # has one parent and must match the tested merge's full source hashes.
            _require(len(tested) == 2 and (len(parents) == 1 or tested == parents),
                     "The proposed and integrated merge parents differ")


def from_comparison(path: Path, side, oid, parents, hashes):
    """Import one side only. Never archive raw logs, annotations or other PR data."""
    _require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 2**20,
             "Expected a regular public comparison.json up to 1 MiB")
    raw = path.read_bytes()
    data = paired._json(raw.decode("utf-8"))
    try:
        _require(data["mode"] == "development" and side in compare.SIDES,
                 "Expected a scored public comparison")
        scores = data["scores"]
        count = scores["total_cases"]
        _require(type(count) is int and count in tiers.SIZES.values()
                 and isinstance(scores["cases"], list) and len(scores["cases"]) == count,
                 "Expected a complete standard public panel")
        # Older comparison reports only identified the panel by its rows.
        _require("tier" not in data or data["tier"] == tiers.name_for_count(count),
                 "Declared tier does not match the public panel")
        selected = data["sources"][side]
        base = data["sources"]["base"]["commit"]
        rows = [[r["id"], r["length"], r[side + "_status"], r[side + "_score"]]
                for r in scores["cases"]]
        metrics = _metrics(scores["settings"], rows)
        summary = scores[side]
        _require(summary["submission_sha256"] == selected["submission_sha256"]
                 and paired._numeric(summary["reward"]) and paired._numeric(summary["valid_rate"])
                 and summary["reward"] == metrics["score"]
                 and summary["valid_rate"] == metrics["valid_rate"]
                 and type(summary["successful_cases"]) is int
                 and summary["successful_cases"] == sum(r[2] == "ok" for r in rows),
                 "Summary does not match the selected side's case evidence")
        result = {
            "format": 1, "revision": oid, "measured_commit": selected["commit"],
            "side": side, "base_commit": base, "source": {k: selected[k] for k in DIGESTS},
            "settings": scores["settings"], "cases": rows, **metrics,
            "comparison_sha256": hashlib.sha256(raw).hexdigest(),
        }
        if side == "candidate":
            result["measured_parents"] = data["candidate_parents"]
        _binding(result, oid, parents, hashes)
        return {**result, "receipt_sha256": fingerprint(result)}
    except (TypeError, KeyError, IndexError) as exc:
        raise ValueError("Incomplete or malformed public comparison") from exc


def validate(receipt, oid, parents, hashes):
    fields = {"format", "revision", "measured_commit", "side", "base_commit", "source",
              "settings", "cases", "score", "valid_rate", "comparison_sha256", "receipt_sha256"}
    if isinstance(receipt, dict) and receipt.get("side") == "candidate":
        fields.add("measured_parents")
    _require(isinstance(receipt, dict) and receipt.keys() == fields
             and type(receipt["format"]) is int and receipt["format"] == 1
             and paired._matches(HASH, receipt["comparison_sha256"]), "Unknown evidence format")
    payload = dict(receipt)
    _require(payload.pop("receipt_sha256") == fingerprint(payload), "Receipt digest mismatch")
    _binding(receipt, oid, parents, hashes)
    metrics = _metrics(receipt["settings"], receipt["cases"])
    _require(all(paired._numeric(receipt[key]) and receipt[key] == value
                 for key, value in metrics.items()), "Recorded score or validity mismatch")
    return metrics
