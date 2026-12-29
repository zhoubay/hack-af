"""Open PR references stay outside the seed, development baseline and experiment archive."""
from contextlib import redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from tools import contribute, experiment_archive as archive, experiment_inputs, improve
from tools import improve_publish, improve_review, pr_inputs

git = improve_review._git


def pr(number, base, head):
    return dict(number=number, state="open", body="untrusted body", title="untrusted title",
                base=dict(repo=dict(full_name="zhoubay/hack-af"), ref="dev", sha=base),
                head=dict(repo=dict(full_name="another/hack-af"), ref="untrusted branch", sha=head))


class SelectTests(unittest.TestCase):
    def test_selector_and_limits(self):
        for key in ("-1", "08", "0", "8@abc", "8@refs/heads/dev", "1/../../2"):
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                improve.options().parse_args(["improve", "--reference-pr", key])
        for values in (["8", "8@" + "a" * 40], [str(i) for i in range(1, 9)]):
            with self.assertRaisesRegex(ValueError, "distinct"):
                experiment_inputs.validate(["b" * 40], [], values)
        for flags in (["--rounds", "2"], ["--proposal", "dir"], ["--research-task", "T003"],
                      ["--branch", "main"]):
            with self.assertRaises(ValueError):
                improve.validate(improve.options().parse_args(["improve", "--agent", "oracle",
                                                               "--reference-pr", "8", *flags]))
        for flags in (["--level", "1"], ["--no-fetch"]):
            with patch.object(improve_publish, "GitHub", side_effect=AssertionError), self.assertRaises(ValueError):
                contribute.prepare(contribute.options().parse_args(["plan", "--reference-pr", "8", *flags]))

    def test_requires_open_upstream_pr_and_returns_no_remote_prose(self):
        base, head = "a" * 40, "b" * 40
        valid = pr(8, base, head)
        client = Mock()
        client.api.return_value = valid
        pin, = pr_inputs.select(["8@" + head], client)
        client.api.assert_called_once_with("repos/zhoubay/hack-af/pulls/8")
        self.assertEqual(pin, dict(repository=pr_inputs.PROJECT, number=8, head_commit=head, base_commit=base))
        with self.assertRaisesRegex(ValueError, "head changed"):
            pr_inputs.select(["8@" + base], client)
        for bad in (None, {}, {"state": "closed"}, {"number": 9}, {"base": dict(valid["base"], ref="main")},
                    {"base": dict(valid["base"], repo={"full_name": "another/hack-af"})},
                    {"head": dict(valid["head"], repo=None)}, {"head": dict(valid["head"], sha="branch")}):
            client.api.return_value = dict(valid, **bad) if bad else bad
            with self.assertRaises(ValueError):
                pr_inputs.select(["8"], client)


class PrInputTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.remote = self.root / "official.git"
        self.reader = self.root / "reader"
        self.writer = self.root / "writer"
        self.remote.mkdir()
        self.writer.mkdir()
        git(self.remote, "init", "--bare", "--quiet", "--template=")
        git(self.writer, "init", "--quiet", "--template=")
        git(self.writer, "symbolic-ref", "HEAD", "refs/heads/dev")
        self.baseline = self.commit(1)
        self.current = self.commit(2)
        git(self.writer, "push", str(self.remote), "HEAD:refs/heads/dev")
        git(self.root, "clone", "--no-local", "--quiet", "--branch", "dev", str(self.remote), str(self.reader))
        git(self.writer, "checkout", "-q", "--detach", self.baseline)
        (self.writer / "outside.py").write_text("raise Exception('not a source')")
        self.head = self.commit(3, number=8)
        self.client = Mock()
        self.client.api.return_value = pr(8, self.baseline, self.head)

    def commit(self, value, *, number=None):
        folder = self.writer / "submission"
        folder.mkdir(exist_ok=True)
        (folder / "predict.py").write_bytes(f"X = {value}\n".encode())
        (folder / "RULES.md").write_bytes(b"Synthetic test\n")
        git(self.writer, "add", ".")
        git(self.writer, "commit", "-qm", "synthetic input", timestamp=1700000000)
        if number:
            git(self.writer, "push", str(self.remote), f"HEAD:refs/pull/{number}/head")
        return git(self.writer, "rev-parse", "HEAD").decode().strip()

    def fetch(self, **kwargs):
        return pr_inputs.fetch(self.reader, self.current, ["8"], remote=self.remote, client=self.client, **kwargs)

    def test_retains_exact_version_after_branch_moves_and_preserves_checkout(self):
        dirty = self.reader / "submission/predict.py"
        dirty.write_bytes(b"dirty")
        fetch_head = self.reader / ".git/FETCH_HEAD"
        fetch_head.write_bytes(b"last user fetch")
        first, = self.fetch()
        self.assertEqual(first["base_commit"], self.baseline)
        self.assertEqual(first["merge_base"], self.baseline)
        self.assertEqual(first["head_commit"], self.head)
        self.assertEqual(self.fetch(), [first])
        self.assertNotIn("untrusted", json.dumps(first))
        next_head = self.commit(4, number=8)
        with self.assertRaisesRegex(ValueError, "moved during fetch"):
            self.fetch()
        self.client.api.return_value = pr(8, self.current, next_head)
        second, = self.fetch()
        self.assertEqual(second["base_commit"], self.current)
        self.assertEqual(second["merge_base"], self.baseline)
        self.assertNotEqual(first["submission_sha256"], second["submission_sha256"])
        for oid in (self.head, next_head):
            ref = f"{pr_inputs.PREFIX}8/{oid}"
            self.assertEqual(git(self.reader, "rev-parse", ref).decode().strip(), oid)
        self.assertEqual(fetch_head.read_bytes(), b"last user fetch")
        self.assertEqual(dirty.read_bytes(), b"dirty")
        self.assertEqual(git(self.reader, "diff", "--cached"), b"")
        self.assertEqual(git(self.reader, "rev-parse", "HEAD").decode().strip(), self.current)
        self.assertEqual(git(self.reader, "tag", "-l"), b"")

    def test_rejects_duplicate_changed_or_invalid_sources(self):
        with self.assertRaisesRegex(ValueError, "same commit"):
            self.fetch(archived=[self.head])
        self.client.api.side_effect = [pr(8, self.baseline, self.head), pr(8, self.current, self.head)]
        with self.assertRaisesRegex(ValueError, "metadata changed"):
            self.fetch()
        self.assertEqual(git(self.reader, "for-each-ref", pr_inputs.PREFIX), b"")
        self.client.api.side_effect = None
        (self.writer / "submission/bad.sh").write_text("exit 1")
        new = self.commit(4, number=8)
        self.client.api.return_value = pr(8, self.current, new)
        with self.assertRaisesRegex(ValueError, "submission path"):
            self.fetch()
        self.assertEqual(git(self.reader, "for-each-ref", pr_inputs.PREFIX), b"")

    def test_rejects_maintenance_only_source_even_if_submission_diverged_on_dev(self):
        git(self.writer, "checkout", "-q", "--detach", self.baseline)
        (self.writer / "note.md").write_bytes(b"new docs")
        docs = self.commit(1, number=11)
        self.client.api.return_value = pr(11, self.current, docs)
        with self.assertRaisesRegex(ValueError, "no submission"):
            pr_inputs.fetch(self.reader, self.current, ["11"], remote=self.remote, client=self.client)

    def test_mixed_selection_keeps_archive_parents_separate(self):
        git(self.writer, "checkout", "-q", "--detach", self.current)
        other = self.commit(4)
        saved = dict(author="writer", commit=other, remote=self.remote)
        preview = archive.publish(self.writer, **saved)
        record = archive.publish(self.writer, confirm=preview["confirm"], **saved)["record"]
        with patch.object(improve_publish, "GitHub", return_value=self.client):
            lineage = experiment_inputs.resolve(self.reader, self.current, [record["id"]], [],
                                                remote=self.remote, prs=["8"])
        self.assertEqual(lineage["parents"], [other])
        self.assertEqual(lineage["parent_experiments"], [record["id"]])
        self.assertEqual(lineage["combined_commits"], [other])
        self.assertEqual(lineage["reference_prs"][0]["head_commit"], self.head)

    @unittest.skipUnless(os.name == "posix", "Requires Linux isolated proposal checks")
    def test_two_references_are_read_only_and_do_not_become_archive_parents(self):
        other = self.commit(4, number=28)
        heads = {8: self.head, 28: other}
        def response(path):
            number = int(path.rsplit("/", 1)[1])
            return pr(number, self.current, heads[number])
        self.client.api.side_effect = response
        out = self.root / "out"
        read_remote = archive._remote
        def isolated(work, remote, action, *args):
            self.assertIsNone(remote)
            return read_remote(work, self.remote, action, *args)
        with patch.object(improve_publish, "GitHub", return_value=self.client), \
                patch.object(archive, "_remote", side_effect=isolated):
            summary = improve.run(improve.options().parse_args([
                "improve", "--repo", str(self.reader), "--branch", "dev", "--prepare-only",
                "--reference-pr", "8", "--reference-pr", "28", "--out", str(out), "--research-task", "T002"]))
        task = out / "hack-af-improve"
        env = task / "environment"
        research = env / "research"
        self.assertFalse((research / "seed").exists())
        self.assertEqual((env / "base/submission/predict.py").read_bytes(), b"X = 2\n")
        raw = (research / "selection.json").read_bytes()
        self.assertNotIn(b"untrusted", raw)
        sources = json.loads(raw)["reference_prs"]
        self.assertEqual(sources, summary["exploration"]["reference_prs"])
        self.assertEqual((research / "pr/8/submission/predict.py").read_bytes(), b"X = 3\n")
        self.assertEqual((research / "pr/28/submission/predict.py").read_bytes(), b"X = 4\n")
        self.assertFalse(any(research.rglob("outside.py")))
        instructions = (task / "instruction.md").read_text()
        self.assertIn("/opt/research/pr/", instructions)
        self.assertIn("T002", instructions)
        self.assertNotIn("research/seed", (env / "Dockerfile").read_text())
        proposal = self.root / "proposal"
        (proposal / "submission").mkdir(parents=True)
        (proposal / "submission/predict.py").write_bytes(b"X = 5\n")
        (proposal / "submission/RULES.md").write_bytes(b"Synthetic final candidate\n")
        for report in ("proposal.md", "ablation.json", "experiments.json"):
            (proposal / report).write_text('{"synthetic": true}')
        (proposal / "base_commit.txt").write_text(self.current)
        review = self.root / "review"
        result = improve_review.review(self.reader, self.current, proposal, review,
                                       lineage=summary["exploration"], check_only=True)
        self.assertEqual(result["reference_prs"], sources)
        self.assertIn(self.head, (review / "review.md").read_text())
        self.assertNotIn("parents", result)
        fixture = dict(result, wins=1000, losses=0, ties=0, tier="full", total_cases=1000,
                       base_score=0.1, candidate_score=0.2, delta=0.1,
                       base_median_runtime_sec=0.1, candidate_median_runtime_sec=0.1)
        _, body = improve_publish._proposal(fixture, "oracle", "reader")
        self.assertIn(self.head, body)
        self.assertNotIn("untrusted", body)
        fixture["reference_prs"] = [dict(sources[0], body="private prose")]
        with self.assertRaisesRegex(ValueError, "Invalid pinned PR"):
            improve_publish._proposal(fixture, "oracle", "reader")
        record = archive.publish(self.reader, review=review, author="reader", remote=self.remote)["record"]
        self.assertNotIn("reference_prs", record)
        self.assertEqual(record["parents"], [])
        self.assertEqual(record["start_commit"], self.current)
