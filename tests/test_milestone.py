"""Offline checks for the Git-to-contest handoff."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from tools import milestone


class MilestoneTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "community"
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        (self.repo / "submission").mkdir()
        self.source = self.repo / "submission/predict.py"
        self.source.write_text("X = 1\nraise RuntimeError('must never execute')\n")
        (self.repo / "submission/RULES.md").write_text("Fixture")
        (self.repo / "rules").mkdir()
        self.catalog = self.repo / "rules/catalog.json"
        self.catalog.write_text(json.dumps({"version": 1, "rules": [{
            "id": "R001", "name": "fixture", "when": "always", "basis": "test",
            "limits": "test", "depends_on": [], "code": {"predict.py": ["X"]}}]}))
        (self.repo / "notes.md").write_text("Keep out of the ZIP")
        self.base = self.save()

    def git(self, *args):
        return subprocess.check_output([
            "git", "-C", str(self.repo), "-c", "user.name=Fixture",
            "-c", "user.email=fixture@example.invalid", "-c", "core.hooksPath=/dev/null",
            "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
            text=True).strip()

    def save(self):
        self.git("add", "--all")
        self.git("commit", "-qm", "Fixture")
        return self.git("rev-parse", "HEAD")

    def test_whole_submission_without_ids_and_required_explanation(self):
        self.source.write_text("def rewritten(): pass\n")
        inherited = milestone.export(self.repo, self.save(), self.root / "inherited")
        self.assertEqual(inherited["catalog_sha256"], sha256(self.catalog.read_bytes()).hexdigest())
        self.catalog.unlink()
        plain = milestone.export(self.repo, self.save(), self.root / "plain")
        self.assertIsNone(plain["catalog_sha256"])
        self.assertEqual(inherited["archive_sha256"], plain["archive_sha256"])
        self.assertEqual(plain["whitebox_review"], "pending")
        (self.repo / "submission/RULES.md").unlink()
        with self.assertRaisesRegex(ValueError, "RULES.md"):
            milestone.export(self.repo, self.save(), self.root / "incomplete")

    def test_exact_rebuild_from_tag_after_main_advances(self):
        self.git("tag", "-a", "round/one", "-m", "First handoff")
        self.git("update-ref", "refs/remotes/upstream/main", self.base)
        first, second = self.root / "one", self.root / "two"
        original = self.source.read_bytes()
        receipt = milestone.export(self.repo, self.base, first, "upstream/main")
        self.source.write_text("X = 2\n")
        self.save()
        self.source.write_text("import socket\n")
        self.git("tag", "main")  # A tag cannot substitute for the trusted branch.
        cli = [sys.executable, "-IB", str(milestone.ROOT / "tools/milestone.py"),
               "--repo", str(self.repo), "--revision", "round/one", "--out", str(second)]
        self.assertEqual(json.loads(subprocess.check_output(cli, cwd=self.root)), receipt)
        self.assertEqual({p.name for p in first.iterdir()}, {"submission.zip", "receipt.json"})
        for item in first.iterdir():
            self.assertEqual(item.read_bytes(), (second / item.name).read_bytes())
        archive = first / "submission.zip"
        with ZipFile(archive) as data:
            self.assertCountEqual(data.namelist(), ["predict.py", "RULES.md"])
            self.assertEqual(data.read("predict.py"), original)
        restored = milestone.package.unpack(archive, self.root / "restored")
        self.assertEqual(json.loads((first / "receipt.json").read_text()), {
            "format": 1, "commit": self.base, "whitebox_review": "pending",
            "catalog_sha256": sha256(self.catalog.read_bytes()).hexdigest(),
            "submission_sha256": restored["submission_sha256"],
            "archive_sha256": sha256(archive.read_bytes()).hexdigest()})

    def test_unmerged_and_merged_side_commits_are_not_milestones(self):
        self.git("checkout", "-qb", "topic")
        self.source.write_text("X = 2\n")
        side = self.save()
        self.git("tag", "main", side)
        self.git("tag", "topic-tag", side)
        out = self.root / "result"
        with self.assertRaisesRegex(ValueError, "first-parent"):
            milestone.export(self.repo, side, out)
        self.git("checkout", "-q", "refs/heads/main")
        self.git("merge", "-q", "--no-ff", "-m", "Integrated revision", side)
        merged = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/heads/main", merged, self.base)
        with self.assertRaisesRegex(ValueError, "first-parent"):
            milestone.export(self.repo, "refs/tags/topic-tag", out)
        self.assertFalse(out.exists())
        self.assertEqual(milestone.export(self.repo, merged, out)["commit"], merged)

    def test_refuse_shallow_history_revision_expressions_and_topic_base(self):
        shallow = self.root / "shallow"
        self.git("clone", "-q", "--depth=1", self.repo.as_uri(), str(shallow))
        out = self.root / "out"
        with self.assertRaisesRegex(ValueError, "full Git clone"):
            milestone.export(shallow, self.base, out)
        for value in ("HEAD~1", "--all", "refs/tags/x^{}", "v1@{1}"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                milestone.export(self.repo, value, out)
        with self.assertRaises(ValueError):
            milestone.export(self.repo, self.base, out, "topic")
        self.assertFalse(out.exists())

    def test_bad_input_cannot_publish_a_partial_handoff(self):
        out = self.root / "out"
        self.source.write_text("X = 2\nimport socket\n")
        with self.assertRaises(ValueError):
            milestone.export(self.repo, self.save(), out)
        self.assertFalse(out.exists())
        self.source.write_text("X = 1\n")
        self.catalog.write_text("{}")
        with self.assertRaises(ValueError):
            milestone.export(self.repo, self.save(), out)
        self.assertFalse(out.exists())

    def test_no_overwrites_or_writes_into_submission(self):
        out = self.root / "existing"
        out.mkdir()
        link = self.root / "link"
        link.symlink_to(self.root / "missing")
        for dest in (out, link, self.source.parent / "output"):
            with self.subTest(dest=dest), self.assertRaisesRegex(ValueError, "new output"):
                milestone.export(self.repo, self.base, dest)
        self.assertFalse(list(out.iterdir()))
        self.assertTrue(link.is_symlink())
