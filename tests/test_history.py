"""Exercise a small first-parent Git history using synthetic public metrics only."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import evidence, history, record_board, revisions


class PanelTests(unittest.TestCase):
    def test_archive_matches_record_without_installing_structures(self):
        evidence.panel.cache_clear()
        with patch.object(evidence.compare.install_dev, "install", side_effect=AssertionError):
            name, cases = evidence.panel()
        self.assertEqual(name, "afdb-v6-af2-dev-v1")
        self.assertEqual(len(cases), 12)
        self.assertEqual(cases, sorted(cases))
        self.assertEqual([size for _, size in cases[:3]], [243, 192, 203])
        with patch.object(evidence.compare.install_dev, "install", side_effect=AssertionError):
            _, extended = evidence.panel(100)
            _, full = evidence.panel(1000)
        self.assertEqual((len(extended), len(full)), (100, 1000))
        self.assertEqual(extended[:12], cases)
        self.assertEqual(full[:100], extended)
        self.assertEqual(full, sorted(set(full)))
        with self.assertRaises(ValueError):
            evidence.panel(72)


class HistoryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "project"
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        (self.repo / "submission").mkdir()
        (self.repo / "rules").mkdir()
        self.source = self.repo / "submission/predict.py"
        self.source.write_text("X = 1\nraise RuntimeError('never executed')\n")
        (self.repo / "submission/RULES.md").write_text("Fixture")
        self.catalog = self.repo / "rules/catalog.json"
        self.catalog.write_text(json.dumps({"version": 1, "rules": [{
            "id": "R001", "name": "fixture", "when": "always", "basis": "manual",
            "limits": "test", "depends_on": [], "code": {"predict.py": ["X"]}}]}))
        self.initial = self.save("Initial fixture")
        self.cases = [(f"{i:064x}", 70) for i in range(1000)]
        mock = patch.object(evidence, "panel", side_effect=lambda n: ("demo", self.cases[:n]))
        mock.start()
        self.addCleanup(mock.stop)
        self.file = self.root / "comparison.json"

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-C", str(self.repo), "-c", "user.name=Example",
             "-c", "user.email=example@test.invalid", "-c", "core.hooksPath=/dev/null",
             "-c", "commit.gpgsign=false", *args], text=True).strip()

    def save(self, title):
        self.git("add", "-A")
        self.git("commit", "-qm", title)
        return self.git("rev-parse", "HEAD")

    def comparison(self, oid, score, *, image="a", failure=False, size=12):
        source, _ = evidence.inspect(self.repo, oid)
        parents = revisions.parents(self.repo, oid)
        side = "candidate" if parents else "base"
        valid = size - int(failure)
        data = {
            "mode": "development",
            "candidate_parents": parents,
            "sources": {"base": {"commit": parents[0] if parents else oid},
                        side: {"commit": oid, **source}},
            "scores": {
                "settings": {"split": "development", "index_sha256": evidence.compare.install_dev.INDEX,
                             "dataset_version": "demo", "evaluator_version": "0.1.0", "seed": 42,
                             "timeout_sec": 120, "runner_image": "sha256:" + image * 64,
                             "scorer_image": "sha256:" + "1" * 64},
                "total_cases": size,
                side: {"reward": score * valid / size,
                       "valid_rate": valid / size,
                       "submission_sha256": source["submission_sha256"],
                       "successful_cases": valid},
                "cases": [{"id": key, "length": length, side + "_score": score,
                           side + "_status": "ok"} for key, length in self.cases[:size]],
            },
            "note": "never publish internal notes",
        }
        if failure:
            data["scores"]["cases"][0].update({side + "_score": 0, side + "_status": "timeout"})
        return data, side

    def attach(self, oid, score, **extra):
        data, side = self.comparison(oid, score, **extra)
        self.file.write_text(json.dumps(data))
        return history.record(self.repo, self.file, oid, side)

    def test_commit_evidence_survives_stale_then_absent_catalog(self):
        self.source.write_text("from other import solve\n")
        self.source.with_name("other.py").write_text("def solve(): return 1\n")
        first = self.save("Rewrite whole predictor")
        self.attach(first, .25)
        original = self.catalog.read_bytes()
        self.catalog.unlink()
        second = self.save("Omit annotations")
        self.attach(second, .375)
        self.save("Record commit results")
        data = history.build(self.repo)
        a, b = data["versions"][1:3]
        self.assertEqual((a["catalog_status"], b["catalog_status"]), ("stale", "absent"))
        self.assertEqual(a["catalog_sha256"], hashlib.sha256(original).hexdigest())
        self.assertIsNone(b["catalog_sha256"])
        self.assertEqual((a["submission_changed"], b["submission_changed"]), (True, False))
        self.assertFalse(any(a["rules"].values()))
        self.assertEqual((a["score"], b["score"]), (.25, .375))
        self.assertIn("stale", history.markdown(data))
        self.catalog.parent.mkdir(exist_ok=True)
        self.catalog.write_bytes(original)
        self.save("Reintroduce invalid catalog")
        with self.assertRaisesRegex(ValueError, "stale annotations"):
            history.build(self.repo)

    def test_records_credits_backslides_and_separate_panels(self):
        oid = self.initial
        for i, score in enumerate((.25, .25, .125, .1875, .375, .5, .75)):
            self.attach(oid, score, image="b" if i == 6 else "a", failure=i == 5)
            if i != 6:
                self.source.write_text(f"X = {i+2}\n")
                oid = self.save(f"Change rule (#{i+10})")
        self.save("Record evidence only")
        data = history.build(self.repo)
        rows = data["versions"]
        self.assertEqual([r["kind"] for r in rows],
                         ["baseline", "evaluated", "evaluated", "evaluated",
                          "record", "evaluated", "baseline", "unscored"])
        self.assertEqual([r["number"] for r in rows], [0, None, None, None, 1, None, 0, None])
        self.assertEqual(rows[4]["delta"], .125)
        self.assertLess(rows[3]["delta"], 0)
        self.assertEqual(rows[2]["rules"]["modified"], ["R001"])
        self.assertEqual(rows[2]["prs"], [11])
        self.assertEqual(len(data["panels"]), 2)
        self.assertEqual(rows[5]["valid_rate"], 11 / 12)
        self.assertIsNone(rows[-1]["score"])
        self.assertEqual(data, history.build(self.repo))
        out = self.root / "out"
        history.export(data, out)
        history.export(data, out)
        self.assertEqual(json.loads((out / "history.json").read_text()), data)
        self.assertIn("R001", (out / "history.md").read_text())
        self.assertNotIn("never publish", (out / "history.html").read_text())

    def test_idempotent_and_committed_only(self):
        path, created = self.attach(self.initial, .25)
        self.assertTrue(created)
        self.assertNotIn("never publish", path.read_text())
        self.assertEqual(self.attach(self.initial, .25), (path, False))
        with self.assertRaisesRegex(ValueError, "already recorded"):
            self.attach(self.initial, .5)
        self.assertFalse(history.build(self.repo)["panels"])
        self.save("Add evidence")
        self.assertTrue(history.build(self.repo)["panels"])
        for change in ("replace", "remove"):
            with self.subTest(change=change):
                if change == "replace":
                    path.write_text("{}")
                else:
                    path.unlink()
                self.save("Alter previous result")
                with self.assertRaisesRegex(ValueError, "cannot be replaced"):
                    history.build(self.repo)

    def test_independent_tiers_on_the_same_revision(self):
        first = self.initial
        legacy, _ = self.attach(first, .75)
        self.assertEqual(legacy.name, f"{first}.json")
        self.save("Commit existing quick receipt")
        full, created = self.attach(first, .25, size=1000)
        self.assertTrue(created)
        self.assertEqual(full.name, f"{first}.1000.json")
        self.assertGreater(full.stat().st_size, 64 * 1024)
        self.assertEqual(self.attach(first, .25, size=1000), (full, False))
        with self.assertRaisesRegex(ValueError, "already recorded"):
            self.attach(first, .5, size=1000)
        extended, _ = self.attach(first, .5, size=100)
        self.assertEqual(extended.name, f"{first}.100.json")
        self.source.write_text("X = 2\n")
        second = self.save("Reviewed change (#2)")
        self.attach(second, .375, size=1000)
        self.attach(second, .5, size=100)
        self.attach(second, .5)
        self.save("Record three new comparisons")
        data = history.build(self.repo)
        self.assertEqual(len(data["panels"]), 3)
        self.assertEqual(len(data["versions"]), 4)
        row = data["versions"][2]
        results = row["evaluations"]
        self.assertEqual(row["score"], .5)
        self.assertEqual([r["tier"] for r in results], ["quick", "extended", "full"])
        self.assertEqual([r["total_cases"] for r in results], [12, 100, 1000])
        self.assertEqual([r["delta"] for r in results], [-.25, 0, .125])
        self.assertEqual([r["kind"] for r in results], ["evaluated", "evaluated", "record"])
        self.assertEqual([r["number"] for r in results], [None, None, 1])
        self.assertEqual(data["panels"][results[2]["panel"]]["records"], [first, second])
        rendered = history.markdown(data)
        self.assertEqual(rendered.count("Reviewed change"), 1)
        for result in results:
            self.assertIn(result["panel"], rendered)
        full.unlink()
        self.save("Try dropping just the full panel")
        with self.assertRaisesRegex(ValueError, "cannot be replaced"):
            history.build(self.repo)

    def test_reject_panel_alias(self):
        path, _ = self.attach(self.initial, .5)
        alias = path.with_suffix(".12.json")
        alias.write_bytes(path.read_bytes())
        self.save("Attempt duplicate receipt for the same panel")
        with self.assertRaisesRegex(ValueError, "revision and tier"):
            history.build(self.repo)

    def test_portable_full_record_matches_audited_history_after_backfill(self):
        first = self.initial
        self.source.write_text("X = 2\n")
        second = self.save("Reviewed change (#2)")
        self.attach(second, .375, size=1000)
        self.attach(second, .75, size=12)
        self.save("Record newer revision first")
        data = history.build(self.repo)
        config = data["panels"][data["versions"][1]["evaluations"][1]["panel"]]["settings"]
        with patch.object(record_board, "settings", return_value=config):
            before = record_board.summary(self.repo, "HEAD")
            self.assertEqual(before["baseline"]["commit"], second)
            path, _ = self.attach(first, .25, size=1000)
            self.assertEqual(record_board.summary(self.repo, "HEAD"), before)
            self.save("Backfill original baseline")
            after = record_board.summary(self.repo, "HEAD")
            full = record_board.build(history.build(self.repo))
            self.assertEqual(after["baseline"]["commit"], first)
            self.assertEqual(after["best"]["commit"], second)
            self.assertEqual(after["record_count"], 1)
            self.assertEqual(after["current"]["same_source_commit"], second)
            for row in full.pop("records"):
                row.pop("version_index")
            self.assertEqual(after, full)
            path.unlink()
            self.save("Drop reviewed full evidence")
            with self.assertRaisesRegex(ValueError, "cannot be replaced"):
                record_board.summary(self.repo, "HEAD")

    def test_reject_mislabeled_receipt(self):
        path, _ = self.attach(self.initial, .5)
        path.rename(path.with_suffix(".100.json"))
        self.save("Attempt to relabel quick as extended")
        with self.assertRaisesRegex(ValueError, "filename"):
            history.build(self.repo)

    def test_reject_mislabeled_or_truncated_comparisons(self):
        data, side = self.comparison(self.initial, .5, size=100)
        data["tier"] = "extended"
        hashes = {key: data["sources"][side][key] for key in evidence.DIGESTS}
        self.file.write_text(json.dumps(data))
        receipt = evidence.from_comparison(self.file, side, self.initial, [], hashes)
        self.assertEqual(len(receipt["cases"]), 100)
        for label, value in [
            (("tier",), "quick"), (("tier",), "full"), (("tier",), None),
            (("scores", "total_cases"), 12), (("scores", "total_cases"), 100.0),
            (("scores", "cases"), data["scores"]["cases"][:-1]),
            (("scores", "cases", -1, "id"), self.cases[100][0]),
            (("scores", "cases", -1, "id"), self.cases[0][0]),
            (("scores", "cases", -1, "length"), 71),
        ]:
            with self.subTest(label=label):
                altered = deepcopy(data)
                part = altered
                for key in label[:-1]:
                    part = part[key]
                part[label[-1]] = value
                self.file.write_text(json.dumps(altered))
                with self.assertRaises(ValueError):
                    evidence.from_comparison(self.file, side, self.initial, [], hashes)
        with self.assertRaisesRegex(ValueError, "complete standard public panel"):
            self.attach(self.initial, .25, size=72)

    def test_only_ancestors_can_be_recorded(self):
        self.git("checkout", "-qb", "other")
        self.source.write_text("X = 23\n")
        outside = self.save("On a branch")
        self.git("checkout", "-q", "main")
        with self.assertRaisesRegex(ValueError, "integrated"):
            self.attach(outside, .5)
        path, _ = self.attach(self.initial, .25)
        path.rename(path.with_name(outside + ".json"))
        self.save("Attempt to include another branch")
        with self.assertRaisesRegex(ValueError, "earlier first-parent"):
            history.build(self.repo)

    def test_reject_bad_public_evidence(self):
        original, side = self.comparison(self.initial, .25)
        hashes = {k: original["sources"]["base"][k] for k in evidence.DIGESTS}
        for key, value in [
            (("mode",), "check"), (("scores", "settings", "split"), "hidden"),
            (("scores", "settings", "runner_image"), "mutable"),
            (("scores", "settings", "seed"), 0), (("scores", "total_cases"), 3),
            (("scores", "cases", 0, "id"), "other"), (("scores", "cases", 0, "length"), True),
            (("scores", "cases", 0, "base_status"), "oom"),
            (("scores", "cases", 0, "base_score"), float("nan")),
            (("scores", "base", "reward"), .8), (("scores", "base", "valid_rate"), .1),
            (("sources", "base", "archive_sha256"), "0" * 64),
            (("sources", "base", "catalog_sha256"), "0" * 64),
            (("sources", "base", "submission_sha256"), "0" * 64),
            (("sources", "base", "commit"), "0" * 40)]:
            with self.subTest(key=key):
                data = deepcopy(original)
                part = data
                for field in key[:-1]:
                    part = part[field]
                part[key[-1]] = value
                self.file.write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    evidence.from_comparison(self.file, side, self.initial, [], hashes)

    def test_reconcile_proposed_and_integrated_merge(self):
        self.source.write_text("X = 4\n")
        merged = self.save("Integrated changes")
        data, side = self.comparison(merged, .25)
        data["sources"][side]["commit"] = "2" * 40
        self.file.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "merge parents differ"):
            history.record(self.repo, self.file, merged, side)
        data["candidate_parents"].append("3" * 40)
        self.file.write_text(json.dumps(data))
        hashes = {k: data["sources"][side][k] for k in evidence.DIGESTS}
        with self.assertRaisesRegex(ValueError, "merge parents differ"):
            evidence.from_comparison(self.file, side, merged, [self.initial, "4"*40], hashes)
        evidence.from_comparison(self.file, side, merged, [self.initial, "3"*40], hashes)
        path, _ = history.record(self.repo, self.file, merged, side)
        payload = json.loads(path.read_text())
        self.assertEqual(payload["measured_commit"], "2" * 40)
        self.assertEqual(payload["revision"], merged)
        self.assertEqual(payload["comparison_sha256"], hashlib.sha256(self.file.read_bytes()).hexdigest())
        self.save("Record merged snapshot")
        new = self.save_another_change()
        with self.assertRaisesRegex(ValueError, "first parent"):
            history.record(self.repo, self.file, new, side)

    def save_another_change(self):
        (self.repo / "note").write_text("follow-up")
        return self.save("Follow-up")

    def test_tamper_on_first_publication(self):
        path, _ = self.attach(self.initial, .25)
        data = json.loads(path.read_text())
        data["score"] = .75
        path.write_text(json.dumps(data))
        self.save("Alter summary")
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            history.build(self.repo)
