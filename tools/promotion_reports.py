"""Recover a merged predictor's Full report from its pre-merge Actions check."""
from __future__ import annotations

from contextlib import closing
import hashlib
import http.client
import io
import json
import os
import re
from urllib.parse import urlsplit
import zipfile

from tools import paired, trial_links

REPO_ID = 1512530323
SHA = r"[0-9a-f]{40}"
LIMIT = 1 << 20


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _api(path, *, redirect=False):
    _require(os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("GITHUB_REPOSITORY") == trial_links.PROJECT
             and os.getenv("GITHUB_REF") == "refs/heads/dev" and os.getenv("GH_TOKEN"),
             "Expected the project's dev Actions job")
    return _actions_get(path, redirect=redirect)


def _actions_get(path, *, redirect=False):
    """Only the fixed GitHub API origin receives the workflow credential."""
    with closing(http.client.HTTPSConnection("api.github.com", timeout=30)) as conn:
        conn.request("GET", f"/repos/{trial_links.PROJECT}{path}", headers={
            "Authorization": "Bearer " + os.environ["GH_TOKEN"], "User-Agent": "hack-af-history",
            "X-GitHub-Api-Version": "2022-11-28"})
        response = conn.getresponse()
        _require(response.status == (302 if redirect else 200),
                 f"Cannot retrieve comparison metadata (HTTP {response.status})")
        if redirect:
            return response.getheader("Location", "")
        data = response.read(8 * LIMIT + 1)
        _require(len(data) <= 8 * LIMIT, "Oversized comparison metadata")
        return json.loads(data)


def _download(item, *, get=None):
    # A signed storage URL is itself sensitive. Never follow a second redirect or
    # propagate client exceptions that could include its query parameters.
    location = (get or _api)(f"/actions/artifacts/{item['id']}/zip", redirect=True)
    try:
        url = urlsplit(location)
        if (url.scheme == "https" and url.port in (None, 443) and url.username is None
                and url.hostname and url.hostname.endswith((".blob.core.windows.net", ".actions.githubusercontent.com"))
                and url.path.startswith("/") and not url.fragment):
            with closing(http.client.HTTPSConnection(url.hostname, timeout=45)) as conn:
                conn.request("GET", url.path + "?" + url.query)
                response = conn.getresponse()
                if response.status == 200:
                    return response.read(LIMIT + 1)
    except (OSError, ValueError, http.client.HTTPException):
        pass
    raise ValueError("Invalid redirect or unavailable Full artifact")


def _read(item, download):
    _require(item["expired"] is False, "Full comparison artifact expired before registration")
    _require(type(item["id"]) is int and item["id"] > 0 and 0 < item["size_in_bytes"] <= LIMIT,
             "Invalid Full artifact ID or size")
    archive = download(item)
    _require(len(archive) == item["size_in_bytes"] and
             "sha256:" + hashlib.sha256(archive).hexdigest() == item["digest"],
             "Full artifact integrity check failed")
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            _require(sorted(z.namelist()) == ["comparison.json", "comparison.md"]
                     and all(i.file_size <= LIMIT and i.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                             for i in z.infolist()), "Unexpected Full comparison archive")
            return z.read("comparison.json")
    except (zipfile.BadZipFile, RuntimeError, EOFError):
        raise ValueError("Invalid Full comparison archive") from None


def _listing(response, key):
    rows = response[key]
    _require(len(rows) == response["total_count"], f"Incomplete GitHub listing for {key}")
    return rows


def _eligible(get, number, head, merged_at):
    # No run-level status filter. A display job can still be running after the
    # required check has passed, and a later rerun can supersede the run status.
    runs = get(f"/actions/workflows/compare.yml/runs?event=pull_request&head_sha={head}&per_page=100")
    for run in _listing(runs, "workflow_runs"):
        rid = run["id"]
        _require(type(rid) is int and rid > 0 and type(run["run_attempt"]) is int
                 and run["repository"]["id"] == REPO_ID and run["head_sha"] == head
                 and run["event"] == "pull_request" and run["path"] == ".github/workflows/compare.yml",
                 "Unexpected comparison workflow")
        artifacts = get(f"/actions/runs/{rid}/artifacts?per_page=100")
        seen = set()
        for item in _listing(artifacts, "artifacts"):
            match = re.fullmatch(fr"hack-af-public-pr-{number}-promotion-full-({SHA})-{rid}-([1-9][0-9]*)",
                                 item["name"])
            if not match:
                continue
            attempt = int(match[2])
            _require(attempt <= run["run_attempt"] and attempt not in seen
                     and item["workflow_run"]["id"] == rid and item["workflow_run"]["head_sha"] == head,
                     "Ambiguous or unrelated comparison artifact")
            seen.add(attempt)
            jobs = get(f"/actions/runs/{rid}/attempts/{attempt}/jobs?per_page=100")
            gates = [j for j in _listing(jobs, "jobs") if j["name"] == "Public paired evaluation"]
            _require(len(gates) == 1, "Expected exactly one required comparison check")
            gate = gates[0]
            _require(gate["run_id"] == rid and gate["run_attempt"] == attempt and gate["head_sha"] == head,
                     "Comparison check and artifact disagree")
            if gate["conclusion"] != "success":
                continue
            completed = gate["completed_at"]
            for stamp in (item["created_at"], completed, merged_at):
                _require(isinstance(stamp, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", stamp),
                         "Invalid comparison timestamp")
            if item["created_at"] <= completed <= merged_at:
                yield completed, rid, attempt, match[1], item


def fetch(number: int, merge: str, parents: list[str], *, get=None, download=None) -> tuple[bytes, int, int]:
    """Return raw comparison.json, run ID and attempt for promotions.record to audit."""
    _require(type(number) is int and 0 < number < 10**10 and len(parents) == 2
             and all(re.fullmatch(SHA, oid) for oid in [merge, *parents]), "Invalid predictor merge")
    get = get or _api
    head = parents[1]
    try:
        pr = get(f"/pulls/{number}")
        _require(pr["number"] == number and pr["merged"] is True and pr["base"]["ref"] == "dev"
                 and pr["base"]["repo"]["id"] == REPO_ID and pr["head"]["sha"] == head
                 and pr["merge_commit_sha"] == merge, "Merged PR and dev history disagree")
        # Newest successful check for this exact pair wins, regardless of score.
        candidates = _eligible(get, number, head, pr["merged_at"])
        for _, rid, attempt, test_merge, item in sorted(candidates, key=lambda row: row[:3], reverse=True):
            raw = _read(item, download or _download)
            report = paired._json(raw.decode("utf-8"))
            _require(report["sources"]["candidate"]["commit"] == test_merge
                     and report["candidate_parents"] == [report["sources"]["base"]["commit"], head]
                     and report["tier"] == "full" and report["promotion_passed"] is True
                     and report["review_required"] is False, "Unexpected Full promotion report")
            if report["candidate_parents"] == parents:
                return raw, rid, attempt
    except (KeyError, TypeError, AttributeError, OSError, http.client.HTTPException):
        raise ValueError(f"Missing or invalid GitHub comparison data for PR #{number}") from None
    raise ValueError(f"No successful pre-merge Full comparison for both parents of PR #{number}")
