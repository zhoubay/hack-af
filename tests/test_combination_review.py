"""Offline static combinations and paired comparison imports. No candidate is executed."""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from tools import combination_review as review, evidence
from tools.improve_review import _git


PRED = "submission/predict.py"
RULES = "submission/RULES.md"
# The branches edit different decisions in one function. Importing this fixture would fail.
CODE = b"""raise RuntimeError("never import the candidate")
def rank():
    center = 0
    radius = center + 1
    compact = radius
    return compact, radius

def other():
    return 7
"""
BASE = {PRED: CODE, RULES: b"Shared rule\n"}
A = CODE.replace(b"center = 0", b"center = 1")
B = CODE.replace(b"compact = radius", b"compact = 1")


class TextReview(unittest.TestCase):
    def test_overlapping_function_and_conflicting_explanation(self):
        left = {PRED: A, RULES: b"Change both terms\n"}
        right = {PRED: B, RULES: b"Keep the tip unchanged\n"}
        files = review._files(BASE, left, right, BASE, BASE)
        docs, code = files
        self.assertEqual(code["shared_functions"], ["rank"])
        for order in ("A_then_B", "B_then_A"):
            self.assertEqual(docs[order], {"text": "conflict"})
            self.assertEqual(code[order]["text"], "clean")
        self.assertEqual(code["A_then_B"], code["B_then_A"])

    def test_same_line_concurrent_add_and_delete_edit(self):
        new = "submission/new.py"
        old = "submission/old.py"
        base = {**BASE, old: b"a = 0"}
        left = {PRED: A, RULES: BASE[RULES], new: b"x = 1"}
        right = {**base, PRED: CODE.replace(b"center = 0", b"center = 2"), old: b"a = 1", new: b"x = 2"}
        rows = {r["path"]: r for r in review._files(base, left, right, base, base)}
        self.assertEqual(rows[new]["A"], "added")
        self.assertEqual(rows[old]["A"], "deleted")
        self.assertEqual(rows[PRED]["shared_functions"], ["rank"])
        for path in (PRED, new, old):
            for order in ("A_then_B", "B_then_A"):
                self.assertEqual(rows[path][order]["text"], "conflict")

    def test_disjoint_functions_and_duplicate_change(self):
        left = {**BASE, PRED: A, RULES: b"Both updated"}
        right = {**left, PRED: CODE.replace(b"return 7", b"return 8")}
        docs, code = review._files(BASE, left, right, BASE, BASE)
        self.assertTrue(docs["same_result"])
        self.assertEqual(docs["A_then_B"]["text"], "clean")
        self.assertEqual(code["A_functions"], ["rank"])
        self.assertEqual(code["B_functions"], ["other"])
        self.assertEqual(code["shared_functions"], [])
        self.assertEqual(code["A_then_B"]["text"], "clean")

    def test_invalid_syntax_is_not_silently_counted_as_disjoint(self):
        bad = {**BASE, PRED: b"def incomplete(:"}
        row, = review._files(BASE, bad, BASE, BASE, BASE)
        self.assertIsNone(row["shared_functions"])


class GitReview(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name).resolve()
        _git(self.repo, "init", "-q", "--bare", "--template=")
        self.dev = self.commit(BASE)
        self.a = self.commit({**BASE, PRED: A}, self.dev)
        self.b = self.commit({**BASE, PRED: B}, self.dev)

    def commit(self, files, *parents):
        entries = []
        for name, data in sorted(files.items()):
            blob = _git(self.repo, "hash-object", "-w", "--stdin", data=data).strip()
            entries.append(b"100644 blob " + blob + b"\t" + name.split("/")[1].encode() + b"\n")
        tree = _git(self.repo, "mktree", data=b"".join(entries)).strip()
        top = _git(self.repo, "mktree", data=b"040000 tree " + tree + b"\tsubmission\n").decode().strip()
        args = [arg for parent in parents for arg in ("-p", parent)]
        return _git(self.repo, "commit-tree", top, *args, "-m", "fixture", timestamp=1735732800).decode().strip()

    def test_cli_keeps_pins_and_requires_behavior_review(self):
        args = [sys.executable, "-IB", review.__file__, "--repo", str(self.repo),
                "--base", self.dev, "--left", self.a, "--right", self.b, "--json"]
        report = json.loads(subprocess.check_output(args))
        self.assertEqual(report["commits"], {"dev": self.dev, "A": self.a, "B": self.b})
        self.assertEqual(report["text_conflicts"], {"A_then_B": [], "B_then_A": []})
        self.assertEqual(report["behavior"], "unverified")
        self.assertEqual(report["evidence"]["rows"], {})
        text = review.markdown(report)
        self.assertIn("tip penalty", text)
        self.assertIn("compactness", text)
        self.assertIn("clean", text)
        self.assertIn("| C | - |", text)
        self.assertEqual(_git(self.repo, "for-each-ref"), b"")

    def test_different_origins_and_missing_new_dev_file(self):
        new = "submission/new.py"
        dev = self.commit({**BASE, new: b"added = 1"}, self.dev)
        b = self.commit({**BASE, PRED: B, new: b"added = 1"}, dev)
        report = review.review(self.repo, dev, self.a, b)
        self.assertEqual(report["diff_bases"], {"A": self.dev, "B": dev})
        row = next(r for r in report["files"] if r["path"] == new)
        self.assertEqual(row["A"], "unchanged")
        self.assertEqual(row["A_vs_dev"], "deleted")
        self.assertEqual(row["A_then_B"]["vs_dev"], "deleted")
        self.assertEqual(row["B_then_A"]["vs_dev"], "unchanged")
        self.assertIn("Order changes the result", review.markdown(report))
        with self.assertRaisesRegex(ValueError, "ancestor"):
            review.review(self.repo, dev, self.a, b, left_base=dev)

    def test_one_source_integrated(self):
        dev = self.commit({**BASE, PRED: A}, self.dev, self.a)
        report = review.review(self.repo, dev, self.a, self.b, left_base=self.dev)
        self.assertEqual(report["in_dev_history"], ["A"])
        self.assertIn("remaining gain", review.markdown(report))
        self.assertEqual(report["files"][0]["A_vs_dev"], "unchanged")
        with self.assertRaisesRegex(ValueError, "distinct full"):
            review.review(self.repo, dev, self.a[:7], self.b)

    def comparison(self, oid, score, *, baseline=0.25):
        version, panel = evidence.panel(12)
        settings = dict(split="development", seed=42, timeout_sec=120, evaluator_version="0.1.0",
                        dataset_version=version, index_sha256=evidence.compare.install_dev.INDEX,
                        scorer_image="sha256:" + "4" * 64, runner_image="sha256:" + "5" * 64)
        cases = [dict(id=k, length=n, base_score=baseline, candidate_score=score,
                      base_status="ok", candidate_status="ok") for k, n in panel]
        scores = dict(total_cases=12, settings=settings, cases=cases)
        sources = {}
        for side, commit in (("base", self.dev), ("candidate", oid)):
            digest = sha256()
            for name, data in sorted(review.archive._files(self.repo, commit).items()):
                digest.update(name.split("/")[1].encode() + b"\0" + len(data).to_bytes(8, "big") + data)
            sources[side] = dict(commit=commit, submission_sha256=digest.hexdigest(), catalog_sha256=None)
            scores[side] = dict(submission_sha256=digest.hexdigest(), valid_rate=1, successful_cases=12,
                                median_runtime_sec=0.2, reward=statistics.fmean(r[side + "_score"] for r in cases))
        parents = _git(self.repo, "rev-list", "--parents", "-1", oid).decode().split()[1:]
        return dict(mode="development", tier="quick", sources=sources, scores=scores, candidate_parents=parents)

    def save(self, name, report):
        path = self.repo / name
        path.write_text(json.dumps(report))
        return path

    def test_paired_reports_include_verified_preview_and_separate_c(self):
        preview = self.commit({**BASE, PRED: A}, self.dev, self.a)
        c = self.commit({**BASE, PRED: B.replace(b"center = 0", b"center = 1")}, self.dev)
        reports = [self.save(name, self.comparison(oid, score))
                   for name, oid, score in (("a", preview, .5), ("b", self.b, .125), ("c", c, .25))]
        report = review.review(self.repo, self.dev, self.a, self.b, combined=c, comparisons=reports)
        rows = report["evidence"]["rows"]
        self.assertEqual(rows["dev"]["score"], .25)
        self.assertEqual(rows["A"]["measured_commit"], preview)
        self.assertEqual(rows["A"]["wins"], 12)
        self.assertEqual(rows["B"]["losses"], 12)
        self.assertEqual(rows["C"]["ties"], 12)
        self.assertIn("12 cases", review.markdown(report))

    def test_equal_means_can_hide_case_disagreement(self):
        a, b = self.comparison(self.a, .5), self.comparison(self.b, .5)
        b["scores"]["cases"][0].update(candidate_score=0, candidate_status="timeout")
        b["scores"]["cases"][1]["candidate_score"] = 1
        b["scores"]["candidate"].update(valid_rate=11 / 12, successful_cases=11)
        paths = [self.save("b", b), self.save("a", a)]
        report = review.review(self.repo, self.dev, self.a, self.b, comparisons=paths)
        table = report["evidence"]
        self.assertEqual(table["rows"]["A"]["score"], table["rows"]["B"]["score"])
        self.assertEqual(table["aligned_cases"], [
            dict(left="A", right="B", equal_scores=10, different_statuses=1)])
        self.assertIn("| A and B | 10 / 12 | 1 |", review.markdown(report))

    def test_mismatched_settings_baseline_and_tampering(self):
        a = self.save("a", self.comparison(self.a, .5))
        b = self.comparison(self.b, .125)
        sources = {oid: review.archive._files(self.repo, oid) for oid in (self.dev, self.a, self.b)}
        commits = dict(dev=self.dev, A=self.a, B=self.b)

        def rejects(data, problem):
            with self.assertRaisesRegex(ValueError, problem):
                review._table(self.repo, [a, self.save("b", data)], commits, sources)

        rejects(self.comparison(self.b, .125, baseline=.375), "case-by-case baseline")
        b["scores"]["settings"]["runner_image"] = "sha256:" + "7" * 64
        rejects(b, "Settings")
        b["scores"]["cases"][0]["candidate_score"] = .2
        rejects(b, "metrics")
        b["sources"]["candidate"]["submission_sha256"] = "9" * 64
        rejects(b, "fingerprints")
        b["sources"]["base"]["commit"] = "0" * 40
        rejects(b, "baseline")
        forged = self.commit({**BASE, PRED: B}, self.dev, self.a)
        rejects(self.comparison(forged, .125), "fingerprints")
