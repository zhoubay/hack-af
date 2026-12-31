"""Discovery, source boundaries and cross-author lineage. No live service or candidate execution."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import (attempt_archive, attempts, credit_page, credits, experiment_board as board,
                   improve_publish, open_credit, research_history, trial_links)

BASE, A, B, C = [x * 40 for x in "abcd"]
ROOT = Path(__file__).resolve().parents[1]


def pr(n, head, user):
    return dict(number=n, user=dict(login=f"Author{user}", id=user), state="open",
                base=dict(ref="dev", sha=BASE, repo=dict(full_name=trial_links.PROJECT)),
                head=dict(sha=head, repo={}), changed_files=1, title="untrusted", body="untrusted")


class DiscoveryTests(unittest.TestCase):
    def test_round_snapshot_discovery_projects_only_predictor_paths(self):
        prefix = "records/experiments/20261231-123456ab/"
        rows = [dict(filename=prefix + p, status="added", patch="untrusted")
                for p in ("experiment.json", "submission/predict.py", "submission/RULES.md", "tests/private.py")]
        data = dict(pr(88, A, 1), changed_files=len(rows))
        with patch.object(self, "api", side_effect=[data, rows, data]):
            result = board._candidate(self, 88, BASE, None)
        self.assertEqual(result["files"], ["submission/RULES.md", "submission/predict.py"])
        self.assertEqual(result["selector"], "88@" + A)
        self.assertIn("experiment_snapshot", result["flags"])
        self.assertNotIn("untrusted", json.dumps(result))
        for path in ("submission/predict.py", "records/experiments/20261231-123456ac/experiment.json"):
            rows[-1]["filename"] = path
            with patch.object(self, "api", side_effect=[data, rows]), self.assertRaises(ValueError):
                board._candidate(self, 88, BASE, None)

    def api(self, path):
        if path.endswith("/heads/dev"):
            return {"object": {"sha": BASE}}
        n = int(path.split("/pulls/")[1].split("/")[0])
        if "/files?" in path:
            return [{"filename": "submission/predict.py" if n != 2 else "docs/a",
                     "patch": "untrusted"}]
        if n == 3:
            raise improve_publish.PublishError("untrusted")
        return pr(n, A if n == 8 else B, 1)

    def test_live_projection_is_versioned_and_bounded(self):
        summary = {"current": {"commit": BASE}}
        notes = {8: dict(base=BASE, head=A, cases=1000), 28: dict(base=BASE, head=C, cases=100)}
        with patch.object(board.record_board, "summary", return_value=summary), patch.object(
                board, "notes", return_value=notes):
            data = board.overview(ROOT, "origin/dev", [2, 3, 8, 28], self)
        self.assertTrue(data["local_matches_upstream"])
        self.assertEqual(data["not_inspected"], [3])
        self.assertNotIn("untrusted", json.dumps(data))
        a, b = data["candidates"]
        self.assertEqual(a["selector"], "8@" + A)
        self.assertEqual(a["shared_files_with"], [28])
        self.assertFalse(a["ranked"])
        self.assertEqual(a["evidence"]["cases"], 1000)
        self.assertIsNone(b["evidence"])
        self.assertFalse(data["snapshot_only"])

    def test_offline_and_unavailable_are_explicit(self):
        with patch.object(board.record_board, "summary", side_effect=ValueError):
            data = board.overview(ROOT, "origin/dev", None)
        self.assertTrue(data["snapshot_only"])
        self.assertEqual(data["record_board"]["status"], "unavailable")
        self.assertTrue(all(not r["ranked"] and r["selector"] is None for r in data["candidates"]))

    def test_changed_head_does_not_inherit_measurements(self):
        with patch.object(self, "api", side_effect=[pr(1, A, 1), [dict(filename="submission/x")], pr(1, B, 1)]):
            with self.assertRaisesRegex(ValueError, "moved"):
                board._candidate(self, 1, BASE, None)


def decision(n, head, parents):
    return dict(id=n, target=dict(pr=n, head=head, base=BASE),
                roles=["integration"] if parents else ["idea"], reason="Reviewed diff and paired report.",
                sources=[dict(kind="rewrites", source=dict(pr=p, head=h, base=BASE),
                              reason="Retained the hypothesis and changed the implementation.") for p, h in parents])


class AttributionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name).resolve()
        self.enterContext(patch.object(open_credit, "ARCHIVE", self.directory))
        self.enterContext(patch.object(open_credit, "REVIEWED", {}))
        self.enterContext(patch("tools.quick_experiments.reviewed", return_value=[]))
        self.enterContext(patch("tools.improve_review._git", return_value=BASE.encode()))
        self.enterContext(patch("tools.improve_review.patch_bytes", return_value=b"patch"))
        self.prs = {1: pr(1, A, 1), 2: pr(2, B, 2), 3: pr(3, C, 1)}

    def api(self, path):
        return self.prs[int(path.split("/")[-1])]

    def prepare(self, draft):
        return open_credit.prepare(ROOT, self, draft, [BASE])

    def add(self, draft):
        row = self.prepare(draft)
        pending = attempt_archive._stage(row, self.directory, row["id"], None)
        self.assertFalse(pending["written"])
        staged = attempt_archive._stage(row, self.directory, row["id"], pending["sha256"])
        self.assertTrue(staged["written"])
        open_credit.REVIEWED.update(staged["pin"])

    def test_roles_survive_replacement_and_self_citations_are_separate(self):
        self.add(decision(1, A, []))
        self.add(decision(2, B, [(1, A)]))
        third = decision(3, C, [(1, A), (2, B)])
        third["sources"][1]["kind"] = "replaces"
        self.add(third)
        directory = credits.build([BASE], rows=[], check=True)
        first, second = directory["contributors"]
        self.assertEqual(first["self_citations"], 1)
        self.assertEqual(first["external_citations"], 1)
        self.assertEqual(first["open_roles"], {"idea": 1, "integration": 1})
        self.assertEqual(second["descendant_prs"], [3])
        self.assertIn("Replacement", credit_page.render(directory))
        profile = research_history._viewer()._profile(directory, "author1")
        self.assertEqual(len(profile["works"]), 2)
        self.assertEqual(credits.build([C], rows=[])["works"], [])
        path = self.directory / "1.json"
        path.write_bytes(path.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "Unreviewed"):
            credits.build([BASE], rows=[])

    def test_archive_to_pr_deduplicates_multiple_citations(self):
        draft = decision(2, B, [(1, A)])
        expid = "f" * 64
        draft["sources"].append(dict(source=dict(experiment=expid), kind="compares", reason="Matched control."))
        self.prs = {2: self.prs[2]}
        author = dict(login="Author1", id=1)
        source = dict(author="Author1", base_commit=BASE, candidate_commit=C, patch_sha256="d"*64)
        with patch("tools.experiment_archive.fetch", return_value=source), patch.object(
                self, "api", side_effect=[pr(1, A, 1), author, self.prs[2]]):
            self.add(draft)
        result = credits.build([BASE], rows=[])
        self.assertEqual(result["contributors"][0]["external_citations"], 1)
        self.assertIn(expid, credit_page.render(result))

    def test_moved_head_and_duplicate_sources_fail_closed(self):
        d = decision(2, B, [(1, A)])
        self.prs[2]["head"]["sha"] = C
        with self.assertRaisesRegex(ValueError, "changed"):
            self.prepare(d)
        self.prs[2]["head"]["sha"] = B
        d["sources"] *= 2
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.prepare(d)
        d["sources"] = []
        with self.assertRaisesRegex(ValueError, "needs a source"):
            self.prepare(d)

    def test_earlier_ancestor_cannot_claim_a_dev_change(self):
        d = decision(1, A, [])
        d["target"]["base"] = B
        with self.assertRaisesRegex(ValueError, "unique dev merge base"):
            open_credit.prepare(ROOT, self, d, [B, BASE])

    def test_same_snapshot_keeps_multiple_measurement_ids(self):
        self.add(decision(1, A, []))
        archive = dict(author="Author1", base_commit=BASE, candidate_commit=A,
                       patch_sha256=sha256(b"patch").hexdigest())
        for n, head in ((2, B), (3, C)):
            draft = decision(n, head, [(1, A)])
            draft["sources"][0]["source"] = dict(experiment=str(n)*64)
            with patch("tools.experiment_archive.fetch", return_value=archive), patch.object(
                    self, "api", side_effect=[self.prs[1]["user"], self.prs[n]]):
                self.add(draft)
        result = credits.build([BASE], rows=[])
        self.assertEqual(len(result["works"]), 3)
        self.assertEqual(len(result["works"][0]["sources"]), 3)
        self.assertEqual(result["contributors"][0]["external_citations"], 1)

    def test_credit_cycle_rejected_and_preview_bound_to_exact_decision(self):
        row = self.prepare(decision(1, A, []))
        altered = deepcopy(row)
        altered["reason"] = "Different evidence."
        with self.assertRaisesRegex(ValueError, "changed"):
            attempt_archive._stage(altered, self.directory, 1, sha256(attempts.encode(row)).hexdigest())
        self.add(decision(2, B, [(1, A)]))
        self.add(decision(1, A, [(2, B)]))
        with self.assertRaises(ValueError):
            credits.build([BASE], rows=[])
