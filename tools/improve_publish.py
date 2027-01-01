"""Host-only publication of a freshly reviewed Harbor improvement."""
from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import time
from urllib.parse import urlencode

from tools import dev_branch, improve_review, research_refs, rounds, trial_links

_LOGIN = r"[A-Za-z0-9][A-Za-z0-9-]{0,38}"


class PublishError(RuntimeError):
    """Safe to show to the contributor, even after an authenticated request."""


def _git(repo, *cmd, token=None):
    # Don't inherit credential helpers, URL rewrites, trace settings or agent secrets.
    env = {"PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0",
           "GIT_ALLOW_PROTOCOL": "https" if token else "file"}
    if token:
        auth = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        # The Git 2.25 host predates GIT_CONFIG_COUNT. Base64 contains no quotes.
        env["GIT_CONFIG_PARAMETERS"] = f"'http.https://github.com/.extraHeader=Authorization: Basic {auth}'"
    try:
        return subprocess.check_output(
            ["git", "--no-replace-objects", "-C", str(repo), "-c", "core.hooksPath=/dev/null",
             "-c", "http.followRedirects=false", *cmd], env=env,
            stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
    except (OSError, subprocess.SubprocessError):
        raise PublishError(f"Git {cmd[0]} failed. Check the reviewed bundle and repository access.") from None


class GitHub:
    def __init__(self):
        self._token = os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN")
        if not self._token:
            raise PublishError("Set GH_TOKEN or GITHUB_TOKEN on the publishing host.")

    def api(self, path, data=None, *, missing=False, method=None):
        # Use one fixed HTTPS endpoint. Never follow redirects or print server responses.
        if method is None:
            method = "GET" if data is None else "POST"
        elif not (method == "PATCH" and not missing and isinstance(data, dict)
                  and data.keys() == {"body"} and isinstance(data["body"], str) and data["body"]
                  and re.fullmatch(r"repos/zhoubay/hack-af/issues/comments/[1-9][0-9]*", path)):
            raise PublishError("Only a Hack-AF discussion comment body can be updated.")
        connection = http.client.HTTPSConnection("api.github.com", timeout=30)
        try:
            connection.request(method, "/" + path, None if data is None else json.dumps(data),
                               {"Accept": "application/vnd.github+json", "User-Agent": "hack-af",
                                "Content-Type": "application/json",
                                "Authorization": "Bearer " + self._token})
            response = connection.getresponse()
            if missing and response.status == 404:
                return None
            if response.status not in (200, 201, 202):
                raise PublishError(f"GitHub {method} {path} returned HTTP {response.status}.")
            payload = json.loads(response.read())
            if missing and payload is None:
                raise PublishError("Only HTTP 404 can indicate a missing GitHub resource.")
            return payload
        except (OSError, http.client.HTTPException, ValueError):
            raise PublishError(f"GitHub {method} {path} failed. Check access and retry.") from None
        finally:
            connection.close()

    def push(self, repo, head_repo, branch, candidate):
        _git(repo, "push", "--no-verify", "--no-follow-tags", f"https://github.com/{head_repo}.git",
             f"{candidate}:refs/heads/{branch}", token=self._token)


def _verify_bundle(repo, bundle, temp, review):
    """Import two immutable commits without touching the contributor's checkout."""
    base, candidate = review["base_commit"], review["candidate_commit"]
    _git(temp, "init", "--quiet", "--template=")
    _git(temp, "fetch", "--no-tags", str(repo.resolve()), base + ":refs/heads/base")
    _git(temp, "fetch", "--no-tags", str(bundle.resolve()), "refs/heads/proposal:refs/heads/proposal")
    if _git(temp, "rev-list", "--parents", "-1", "refs/heads/proposal").decode().split() != [
            candidate, base]:
        raise PublishError("The bundled commit or its parent differs from the reviewed proposal.")
    patch = improve_review.patch_bytes(temp, base, candidate)
    if hashlib.sha256(patch).hexdigest() != review["patch_sha256"]:
        raise PublishError("The bundled changes differ from the reviewed patch.")


def _tip(client, repo, branch, *, missing=False):
    result = client.api(f"repos/{repo}/git/ref/heads/{branch}", missing=missing)
    if result is None and missing:
        return None
    if (result["ref"] != f"refs/heads/{branch}" or result["object"]["type"] != "commit"
            or not re.fullmatch("[a-f0-9]{40}", result["object"]["sha"])):
        raise PublishError("GitHub returned an unexpected branch reference.")
    return result["object"]["sha"]


def _head_repo(client, upstream, login, *, create):
    owner, name = upstream.split("/")
    if owner.lower() == login.lower():
        return upstream
    target = f"{login}/{name}"
    fork = client.api("repos/" + target, missing=True)
    if fork is None:
        if not create:
            raise PublishError("The prior PR's fork is missing. Inspect it before retrying.")
        client.api(f"repos/{upstream}/forks", {"default_branch_only": True})
        for delay in (1, 2, 4, 8):
            time.sleep(delay)
            fork = client.api("repos/" + target, missing=True)
            if fork is not None:
                break
        else:
            raise PublishError("Fork creation still pending. Wait and retry.")
    _validate_fork(fork, target, upstream)
    return target


def _validate_fork(fork, target, upstream):
    if (fork["full_name"].lower() != target.lower() or fork["fork"] is not True
            or fork["parent"]["full_name"].lower() != upstream.lower()
            or type(fork["private"]) is not bool or fork["private"] is not fork["parent"]["private"]):
        raise PublishError(f"Expected a direct fork of {upstream} with matching visibility at {target}.")


def _proposal(review, agent, login, references=None):
    # Include only host-approved references. Agent-written prose stays in the diff.
    rules = []
    for change in ("added", "modified", "removed"):
        ids = review["rules"][change]
        if not isinstance(ids, list) or not all(re.fullmatch(r"R[0-9]{3,6}", rid) for rid in ids):
            raise PublishError("Invalid reviewed rule IDs.")
        rules.append(f"- {change.title()}  " + (", ".join(ids) or "none"))
    base, candidate = review["base_commit"], review["candidate_commit"]
    tier, n = review["tier"], review["total_cases"]
    counts = [review[key] for key in ("wins", "ties", "losses")]
    if not all(type(v) is int and v >= 0 for v in counts) or sum(counts) != n:
        raise PublishError("Invalid paired counts.")
    title = f"Archive experiment after a {n:,}-case host review ({review['delta']:+.6f})"
    if agent in ("Hub trial", "local trial"):
        attribution = f"Submitted by `{login}` from the Harbor trial referenced below."
    elif agent == "exported proposal":
        attribution = f"Submitted by `{login}` from an exported proposal."
    else:
        attribution = f"Submitted by `{login}` with Harbor agent `{agent}`. The agent proposed the candidate."
    body = [
        "## Starting point", "",
        attribution,
        f"Based on community commit `{base}`. Reviewed candidate `{candidate}`.",
        f"Patch SHA-256 `{review['patch_sha256']}`.", "",
        "## Legacy catalog differences (optional)", "", *rules, "",
        "Review the experiment's `submission/RULES.md` for assumptions, limitations and sources.",
        "", "## Public development evidence", "",
        "| Tier | Mean fixed TM-score | Valid on both sides | Wins / ties / losses | Median runtime |",
        "| --- | --- | --- | --- | --- |",
        f"| {tier} · {n} | {review['base_score']:.6f} → {review['candidate_score']:.6f} | 100% | "
        f"{counts[0]} / {counts[1]} / {counts[2]} | {review['base_median_runtime_sec']:.3f}s → "
        f"{review['candidate_median_runtime_sec']:.3f}s |", "",
        "The host reviewed the local candidate bundle. Actions independently checks the archived program "
        "against the frozen round baseline. Only a separate promotion PR can update the official predictor.",
        "Review the rule explanations, attribution, licensing and regressions before archival.",
    ]
    if "parents" in review:
        parents, start = review["parents"], review["start_commit"]
        if (not isinstance(parents, list) or not parents or start not in [base, *parents]
                or any(not isinstance(x, str) or not re.fullmatch("[a-f0-9]{40}", x) for x in parents)):
            raise PublishError("Invalid experiment ancestry.")
        body.extend(["", "## Archived inputs", "", f"Exploration start `{start}`",
                     *(f"- `{oid}`" for oid in parents)])
    if "reference_prs" in review:
        from tools import pr_inputs
        sources = pr_inputs.validate_records(review["reference_prs"])
        body += ["", "## Read-only PR sources", "",
                 "These snapshots were available for inspection. Access alone gives no credit.", ""]
        for item in sources:
            n, head = item["number"], item["head_commit"]
            body.append(f"- [#{n} @ `{head}`](https://github.com/{trial_links.PROJECT}/pull/{n}/commits/{head}) "
                        f"· submission `{item['submission_sha256']}`")
    body += ["", "## Integration review", "",
             "Identify any reused or replaced behavior, original authors, and the test that distinguishes "
             "alternatives. Report untested comparisons explicitly. Record research credit separately."]
    if "research_task" in review:
        from tools import community
        community.task_prompt(review["research_task"])
        body.extend(["", f"Community research task `{review['research_task']}`"])
    if "harbor" in review:
        body.extend(["", trial_links.markdown(review)])
    if references is not None:
        body.extend(["", research_refs.section(research_refs.record(review, references))])
    return title, "\n".join(body)


def publish(repo: Path, review: dict, *, bundle: Path, agent: str,
            upstream="zhoubay/hack-af", client=None, references=None) -> dict:
    """Accept only a fresh in-memory host review. No agent reports or cached approvals."""
    try:
        if (not re.fullmatch(_LOGIN + r"/[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}", upstream)
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._ /:+-]{0,99}", agent)):
            raise PublishError("Expected a GitHub owner/repository and a short agent name.")
        if review["eligible"] is not True or not improve_review.eligible(review):
            raise PublishError("A passing full 1,000-case host review is required.")
        if references is not None:
            research_refs.check(repo, review["research_task"], review["base_commit"], references)
        with TemporaryDirectory(prefix="hack-af-publish-") as directory:
            temp = Path(directory)
            _verify_bundle(repo, bundle, temp, review)
            return _submit(client or GitHub(), temp, review, upstream, agent, references)
    except (KeyError, TypeError, ValueError, AttributeError, subprocess.SubprocessError):
        raise PublishError("Invalid host review or unexpected GitHub response.") from None


def archive_identity(client, repo, head, review):
    """Recover the first ID from a pinned commit, not the mutable PR body."""
    if not re.fullmatch("[0-9a-f]{40}", head):
        raise ValueError("Invalid experiment commit")
    commit = client.api(f"repos/{repo}/git/commits/{head}")
    match = re.fullmatch(r"Archive experiment ([0-9]{8}-[0-9a-f]{8}) for round ([0-9]{6})\n\n"
                         r"Reviewed candidate ([0-9a-f]{40})\nPatch SHA-256 ([0-9a-f]{64})\n?",
                         commit["message"])
    if (commit["sha"] != head or [p["sha"] for p in commit["parents"]] != [review["base_commit"]]
            or not match or match[3] != review["candidate_commit"] or match[4] != review["patch_sha256"]):
        raise ValueError("Unexpected experiment commit")
    rounds.experiment_path(match[1])
    return match[1], match[2]


def archive_line(repo, head, identifier, number):
    path = rounds.experiment_path(identifier)
    return (f"Archive [experiment {identifier}](https://github.com/{repo}/tree/{head}/{path}) "
            f"for round {number}. Official predictor unchanged.")


def _submit(client, temp, review, upstream, agent, references=None):
    from tools import submit

    base, candidate = review["base_commit"], review["candidate_commit"]
    try:
        number, frozen = rounds.current(temp, base)
    except ValueError as exc:
        raise PublishError("Automatic submission needs an open round on the current dev.") from exc
    # The stable branch key keeps trial links, retry discovery and local
    # measurement receipts tied to the candidate. Only the archive is pushed.
    branch = "harbor/" + candidate
    pulls = f"repos/{upstream}/pulls"

    def check_dev():
        if _tip(client, upstream, dev_branch.TARGET) != base:
            raise PublishError("Upstream dev moved. Review again against the new base.")

    login = client.api("user")["login"]
    if not re.fullmatch(_LOGIN, login):
        raise PublishError("Expected a GitHub user login.")
    title, body = _proposal(review, agent, login, references)
    check_dev()
    head = f"{login}:{branch}"

    def history():
        # Filtering by base would hide retargeted PRs. Two matches already block reuse.
        query = urlencode({"head": head, "state": "all", "per_page": 2})
        matches = client.api(pulls + "?" + query)
        if not isinstance(matches, list) or len(matches) > 1:
            raise PublishError("Unexpected results looking up the PR. Check it manually.")
        return matches

    prior = history()
    head_repo = _head_repo(client, upstream, login, create=not prior)
    tip = _tip(client, head_repo, branch, missing=True)
    if tip is None:
        if prior:
            raise PublishError("The topic branch disappeared. Refusing to overwrite it.")
        identifier = submit.new_identifier()
    else:
        try:
            identifier, previous_round = archive_identity(client, head_repo, tip, review)
        except (ValueError, KeyError, TypeError, PublishError):
            raise PublishError("The topic branch changed. Refusing to overwrite it.") from None
        if previous_round != number:
            raise PublishError("This branch belongs to another round.")
    archive = submit.from_review(temp, review, identifier, number, frozen)
    title = f"Round {number} · {identifier} · {title}"
    body = archive_line(head_repo, archive, identifier, number) + "\n\n" + body
    if tip is None:
        check_dev()
        client.push(temp, head_repo, branch, archive)
        tip = _tip(client, head_repo, branch)
    if tip != archive:
        raise PublishError("The topic branch changed or disappeared. Refusing to overwrite it.")
    check_dev()
    if not prior:
        # Another publisher may have finished while we prepared or checked the branch.
        prior = history()
    pr = prior[0] if prior else client.api(pulls, {
        "base": dev_branch.TARGET, "head": branch if head_repo == upstream else head,
        "title": title, "body": body, "maintainer_can_modify": False,
    })
    pr_number = pr["number"]
    if (pr["state"] != "open" or type(pr_number) is not int or pr_number < 1
            or pr["base"]["repo"]["full_name"].lower() != upstream.lower()
            or pr["base"]["ref"] != dev_branch.TARGET or pr["base"]["sha"] != base
            or pr["head"]["repo"]["full_name"].lower() != head_repo.lower()
            or pr["head"]["ref"] != branch or pr["head"]["sha"] != archive):
        raise PublishError("Closed or mismatched PR. Inspect the branch and PR before retrying.")
    if references is not None:
        if (pr["user"]["login"].lower() != login.lower()
                or research_refs.published(pr["body"]) != research_refs.record(review, references)):
            raise PublishError("PR references differ. Inspect the existing PR before retrying.")
    if prior and "harbor" in review:
        trial_links.associate(client, upstream, pr, login, review)
    return {"url": f"https://github.com/{upstream}/pull/{pr_number}", "number": pr_number,
            "head_repo": head_repo, "branch": branch, "base_branch": dev_branch.TARGET,
            "base": base, "candidate": candidate, "experiment_commit": archive,
            "experiment": identifier, "round": number,
            "created": not prior}
