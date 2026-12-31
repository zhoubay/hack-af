"""Replay PR events and immutable owner decisions without GitHub or a candidate checkout."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import attribution_gate as gate
from tools.improve_review import _git

Q = "Q8184537485"
BASE, HEAD, TREE, MERGE = (x * 40 for x in "abcd")
TIMESTAMP = "2026-12-29T10:00:00Z"
AUTHOR = dict(id=8, login="PR-author", type="User")
OWNER = dict(id=7, login="zhoubay", type="User")
BOT = dict(id=gate.cloud_quota.BOT_ID, login="github-actions[bot]", type="Bot")
REPO = dict(full_name=gate.PROJECT, owner=OWNER, default_branch="dev")
DECLARED = f"Attribution: {Q} Reworked the original rule."


def proposal():
    return dict(number=12, user=AUTHOR, body=DECLARED, state="open", mergeable=True,
                base=dict(sha=BASE, ref="dev", repo=REPO), head=dict(sha=HEAD),
                merge_commit_sha=MERGE, attribution_tree=TREE)


def record():
    return dict(id=Q, author_id=9, base_commit=BASE, candidate_commit="e" * 40,
                request_sha256="1" * 64, patch_sha256="2" * 64, created_at=TIMESTAMP,
                result=8184614102, result_sha256="3" * 64, public_credit=True)


def command(binding, text="rewrites Removed the upper bound.\nImplementation: Linear decoder and regression tests."):
    return dict(id=100, body=f"{gate.COMMAND} {Q} {binding} {text}",
                issue_url=f"https://api.github.com/{gate.API}/issues/12",
                user=OWNER, created_at=TIMESTAMP, updated_at=TIMESTAMP)


class Policy(unittest.TestCase):
    def setUp(self):
        self.pr, self.row = proposal(), record()
        self.binding = self.check()["bindings"][Q]
        self.comment = command(self.binding)

    def check(self, *comments, matches=(Q,)):
        return gate.evaluate(self.pr, comments, [self.row], matches, OWNER["id"])

    def test_declared_or_discovered_both_require_review(self):
        self.assertFalse(self.check(matches=())["ready"])
        self.assertTrue(self.check(self.comment, matches=())["ready"])
        for body in ("", "Attribution: Q12", "Attribution: Q12 unknown", DECLARED + "\n" + DECLARED,
                     "Attribution: independent\n" + DECLARED):
            self.pr["body"] = body
            self.assertFalse(self.check(matches=())["ready"])
        self.pr["body"] = "Attribution: independent"
        self.assertTrue(self.check(matches=())["ready"])
        self.assertFalse(self.check()["ready"])
        key = self.check()["bindings"][Q]
        self.assertFalse(self.check(command(key))["ready"])  # Adoption needs an explanation.
        self.assertTrue(self.check(command(key, "independent Different derivation."))["ready"])

    def test_owner_must_be_distinct_and_use_an_unedited_current_comment(self):
        for bad in (dict(user=AUTHOR), dict(user=dict(OWNER, type="Bot")), dict(issue_url="elsewhere"),
                    dict(updated_at="later"), dict(body=self.comment["body"].splitlines()[0])):
            self.assertFalse(self.check(dict(self.comment, **bad))["ready"])
        self.assertFalse(self.check(self.comment, dict(self.comment, id=101, updated_at="later"))["ready"])
        self.pr["user"] = OWNER
        self.assertFalse(self.check(command(self.check()["bindings"][Q]))["ready"])

    def test_approvals_bind_code_and_declarations_but_consent_can_arrive_later(self):
        for key, value in (("head", dict(sha="f" * 40)), ("base", dict(sha="1" * 40)),
                           ("attribution_tree", "2" * 40), ("body", DECLARED + " Changed."), ("number", 8)):
            with patch.dict(self.pr, {key: value}):
                self.assertFalse(self.check(self.comment)["ready"])
        for field in ("candidate_commit", "patch_sha256", "request_sha256", "result_sha256"):
            with patch.dict(self.row, {field: "f" * len(self.row[field])}):
                self.assertFalse(self.check(self.comment)["ready"])
        self.assertTrue(self.check(self.comment)["ready"])
        with patch.dict(self.row, {"public_credit": False, "author_id": None}):
            outcome = self.check(self.comment)
            self.assertTrue(outcome["ready"])
            self.assertEqual(outcome["awaiting_consent"], [Q])
        self.assertEqual(self.check(self.comment)["awaiting_consent"], [])

    def test_synced_head_exemption_requires_verified_author_and_exact_patch(self):
        self.pr.update(body="Attribution: independent", attribution_patch=self.row["patch_sha256"])
        self.assertFalse(self.check()["ready"])  # Same patch by another account.
        self.row.update(author_id=None)
        request = dict(id=int(Q[1:]), body="quick", created_at=TIMESTAMP, updated_at=TIMESTAMP, user=AUTHOR,
                       issue_url="https://api.github.com/" + gate.cloud_queue.THREAD)
        self.row.update(request_sha256=gate.cloud_queue.fingerprint(request))
        with patch.object(FakeGitHub, "api", return_value=request):
            self.row, = gate.identify_own(FakeGitHub(), self.pr, [self.row])
        self.assertTrue(self.check()["ready"])
        self.pr["attribution_patch"] = "a" * 64
        self.assertFalse(self.check()["ready"])

    def test_own_quick_exemption_requires_same_author_and_head(self):
        self.pr["body"] = "Attribution: independent"
        self.row["author_id"] = AUTHOR["id"]
        self.assertFalse(self.check()["ready"])
        self.row.update(candidate_commit=HEAD, author_id=None)
        request = dict(id=int(Q[1:]), body="quick", created_at=TIMESTAMP, updated_at=TIMESTAMP, user=AUTHOR,
                       issue_url="https://api.github.com/" + gate.cloud_queue.THREAD)
        self.row.update(request_sha256=gate.cloud_queue.fingerprint(request))
        client = FakeGitHub()
        with patch.object(client, "api", return_value=request):
            self.row, = gate.identify_own(client, self.pr, [self.row])
        self.assertTrue(self.check()["ready"])
        self.row["requester_id"] = 9
        self.assertFalse(self.check()["ready"])


class FakeGitHub:
    def __init__(self):
        self.pr = proposal()
        self.comments, self.statuses, self.writes = [], [], []
        self.tip = BASE
        self.open = [self.pr]

    def api(self, path, data=None, *, method=None, missing=False):
        path = path.removeprefix(gate.API + "/")
        if path == "pulls/12":
            return deepcopy(self.pr)
        if path == "pulls?state=open&base=dev&per_page=100&page=1":
            return deepcopy(self.open)
        if path == "git/ref/heads/dev":
            return dict(ref="refs/heads/dev", object=dict(type="commit", sha=self.tip))
        if path == "issues/12/comments?per_page=100&page=1":
            return deepcopy(self.comments)
        if path == "issues/12/comments" and data:
            self.comments.append(dict(user=BOT, id=22, **data))
            self.writes.append("POST")
            return self.comments[-1]
        if path == "issues/comments/22" and method == "PATCH":
            self.comments[0].update(data)
            self.writes.append("PATCH")
            return self.comments[0]
        if path == "statuses/" + HEAD and data["context"] == "Contribution attribution":
            self.statuses.append(data["state"])
            return data
        raise AssertionError(path)


class EventTests(unittest.TestCase):
    def setUp(self):
        self.api = FakeGitHub()
        self.event = dict(repository=REPO, number=12, pull_request=self.api.pr)
        self.env = dict(GITHUB_EVENT_NAME="pull_request_target", GITHUB_REPOSITORY=gate.PROJECT,
                        GITHUB_REF="refs/heads/dev", GITHUB_SHA=BASE)
        self.enterContext(patch.object(gate, "_git", return_value=BASE.encode()))
        self.enterContext(patch.object(gate.quick_experiments, "reviewed", return_value=[record()]))
        self.inspect = self.enterContext(patch.object(gate, "_inspect", return_value={Q: "removed line 4"}))

    def test_strict_by_default_and_update_only_own_bot_comment(self):
        self.assertFalse(gate.run(self.api, self.env, self.event))
        self.assertEqual(self.api.statuses, ["pending", "failure"])
        report = self.api.comments[0]["body"]
        self.assertIn("removed line 4", report)
        self.assertNotIn("PR-author", report)
        binding = report.split(f"{gate.COMMAND} {Q} ")[1].split(" ")[0]
        self.api.comments.append(command(binding))
        self.event.update(issue=dict(number=12, pull_request={}))
        self.env["GITHUB_EVENT_NAME"] = "issue_comment"
        self.assertTrue(gate.run(self.api, self.env, self.event))
        self.assertTrue(gate.run(self.api, self.env, self.event))
        self.assertEqual(self.api.writes, ["POST", "PATCH"])
        self.assertEqual(self.api.statuses[-1], "success")
        self.assertIn("Decision [rewrites]", self.api.comments[0]["body"])

    def test_push_uses_verified_dev_tip_when_pr_metadata_lags(self):
        self.env.update(GITHUB_EVENT_NAME="push", PR_NUMBER="12")
        self.api.pr["base"]["sha"] = "f" * 40
        old_binding = gate._binding(self.api.pr, record(), [DECLARED])
        self.api.comments.append(dict(user=BOT, id=22, body=gate.MARKER + "\nPrevious review"))
        self.api.comments.append(command(old_binding))
        self.assertFalse(gate.run(self.api, self.env, self.event))
        reviewed = self.inspect.call_args.args[1]
        self.assertEqual(reviewed["base"]["sha"], BASE)
        self.assertEqual(self.api.pr["base"]["sha"], "f" * 40)
        binding = gate._binding(proposal(), record(), [DECLARED])
        self.assertIn(f"{gate.COMMAND} {Q} {binding}", self.api.comments[0]["body"])
        self.api.comments.append(dict(command(binding), id=101))
        self.assertTrue(gate.run(self.api, self.env, self.event))
        self.assertEqual(self.api.statuses, ["pending", "failure", "pending", "success"])

    def test_lagging_metadata_cannot_hide_a_moved_dev_or_wrong_target(self):
        self.api.pr["base"]["sha"] = "f" * 40
        for change in (dict(ref="main"), dict(sha="broken"), dict(repo=dict(full_name="other/repo"))):
            with self.subTest(change=change), patch.dict(self.api.pr["base"], change):
                with self.assertRaises(ValueError):
                    gate.run(self.api, self.env, self.event)
        self.api.tip = "f" * 40
        with self.assertRaisesRegex(ValueError, "Refresh the proposed merge"):
            gate.run(self.api, self.env, self.event)
        self.inspect.assert_not_called()
        self.assertFalse(self.api.writes)

    def test_push_waits_for_new_merge_before_reviewing_once(self):
        self.env.update(GITHUB_EVENT_NAME="push", PR_NUMBER="12")
        self.api.pr["base"]["sha"] = "f" * 40
        self.api.pr["body"] = "Attribution: independent"
        self.inspect.side_effect = [gate._StaleMerge(), {}]

        def refresh(delay):
            if delay:
                self.api.pr["merge_commit_sha"] = "e" * 40

        with patch.object(gate.time, "sleep", side_effect=refresh), patch.object(
                gate, "_resolve", wraps=gate._resolve) as resolve:
            self.assertTrue(gate.run(self.api, self.env, self.event))
        self.assertEqual([call.args[1]["merge_commit_sha"] for call in self.inspect.call_args_list],
                         [MERGE, "e" * 40])
        resolve.assert_called_once()
        self.assertEqual(self.api.writes, ["POST"])
        self.assertEqual(self.api.statuses, ["pending", "success"])

    def test_stale_merge_cannot_publish_or_retry_beyond_the_limit(self):
        for event, attempts in (("push", 6), ("pull_request_target", 1)):
            self.api = FakeGitHub()
            self.env.update(GITHUB_EVENT_NAME=event, PR_NUMBER="12")
            self.inspect.reset_mock()
            self.inspect.side_effect = gate._StaleMerge()
            with self.subTest(event=event), patch.object(gate.time, "sleep"), patch.object(
                    gate, "_resolve") as resolve, self.assertRaises(gate._StaleMerge):
                gate.run(self.api, self.env, self.event)
            self.assertEqual(self.inspect.call_count, attempts)
            resolve.assert_not_called()
            self.assertFalse(self.api.writes)
            self.assertEqual(self.api.statuses, ["pending", "failure"])

    def test_push_stops_if_submission_changes_during_refresh(self):
        self.env.update(GITHUB_EVENT_NAME="push", PR_NUMBER="12")
        self.inspect.side_effect = gate._StaleMerge()

        def change(delay):
            if delay:
                self.api.pr["body"] = "Attribution: independent"

        with patch.object(gate.time, "sleep", side_effect=change), self.assertRaisesRegex(ValueError, "PR changed"):
            gate.run(self.api, self.env, self.event)
        self.inspect.assert_called_once()
        self.assertFalse(self.api.writes)
        self.assertEqual(self.api.statuses, ["pending", "failure"])

    def test_advisory_refresh_and_maintenance(self):
        self.env.update(GITHUB_EVENT_NAME="push", PR_NUMBER="12", ATTRIBUTION_MODE="advisory")
        self.assertTrue(gate.run(self.api, self.env, self.event))
        self.assertIn("Review needed", self.api.comments[0]["body"])
        self.inspect.return_value = None
        self.env.update(GITHUB_EVENT_NAME="workflow_dispatch", ATTRIBUTION_MODE="strict")
        self.assertTrue(gate.run(self.api, self.env, self.event))
        self.assertEqual(self.api.statuses, ["pending", "success"] * 2)
        self.assertIn("No predictor change remains", self.api.comments[0]["body"])

    def test_shared_commit_status_cannot_pass_for_two_different_prs(self):
        self.api.open.append(dict(self.api.pr, number=90))
        self.env.update(ATTRIBUTION_MODE="advisory")
        with self.assertRaisesRegex(ValueError, "unique PR head"):
            gate.run(self.api, self.env, self.event)
        self.assertEqual(self.api.statuses, ["pending", "failure"])

    def test_changed_base_or_scan_failure_cannot_pass(self):
        for key in ("tip", "exception"):
            self.api = FakeGitHub()

            def update(*args):
                if key == "exception":
                    raise ValueError("untrusted")
                self.api.tip = "f" * 40
                return {}

            self.inspect.side_effect = update
            with self.assertRaises(ValueError):
                gate.run(self.api, self.env, self.event)
            self.assertEqual(self.api.statuses, ["pending", "failure"])


class GitObjectTests(unittest.TestCase):
    def test_fetched_test_merge_is_read_only_and_must_match_both_parents(self):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve()
            _git(repo, "init", "--quiet", "--template=")
            (repo / "submission").mkdir()
            (repo / "submission/RULES.md").write_text("Synthetic constraints.")
            predictor = repo / "submission/predict.py"
            predictor.write_text("raise SystemExit('never run this candidate')\n")
            _git(repo, "add", "--all")
            _git(repo, "commit", "--quiet", "-m", "base", timestamp=1735732800)
            base = _git(repo, "rev-parse", "HEAD").decode().strip()
            predictor.write_text("raise SystemExit('candidate must still not run')\n")
            _git(repo, "commit", "--quiet", "-am", "head", timestamp=1735732801)
            head = _git(repo, "rev-parse", "HEAD").decode().strip()
            tree = _git(repo, "rev-parse", "HEAD^{tree}").decode().strip()
            merge = _git(repo, "commit-tree", tree, "-p", base, "-p", head,
                         "-m", "merge", timestamp=1735732802).decode().strip()
            _git(repo, "update-ref", "refs/pull/12/merge", merge)
            pr = dict(proposal(), base=dict(sha=base), head=dict(sha=head), merge_commit_sha=merge)
            remote = gate.experiment_archive._remote

            def local(work, origin, action, *args):
                self.assertIsNone(origin)
                return remote(work, repo, action, *args)

            with patch.object(gate.experiment_archive, "_remote", side_effect=local):
                work = repo / "work"
                work.mkdir()
                self.assertEqual(gate._inspect(work, pr, []), {})
                self.assertEqual(pr["attribution_tree"], tree)
                self.assertEqual(pr["attribution_patch"],
                                 gate.sha256(gate.improve_review.patch_bytes(repo, base, head)).hexdigest())
                self.assertFalse((work / "submission").exists())
                with patch.dict(pr["base"], sha="f" * 40):
                    with self.assertRaisesRegex(gate._StaleMerge, "parents"):
                        gate._inspect(work, pr, [])
                with patch.dict(pr, merge_commit_sha="f" * 40):
                    with self.assertRaisesRegex(gate._StaleMerge, "ref"):
                        gate._inspect(work, pr, [])
                pr["head"]["sha"] = "e" * 40
                with self.assertRaisesRegex(ValueError, "parents"):
                    gate._inspect(work, pr, [])
