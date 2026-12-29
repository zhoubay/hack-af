"""Share exact experimental commits via create-only annotated tags on the trusted host."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools import attempts, improve_publish, improve_review, paired, replay, tiers, trial_links
from tools.attempts import require
from tools.improve_contract import _oid, reward

PREFIX = "refs/tags/exp/"
REMOTE = "https://github.com/zhoubay/hack-af.git"
DEV = "refs/heads/dev"
TAG = re.compile(PREFIX + r"([0-9a-f]{40})/([0-9a-f]{64})")
_git = improve_review._git


def _remote(work, remote, action, *args):
    # Never resolve a remote name, use a URL rewrite or send a token to a fork.
    # A local bare repo is injectable in tests only, never from the CLI.
    token = None
    if remote is None or isinstance(remote, str):
        token = os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN")
        require(token, "Set GH_TOKEN or GITHUB_TOKEN on the trusted host.")
        require(remote is None or re.fullmatch(improve_publish._LOGIN, remote), "Invalid fork owner")
        url = REMOTE if remote is None else f"https://github.com/{remote}/hack-af.git"
    else:
        require(isinstance(remote, Path) and remote.is_dir(), "Expected a local test repository")
        url = str(remote.resolve())
    flags = {
        "fetch": ["--quiet", "--no-tags", "--no-recurse-submodules"],
        "push": ["--no-verify", "--no-follow-tags", "--recurse-submodules=no"],
        "ls-remote": ["--refs"],
    }[action]
    if action == "fetch" and remote is None and "*" in args[0]:
        flags.append("--filter=tree:0")
    return improve_publish._git(work, "-c", "fetch.fsckObjects=true", action, *flags, url, *args,
                                token=token)


def _refs(work, remote):
    refs = _remote(work, remote, "ls-remote", DEV, PREFIX + "*")
    index, tip = {}, None
    for line in refs.splitlines():
        obj, name = line.decode().split("\t")
        if name == DEV:
            tip = obj
        elif m := TAG.fullmatch(name):
            require(m[2] not in index and _oid(obj), "Conflicting experiment IDs")
            index[m[2]] = (m[1], name, obj)
    return tip, index


def _inventory(work, remote):
    require(remote is None or isinstance(remote, Path), "Use the official archive")
    _git(work, "init", "--quiet", "--bare", "--template=")
    tip, index = _refs(work, remote)
    require(_oid(tip), "Missing official dev")
    return tip, index


def _fork(author, remote, fork):
    require(re.fullmatch(improve_publish._LOGIN, author), "Invalid fork owner")
    if remote is not None:
        require(isinstance(fork, Path), "Expected a separate local test fork")
        return fork
    require(fork is None and author.lower() != "zhoubay", "Use a contributor's direct fork")
    target = f"{author}/hack-af"
    client = improve_publish.GitHub()
    data = client.api("repos/" + target)
    improve_publish._validate_fork(data, target, trial_links.PROJECT)
    return author


def _baseline(work, repo, tip):
    try:
        _git(work, "fetch", "--quiet", "--no-tags", str(repo.resolve()), tip + ":" + DEV)
    except ValueError:
        raise ValueError("Fetch official dev in this full clone before using experiments.") from None
    require(_git(work, "rev-parse", "--is-shallow-repository").strip() == b"false",
            "Use a full trusted clone")
    return set(_git(work, "rev-list", "--first-parent", tip).decode().split())


def _bounded(work, oid, kind, limit):
    require(int(_git(work, "cat-file", "-s", oid)) <= limit, "Oversized archived object")
    raw = _git(work, "cat-file", kind, oid)
    _inspect(raw)
    return raw


def _inspect(raw):
    raw.decode("utf-8")
    require(b"\0" not in raw and not replay.SENSITIVE.search(raw),
            "Possible credential or binary data in commit. Do not publish.")


def _scope(work, candidate, line):
    """Inspect Git objects only. A push also publishes the commit message, identities and ancestry."""
    require(_oid(candidate) and _git(work, "cat-file", "-t", candidate).strip() == b"commit",
            "Expected a full commit SHA")
    raw = _bounded(work, candidate, "commit", 64 << 10)
    parents = [row[7:].decode() for row in raw.split(b"\n\n", 1)[0].splitlines()
               if row.startswith(b"parent ")]
    require(len(parents) == 1 and parents[0] in line and candidate not in line,
            "Publish one experimental commit directly atop an official dev first parent")
    base = parents[0]
    raw_changes = _git(work, "diff-tree", "-r", "-z", "--no-renames", "--no-commit-id",
                       "--raw", "--no-abbrev", base, candidate, "--")
    changes = raw_changes.rstrip(b"\0").split(b"\0") if raw_changes else []
    require(len(changes) <= 2 * (2 * 256 + 33) and not len(changes) % 2,
            "Expected a bounded experiment")
    tests, paths = set(), []
    for meta, name in zip(changes[::2], changes[1::2]):
        _, new, _, oid, status = meta.split()
        path = name.decode("ascii")
        paths.append(path)
        if path.startswith("submission/") or path == "rules/catalog.json":
            continue
        require(status == b"A" and new == b"100644"
                and re.fullmatch(r"tests/test_[A-Za-z0-9_]+\.py", path)
                and path.lower() not in tests and len(tests) < 32,
                "Only submission, catalog and new standalone tests may change")
        tests.add(path.lower())
        _bounded(work, oid.decode(), "blob", 64 << 10)
    if tests:
        existing = _git(work, "ls-tree", "-r", "--name-only", base, "--", "tests/")
        require(tests.isdisjoint(existing.decode().lower().splitlines()), "Existing test name")
    files = _files(work, candidate)
    patch = improve_review.patch_bytes(work, base, candidate)
    require(len(patch) <= replay.MAX_PATCH and b"\nGIT binary patch\n" not in patch
            and not replay.SENSITIVE.search(patch), "Unsafe experimental patch")
    return base, sha256(patch).hexdigest(), raw.decode(), paths, files


def _files(work, commit):
    # Bound the whole submission before reading any blobs. Never check out or execute it.
    tree = _git(work, "ls-tree", "-r", "-l", "-z", commit, "--", "submission", "rules/catalog.json")
    objects, size = {}, 0
    for row in tree.rstrip(b"\0").split(b"\0"):
        meta, name = row.split(b"\t", 1)
        mode, kind, oid, length = meta.split()
        path = name.decode("ascii")
        require(mode in (b"100644", b"100755") and kind == b"blob" and len(objects) < 257,
                "Expected bounded regular files")
        if path == "rules/catalog.json":
            require(int(length) <= 256 << 10, "Oversized optional catalog")
        else:
            require(path == "submission/RULES.md" or (
                path.startswith("submission/") and path.count("/") <= 8
                and path.endswith((".py", ".json"))
                and all(re.fullmatch("[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", p) for p in path.split("/"))),
                "Unexpected submission path")
            size += int(length)
            require(size <= 1 << 20, "Submission exceeds 1 MiB")
        objects[path] = oid, int(length)
    raw = _git(work, "cat-file", "--batch", data=b"".join(oid + b"\n" for oid, _ in objects.values()))
    files, offset = {}, 0
    for path, (oid, length) in objects.items():
        header = oid + b" blob " + str(length).encode() + b"\n"
        require(raw.startswith(header, offset), "Invalid Git blob response")
        start = offset + len(header)
        offset = start + length + 1
        files[path] = raw[start:start + length]
        _inspect(files[path])
    require(all(files.get(name, b"").strip() for name in
                ("submission/RULES.md", "submission/predict.py")), "Missing submission")
    return files


def _read(path, limit):
    path = path.absolute()
    info = path.lstat()
    require(path.resolve(strict=True) == path and stat.S_ISREG(info.st_mode) and info.st_nlink == 1,
            "Use an unlinked regular host file")
    with path.open("rb") as stream:
        require(os.path.samestat(info, os.fstat(stream.fileno())), "Host file changed")
        raw = stream.read(limit + 1)
    require(0 < len(raw) <= limit, "Empty or oversized host file")
    return raw


def submission_digest(files):
    """Hash the bounded Git source bytes in the same order as freeze_submission."""
    digest = sha256()
    for name, content in sorted(files.items()):
        if name.startswith("submission/"):
            digest.update(name.removeprefix("submission/").encode() + b"\0"
                          + len(content).to_bytes(8, "big") + content)
    return digest.hexdigest()


def _check_source(source, files):
    catalog = files.get("rules/catalog.json")
    require(source["submission_sha256"] == submission_digest(files)
            and source["catalog_sha256"] == (None if catalog is None else sha256(catalog).hexdigest()),
            "Comparison fingerprints differ from the archived code")


def _measurement(work, path, base, candidate, files, review):
    raw = _read(path, 8 << 20)
    data = paired._json(raw.decode())
    sources = data["sources"]
    require(data["candidate_parents"] == [base] and sources["base"]["commit"] == base
            and sources["candidate"]["commit"] == candidate, "Comparison belongs to another commit")
    _check_source(sources["candidate"], files)
    _check_source(sources["base"], _files(work, base))
    if review is not None:
        require(sources == review["sources"], "Review source mismatch")
    if data["mode"] == "check":
        require("scores" not in data and (review is None or review["status"] == "checked"),
                "Unexpected scores on a static check")
        return {"status": "checked"}
    require(data["mode"] == "development", "Expected a public comparison")
    scores, tier = data["scores"], data["tier"]
    for side in ("base", "candidate"):
        require(scores[side]["submission_sha256"] == sources[side]["submission_sha256"],
                "Score fingerprint mismatch")
    measured = improve_review._measure(data, tier)
    if review is not None:
        require(review["tier"] == tier and all(review[key] == value for key, value in measured.items()),
                "Review metrics differ from the paired comparison")
    return dict(measured, tier=tier, settings=paired._settings(scores["settings"]),
                comparison_sha256=sha256(raw).hexdigest())


def _check_measurement(m):
    if m["status"] in ("checked", "failed", "unmeasured"):
        require(set(m) == {"status"}, "No scores allowed for an unmeasured attempt")
        return
    require(set(m) == {"status", "tier", "total_cases", "base_score", "candidate_score",
                       "base_valid_rate", "candidate_valid_rate", "delta", "reward", "settings",
                       "wins", "ties", "losses", "base_median_runtime_sec",
                       "candidate_median_runtime_sec", "comparison_sha256"})
    n = tiers.SIZES[m["tier"]]
    gain = reward(m["base_score"], m["candidate_score"], m["base_valid_rate"], m["candidate_valid_rate"])
    status = "improved" if gain else "no_improvement"
    if m["base_valid_rate"] != 1 or m["candidate_valid_rate"] != 1:
        status = "invalid"
    require(m["status"] == status and type(m["total_cases"]) is int and m["total_cases"] == n
            and type(m["delta"]) in (float, int) and m["delta"] == m["candidate_score"] - m["base_score"]
            and type(m["reward"]) in (float, int) and m["reward"] == gain
            and all(type(m[k]) is int and 0 <= m[k] <= n for k in ("wins", "ties", "losses"))
            and m["wins"] + m["ties"] + m["losses"] == n
            and -m["losses"]/n - 1e-12 <= m["delta"] <= m["wins"]/n + 1e-12
            and re.fullmatch("[0-9a-f]{64}", m["comparison_sha256"]), "Inconsistent measurement")
    for side in ("base", "candidate"):
        rate = m[side + "_valid_rate"]
        require(rate == round(n * rate) / n and m[side + "_score"] <= rate + 1e-12
                and paired._numeric(m[side + "_median_runtime_sec"], sys.float_info.max))
    settings = paired._settings(m["settings"])
    require(settings == m["settings"] and all(re.fullmatch("[A-Za-z0-9_.-]{1,64}", settings[key])
            for key in ("dataset_version", "evaluator_version")), "Unexpected environment")


def _validate(row, index):
    require(set(row) == {"format", "author", "summary", "candidate_commit", "base_commit", "parents",
                         "start_commit", "patch_sha256", "source", "measurement", "run", "consent",
                         "combined_commits", "parent_experiments"}
            and row["format"] == "hack-af-experiment-v1"
            and row["consent"] in ("archive-exact-commit", "fork-and-upstream")
            and re.fullmatch(improve_publish._LOGIN, row["author"])
            and row["source"] in ("commit", "review", "local", "uploaded", "hosted")
            and (row["run"] is None or re.fullmatch(r"[0-9a-f]{64}", row["run"]))
            and _oid(row["candidate_commit"]) and _oid(row["base_commit"])
            and row["base_commit"] != row["candidate_commit"]
            and re.fullmatch("[0-9a-f]{64}", row["patch_sha256"]), "Malformed experiment")
    if row["summary"] or row["measurement"]["status"] == "failed":
        attempts._line(row["summary"])
    else:
        require(row["summary"] == "")
    if row["patch_sha256"] == sha256(b"").hexdigest():
        require(row["measurement"]["status"] != "unmeasured",
                "An unchanged control needs a recorded check, measurement or failure")
    parents, ids, combined = row["parents"], row["parent_experiments"], row["combined_commits"]
    require(type(parents) is list and len(parents) <= 8 and all(map(_oid, parents))
            and len(set(parents)) == len(parents) and type(ids) is list and len(ids) == len(parents)
            and all(key in index and index[key][0] == sha for key, sha in zip(ids, parents))
            and (row["candidate_commit"] not in parents or
                 (row["source"] != "commit" and row["measurement"].get("comparison_sha256")
                  and sha256(attempts.encode(row)).hexdigest() not in ids))
            and type(combined) is list and combined == parents[:len(combined)]
            and row["start_commit"] == (combined[0] if combined else row["base_commit"]),
            "Provide distinct archived parent SHAs and a matching start commit")
    _check_measurement(row["measurement"])


def _tag(row):
    raw = attempts.encode(row)
    key = sha256(raw).hexdigest()
    candidate = row["candidate_commit"]
    name = f"exp/{candidate}/{key}"
    # Stable bytes make concurrent retries publish exactly the same Git object.
    header = (f"object {candidate}\ntype commit\ntag {name}\n"
              "tagger hack-af archive <archive@hack-af.invalid> 0 +0000\n\n")
    return key, "refs/tags/" + name, header.encode() + raw


def _records(work, index, keys, *, official=None):
    objects = "".join(index[k][2] + "\n" for k in keys).encode()
    headers = _git(work, "cat-file", "--batch-check", data=objects).splitlines()
    for key, line in zip(keys, headers, strict=True):
        oid, kind, size = line.decode().split()
        require(oid == index[key][2] and kind == "tag" and int(size) <= attempts.LIMIT,
                "Expected a bounded annotated experiment tag")
    raw = _git(work, "cat-file", "--batch", data=objects)
    offset, result = 0, []
    for key, line in zip(keys, headers):
        start = offset + len(line) + 1
        end = start + int(line.split()[2])
        data, offset = raw[start:end], end + 1
        row = attempts.decode(data.split(b"\n\n", 1)[-1])
        _validate(row, index if official is None else official)
        require(_tag(row) == (key, index[key][1], data), "Tag metadata or experiment digest changed")
        result.append(dict(row, id=key))
    return result


def list_records(repo: Path, *, remote=None):
    """Fetch the tag index in one batch. Discovery metadata is never promotion evidence."""
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        _, index = _inventory(work, remote)
        if not index:
            return []
        # No checkout. Use a tree-less transfer on GitHub even for large archives.
        _remote(work, remote, "fetch", PREFIX + "*:" + PREFIX + "*")
        return _records(work, index, sorted(index))


def fetch(repo: Path, key: str, *, remote=None):
    """Verify one experiment, retaining its objects without touching branches, index or working tree."""
    require(isinstance(key, str) and (_oid(key) or re.fullmatch("[a-f0-9]{64}", key)),
            "Use a full candidate SHA or experiment ID")
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        tip, index = _inventory(work, remote)
        if _oid(key):
            key = min((k for k, (c, _, _) in index.items() if c == key), default=None)
        require(key in index, "Unknown experiment")
        candidate, ref, obj = index[key]
        line = _baseline(work, repo, tip)
        _remote(work, remote, "fetch", ref + ":" + ref)
        require(_git(work, "rev-parse", ref).decode().strip() == obj, "Experiment moved during fetch")
        row, = _records(work, index, [key])
        base, digest, _, _, _ = _scope(work, candidate, line)
        require(row["base_commit"] == base and row["patch_sha256"] == digest,
                "Experiment commit, baseline or patch changed")
        # Transfer only the verified tag and its bounded changes. Do not refresh FETCH_HEAD.
        pack = _git(work, "pack-objects", "--stdout", "--revs", data=f"{obj}\n^{base}\n".encode())
        _git(repo, "index-pack", "--stdin", data=pack)
        local = "refs/hack-af/experiments/" + key
        try:
            _git(repo, "update-ref", local, obj, "0" * 40)
        except ValueError:
            require(_git(repo, "rev-parse", local).decode().strip() == obj, "Conflicting local tag")
        return row


def _release(work, target, index, row, header, paths, confirm, show_patch, *, relay=False):
    key, ref, tag = _tag(row)
    result = dict(record=dict(row, id=key), ref=ref,
                  destination="fork" if not relay and row["consent"] == "fork-and-upstream" else "official")
    if confirm is None:
        if show_patch:
            result["diff"] = improve_review.patch_bytes(work, row["base_commit"],
                                                        row["candidate_commit"]).decode()
        return dict(result, status="preview", confirm=key, commit_metadata=header, changed_paths=paths,
                    disclosure="Publishing shares the complete commit, identities, emails and diff.")
    require(confirm == key, "Preview the precise commit and measurement before publishing")
    if not isinstance(target, Path):
        actor = improve_publish.GitHub().api("user")["login"]
        require(actor.lower() == ("zhoubay" if relay else row["author"].lower()),
                "Authenticated account does not match the publisher")
    obj = _git(work, "mktag", data=tag).decode().strip()
    if key in index:
        require(index[key] == (row["candidate_commit"], ref, obj),
                "Refusing to overwrite an existing experiment")
        return dict(result, status="existing")
    try:
        _remote(work, target, "push", obj + ":" + ref)
    except improve_publish.PublishError:
        # A concurrent writer may have published exactly the same object.
        if _remote(work, target, "ls-remote", ref).decode().split() != [obj, ref]:
            raise
        return dict(result, status="existing")
    require(_remote(work, target, "ls-remote", ref).decode().split() == [obj, ref],
            "Publication unconfirmed. Retry with the same digest.")
    return dict(result, status="published")


def relay(repo: Path, key: str, *, author, confirm=None, show_patch=False, remote=None, fork=None):
    """Import only a contributor's exact tag, after independent inspection and explicit owner consent."""
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        tip, official = _inventory(work, remote)
        source = _fork(author, remote, fork)
        _, index = _refs(work, source)
        require(key in index, "Unknown experiment ID on the author's fork")
        candidate, ref, obj = index[key]
        line = _baseline(work, repo, tip)
        _remote(work, source, "fetch", ref + ":" + ref)
        require(_git(work, "rev-parse", ref).decode().strip() == obj, "Fork tag moved during import")
        row, = _records(work, index, [key], official=official)
        row.pop("id")
        require(row["consent"] == "fork-and-upstream" and row["author"].lower() == author.lower(),
                "Missing fork author's explicit permission for upstream archival")
        base, digest, header, paths, _ = _scope(work, candidate, line)
        require(row["base_commit"] == base and row["patch_sha256"] == digest,
                "Fork commit, baseline or patch changed")
        return _release(work, remote, official, row, header, paths, confirm, show_patch, relay=True)


def publish(repo: Path, *, author, commit=None, review=None, parents=None, start_commit=None,
            comparison=None, failed=False, summary="", confirm=None, remote=None, via_fork=False,
            fork=None, show_patch=False):
    """Preview or publish a caller-approved commit. A saved review grants no release authority."""
    require((commit is None) != (review is None), "Choose one local commit or host review")
    require(not (failed and comparison), "Do not attach scores to a failed run")
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        tip, index = _inventory(work, remote)
        line = _baseline(work, repo, tip)
        host, source, run, ids, combined = None, "commit", None, None, None
        if review is not None:
            require(not (comparison or failed or parents is not None or start_commit),
                    "A review already binds the comparison and ancestry")
            host = paired._json(_read(review / "review.json", 1 << 20).decode())
            commit, source = host["candidate_commit"], "review"
            require(_oid(commit), "Missing reviewed commit")
            parents, start_commit = host.get("parents", []), host.get("start_commit")
            ids, combined = host.get("parent_experiments"), host.get("combined_commits")
            if "harbor" in host:
                info = trial_links.validated(host["harbor"], host["base_commit"])
                source = info["source"]
                run = sha256(attempts.encode(info)).hexdigest()
            comparison = review / "comparison/comparison.json"
            bundle = work / "candidate.bundle"
            bundle.write_bytes(_read(review / "candidate.bundle", 8 << 20))
            _git(work, "fetch", "--quiet", "--no-tags", str(bundle), "refs/heads/proposal")
            require(_git(work, "rev-parse", "FETCH_HEAD").decode().strip() == commit,
                    "Review and bundle differ")
        else:
            require(_oid(commit), "Use a full local commit SHA")
            _git(work, "fetch", "--quiet", "--no-tags", str(repo.resolve()), commit)
        base, digest, header, paths, files = _scope(work, commit, line)
        if host is not None:
            require(host["base_commit"] == base and host["patch_sha256"] == digest,
                    "Review patch or parent mismatch")
        measured = (_measurement(work, comparison, base, commit, files, host) if comparison else
                    {"status": "failed" if failed else "unmeasured"})
        parents = [] if parents is None else parents
        start_commit = base if start_commit is None else start_commit
        if ids is None:
            ids = [min((k for k, (oid, _, _) in index.items() if oid == parent), default=None)
                   for parent in parents]
        if combined is None:
            combined = [] if start_commit == base else [start_commit]
        row = dict(format="hack-af-experiment-v1", author=author, summary=summary,
                   candidate_commit=commit, base_commit=base, parents=parents,
                   start_commit=start_commit, parent_experiments=ids, combined_commits=combined,
                   patch_sha256=digest, source=source, run=run, measurement=measured,
                   consent="fork-and-upstream" if via_fork else "archive-exact-commit")
        _validate(row, index)
        if via_fork:
            remote = _fork(author, remote, fork)
            _, index = _refs(work, remote)
        return _release(work, remote, index, row, header, paths, confirm, show_patch)


def main():
    parser = argparse.ArgumentParser(prog="hack-af experiments", description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("list", help="Discover unverified community measurements")
    sub.add_parser("fetch", help="Verify and import an ID or candidate SHA").add_argument("key")
    p = sub.add_parser("publish", allow_abbrev=False, help="Preview or explicitly archive a commit")
    relay_parser = sub.add_parser("import", allow_abbrev=False, help="Owner import from a consenting fork")
    relay_parser.add_argument("key", help="Exact experiment ID on the author's fork")
    for command in (p, relay_parser):
        command.add_argument("--author", required=True, help="GitHub login of the consenting contributor")
        command.add_argument("--confirm", help="Publish only the exact SHA-256 returned by preview")
        command.add_argument("--show-patch", action="store_true", help="Include the raw diff in the local preview")
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("--commit", help="Full local SHA, one commit directly on dev")
    target.add_argument("--review", type=Path, help="Host review directory containing candidate.bundle")
    p.add_argument("--via-fork", action="store_true", help="Publish in my direct fork and consent to owner import")
    p.add_argument("--summary", default="", help="Short public hypothesis or failure explanation")
    p.add_argument("--parent", dest="parents", action="append", help="Archived candidate SHA, repeatable")
    p.add_argument("--start-commit", help="Initial candidate among the selected parents")
    p.add_argument("--comparison", type=Path, help="Paired comparison.json for a local commit")
    p.add_argument("--failed", action="store_true", help="Unscored failure, requires --summary")
    args = vars(parser.parse_args())
    action = args.pop("action")
    try:
        result = {"list": list_records, "fetch": fetch, "publish": publish, "import": relay}[action](ROOT, **args)
    except (ValueError, OSError, RuntimeError, KeyError, TypeError, AttributeError,
            OverflowError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
