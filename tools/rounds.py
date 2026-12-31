"""Review experiment and round changes from Git objects, never from the PR checkout."""
from __future__ import annotations

from datetime import date
from pathlib import Path
import re
from typing import NamedTuple

from tools import paired, revisions, tiers
from tools.attempts import encode, require

EXPERIMENTS = "records/experiments"
ROUNDS = "records/rounds"
TEST = re.compile(r"tests/test_predictor_[a-zA-Z0-9_]+\.py")
RULES = ("rules/catalog.json", "rules/provenance.md", "rules/README.md")
# The benchmark tree includes the public data, the pinned Dockerfiles, NumPy
# lockfile, compiler, runner and scorer. Keep unrelated engineering out of the key.
EVALUATOR = (
    "benchmark", "benchmark.sha256", "Makefile", ".github/workflows/compare.yml",
    "tools/compare.py", "tools/paired.py", "tools/tiers.py", "tools/revisions.py",
    "tools/rounds.py", "tools/round_scores.py", "tools/evidence.py",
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


def current(repo, base):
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
            and encode(frozen) == encode(dict(expected, base=original))
            and frozen == manifest(repo, original),
            "The official predictor or scoring conditions changed. Open a new round.")
    return number, frozen


def package_path(path):
    if path.startswith("submission/"):
        return (path == "submission/RULES.md" or (
            path.count("/") <= 8 and path.endswith((".py", ".json"))
            and all(re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}", p)
                    for p in path.split("/")[1:])))
    return path in RULES or bool(TEST.fullmatch(path))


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
    require(all(k in files and files[k].size for k in ("submission/predict.py", "submission/RULES.md")),
            "Include the complete submission and RULES.md")
    require(all(v.size for k, v in files.items() if TEST.fullmatch(k)),
            "Omit unused predictor tests instead of including empty files")
    require(sum(v.size for k, v in files.items() if k.startswith("submission/")) <= 1 << 20,
            "Submission exceeds 1 MiB")
    return files


def official(repo, oid):
    return {p: b for p, b in entries(repo, oid, "submission", *RULES, "tests").items()
            if p.startswith("submission/") or p in RULES or TEST.fullmatch(p)}


def selection(repo, base, identifier):
    """Bind the entire archived experiment but install only its submission."""
    number, _ = current(repo, base)
    files = package(repo, base, identifier, number)
    path = experiment_path(identifier)
    marker = f"{ROUNDS}/{number}/promotion.json"
    program = {p: b for p, b in files.items() if p.startswith("submission/")}
    return marker, encode(dict(experiment=identifier, tree=trees(repo, base, path)[path])), program


def review(repo: Path, base: str, candidate: str, *, require_promotion=False):
    """Classify the net merge diff. Never derive permissions from labels or PR text."""
    changes = _git(repo, "diff-tree", "--no-commit-id", "--name-only", "--no-renames",
                   "-r", "-z", base, candidate, "--")
    paths = {p.decode() for p in changes.split(b"\0")[:-1]}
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
    if predictor and (rounds or require_promotion or latest(repo, base) != "000000"):
        number, frozen = current(repo, base)
        marker = f"{ROUNDS}/{number}/promotion.json"
        require(rounds == {marker} and all(p.startswith("submission/") for p in paths - rounds),
                "Promotion may change only submission/ and its promotion record. "
                "Review tests, catalogs and provenance separately.")
        note = _json(repo, entries(repo, candidate, marker).get(marker))
        identifier = note.get("experiment")
        _, expected, program = selection(repo, base, identifier)
        require(encode(note) == expected and entries(repo, candidate, "submission") == program,
                "Promotion must match the archived submission and promotion record exactly")
        return dict(kind="promotion", number=number, experiment=identifier, frozen=frozen)
    return None
