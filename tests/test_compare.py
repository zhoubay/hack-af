"""Exercise the same Git object path used by PRs, including hostile snapshots."""
from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
import json
import sys
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import compare, revisions
from test_paired import case, write_report


class MergeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.repo = self.root / "fork"
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        (self.repo / "submission").mkdir()
        (self.repo / "submission" / "RULES.md").write_text("Synthetic fixture")
        self.source = self.repo / "submission" / "predict.py"
        self.source.write_text("raise RuntimeError('fixture must never execute')\nX = 1\n")
        (self.repo / "rules").mkdir()
        self.catalog = self.repo / "rules" / "catalog.json"
        self.catalog.write_text(json.dumps({"version": 1, "rules": [
            {"id": "R123", "name": "fixture", "when": "never", "limits": "test",
             "basis": "test", "depends_on": [], "code": {"predict.py": ["X"]}}]}))
        self.base = self.save("Initial fixture")
        self.git("checkout", "-qb", "topic")

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-C", str(self.repo), "-c", "user.email=fixture@example.invalid",
             "-c", "user.name=Fixture", "-c", "core.hooksPath=/dev/null",
             "-c", "commit.gpgsign=false", *args], text=True).strip()

    def save(self, message):
        self.git("add", "--all")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def merge(self):
        self.source.write_text(self.source.read_text().replace("X = 1", "X = 2"))
        (self.repo / "tools").mkdir()
        (self.repo / "tools" / "compare.py").write_text("raise SystemExit(99)")
        self.save("Add change")
        (self.repo / "notes.md").write_text("A follow-up by another contributor")
        head = self.save("Document previous change")
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "Proposed merge", head)
        return head, self.git("rev-parse", "HEAD")

    def test_shallow_merge_from_git_objects(self):
        head, merge = self.merge()
        checkout = self.root / "proposed"
        self.git("clone", "-q", "--depth=2", "--no-checkout", self.repo.as_uri(), str(checkout))
        cmd = [sys.executable, "-IB", str(compare.ROOT / "tools/compare.py"),
               "--repo", str(checkout), "--base", self.base, "--candidate", merge,
               "--require-head", head, "--check-only", "--out", str(self.root / "result")]
        text = subprocess.check_output(cmd, cwd=self.root, text=True)
        self.assertIn("R123", text)
        plan = json.loads((self.root / "result/comparison.json").read_text())
        self.assertEqual(plan["candidate_parents"], [self.base, head])
        self.assertEqual(plan["rules"]["modified"], ["R123"])
        self.assertNotIn("scores", plan)
        self.assertNotEqual(plan["sources"]["base"]["submission_sha256"],
                            plan["sources"]["candidate"]["submission_sha256"])
        self.assertFalse((checkout / "submission").exists())
        with self.assertRaisesRegex(ValueError, "does not match"):
            compare.prepare(self.repo, self.base, merge, self.root / "bad", self.base)

    def test_reject_old_merge_even_if_pr_head_is_unchanged(self):
        head, old_merge = self.merge()
        self.git("checkout", "-qb", "new-main", self.base)
        (self.repo / "maintenance.md").write_text("Unrelated change on main")
        new_base = self.save("Advance the base without changing the PR head")
        with self.assertRaisesRegex(ValueError, "does not match"):
            compare.prepare(self.repo, new_base, old_merge, self.root / "stale", head)

    def test_committed_sources_only(self):
        (self.repo / "test.md").write_text("explanation")
        tip = self.save("Documentation outside predictor")
        self.source.write_text("import socket")
        temp = self.root / "new"
        temp.mkdir()
        plan = compare.prepare(self.repo, "main", tip, temp)
        self.assertNotEqual(tip, self.base)
        self.assertEqual(plan["sources"]["base"]["submission_sha256"],
                         plan["sources"]["candidate"]["submission_sha256"])
        self.assertFalse((temp / "candidate/test.md").exists())

    def test_reject_unsafe_blobs(self):
        for issue in ("link", "blob", "catalog", "hidden"):
            with self.subTest(issue=issue):
                if issue == "link":
                    path = self.source.with_name("other.py")
                    path.symlink_to(self.source)
                elif issue == "blob":
                    path = self.source.with_name("big.py")
                    path.write_bytes(b"0" * (1 << 20))
                elif issue == "catalog":
                    path = self.catalog
                    path.write_bytes(b"0" * (1 + (256 << 10)))
                else:
                    path = self.source.with_name(".hidden")
                    path.write_text("hidden")
                tip = self.save(issue)
                with self.assertRaises(ValueError):
                    revisions.snapshot(self.repo, tip, self.root / issue)
                if issue == "catalog":
                    self.git("checkout", "main", "--", "rules/catalog.json")
                else:
                    path.unlink()

    def test_reject_unsafe_options_and_paths(self):
        with self.assertRaises(ValueError):
            revisions.commit(self.repo, "--all")
        with self.assertRaises(ValueError):
            compare.image_id("--help")
        with self.assertRaisesRegex(ValueError, "new output"):
            compare.run(SimpleNamespace(limit=5, out=self.repo))
        with self.assertRaisesRegex(ValueError, "development cases"):
            compare.run(SimpleNamespace(limit=1001, out=self.repo))

    def test_public_evidence_and_failed_candidate(self):
        head, merge = self.merge()
        args = SimpleNamespace(repo=self.repo, base=self.base, candidate=merge, require_head=head,
                               runner_image="sha256:" + "1"*64, scorer_image="sha256:" + "2"*64,
                               check_only=False, limit=1, out=self.root / "report")
        sample = ({"version": "fixture"}, [SimpleNamespace(id="dev1", sequence="A" * 70)])
        def synthetic(source, meta, cases, out, **options):
            self.assertEqual(options, dict(image=args.runner_image, scorer=args.scorer_image,
                                           seed=42, timeout=120))
            receipt = compare.package.pack(source, source.parent / "checked.zip")
            row = case("dev1", 0.5) if out.name == "base" else case("dev1", 0, "runtime_error")
            write_report(out, [row], receipt["submission_sha256"])

        with patch.object(compare.install_dev, "install"), \
                patch.object(compare.install_dev, "INDEX", "b"*64), \
                patch.object(compare.public, "development_sample", return_value=sample), \
                patch.object(compare.contest, "evaluate", side_effect=synthetic), \
                patch.object(compare, "image_id", side_effect=lambda name: name), \
                redirect_stdout(StringIO()):
            self.assertEqual(compare.run(args), 1)
            data = json.loads((args.out / "comparison.json").read_text())
            self.assertEqual(data["scores"]["regressions"], ["dev1"])
            self.assertIn("Check failed", (args.out / "comparison.md").read_text())
            args.out = self.root / "mismatch"
            sample[1][0].id = "unrelated"
            with self.assertRaisesRegex(ValueError, "frozen inputs"):
                compare.run(args)
            self.assertFalse((args.out / "comparison.json").exists())
