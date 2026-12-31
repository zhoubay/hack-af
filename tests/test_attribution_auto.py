"""Offline review and replay of source decisions. Never access a provider or GitHub."""
from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

import test_attribution_gate as fixture
from tools import attribution_auto as auto, attribution_gate as gate, attribution_model as model

Q = fixture.Q
PATH = f"{gate.API}/issues/12/comments"
SIGNAL = dict(added=4, removed=1, functions=1, source_fingerprints=8, unique_added=3,
              candidate_edits=11, simple_call=False, alternative=False, exact=False)
STRONG = dict(SIGNAL, added=6, unique_added=6)
YES = ("uses", model._reason("uses", SIGNAL, True))
UNKNOWN = ("uncertain", model._reason("uncertain", SIGNAL, True))


class Review(fixture.FakeGitHub):
    def api(self, path, data=None, **kwargs):
        if path == f"{gate.API}/issues/comments/22" and kwargs.get("method") == "PATCH":
            summary, = [row for row in self.comments if row["id"] == 22]
            summary.update(data)
            return summary
        if path == PATH and data and data["body"].startswith(auto.MARKER):
            comment = dict(fixture.command(""), id=10 + len(self.comments), user=fixture.BOT, **data)
            self.comments.append(comment)
            return comment
        return super().api(path, data, **kwargs)


class Automatic(unittest.TestCase):
    def setUp(self):
        self.api = Review()
        self.api.pr["attribution_signals"] = {Q: SIGNAL}
        self.row = fixture.record()
        self.env = dict(GITHUB_EVENT_NAME="pull_request_target", GITHUB_REPOSITORY=gate.PROJECT,
                        GITHUB_REF="refs/heads/dev", GITHUB_SHA=fixture.BASE)
        self.event = dict(repository=fixture.REPO, number=12, pull_request=self.api.pr)
        self.enterContext(patch.object(gate, "_git", return_value=fixture.BASE.encode()))
        self.enterContext(patch.object(gate.quick_experiments, "reviewed", return_value=[self.row]))
        self.enterContext(patch.object(gate, "_inspect", return_value={Q: "shared edits"}))
        self.paid = self.enterContext(patch.object(auto.budget, "review", return_value=YES))

    def run_gate(self):
        return gate.run(self.api, self.env, self.event)

    def check(self):
        return gate.evaluate(self.api.pr, self.api.comments, [self.row], [Q], fixture.OWNER["id"])

    def test_rules_are_free_and_consent_is_separate(self):
        self.api.pr["attribution_signals"][Q] = STRONG
        self.row["public_credit"] = False
        self.assertTrue(self.run_gate())
        self.assertTrue(self.run_gate())
        self.paid.assert_not_called()
        self.assertEqual(self.check()["awaiting_consent"], [Q])
        self.assertEqual(self.check()["decisions"][Q]["method"], "rules")
        self.assertEqual(len(self.api.comments), 2)

    def test_flash_then_pro_only_for_uncertainty_and_never_again_on_replay(self):
        self.paid.side_effect = [UNKNOWN, YES]
        self.assertTrue(self.run_gate())
        self.assertEqual([c.args[1] for c in self.paid.call_args_list], [model.FLASH, model.PRO])
        self.assertEqual(self.check()["decisions"][Q]["method"], model.PRO)
        self.assertTrue(self.run_gate())
        self.assertEqual(self.paid.call_count, 2)
        self.assertNotIn("PR-author", self.api.comments[0]["body"])

    def test_unresolvable_evidence_and_pro_uncertainty_stay_pending(self):
        self.api.pr["attribution_signals"][Q] = dict(SIGNAL, unique_added=0)
        self.assertFalse(self.run_gate())
        self.paid.assert_not_called()
        self.api.pr["attribution_signals"][Q] = SIGNAL
        self.paid.return_value = UNKNOWN
        self.assertFalse(self.run_gate())
        self.assertEqual(self.paid.call_count, 2)
        self.assertIn("insufficient", self.api.comments[0]["body"])

    def test_appeals_and_latest_manual_decision_take_priority(self):
        self.assertTrue(self.run_gate())
        self.assertEqual(self.paid.call_count, 1)
        result = self.check()
        self.assertEqual(result["decisions"][Q]["method"], model.FLASH)
        binding = result["bindings"][Q]
        appeal = dict(fixture.command(""), user=fixture.AUTHOR, id=99,
                      body=f"{auto.APPEAL} {Q} {binding}\nPlease check.")
        self.api.comments.append(appeal)
        self.assertFalse(self.run_gate())
        self.api.comments.append(fixture.command(binding, "independent Separate derivation."))
        self.assertTrue(self.run_gate())
        self.assertEqual(self.check()["decisions"][Q]["kind"], "independent")
        self.api.comments.append(dict(appeal, id=101))
        self.assertFalse(self.run_gate())
        self.assertEqual(self.paid.call_count, 1)

    def test_edited_or_forged_receipt_and_changed_revision(self):
        self.assertTrue(self.run_gate())
        proof = self.api.comments[0]
        for edit in [dict(updated_at="later"), dict(issue_url="somewhere"),
                     dict(body=proof["body"] + " Text")]:
            with patch.dict(proof, edit), self.assertRaises(ValueError):
                self.check()
        with patch.dict(proof, user=fixture.AUTHOR):
            self.assertFalse(self.check()["ready"])
        with patch.dict(self.api.pr, attribution_tree="1"*40):
            self.assertFalse(self.check()["ready"])
        with patch.dict(self.api.pr, body=fixture.DECLARED + " A change."):
            self.assertFalse(self.check()["ready"])
        self.api.comments.append(deepcopy(proof))
        with self.assertRaises(ValueError):
            self.check()

    def test_service_errors_block_even_advisory_and_never_escalate(self):
        self.env.update(ATTRIBUTION_MODE="advisory")
        for err in (ValueError("unsafe secret"), auto.budget.Unavailable("Monthly budget exhausted.")):
            self.paid.side_effect = err
            self.assertFalse(self.run_gate())
            self.assertEqual(self.api.statuses[-1], "failure")
            self.assertNotIn("unsafe secret", self.api.comments[0]["body"])
        self.assertEqual([c.args[1] for c in self.paid.call_args_list], [model.FLASH] * 2)

    def test_retry_requires_owner_dispatch(self):
        self.event["sender"] = fixture.OWNER
        self.env.update(GITHUB_ACTOR="zhoubay")
        self.paid.return_value = UNKNOWN
        self.assertFalse(self.run_gate())
        self.assertFalse(self.paid.call_args.kwargs["retry"])
        self.env.update(GITHUB_EVENT_NAME="workflow_dispatch", PR_NUMBER="12")
        self.assertFalse(self.run_gate())
        self.assertTrue(self.paid.call_args.kwargs["retry"])

    def test_workflow_only_protected_base_can_read_key(self):
        text = (Path(__file__).resolve().parents[1] / ".github/workflows/contribution-attribution.yml").read_text()
        self.assertIn("github.ref_protected", text)
        self.assertIn("ref: ${{ github.sha }}", text)
        # Code and workflow changes are published separately. An unconfigured
        # rollout cannot have either the key or repository write permission.
        if "DEEPSEEK_API_KEY" not in text:
            self.assertNotIn("contents: write", text)
            self.assertNotIn("secrets.", text)
            return
        self.assertIn("group: hack-af-attribution-budget", text)
        self.assertIn("queue: max", text)
        self.assertEqual(text.count("secrets."), 1)
        self.assertIn("DEEPSEEK_API_KEY: ${{ secrets.DEEPSEEK_API_KEY }}", text.split("persist-credentials: false")[1])
        self.assertNotIn("github.event.pull_request.head", text)
