"""Opt-in Linux CI control with a local bare archive and Harbor's offline Oracle."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import experiment_archive as archive, improve, improve_review, revisions


def smoke(work):
    git = improve_review._git
    base = revisions.commit(ROOT, "refs/remotes/origin/dev")
    remote, reader, out = work / "fixture.git", work / "reader", work / "trial"
    remote.mkdir()
    git(remote, "init", "--bare", "--initial-branch=dev", "--template=")
    git(remote, "fetch", "--no-tags", str(ROOT), base + ":refs/heads/dev")

    def save(repo, **kwargs):
        args = dict(author="smoke", remote=remote, **kwargs)
        preview = archive.publish(repo, **args)
        result = archive.publish(repo, confirm=preview["confirm"], **args)
        assert result["status"] == "published"
        return result["record"]

    files = archive._files(remote, base)
    path = "submission/predict.py"
    original = files[path]
    first, last = b"# First independent control\n", b"\n# Second independent control\n"
    parents = []
    for i, code in enumerate((first + original, original + last)):
        writer = work / f"author-{i}.git"
        oid, _ = improve_review._candidate(remote, base, {**files, path: code}, writer)
        parents.append(save(writer, commit=oid))
    a, b = (row["candidate_commit"] for row in parents)
    git(work, "clone", "--no-local", "--no-tags", str(remote), str(reader))
    fetch = archive.fetch
    args = improve.options().parse_args([
        "improve", "--repo", str(reader), "--branch", "dev", "--no-fetch", "--base", base,
        "--agent", "oracle", "--from-commit", a, "--from-commit", b, "--out", str(out)])
    # Redirect archive reads only. Use the production builder, Oracle, verifier and host comparison.
    with patch.object(archive, "fetch", side_effect=lambda repo, key, **_: fetch(repo, key, remote=remote)):
        run = improve.run(args)

    env = out / "hack-af-improve/environment"
    expected = first + original + last
    assert (env / "base" / path).read_bytes() == original
    assert (env / "research/seed" / path).read_bytes() == expected
    trial, = (out / "jobs").glob("*/*/result.json")
    assert (trial.parent / "artifacts/app/proposal" / path).read_bytes() == expected
    verifier = json.loads((trial.parent / "verifier/improvement.json").read_bytes())
    review = json.loads((out / "review/review.json").read_bytes())
    assert run["start"] == verifier["base_commit"] == review["base_commit"] == base
    assert verifier["base"]["submission_sha256"] != verifier["candidate"]["submission_sha256"]
    assert verifier["delta"] == review["delta"] == 0 and review["ties"] == 12
    assert review["base_valid_rate"] == review["candidate_valid_rate"] == 1
    assert review["tier"] == "quick" and review["eligible"] is False
    assert review["candidate_commit"] not in (a, b, base)
    result = save(reader, review=out / "review")
    child = fetch(reader, result["id"], remote=remote)
    assert child["parents"] == child["combined_commits"] == [a, b] and child["start_commit"] == a
    assert child["parent_experiments"] == [row["id"] for row in parents]
    assert child["source"] == "local" and child["measurement"]["ties"] == 12
    assert revisions.parents(reader, child["candidate_commit"]) == [base]
    assert git(reader, "show", child["candidate_commit"] + ":" + path) == expected
    assert revisions.commit(remote, "refs/heads/dev") == base
    print("Verified two archived inputs, unchanged dev", base, "and local child", child["candidate_commit"])
    print("12 valid ties, zero gain, no promotion. All experiment tags stayed in the temporary repository.")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        smoke(Path(directory).resolve())
