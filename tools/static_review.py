"""Human-writable, unmeasured research notes with commit-pinned local evidence."""
from __future__ import annotations

from hashlib import sha256
import re

from tools import attempts, improve_contract, revisions, trial_links
from tools.attempts import require


HEADING = "### hack-af static review v1"
LINK = re.compile(
    re.escape(f"https://github.com/{trial_links.PROJECT}/blob/")
    + r"([0-9a-f]{40})/([A-Za-z0-9_./-]+)#L([1-9][0-9]{0,5})(?:-L([1-9][0-9]{0,5}))?")
LIMIT = 12 * 1024
FIELDS = {"format", "task", "kind", "status", "base_commit", "evidence", "hypothesis",
          "findings", "limitations", "next_steps", "parent_attempts"}


def identifier(comment):
    """A contributor cannot assign themselves an existing attempt's ID."""
    origin = f"{trial_links.PROJECT}/issues/comments/{attempts.number(comment)}"
    return "A" + sha256(origin.encode("ascii")).hexdigest()[:20]


def validate(row):
    """Check the same narrow schema for web drafts, live comments and pinned files."""
    from tools import community

    require(type(row["format"]) is int and row["format"] == 2 and row["kind"] == "static_review"
            and row["status"] in ("observation", "open_question")
            and isinstance(row["task"], str) and improve_contract._oid(row["base_commit"]),
            "Invalid static review or status")
    spec = community.task_spec(row["task"])
    card = spec.get("static_review")
    evidence = row["evidence"]
    require(card and isinstance(evidence, dict) and set(evidence) == {"references"},
            "A static review may cite only source locations")
    refs = evidence["references"]
    require(isinstance(refs, list) and 1 <= len(refs) <= 4, "Include one to four source links")
    seen = set()
    for ref in refs:
        require(isinstance(ref, dict) and set(ref) == {"path", "start", "end"}
                and isinstance(ref["path"], str) and ref["path"] in card["paths"]
                and type(ref["start"]) is int and type(ref["end"]) is int
                and 1 <= ref["start"] <= ref["end"] <= 999999,
                "Use an allowed file and a valid line range for this task")
        key = (ref["path"], ref["start"], ref["end"])
        require(key not in seen, "Duplicate source link")
        seen.add(key)
    if spec["kind"] == "review":
        paths = {ref["path"] for ref in refs}
        require(card["paths"][0] in paths and len(paths) > 1,
                "Cite both the source code and a documented explanation")
    attempts._line(row["hypothesis"])
    for field in ("findings", "limitations", "next_steps"):
        require(isinstance(row[field], list) and len(row[field]) == 1, "Expected one line per note")
        attempts._line(row[field][0])
    attempts.validate_parents(row)


def parse(text, task):
    """Parse a plain GitHub comment without fetching any URL or trusting an actor field."""
    require(isinstance(text, str) and len(text) <= LIMIT and len(text.encode()) <= LIMIT,
            "Expected a short UTF-8 review")
    lines = [line.rstrip(" ") for line in text.replace("\r\n", "\n").strip("\n").split("\n") if line.strip(" ")]
    require(lines and lines.pop(0) == HEADING, "Use the static review heading from docs/browser.md")

    def take(name):
        prefix = f"- {name}: "
        require(lines and lines[0].startswith(prefix), f"Expected a {name} line in the review template")
        return lines.pop(0)[len(prefix):].strip(" ")

    require(take("Task") == task, "The review belongs to a different task")
    status, question = take("Status"), take("Question")
    base, refs = None, []
    while lines and lines[0].startswith("- Source: "):
        match = LINK.fullmatch(take("Source"))
        require(match and (base is None or match[1] == base),
                "Copy permanent GitHub line links at a single full development commit")
        base = match[1]
        refs.append(dict(path=match[2], start=int(match[3]), end=int(match[4] or match[3])))
    finding, limit, next_step = take("Finding"), take("Limit"), take("Next")
    parents = take("Parents") if lines else "-"
    require(not lines and parents, "Unexpected fields in static review")
    row = dict(format=2, kind="static_review", status=status, task=task, base_commit=base,
               hypothesis=question, evidence={"references": refs}, findings=[finding],
               limitations=[limit], next_steps=[next_step],
               parent_attempts=[] if parents == "-" else [p.strip(" ") for p in parents.split(",")])
    validate(row)
    return row


def verify_sources(repo, row):
    """Inspect only small regular text blobs from the checked development history."""
    validate(row)
    base = row["base_commit"]
    sizes = {}
    for source in row["evidence"]["references"]:
        path = source["path"]
        if path not in sizes:
            entry = revisions._git(repo, "ls-tree", "-l", "-z", base, "--", path)
            meta, _, raw = entry.partition(b"\t")
            require(raw == path.encode() + b"\0", "Review source missing at the cited commit")
            mode, kind, oid, size = meta.split()
            require(mode in (b"100644", b"100755") and kind == b"blob" and int(size) <= 1 << 20,
                    "Expected a small regular source file")
            data = revisions._git(repo, "cat-file", "blob", oid.decode("ascii"))
            require(b"\0" not in data and len(data) == int(size), "Invalid text source")
            data.decode("utf-8")
            sizes[path] = data.count(b"\n") + int(bool(data) and not data.endswith(b"\n"))
        require(source["end"] <= sizes[path], "Line range extends beyond the cited file")
