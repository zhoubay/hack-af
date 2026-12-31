"""Review experiment and round changes from Git objects, never from the PR checkout."""
from __future__ import annotations

from datetime import date
from pathlib import Path, PurePosixPath
import re
from typing import NamedTuple

from tools import paired, revisions, tiers
from tools.attempts import encode, require

EXPERIMENTS = "records/experiments"
ROUNDS = "records/rounds"
# Keep the complete relative path at most 180 ASCII characters. A Windows
# checkout without long path support also needs room for the clone directory.
MAX_PACKAGE_PATH = 180 - len(f"{EXPERIMENTS}/YYYYMMDD-xxxxxxxx/")
TEST = re.compile(r"tests/test_predictor_[a-zA-Z0-9_]+\.py")
RULES = ("rules/catalog.json", "rules/provenance.md", "rules/README.md")
# The benchmark tree includes the public data, the pinned Dockerfiles, NumPy
# lockfile, compiler, runner and scorer. Keep unrelated engineering out of the key.
EVALUATOR = (
    "benchmark", "benchmark.sha256", "Makefile", ".github/workflows/compare.yml",
    "tools/compare.py", "tools/paired.py", "tools/tiers.py", "tools/revisions.py",
    "tools/rounds.py", "tools/round_scores.py", "tools/round_runtime.py", "tools/evidence.py",
)
_git = revisions._git


class Blob(NamedTuple):
    mode: str
    oid: str
    size: int


def experiment_path(identifier):
    require(isinstance(identifier, str) and re.fullmatch(r"[0-9]{8}-[a-f0-9]{8}", identifier),
            "Expected YYYYMMDD and eight lowercase hex digits")
    date.fromisoformat(identifier[:8])
    return f"{EXPERIMENTS}/{identifier}"


def entries(repo, revision, *paths):
    raw = _git(repo, "ls-tree", "-rzl", revision, "--", *paths)
    result = {}
    for row in raw.split(b"\0")[:-1]:
        meta, path = row.split(b"\t", 1)
        mode, kind, oid, size = meta.decode("ascii").split()
        require(kind == "blob" and mode in ("100644", "100755"), "Expected regular files only")
        result[path.decode("utf-8")] = Blob(mode, oid, int(size))
    return result


def _json(repo, item):
    require(item and item.mode == "100644" and item.size <= 32 << 10, "Missing or oversized record")
    data = paired._json(_git(repo, "cat-file", "blob", item.oid).decode())
    require(isinstance(data, dict), "Expected a JSON object")
    return data


def trees(repo, oid, *paths):
    result = {}
    for row in _git(repo, "ls-tree", "-z", oid, "--", *paths).split(b"\0")[:-1]:
        meta, path = row.split(b"\t", 1)
        mode, _, sha = meta.decode("ascii").split()
        require(mode in ("040000", "100644", "100755"), "Invalid round input")
        result[path.decode()] = sha
    return result


def manifest(repo, base):
    """Capture the official Git tree and reproducible build inputs on opening day."""
    from tools import compare

    pins = trees(repo, base, "submission", *EVALUATOR)
    program = pins.pop("submission", None)
    require(program and pins.keys() == set(EVALUATOR), "Missing official predictor or evaluation inputs")
    return dict(format=1, base=base, submission=program, evaluator=pins, split="development",
                cases=tiers.SIZES["full"], index_sha256=compare.install_dev.INDEX,
                seed=compare.SEED, timeout_sec=compare.TIMEOUT, platform="linux/amd64")


def latest(repo, base):
    paths = _git(repo, "ls-tree", "-z", "--name-only", base, "--", ROUNDS + "/")
    names = [p.decode().rsplit("/", 1)[1] for p in paths.split(b"\0")[:-1]]
    require(all(re.fullmatch("[0-9]{6}", n) for n in names), "Unexpected round directory")
    return max(names, default="000000")


def next_round(repo, base):
    name = f"{int(latest(repo, base)) + 1:06d}"
    require(len(name) == 6, "Round number out of range")
    return f"{ROUNDS}/{name}/round.json", encode(manifest(repo, base))


def open_record(repo, base):
    """Read the active pin from the trusted dev tree, including in a shallow checkout."""
    number = latest(repo, base)
    folder = f"{ROUNDS}/{number}"
    files = entries(repo, base, folder)
    require(f"{folder}/round.json" in files, "No round yet. Ask the maintainer to open one.")
    require(len(files) == 1, "This round has closed. Open the next round first.")
    frozen = _json(repo, files[f"{folder}/round.json"])
    # The public baseline commit stays fixed across unrelated dev merges.
    expected = manifest(repo, base)
    original = frozen.get("base")
    require(isinstance(original, str) and re.fullmatch("[0-9a-f]{40}", original)
            and encode(frozen) == encode(dict(expected, base=original)),
            "The official predictor or scoring conditions changed. Open a new round.")
    return number, frozen


def current(repo, base):
    number, frozen = open_record(repo, base)
    require(frozen == manifest(repo, frozen["base"]),
            "The official predictor or scoring conditions changed. Open a new round.")
    return number, frozen


def package_path(path):
    if len(path) > MAX_PACKAGE_PATH:
        return False
    if path.startswith("submission/"):
        return (path == "submission/RULES.md" or (
            path.count("/") <= 8 and path.endswith((".py", ".json"))
            and all(revisions.portable_component(p.encode()) for p in path.split("/")[1:])))
    return path in RULES or bool(TEST.fullmatch(path) and revisions.portable_component(path.split("/")[1].encode()))


def package(repo, oid, identifier, number):
    """Only one complete, bounded snapshot. Scores and PR numbers have no input field."""
    prefix = experiment_path(identifier) + "/"
    raw = entries(repo, oid, prefix)
    files = {k.removeprefix(prefix): v for k, v in raw.items()}
    note = _json(repo, files.pop("experiment.json", None))
    require(note.keys() == {"round", "method", "sources"} and note["round"] == number
            and isinstance(note["method"], str) and note["method"].strip()
            and isinstance(note["sources"], list) and note["sources"]
            and all(isinstance(s, str) and s.strip() for s in note["sources"]),
            "Expected this round, a method description and sources")
    require(all(package_path(k) for k in files) and len(files) <= 323
            and len({k.lower() for k in files}) == len(files)
            and sum(b.size for b in files.values()) <= 2 << 20,
            "Unexpected experiment file, name collision or oversized package")
    # A file-only snapshot cannot reproduce a Git tree containing empty directories.
    directories = _git(repo, "ls-tree", "-rdz", "--name-only", oid, "--", prefix)
    parents = {str(d) for name in raw for d in PurePosixPath(name).parents}
    require(all(p.decode() in parents for p in directories.split(b"\0")[:-1]),
            "Empty Git directories are not allowed in an experiment")
    # Match the packer's directory-inclusive entry limit, before creating a preview ref.
    paths = {p for p in files if p.startswith("submission/")}
    entries_in_program = paths | {str(d) for p in paths for d in PurePosixPath(p).parents
                                  if len(d.parts) > 1}
    require(len(entries_in_program) <= 256, "Too many files or directories in submission")
    require(len({p.lower() for p in entries_in_program}) == len(entries_in_program),
            "Name collision in submission")
    require("rules/catalog.json" not in files or files["rules/catalog.json"].size <= 256 << 10,
            "Catalog exceeds 256 KiB")
    require(sum(v.size for k, v in files.items() if k.startswith("submission/")) <= 1 << 20,
            "Submission exceeds 1 MiB")
    for name in ("submission/predict.py", "submission/RULES.md", *(p for p in files if TEST.fullmatch(p))):
        require(name in files and _git(repo, "cat-file", "blob", files[name].oid).strip(),
                f"Missing or empty {name}")
    return files


def official(repo, oid):
    return {p: b for p, b in entries(repo, oid, "submission", *RULES, "tests").items()
            if p.startswith("submission/") or p in RULES or TEST.fullmatch(p)}


def inherited_catalog(repo, dev, snapshot, frozen):
    """Recognize only exact official catalog blobs from this round's dev history."""
    path = "rules/catalog.json"
    blob = trees(repo, snapshot, path).get(path)
    if not blob:
        return False
    if blob == trees(repo, dev, path).get(path):
        return True
    # A newer maintenance PR may already have replaced the inherited catalog.
    # Never search commits reachable only through a PR's side branch.
    history = _git(repo, "rev-list", "--first-parent", f"{frozen}..{dev}", "--", path)
    return any(blob == trees(repo, oid, path).get(path) for oid in history.decode().split())


def selection(repo, base, identifier):
    """Bind the entire archived experiment but install only its submission."""
    number, _ = current(repo, base)
    files = package(repo, base, identifier, number)
    path = experiment_path(identifier)
    marker = f"{ROUNDS}/{number}/promotion.json"
    program = {p: b for p, b in files.items() if p.startswith("submission/")}
    return marker, encode(dict(experiment=identifier, tree=trees(repo, base, path)[path])), program


def changed(repo, base, candidate, *paths):
    changes = _git(repo, "diff-tree", "--no-commit-id", "--name-only", "--no-renames",
                   "-r", "-z", base, candidate, "--", *paths)
    return {p.decode() for p in changes.split(b"\0")[:-1]}


def _shared_archives(repo, dev, head, common):
    """A direct edit after concurrent merges may inherit archives from both sides."""
    def records(oid):
        # One entry per archive binds every nested blob and mode, including tests.
        rows = _git(repo, "ls-tree", "-z", oid, "--", EXPERIMENTS + "/").split(b"\0")[:-1]
        require(rows or not trees(repo, oid, EXPERIMENTS), "Invalid experiment directory")
        return set(rows)

    actual = records(head)
    return actual <= records(dev) and actual == set().union(*(records(base) for base in common))


def source_base(repo, dev, head, *, require_unique=False):
    """Find the official diff base, or None for a direct edit spanning multiple bases."""
    common = _git(repo, "merge-base", "--all", dev, head).decode().split()
    integrated = head in common
    if len(common) == 1 and not integrated:
        shared, = common
        # A test merge and the final merge can share the *proposal* as their
        # only merge base. Preserve a real direct edit on such a branch, but
        # never let that shared proposal hide the experiment in either merge.
        if shared == dev or not trees(repo, shared, EXPERIMENTS) or changed(repo, shared, head, "submission"):
            return shared, False
    require(not require_unique or len(common) == 1, "Multiple merge bases. Supply the source's exact diff base.")
    # No single dev commit represents all inherited archives in this case.
    # A sync alone has no direct edit and must still resolve its own experiment.
    if len(common) > 1 and all(changed(repo, base, head, "submission") for base in common):
        require(_shared_archives(repo, dev, head, common),
                "Local predictor edits must preserve the shared experiment archives")
        return None, False
    # A PR can have merged dev into its own branch, in which case head^1 is
    # the old proposal. Concurrent merges can even share both parents. Find
    # the last official first-parent commit included in the source history.
    newer = _git(repo, "rev-list", "--first-parent", "--parents", dev, "^" + head).splitlines()
    if newer:
        boundary = newer[-1].decode().split()[1:]
        require(boundary, "Fetch the full development history to identify this source")
        if boundary[0] != head:
            return boundary[0], integrated
    # An individual integration commit on dev itself is relative to dev^1.
    parents = revisions.parents(repo, head)
    return (parents[0] if parents else head), integrated


def experiment_plan(repo, ancestor, head):
    """Classify only the archive changes introduced by this source."""
    if not changed(repo, ancestor, head, EXPERIMENTS):
        return None
    plan = review(repo, ancestor, head)
    require(plan and plan["kind"] == "experiment", "Expected one experiment reference")
    return plan


def local_experiment(repo, dev, head):
    """Resolve local previews without treating a new dev archive as a branch deletion."""
    if dev == head or not (trees(repo, head, EXPERIMENTS) or trees(repo, dev, EXPERIMENTS)):
        return None
    ancestor, integrated = source_base(repo, dev, head)
    if ancestor is None:
        return None
    # Older dev merges (e.g. #13) stored study notes here before round
    # submissions existed. Only recognize them in already integrated history.
    if (integrated and not trees(repo, head, ROUNDS, "tools/rounds.py")
            and all(re.fullmatch(EXPERIMENTS + r"/pr-[1-9][0-9]*\.json", path)
                    for path in changed(repo, ancestor, head, EXPERIMENTS))):
        return None
    plan = experiment_plan(repo, ancestor, head)
    if plan and ancestor != dev:
        require(current(repo, dev) == (plan["number"], plan["frozen"]),
                "Review this experiment against its original round")
        path = experiment_path(plan["experiment"])
        existing = trees(repo, dev, path)
        require(integrated or not existing or existing == trees(repo, head, path),
                "This experiment ID already has a different archive on dev")
    return plan


def reference(repo, ancestor, head):
    """Resolve a predictor against its verified source base, never a guessed merge parent."""
    require(ancestor != head or not revisions.parents(repo, head), "Supply the source's original diff base")
    plan = experiment_plan(repo, ancestor, head)
    if not plan:
        return head
    return head + ":" + experiment_path(plan["experiment"])


def _review_paths(repo, base, candidate):
    """Check tree changes too. A recursive file diff silently omits empty Git trees."""
    raw = _git(repo, "diff-tree", "--no-commit-id", "--raw", "--no-abbrev", "--no-renames",
               "-r", "-t", "-z", base, candidate, "--")
    empty = _git(repo, "hash-object", "-t", "tree", "--stdin").strip()
    entries = iter(raw.split(b"\0")[:-1])
    paths = set()
    for header, path in zip(entries, entries, strict=True):
        before, after, old, new, _ = header.split()
        require(empty not in (old, new), "Empty Git directories are not allowed in a PR")
        # Intermediate tree entries merely summarize the file changes below.
        if before[1:] not in (b"000000", b"040000") or after not in (b"000000", b"040000"):
            paths.add(path.decode())
    return paths


def review(repo: Path, base: str, candidate: str, *, require_promotion=False):
    """Classify the net merge diff. Never derive permissions from labels or PR text."""
    paths = _review_paths(repo, base, candidate)
    for path in paths:
        if path == "records/studies" or path.startswith("records/studies/"):
            require(re.fullmatch(r"records/studies/pr-[1-9][0-9]*\.json", path)
                    and not trees(repo, base, path) and not trees(repo, base, path.replace("/studies/", "/experiments/")),
                    "Only new study notes are allowed. Existing studies are immutable.")
            files = entries(repo, candidate, path)
            require(path in files and files[path].mode == "100644" and files[path].size < 65536,
                    "Expected a bounded regular study record")
    experiments = {p for p in paths if p == EXPERIMENTS or p.startswith(EXPERIMENTS + "/")}
    rounds = {p for p in paths if p == ROUNDS or p.startswith(ROUNDS + "/")}
    predictor = any(p == "submission" or p.startswith("submission/") for p in paths)
    if experiments:
        require(paths == experiments, "An experiment PR may only add one experiment directory")
        identifier = min(experiments).removeprefix(EXPERIMENTS + "/").split("/", 1)[0]
        root = experiment_path(identifier)
        require(all(p.startswith(root + "/") for p in paths) and not trees(repo, base, root),
                "Only one new experiment is allowed. Archived experiments are immutable.")
        number, frozen = current(repo, base)
        package(repo, candidate, identifier, number)
        return dict(kind="experiment", number=number, experiment=identifier, frozen=frozen,
                    submission=trees(repo, candidate, root + "/submission")[root + "/submission"])
    if rounds and not predictor:
        path, expected = next_round(repo, base)
        require(paths == {path}, "Only a new immutable round can be added by itself")
        actual = _json(repo, entries(repo, candidate, path).get(path))
        require(encode(actual) == expected, "Open a round on the exact current dev and scoring kit")
        return None
    # Exact PR reviews use the policy installed on the target commit, including
    # the gap before round one. Historical pre-round checkouts remain reviewable.
    if predictor and (rounds or require_promotion or latest(repo, base) != "000000"
                      or trees(repo, base, "tools/rounds.py")):
        require(rounds, "Direct predictor PRs must migrate after a round opens. "
                "Use bin/hack-af submit --from-pr NUMBER --from-commit FULL_SHA on the new dev.")
        number, frozen = current(repo, base)
        marker = f"{ROUNDS}/{number}/promotion.json"
        require(rounds == {marker} and all(p.startswith("submission/") for p in paths - rounds),
                "Promotion may change only submission/ and its promotion record. "
                "Review tests, catalogs and provenance separately.")
        note = _json(repo, entries(repo, candidate, marker).get(marker))
        identifier = note.get("experiment")
        _, expected, _ = selection(repo, base, identifier)
        archive = experiment_path(identifier) + "/submission"
        require(encode(note) == expected and trees(repo, candidate, "submission").get("submission")
                == trees(repo, base, archive)[archive],
                "Promotion must match the archived submission and promotion record exactly")
        return dict(kind="promotion", number=number, experiment=identifier, frozen=frozen)
    return None
