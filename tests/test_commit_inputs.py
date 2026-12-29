"""Two offline researchers, a bare upstream and independent official dev."""
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import experiment_archive as archive, experiment_inputs as inputs, improve, improve_review


class CommitInputs(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.writer = self.root / "alice"
        self.remote = self.root / "official.git"
        self.reader = self.root / "bob"
        self.writer.mkdir()
        self.git("init", "-q", "-b", "dev")
        sub = self.writer / "submission"
        sub.mkdir()
        (sub / "predict.py").write_text("X = 1\n" + "# unchanged\n" * 12 + "Y = 1\n")
        (sub / "RULES.md").write_text("Synthetic source, no data tables")
        self.base = self.commit("base")
        self.git("clone", "-q", "--bare", str(self.writer), str(self.remote))

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.writer), "-c", "user.name=Alice",
            "-c", "user.email=alice@example.invalid", "-c", "commit.gpgsign=false",
            "-c", "core.hooksPath=/dev/null", "-c", "core.autocrlf=false", *args],
            stderr=subprocess.PIPE, text=True).strip()

    def commit(self, name):
        self.git("add", "submission")
        self.git("commit", "-qm", name)
        return self.git("rev-parse", "HEAD")

    def candidate(self, name, change):
        self.git("switch", "-qc", name, self.base)
        pred = self.writer / "submission/predict.py"
        pred.write_text(pred.read_text().replace(*change))
        candidate = self.commit(name)
        args = dict(author="alice", commit=candidate, failed=True,
                    summary="Synthetic failure for reuse", remote=self.remote)
        preview = archive.publish(self.writer, **args)
        archive.publish(self.writer, confirm=preview["confirm"], **args)
        self.git("switch", "-q", "dev")
        self.git("branch", "-D", name)  # disposable fixture only
        return candidate

    def setup_bob(self):
        # New dev adds an independent file. The archived seed remains a complete
        # snapshot, while the comparison side must include this newer file.
        (self.writer / "submission/new.py").write_text("Z = 3\n")
        self.current = self.commit("new dev")
        self.git("push", "-q", str(self.remote), "dev")
        self.git("clone", "-q", "--no-tags", "--no-local", str(self.remote), str(self.reader))

    def test_select_sources_after_branch_deletion(self):
        a = self.candidate("first", ("X = 1", "X = 2"))
        b = self.candidate("second", ("Y = 1", "Y = 2"))
        self.setup_bob()
        for starts, refs in [([a], []), ([a, b], []), ([b], [a]), ([], [a, b])]:
            selection = inputs.resolve(self.reader, self.current, starts, refs, remote=self.remote)
            self.assertEqual(selection["start_commit"], starts[0] if starts else self.current)
            self.assertEqual(selection["parents"], starts + refs)
            self.assertEqual(selection["combined_commits"], starts)
        self.assertEqual(self.git("-C", str(self.reader), "status", "--porcelain"), "")

    def test_conflict_is_explicit_and_never_last_writer_wins(self):
        with self.assertRaisesRegex(ValueError, "reference-commit"):
            inputs.combine({"x": b"2"}, {"x": b"1"}, {"x": b"3"})
        for old, left, right in [({}, {"x": b"a"}, {"x": b"b"}),
                                 ({"x": b"a"}, {}, {"x": b"b"})]:
            with self.assertRaisesRegex(ValueError, "Conflict"):
                inputs.combine(left, old, right)
        with self.assertRaisesRegex(ValueError, "distinct"):
            inputs.validate(["a"*40], ["a"*40])

    @unittest.skipUnless(os.name == "posix", "Linux isolated submission checks")
    def test_real_harbor_task_seed_and_archive_child_against_new_dev(self):
        a = self.candidate("first", ("X = 1", "X = 2"))
        b = self.candidate("second", ("Y = 1", "Y = 2"))
        self.setup_bob()
        fetch = archive.fetch
        def local(repo, key, **kwargs):
            return fetch(repo, key, remote=self.remote)
        def run(name, *args):
            out = self.root / name
            with patch.object(archive, "fetch", side_effect=local):
                improve.run(improve.options().parse_args([
                    "improve", "--repo", str(self.reader), "--branch", "dev", "--prepare-only",
                    "--out", str(out), *args]))
            return out / "hack-af-improve/environment"
        single = run("single", "--from-commit", a, "--reference-commit", b)
        self.assertIn("Y = 1", (single / "research/seed/submission/predict.py").read_text())
        self.assertTrue((single / "research" / b / "submission/predict.py").is_file())
        env = run("both", "--from-commit", a, "--from-commit", b)
        self.assertTrue((env / "base/submission/new.py").is_file())
        self.assertFalse((env / "research/seed/submission/new.py").exists())
        pin = json.loads((env / "base.json").read_bytes())
        self.assertEqual(pin["base_commit"], self.current)
        self.assertIn("COPY research/", (env / "Dockerfile").read_text())
        seed = env / "research/seed"
        code = (seed / "submission/predict.py").read_text()
        self.assertIn("X = 2", code)
        self.assertIn("Y = 2", code)
        for name in ("proposal.md", "ablation.json", "experiments.json"):
            (seed / name).write_text('{"synthetic": true}')
        (seed / "base_commit.txt").write_text(self.current)
        review = self.root / "review"
        data = improve_review.review(self.reader, self.current, seed, review,
                                     lineage=pin["exploration"], check_only=True)
        self.assertFalse(data["eligible"])
        self.assertNotIn(data["candidate_commit"], (a, b, self.current))
        params = dict(review=review, author="bob", remote=self.remote)
        preview = archive.publish(self.reader, **params)
        archive.publish(self.reader, confirm=preview["confirm"], **params)
        child = fetch(self.reader, data["candidate_commit"], remote=self.remote)
        self.assertEqual(child["parents"], [a, b])
        self.assertEqual(child["base_commit"], self.current)
        self.assertEqual(child["start_commit"], a)
