"""Replay manual and automatic pre-merge decisions against real two-parent Git history."""
from copy import deepcopy
import unittest
from unittest.mock import patch

import test_quick_credit as fixture
from tools import (attribution_auto as auto, attribution_gate as gate, attribution_import as importer,
                   attribution_signals, leaderboard, leaderboard_page, open_credit, quick_experiments as quick)
from tools.improve_review import _git


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.t = t = fixture.QuickCreditTests()
        self.addCleanup(t.doCleanups)
        t.setUp()
        t.archive()
        owner = dict(id=13, login="zhoubay", type="User")
        t.pr.update(state="closed", body=f"Attribution: {fixture.QID} Reused the rule.", comments=1)
        t.pr["base"]["repo"].update(owner=owner)
        t.pr["base"]["sha"] = t.base
        t.pr["user"]["type"] = "User"
        self.tree = _git(t.repo, "rev-parse", t.merge + "^{tree}").decode().strip()
        report = gate.evaluate(dict(t.pr, attribution_tree=self.tree), [], list(quick.reviewed()), [], owner["id"])
        prefix = f"/hack-af attribution {fixture.QID} {report['bindings'][fixture.QID]}"
        self.comment = fixture.comment(8184614104, owner, prefix + " rewrites Removed the cap.\n"
                                       "Implementation: Linear decoder and tests.")
        self.comment.update(issue_url=f"https://api.github.com/repos/{quick.PROJECT}/issues/42",
                            created_at="2026-12-29T13:00:00Z", updated_at="2026-12-29T13:00:00Z")
        self.data = dict(dev=t.merge, prs=[t.pr], ledger=t.ledger, comments={"42": [self.comment]})

    def stage(self, **kwargs):
        return importer.stage(self.t.repo, self.data, **kwargs)

    def auto_adoption(self, author=None):
        """Integrate a Quick change under a new head, retaining the original patch."""
        t = self.t
        t.head = t.commit("return size")
        tree = _git(t.repo, "rev-parse", t.head + "^{tree}").decode().strip()
        t.merge = _git(t.repo, "commit-tree", tree, "-p", t.base, "-p", t.head,
                       "-m", "Merge pull request #42", timestamp=1700000001).decode().strip()
        self.data["dev"] = t.merge
        t.pr.update(merge_commit_sha=t.merge, head=dict(sha=t.head), user=author or dict(
            type="Bot", id=375041201, login="zhoubay-hack-af-agent[bot]"))
        report = gate.evaluate(dict(t.pr, attribution_tree=tree), [], list(quick.reviewed()), [], 13)
        binding = report["bindings"][fixture.QID]
        kind, reason = attribution_signals.rule(dict(exact=True), True)
        self.comment.update(user=fixture.BOT, body=auto.receipt(fixture.QID, binding, "rules", kind, reason))
        return report["bindings"]

    def test_automatic_proof_uses_merge_parent_even_when_api_base_is_stale(self):
        self.auto_adoption()
        self.t.pr["base"]["sha"] = "f" * 40
        with patch.object(open_credit, "_identity", wraps=open_credit._identity) as verify:
            self.assertEqual(self.stage()["imported"], {"42": self.comment["id"]})
        self.assertEqual(verify.call_args.kwargs["submitted"], quick.get(fixture.QID)["created_at"])

    def test_automatic_integration_preserves_bot_identity_and_consent(self):
        self.auto_adoption()
        record = quick.get(fixture.QID)
        private = dict(record, public_credit=False, contributor=None, author_id=None, repo=None,
                       consent=int(fixture.QID[1:]))
        with patch.object(quick, "reviewed", return_value=[private]):
            self.assertEqual(self.stage()["skipped"], {"42": "awaiting-consent"})
        withdrawal = fixture.comment(8184614105, fixture.AUTHOR, f"/hack-af consent {fixture.QID} none")
        with patch.dict(self.data, ledger=self.t.ledger + [withdrawal]):
            self.assertFalse(self.stage()["pins"])
        result = self.stage(write=True)
        self.assertEqual(result["imported"], {"42": self.comment["id"]})
        open_credit.REVIEWED.update(result["pins"])
        row, = open_credit.reviewed(check=True)
        self.assertEqual(row["review"]["comments"][fixture.QID]["method"], "rules")
        self.assertEqual(row["target"]["contributor"], "zhoubay-hack-af-agent[bot]")
        board = leaderboard.build(self.t.history())
        self.assertEqual(board["promotions"][0]["attribution"]["methods"][0]["contributor"], "BNSWT")
        self.assertIn("@BNSWT", leaderboard_page.render(board))
        self.assertNotIn('href="https://github.com/zhoubay-hack-af-agent"', leaderboard_page.render(board))
        for changes in (dict(author_id=5), dict(contributor="zhoubay-hack-af-agent")):
            with patch.dict(row["target"], changes), self.assertRaises(ValueError):
                open_credit._validate(row, resolved=True)

    def test_untrusted_automatic_proof_or_pr_author_does_not_register(self):
        self.auto_adoption()
        for change in (dict(user=fixture.AUTHOR), dict(issue_url="elsewhere"),
                       dict(updated_at="2026-12-29T13:01:00Z"),
                       dict(created_at="2026-12-29T15:00:00Z", updated_at="2026-12-29T15:00:00Z")):
            with self.subTest(change=change), patch.dict(self.comment, change):
                self.assertFalse(self.stage()["pins"])
        for change in (dict(id=5), dict(login="other[bot]"), dict(type="User")):
            with self.subTest(change=change), patch.dict(self.t.pr["user"], change):
                self.assertEqual(self.stage()["skipped"], {"42": "cannot-verify"})
        with patch.dict(self.t.pr, body=self.t.pr["body"] + " Revised."):
            self.assertFalse(self.stage()["pins"])

    def test_post_merge_appeal_holds_registration_only_for_its_bound_revision(self):
        binding = self.auto_adoption()[fixture.QID]
        appeal = dict(self.comment, id=8184614105, user=fixture.AUTHOR,
                      created_at="2026-12-29T14:02:00Z", updated_at="2026-12-29T14:02:00Z",
                      body=f"{auto.APPEAL} {fixture.QID} {binding}")
        self.t.pr["comments"] = 2
        self.data["comments"]["42"].append(appeal)
        self.assertEqual(self.stage()["skipped"], {"42": "post-merge-review"})
        appeal["body"] = appeal["body"].replace(binding, "a" * 64)
        self.assertEqual(self.stage()["imported"], {"42": self.comment["id"]})

    def test_owner_pr_requires_automated_decisions_for_all_adopted_sources(self):
        self.auto_adoption(self.t.pr["base"]["repo"]["owner"])
        open_credit.REVIEWED.update(self.stage(write=True)["pins"])
        row, = open_credit.reviewed(check=True)
        proof = row["review"]["comments"][fixture.QID]
        for method in ("rules", "deepseek-flash", "deepseek-v4-pro"):
            proof["method"] = method
            open_credit._validate(row, resolved=True)
        proof["method"] = "manual"
        with self.assertRaises(ValueError):
            open_credit._validate(row, resolved=True)
        del proof["method"]
        with self.assertRaisesRegex(ValueError, "self-approval"):
            open_credit._validate(row, resolved=True)

    def test_mixed_proofs_keep_distinct_comment_ids_and_the_owner_note(self):
        t = self.t
        qid = "Q8184614200"
        for i, c in enumerate(t.ledger[:3]):
            text = c["body"].replace(fixture.QID[1:], qid[1:]).replace(t.source, t.head)
            t.ledger.append(fixture.comment(int(qid[1:]) + i, c["user"], text))
        quick.REVIEWED.update(quick.stage(t.repo, t, [qid], write=True))
        t.pr.update(comments=2, body=t.pr["body"] + f"\nAttribution: {qid} Reworked the prior approach.")
        bindings = self.auto_adoption()
        text = (f"{gate.COMMAND} {qid} {bindings[qid]} rewrites Changed the selection rule.\n"
                "Implementation: Combined both prior contributions.")
        self.data["comments"]["42"].append(dict(self.comment, id=8184614210, body=text,
                                                user=t.pr["base"]["repo"]["owner"]))
        open_credit.REVIEWED.update(self.stage(write=True)["pins"])
        row, = open_credit.reviewed(check=True)
        proofs = row["review"]["comments"]
        self.assertEqual(row["id"], 8184614210)
        self.assertEqual(row["reason"], "Combined both prior contributions.")
        self.assertNotIn("method", proofs[qid])
        self.assertEqual(proofs[fixture.QID]["method"], "rules")
        self.assertNotEqual(proofs[qid]["id"], proofs[fixture.QID]["id"])

    def test_preview_register_and_preserve_corrections(self):
        original = deepcopy(self.data)
        preview = self.stage()
        self.assertEqual(preview["imported"], {"42": self.comment["id"]})
        self.assertEqual(list(open_credit.ARCHIVE.iterdir()), [])
        self.assertEqual(self.data, original)
        module = self.t.repo / "open_credit.py"
        module.write_bytes(b"REVIEWED = {}\n")
        with patch.object(open_credit, "__file__", str(module)):
            self.assertEqual(self.stage(write=True, pin=True), preview)
        self.assertIn(next(iter(preview["pins"].values())), module.read_text())
        open_credit.REVIEWED.update(preview["pins"])
        row, = open_credit.reviewed(check=True)
        self.assertEqual(row["review"]["tree"], self.tree)
        self.assertEqual(row["review"]["comments"][fixture.QID]["id"], self.comment["id"])
        promotion, = leaderboard.build(self.t.history())["promotions"]
        self.assertEqual(promotion["attribution"]["methods"][0]["contributor"], "BNSWT")
        self.assertEqual(self.stage(write=True)["skipped"], {"42": "already-reviewed"})
        self.assertEqual(row, next(open_credit.reviewed()))

    def test_different_merged_tree_or_premerge_tip_invalidates_approval(self):
        t = self.t
        # The live dev tip can move after integration without changing its reviewed parents.
        t.pr["base"]["sha"] = self.data["dev"] = _git(
            t.repo, "commit-tree", self.tree, "-p", t.merge, "-m", "Later", timestamp=1700000001
        ).decode().strip()
        self.assertTrue(self.stage()["pins"])
        older = _git(t.repo, "commit-tree", self.tree, "-p", t.base, "-m", "Dev update",
                     timestamp=1700000001).decode().strip()
        alternate = _git(t.repo, "rev-parse", t.source + "^{tree}").decode().strip()
        for tree, base in ((self.tree, older), (alternate, t.base)):
            t.pr["merge_commit_sha"] = self.data["dev"] = _git(
                t.repo, "commit-tree", tree, "-p", base, "-p", t.head, "-m", "Merge", timestamp=1700000002
            ).decode().strip()
            self.assertFalse(self.stage()["pins"])

    def test_independent_self_edited_late_or_missing_decisions_give_no_credit(self):
        independent = self.comment["body"].split(" rewrites ")[0] + " independent Unrelated code."
        for change in (dict(body=independent), dict(updated_at="2026-12-29T13:01:00Z"),
                       dict(user=self.t.pr["user"]), dict(created_at="2026-12-29T15:00:00Z",
                                                         updated_at="2026-12-29T15:00:00Z")):
            with self.subTest(change=change), patch.dict(self.comment, change):
                self.assertFalse(self.stage(write=True)["pins"])
        self.data["comments"]["42"] = []
        self.assertFalse(self.stage(write=True)["pins"])
        self.assertEqual(list(open_credit.ARCHIVE.iterdir()), [])

    def test_manual_review_and_withdrawal_take_priority(self):
        self.t.approve()
        self.assertEqual(self.stage()["skipped"], {"42": "already-reviewed"})
        with patch.object(open_credit, "REVIEWED", {}):
            self.t.ledger.append(fixture.comment(8184614105, fixture.AUTHOR,
                                                f"/hack-af consent {fixture.QID} none"))
            self.assertFalse(self.stage()["pins"])

    def test_later_consent_unlocks_existing_approval_but_future_requests_cannot_block_it(self):
        record = quick.get(fixture.QID)
        private = dict(record, public_credit=False, contributor=None, author_id=None, repo=None,
                       consent=int(fixture.QID[1:]))
        with patch.object(quick, "reviewed", return_value=[private]):
            self.assertEqual(self.stage()["skipped"], {"42": "awaiting-consent"})
        self.t.ledger[-1].update(created_at="2026-12-29T15:00:00Z", updated_at="2026-12-29T15:00:00Z")
        future = dict(record, id="Q8184614155", created_at="2026-12-29T15:30:00Z")
        self.data["prs"].append(dict(self.t.pr, number=41, merged=False))
        self.data["comments"]["41"] = []
        with patch.object(quick, "reviewed", return_value=[record, future]):
            result = self.stage()
        self.assertEqual(result["imported"], {"42": self.comment["id"]})
        self.assertEqual(result["skipped"], {"41": "cannot-verify"})
