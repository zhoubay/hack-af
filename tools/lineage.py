"""Read first-parent history and public attribution from Git objects only."""
from __future__ import annotations

from pathlib import Path
import re
import unicodedata

from tools import revisions, rounds
from tools.attempts import require


def first_parent(repo: Path, start: str | None, tip: str) -> list[str]:
    """Return an inclusive oldest-first path. With no start, include the root."""
    last = revisions.commit(repo, tip)
    path = revisions._git(repo, "rev-list", "--first-parent", last, "--").decode().splitlines()
    if (not path or revisions.parents(repo, path[-1])
            or revisions._git(repo, "rev-parse", "--is-shallow-repository").strip() != b"false"):
        raise ValueError("History requires a full Git clone. Fetch the complete history first.")
    first = revisions.commit(repo, start) if start is not None else path[-1]
    if first not in path:
        raise ValueError("Start commit is outside the tip's first-parent history")
    return list(reversed(path[:path.index(first) + 1]))


def _plain(value: str, limit: int) -> str:
    """Single-line text for JSON. Renderers must still escape their own markup."""
    value = unicodedata.normalize("NFC", value)
    words = "".join(c if c.isprintable() else " " for c in value).split()
    # Even a subject or an author *name* can include an address.
    text = " ".join("[redacted]" if "@" in w[1:] else w for w in words)
    return text if len(text) <= limit else text[:limit - 1] + "…"


_PR = re.compile(r"(?:\b(?:pull request|PR)\s*:?\s*|\()#([1-9][0-9]{0,9})\b", re.I)
_PR_LINE = re.compile(r"^PR:[ \t]*(.*)$", re.I | re.M)
_COAUTHOR = re.compile(r"^Co-authored-by:[ \t]*([^<\r\n]+)", re.I | re.M)


def promotion_archive(repo, oid, parents):
    """Trace only the introduction of an exact, unchanged experiment on the dev line."""
    if not parents:
        return None
    base = parents[0]
    markers = [p for p in rounds.changed(repo, base, oid, rounds.ROUNDS)
               if re.fullmatch(r"records/rounds/[0-9]{6}/promotion\.json", p)]
    if not markers:
        return None
    marker, = markers
    require(not rounds.trees(repo, base, marker), "A promotion record is immutable")
    note = rounds._json(repo, rounds.entries(repo, oid, marker).get(marker))
    path = rounds.experiment_path(note["experiment"])
    program = path + "/submission"
    require(rounds.trees(repo, base, path) == rounds.trees(repo, oid, path) == {path: note["tree"]}
            and rounds.trees(repo, base, program)[program] == rounds.trees(repo, oid, "submission")["submission"],
            "Promotion credit does not match the archived program")
    record = path + "/experiment.json"
    require(rounds._json(repo, rounds.entries(repo, base, record).get(record))["round"] == marker.split("/")[2],
            "Promotion credit belongs to another round")
    # A single addition to the first-parent history, including squash merges.
    source, = revisions._git(repo, "log", "--first-parent", "--format=%H", base, "--", path).decode().split()
    return source


def _metadata(repo, oid, parents):
    """Credit the integration commit and its newly reachable side commits once."""
    # Excluding the first parent also excludes everything merged on earlier PRs.
    # With --topo-order the integration commit is first, even under clock skew.
    revs = [oid, "^" + parents[0]] if parents else [oid]
    raw = revisions._git(repo, "log", "--topo-order", "--no-show-signature", "--no-notes",
                         "--encoding=UTF-8", "-z",
                         "--format=%cI%x00%an%x00%s%x00%b%x00%(trailers:only,unfold)",
                         *revs, "--")
    fields = raw.decode("utf-8", errors="replace").split("\0")
    if not raw or fields.pop() or len(fields) % 5:
        raise ValueError("Malformed Git attribution data")
    names = {}
    prs = {}
    for offset in range(0, len(fields), 5):
        _, author, subject, body, trailers = fields[offset:offset + 5]
        for value in [author, *_COAUTHOR.findall(trailers)]:
            name = _plain(value, 100)
            if name:
                names.setdefault(name.casefold(), name)
        # A bare issue number (e.g. "Fixes #52") is not necessarily a PR.
        for number in _PR.findall(subject):
            prs[int(number)] = None
        for line in _PR_LINE.findall(subject + "\n" + body):
            for number in re.findall(r"#([1-9][0-9]{0,9})\b", line):
                prs[int(number)] = None
    return {"commit": oid, "parents": parents, "date": fields[0],
            "subject": _plain(fields[2], 180), "contributors": list(names.values()),
            "prs": list(prs)}


def _integration_pr(record):
    """Use only this integration's own merge or squash subject for a round receipt."""
    if len(record["parents"]) == 2:
        match = re.match(r"Merge pull request #([1-9][0-9]{0,9})(?: |$)", record["subject"])
    elif len(record["parents"]) == 1:
        match = re.search(r" \(#([1-9][0-9]{0,9})\)$", record["subject"])
    else:
        return []
    return [int(match[1])] if match else []


def metadata(repo: Path, oid: str) -> dict:
    oid = revisions.commit(repo, oid)
    parents = revisions.parents(repo, oid)
    result = _metadata(repo, oid, parents)
    if source := promotion_archive(repo, oid, parents):
        archived = _metadata(repo, source, revisions.parents(repo, source))
        # The PR description, trailers and side history can refer to other work.
        result["prs"] = _integration_pr(result)
        result["experiment_merge"] = source
        result["experiment_prs"] = _integration_pr(archived)
        result["contributors"] = list(dict.fromkeys(result["contributors"] + archived["contributors"]))
    return result
