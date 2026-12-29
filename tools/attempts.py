"""Research attempts are handoffs, never score receipts or PR authorizations."""
from __future__ import annotations

from datetime import datetime
from graphlib import TopologicalSorter
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import unicodedata

from tools import attempt_evidence, improve_contract


ARCHIVE = Path(__file__).resolve().parents[1] / "records/attempts"
# Maintainers review the exact published content and identities before adding a pin.
# Never read this list or these files from a candidate checkout or a --repo path.
REVIEWED = {}
ID = re.compile(r"A[0-9a-f]{20}")
TEXT_LISTS = ("experiments", "findings", "limitations", "next_steps")
NOTES = {"hypothesis", "status", "parent_attempts", *TEXT_LISTS}
FIXED = {"format", "attempt_id", "task", "base_commit", "evidence"}
SOURCE = {"contributor", "author_id", "issue", "comment", "created_at"}
LIMIT = 32 * 1024
MARK = "<!-- hack-af-attempt-v1 "
FENCE = "```"


def require(ok, message="Invalid research attempt"):
    if not ok:
        raise ValueError(message)


def encode(record):
    return (json.dumps(record, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False)
            + "\n").encode()


def decode(data):
    def unique(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), "Duplicate attempt field")
        return result

    try:
        require(len(data) <= LIMIT)
        return json.loads(data.decode(), object_pairs_hook=unique)
    except (ValueError, RecursionError):
        raise ValueError("Expected a bounded UTF-8 attempt with unique JSON fields") from None


def read(directory, name, *, limit=LIMIT):
    require(directory.resolve(strict=True) == directory, "Unexpected link in attempt directory")
    if os.name == "nt":
        # Only reviewed archive records use this Windows path. Session data
        # and untrusted proposals still require the Linux descriptor checks.
        require(re.fullmatch(r"(?:A[0-9a-f]{20}|[1-9][0-9]*)\.json", name),
                "Expected a research archive filename")
        path = directory / name
        info = path.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                and not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                and path.resolve(strict=True) == path, "Unexpected link in research record")
        with path.open("rb") as stream:
            current = os.fstat(stream.fileno())
            require(os.path.samestat(info, current) and current.st_nlink == 1,
                    "Research record changed during read")
            data = stream.read(LIMIT + 1)
        require(len(data) <= LIMIT and b"\0" not in data and data.decode().strip(),
                "Expected a bounded, nonempty UTF-8 research record")
        return data
    fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        return improve_contract._read(fd, name, limit)
    except ValueError:
        raise ValueError("Expected a bounded, unlinked UTF-8 research record") from None
    finally:
        os.close(fd)


def number(n):
    require(type(n) is int and 0 < n < 2**63, "Invalid source identifier")
    return n


def valid_id(value):
    return isinstance(value, str) and ID.fullmatch(value) is not None


# Reject common disclosures. No pattern can establish that prose is safe to publish.
PRIVATE = re.compile(
    r"[@<>\\\x60]|(?:^|[\s(=:'\"\[])(?:~?/|[a-z]:/)|://|(?:\w+/){2}|www\."
    r"|(?:password|passwd|bearer|authorization|secret|(?:access|api)[_ -]?key|token)\s*(?:[=:]|\s+\S)"
    r"|(?:gh[pousr]_|github_pat_|(?<![a-z0-9])sk-|akia|xox[bpa]-|-----BEGIN )"
    r"|[a-z0-9_+=-]{28,}|\b(?:\d{1,3}\.){3}\d{1,3}\b", re.I)


def _line(text):
    require(isinstance(text, str) and text == text.strip() and 0 < len(text) <= 400
            and text.isprintable() and not PRIVATE.search(unicodedata.normalize("NFKC", text)),
            "Use short plain text. Remove credentials, private identifiers, paths, links and markup.")


def validate_parents(record):
    parents = record["parent_attempts"]
    require(isinstance(parents, list) and len(parents) <= 8 and all(map(valid_id, parents))
            and len(set(parents)) == len(parents) and record.get("attempt_id") not in parents,
            "Expected up to eight distinct parent attempts")


def _experiment(record, draft):
    from tools import community

    require(type(record["format"]) is int and record["format"] == 1
            and valid_id(record["attempt_id"]) and isinstance(record["task"], str)
            and improve_contract._oid(record["base_commit"]))
    community.task_spec(record["task"])
    evidence = record["evidence"]
    attempt_evidence.validate(evidence, task=record["task"], base_commit=record["base_commit"])
    allowed = {attempt_evidence.default_status(evidence)}
    if evidence["result"] != "not_measured":
        allowed.update(("partial_result", "inconclusive", "replication"))
    require(isinstance(record["status"], str) and record["status"] in allowed,
            "Attempt status disagrees with the recorded measurement")
    validate_parents(record)
    if not draft or record["hypothesis"] != "":
        _line(record["hypothesis"])
    for field in TEXT_LISTS:
        lines = record[field]
        require(isinstance(lines, list) and len(lines) <= 6 and (draft or lines),
                f"Complete {field} with one to six short observations before sharing")
        for text in lines:
            _line(text)


def validate(record, *, archived=False, draft=False):
    from tools import static_review

    require(isinstance(record, dict), "Expected a research record")
    if record.get("kind") == "static_review":
        require(archived and not draft
                and set(record) == static_review.FIELDS | SOURCE | {"attempt_id"}
                and record["attempt_id"] == static_review.identifier(record["comment"]),
                "Static review fields or comment identity mismatch")
        static_review.validate(record)
    else:
        require(set(record) == FIXED | NOTES | (SOURCE if archived else set()),
                "Unexpected or missing attempt fields")
        _experiment(record, draft)
    if archived:
        for key in ("issue", "comment", "author_id"):
            number(record[key])
        require(isinstance(record["contributor"], str)
                and re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9-]{0,38}", record["contributor"]))
        stamp = record["created_at"]
        require(isinstance(stamp, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:]{8}Z", stamp))
        datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")
    # Reserve space before publication for GitHub attribution at archive time.
    require(len(encode(record)) <= (LIMIT if archived else LIMIT - 512), "Shorten the research summary")


def source_order(row):
    return row["created_at"], row["comment"]


def ordered(records):
    """Validate identities and the complete attribution graph before exposing any records."""
    index = {}
    sources, trials, reviews = set(), set(), set()
    for record in records:
        validate(record, archived=True)
        key = record["attempt_id"]
        require(key not in index and record["comment"] not in sources,
                "Duplicate attempt or GitHub source")
        index[key] = record
        sources.add(record["comment"])
        if record.get("kind") == "static_review":
            content = encode({k: v for k, v in record.items() if k not in SOURCE | {"attempt_id"}})
            review = (record["author_id"], sha256(content).digest())
            require(review not in reviews, "Duplicate static review from the same contributor")
            reviews.add(review)
        if "trial_id" in record["evidence"]:
            trial = record["evidence"]["trial_id"]
            require(trial not in trials, "A measured Trial may be credited only once")
            trials.add(trial)
    edges = {key: row["parent_attempts"] for key, row in index.items()}
    for key, parents in edges.items():
        for parent in parents:
            require(parent in index and index[parent]["task"] == index[key]["task"],
                    "Review same-task parents first")
            require(source_order(index[parent]) < source_order(index[key]),
                    "A parent must predate its citation")
    return [index[key] for key in TopologicalSorter(edges).static_order()]


def reviewed():
    records = []
    for key, digest in sorted(REVIEWED.items()):
        require(valid_id(key), "Invalid reviewed ID")
        raw = read(ARCHIVE, key + ".json")
        require(sha256(raw).hexdigest() == digest, "Unreviewed attempt content")
        row = decode(raw)
        require(isinstance(row, dict) and row.get("attempt_id") == key and raw == encode(row),
                "Wrong attempt file or noncanonical content")
        records.append(row)
    return ordered(records)


def body(record):
    validate(record)
    return (f"{MARK}{record['attempt_id']} -->\n"
            f"### {record['task']} · {record['status']} · {record['attempt_id']}\n\n"
            "Contributor report pending review. Results apply to the stated baseline and panel.\n\n"
            + FENCE + "json\n" + encode(record).decode() + FENCE)


def from_comment(comment, task, issue):
    """Only the GitHub response can supply identity, time and source. Ignore edited prose."""
    from tools import community, static_review

    try:
        text = comment["body"]
        if (not isinstance(text, str) or len(text) > LIMIT + 512
                or comment["issue_url"] != f"https://api.github.com/{community.ISSUES}/{issue}"
                or comment["created_at"] != comment["updated_at"]):
            return None
        if text.startswith(MARK):
            data = text.split(FENCE + "json\n", 1)[-1].removesuffix(FENCE)
            record = decode(data.encode())
            if body(record) != text or record["task"] != task:
                return None
        elif text.lstrip("\r\n").startswith(static_review.HEADING):
            record = static_review.parse(text, task)
            record["attempt_id"] = static_review.identifier(comment["id"])
        else:
            return None
        row = dict(record, issue=issue, comment=comment["id"], contributor=comment["user"]["login"],
                   author_id=comment["user"]["id"], created_at=comment["created_at"])
        validate(row, archived=True)
        return row
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError, OverflowError):
        return None


def summary(record, *, pending=False):
    """Online discovery must not put unreviewed text or claimed PRs into an agent brief."""
    from tools.trial_links import PROJECT

    fields = ["attempt_id", "author_id", "status", "base_commit", "created_at", "parent_attempts"]
    if record.get("kind") == "static_review":
        fields.append("kind")
    if not pending:
        fields += ["contributor", "hypothesis", "findings", "limitations", "next_steps", "evidence"]
        if "experiments" in record:
            fields.append("experiments")
    source = f"https://github.com/{PROJECT}/issues/{record['issue']}#issuecomment-{record['comment']}"
    result = {**{key: record[key] for key in fields}, "source": source}
    if not pending:
        from tools import replay
        if record["attempt_id"] in replay.REVIEWED:
            result["replay_available"] = True
    return result
