"""Exercise the complete offline relay. No fixture is a real person or a real PR."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_credit_review import cite, experiment, role
from test_attempts import isolate_credits
from tools import (attempt_archive, attempts, community, credit_page, credit_review,
                   credits, pr_credit, research_history, research_refs)


class RelayTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        isolate_credits(self, root)
        self.enterContext(patch.object(attempts, "ARCHIVE", root / "attempts"))
        self.enterContext(patch.object(attempts, "REVIEWED", {}))
        attempts.ARCHIVE.mkdir()
        self.base = "a" * 40
        self.enterContext(patch.object(attempt_archive, "_baseline", return_value=[self.base]))
        self.first = dict(experiment(1), contributor="Alice", hypothesis="Test the original control.")
        self.a = self.first["attempt_id"]
        self.second = dict(experiment(2, self.a), contributor="Bob", hypothesis="Recheck the result.")
        self.b = self.second["attempt_id"]
        self.reproduce = role("independent_replication", target=self.a, outcome="confirmed")
        self.prior = cite(self.a)
        self.add(self.first, roles=[role("valuable_negative")])
        self.add(self.second, roles=[self.reproduce], refs=[self.prior])
        self.proposal = dict(proposal="Q001", reason="Changed the decision after checking both sources.")
        self.reference = cite(self.b, "uses")
        self.bound = dict(task="T001", base_commit=self.base, candidate_commit="c"*40,
                          patch_sha256="e"*64, references=[self.reference])
        self.pr = dict(number=71, user=dict(id=3, login="Carol"), created_at="2026-12-12T12:00:02Z",
                       base=dict(ref="dev", repo=dict(full_name=community.PROJECT)),
                       head=dict(ref="harbor/" + "c"*40, sha="c"*40), body=research_refs.section(self.bound))

    def api(self, path):
        self.assertEqual(path, f"repos/{community.PROJECT}/pulls/71")
        return self.pr

    def add(self, row, *, roles=None, refs=None):
        key = row["attempt_id"]
        raw = attempts.encode(row)
        (attempts.ARCHIVE / (key + ".json")).write_bytes(raw)
        attempts.REVIEWED[key] = sha256(raw).hexdigest()
        if roles or refs:
            data = dict(credit_review._template(row), roles=roles or [], references=refs or [])
            raw = attempts.encode(data)
            (credit_review.ARCHIVE / (key + ".json")).write_bytes(raw)
            credit_review.REVIEWED[key] = sha256(raw).hexdigest()

    def stage(self, digest=None):
        return attempt_archive.stage_pr(self, 71, proposal=self.proposal, accept_sha256=digest)

    def accept(self):
        preview = self.stage()
        self.assertFalse(preview["written"])
        result = self.stage(preview["sha256"])
        self.assertTrue(result["written"])
        self.assertFalse(self.stage(preview["sha256"])["written"])
        with self.assertRaisesRegex(ValueError, "pins"):
            attempt_archive.check()
        self.assertEqual(len(credits.build()["works"]), 2)
        pr_credit.REVIEWED.update(result["pin"])
        attempt_archive.check("origin/dev")

    def test_pr_without_issue_handoff_credits_the_chain(self):
        self.accept()
        result = credits.build([self.base])
        a, b, c = result["contributors"]
        self.assertEqual([a["valuable_negatives"], b["independent_replications"], c["rule_proposals"]],
                         [1, 1, 1])
        self.assertEqual([x["external_citations"] for x in (a, b, c)], [1, 1, 0])
        self.assertEqual(a["descendant_prs"], [71])
        self.assertEqual(b["descendant_prs"], [71])
        self.assertEqual(c["linked_prs"], [71])
        self.assertEqual([w["external_citations"] for w in result["works"]], [1, 1, 0])
        self.assertEqual([w["descendant_prs"] for w in result["works"]], [[71], [71], []])
        self.assertNotIn("trial_id", json.dumps(result))
        self.assertNotIn("patch_sha256", json.dumps(result))
        self.assertIn('href="#work-P71"', credit_page.render(result))
        self.assertEqual(credits.build(["f"*40])["works"], [])
        task, _, audit = community.brief()["tasks"]
        self.assertEqual(task["research_credits"][-1]["pr"], 71)
        self.assertNotIn("research_credits", audit)
        viewer = research_history._viewer()
        parser = argparse.ArgumentParser()
        viewer.add_queries(parser)
        data = dict(base_commit=self.base, experiments=[], versions=[], catalogs={}, credits=result,
                    attempts=research_history._attempts({self.base}))
        def query(*args):
            return viewer.select(data, parser.parse_args(args))
        self.assertEqual(query("--contributors")["contributors"], [a, b, c])
        self.assertEqual(query("--contributor", "BOB"), query("--contributor", "id:2"))
        self.assertEqual(query("--contributor", "bob")["incoming"][0]["source"], "P71")
        self.assertEqual(query("--attempt", self.b)["incoming"][0]["pr"], 71)
        self.assertEqual(query("--task", "T001")["reviewed_works"], result["works"])
        with self.assertRaisesRegex(ValueError, "Unknown"):
            query("--contributor", "absent")

    def test_diamond_then_report_credits_each_distinct_study_once(self):
        extra = cite(self.a, "explains")
        self.pr["body"] = research_refs.section(dict(self.bound, references=[self.reference, extra]))
        self.accept()
        initially = credits.build()["contributors"]
        self.assertEqual(initially[0]["external_citations"], 2)
        self.assertEqual(initially[0]["descendant_prs"], [71])
        c = dict(experiment(3, self.a, self.b, change=0.125), contributor="Carol",
                 created_at="2026-12-12T12:00:03Z")
        c["evidence"].update(candidate_commit="c"*40, patch_sha256="e"*64)
        self.add(c, roles=[role("rule_proposal", proposal="Q001")], refs=[extra])
        joined = credits.build()
        self.assertEqual(initially, joined["contributors"])
        self.assertEqual(len(joined["works"]), 3)
        self.assertEqual(joined["works"][-1]["pr"], 71)
        self.assertEqual(len(joined["works"][-1]["references"]), 2)
        self.assertEqual(len(joined["works"][-1]["roles"]), 1)

    def test_context_self_citations_and_same_author_multiple_works(self):
        self.add(dict(experiment(3, self.a), author_id=1, contributor="AliceUpdated"),
                 refs=[cite(self.a, "explains")])
        other = experiment(4, self.a, f"A{3:020x}")
        self.add(other, refs=[cite(k, "challenges") for k in other["parent_attempts"]])
        self.add(experiment(5, self.a))
        self.add(dict(experiment(6, task="T002"), author_id=1, contributor="AliceUpdated"))
        result = credits.build()
        first = result["contributors"][0]
        self.assertEqual(first["external_citations"], 2)
        self.assertEqual(first["self_citations"], 1)
        self.assertEqual(first["citing_authors"], 2)
        self.assertEqual(first["contributor"], "AliceUpdated")
        self.assertEqual(len(result["contributors"]), 4)
        self.assertIn("context", {r["kind"] for w in result["works"] for r in w["references"]})

    def test_round_archive_pins_both_the_measured_candidate_and_the_pr_head(self):
        verify = self.enterContext(patch.object(pr_credit, "_verify_archive"))
        head = "d" * 40
        repo = "Carol/hack-af"
        self.pr["head"].update(sha=head, repo=dict(full_name=repo))
        line = pr_credit.improve_publish.archive_line(repo, head, "20261231-abcdaaaa", "000001")
        self.pr["body"] = line + "\n\n" + self.pr["body"]
        commit = dict(sha=head, parents=[dict(sha=self.base)],
                      message="Archive experiment 20261231-abcdaaaa for round 000001\n\n"
                              f"Reviewed candidate {self.bound['candidate_commit']}\n"
                              f"Patch SHA-256 {self.bound['patch_sha256']}")
        api = self.api
        self.api = lambda path: commit if path == f"repos/{repo}/git/commits/{head}" else api(path)
        first = self.stage()
        self.pr["body"] = "Attribution: independent\r\n\r\n" + self.pr["body"]
        self.assertEqual(self.stage()["sha256"], first["sha256"])
        with patch.dict(self.pr, body=line + "\n" + self.pr["body"]), self.assertRaisesRegex(ValueError, "single"):
            self.stage()
        with patch.dict(self.pr, body=self.pr["body"].replace("round 000001", "round 000002")), \
                self.assertRaisesRegex(ValueError, "archive changed"):
            self.stage()
        self.pr["head"]["sha"] = "e"*40
        with self.assertRaisesRegex(ValueError, "Source changed"):
            self.stage(first["sha256"])
        preview = self.stage()
        self.assertEqual(verify.call_args.args[1:5], (head, "e"*40, "20261231-abcdaaaa", "000001"))
        self.stage(preview["sha256"])
        row = json.loads((pr_credit.ARCHIVE / "71.json").read_text())
        self.assertEqual(row["candidate_commit"], self.bound["candidate_commit"])
        self.assertEqual(row["experiment_commit"], head)
        self.assertEqual(row["reviewed_head"], "e"*40)
        for delta in (dict(sha="e"*40), dict(parents=[dict(sha="0"*40)]),
                      dict(message=commit["message"].replace("abcdaaaa", "abcdffff")),
                      dict(message=commit["message"].replace("c"*40, "d"*40))):
            with patch.dict(commit, delta), self.assertRaises(ValueError):
                self.stage()

    def test_invalid_pr_or_changed_source_stops_before_credit(self):
        preview = self.stage()
        for delta in (dict(head=dict(self.pr["head"], sha="f"*40)),
                      dict(base=dict(self.pr["base"], ref="main")),
                      dict(created_at=self.first["created_at"]),
                      dict(body=research_refs.section(dict(self.bound, task="T002"))),
                      dict(body=research_refs.section(dict(self.bound, base_commit="f"*40))),
                      dict(body=self.pr["body"].replace("#issuecomment-2", "#issuecomment-4")),
                      dict(body=self.pr["body"] * 2)):
            with patch.dict(self.pr, delta), self.assertRaises(ValueError):
                self.stage()
        self.pr["user"]["id"] = 4
        with self.assertRaisesRegex(ValueError, "Source changed"):
            self.stage(preview["sha256"])
        self.assertFalse(list(pr_credit.ARCHIVE.iterdir()))

    def test_original_proposal_can_explicitly_declare_no_references(self):
        self.pr["body"] = research_refs.markdown(dict(self.bound, references=[]))
        self.accept()
        a, b, c = credits.build()["contributors"]
        self.assertEqual(c["rule_proposals"], 1)
        self.assertEqual((a["descendant_prs"], b["descendant_prs"]), ([], []))
        self.assertEqual(b["external_citations"], 0)

    def test_reject_conflicting_or_modified_credits(self):
        self.accept()
        other = dict(experiment(3), author_id=3)
        other["evidence"].update(patch_sha256="e"*64)
        self.add(other, roles=[role("rule_proposal", proposal="Q003")])
        with self.assertRaisesRegex(ValueError, "same proposal"):
            credits.build()
        path = pr_credit.ARCHIVE / "71.json"
        path.write_bytes(path.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "Unreviewed PR"):
            credits.build()
