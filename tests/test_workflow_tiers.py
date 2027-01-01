"""Offline checks for manual selection of a trusted, open PR."""
from contextlib import redirect_stderr
from io import StringIO
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import call, patch

from tools import workflow_pr
from tools.tiers import SIZES


class WorkflowTierTests(unittest.TestCase):
    def setUp(self):
        self.env = {
            "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": "refs/heads/dev",
            "GITHUB_REPOSITORY": "example/hack-af", "GITHUB_SHA": "a" * 40,
            "PR_NUMBER": "27", "TIER": "extended",
        }
        self.pr = {
            "number": 27, "state": "open", "mergeable": True,
            "base": {"repo": {"full_name": "example/hack-af"}, "ref": "dev", "sha": "a" * 40},
            "head": {"repo": {"full_name": "fork/hack-af"}, "sha": "b" * 40},
            "merge_commit_sha": "c" * 40,
        }
        self.dev = {"ref": "refs/heads/dev", "object": {"type": "commit", "sha": "a" * 40}}

    def test_manual_tiers_pin_the_same_pr(self):
        for tier in ("quick", "extended", "full"):
            with self.subTest(tier=tier), patch.object(
                subprocess, "check_output", side_effect=[json.dumps(self.pr), json.dumps(self.dev)]
            ) as api:
                target = workflow_pr.resolve(dict(self.env, TIER=tier))
                self.assertEqual(target, {"limit": SIZES[tier], "ref": "refs/pull/27/merge",
                                           "head": "b" * 40, "merge": "c" * 40})
                self.assertEqual(api.call_args_list, [
                    call(["gh", "api", f"repos/example/hack-af/{path}"],
                         timeout=30, stdin=subprocess.DEVNULL)
                    for path in ("pulls/27", "git/ref/heads/dev")])

    def test_older_pr_metadata_with_current_dispatch_and_dev(self):
        pr = dict(self.pr, base=dict(self.pr["base"], sha="d" * 40))
        with patch.object(subprocess, "check_output",
                          side_effect=[json.dumps(pr), json.dumps(self.dev)]), \
                redirect_stderr(StringIO()) as log:
            target = workflow_pr.resolve(self.env)
        self.assertEqual(target, {"ref": "refs/pull/27/merge", "limit": 100,
                                  "head": "b" * 40, "merge": "c" * 40})
        self.assertIn("dddddddddddd", log.getvalue())
        self.assertIn("aaaaaaaaaaaa", log.getvalue())

    def test_reject_moved_or_invalid_live_ref_even_when_pr_metadata_matches(self):
        for dev in (
            dict(self.dev, object={"type": "commit", "sha": "d" * 40}),
            dict(self.dev, ref="refs/heads/other"),
            dict(self.dev, object={"type": "tag", "sha": "a" * 40}),
            dict(self.dev, object={"type": "commit", "sha": None}),
        ):
            with self.subTest(dev=dev), patch.object(
                subprocess, "check_output", side_effect=[json.dumps(self.pr), json.dumps(dev)]
            ):
                with self.assertRaisesRegex(ValueError, "dev moved|Expected a commit"):
                    workflow_pr.resolve(self.env)

    def test_repository_name_case_is_insensitive(self):
        with patch.object(subprocess, "check_output",
                          side_effect=[json.dumps(self.pr), json.dumps(self.dev)]):
            target = workflow_pr.resolve(dict(self.env, GITHUB_REPOSITORY="Example/Hack-AF"))
        self.assertEqual(target["ref"], "refs/pull/27/merge")

    @patch("tools.workflow_pr.time.sleep")
    def test_wait_for_refreshed_test_merge(self, sleep):
        pending = dict(self.pr, mergeable=None, merge_commit_sha="e" * 40)
        with patch.object(workflow_pr, "_api", side_effect=[pending, self.pr, self.dev]):
            target = workflow_pr.resolve(self.env)
        self.assertEqual(target["merge"], self.pr["merge_commit_sha"])
        sleep.assert_called_once_with(2)

    @patch("tools.workflow_pr.time.sleep")
    def test_pending_merge_fails_after_bounded_wait(self, sleep):
        with patch.object(workflow_pr, "_api", return_value=dict(self.pr, mergeable=None)) as api:
            with self.assertRaisesRegex(ValueError, "still computing"):
                workflow_pr.resolve(self.env)
        self.assertEqual(api.call_count, 4)
        self.assertEqual(sleep.call_args_list, [call(2), call(4), call(8)])

    @patch("tools.workflow_pr.time.sleep")
    def test_revalidate_pr_after_waiting(self, sleep):
        pending = dict(self.pr, mergeable=None, merge_commit_sha=None)
        closed = dict(self.pr, state="closed")
        with patch.object(workflow_pr, "_api", side_effect=[pending, closed]):
            with self.assertRaisesRegex(ValueError, "no longer open"):
                workflow_pr.resolve(self.env)
        sleep.assert_called_once_with(2)

    def test_untrusted_inputs_stop_before_api_lookup(self):
        for key, value in [
            ("GITHUB_REF", "refs/heads/main"), ("GITHUB_REF", "refs/heads/topic"),
            ("GITHUB_REF", "refs/tags/dev"), ("GITHUB_SHA", "dev"),
            ("GITHUB_EVENT_NAME", "pull_request"), ("TIER", "private"), ("TIER", "100"),
            ("PR_NUMBER", "0"), ("PR_NUMBER", "-3"), ("PR_NUMBER", "1/merge"),
            ("PR_NUMBER", "1\nother=2"), ("PR_NUMBER", "2;exit"), ("PR_NUMBER", "01"),
        ]:
            with self.subTest(key=key, value=value), patch.object(subprocess, "check_output") as api:
                with self.assertRaises(ValueError):
                    workflow_pr.resolve({**self.env, key: value})
                api.assert_not_called()

    def test_reject_closed_mismatched_or_incomplete_pull_requests(self):
        for change in [
            {"number": 9}, {"state": "closed"}, {"mergeable": False}, {"merge_commit_sha": None},
            {"merge_commit_sha": "a" * 40 + "\noutput=bad"}, {"head": {"sha": "HEAD"}},
            {"base": dict(self.pr["base"], sha="bad")},
            {"base": dict(self.pr["base"], repo={"full_name": "other/hack-af"})},
            {"base": dict(self.pr["base"], ref="main")},
            {"base": dict(self.pr["base"], ref="release")},
        ]:
            with self.subTest(change=change), patch.object(
                subprocess, "check_output", return_value=json.dumps({**self.pr, **change})
            ):
                with self.assertRaises(ValueError):
                    workflow_pr.resolve(self.env)

    def test_prs_including_retargeted_ones_and_manual_evaluations_use_dev(self):
        workflow = Path(__file__).resolve().parents[1] / ".github/workflows/compare.yml"
        source = workflow.read_text(encoding="utf-8")
        self.assertIn("branches: [dev]", source)
        self.assertIn("types: [opened, synchronize, reopened, ready_for_review, edited]", source)
        self.assertIn("github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/dev'", source)
        compare, gate = source.split("\n  gate:")
        self.assertIn("github.event_name == 'pull_request' && 'Measure public predictions'", compare)
        self.assertIn("Manual paired evaluation", compare)
        self.assertEqual(source.count("Public paired evaluation"), 1)
        self.assertIn("github.event_name == 'pull_request' && 'Public paired evaluation' || "
                      "'Manual comparison summary'", gate)
        self.assertIn("cancel-in-progress: ${{ github.event_name == 'pull_request' }}", compare)
        self.assertNotIn("refs/heads/main", source)

    def test_promotion_uses_the_whole_program_tree_and_full_panel(self):
        workflow = Path(__file__).resolve().parents[1] / ".github/workflows/compare.yml"
        source = workflow.read_text(encoding="utf-8")
        self.assertIn("if: github.event_name == 'workflow_dispatch'\n        id: manual", source)
        self.assertIn("github.event_name == 'pull_request' && 'full' || inputs.tier", source)
        self.assertIn('rev-parse --verify "$BASE:submission"', source)
        self.assertIn('rev-parse --verify "$MERGE_SHA:submission"', source)
        self.assertIn('if [[ "$old" == "$new" ]]', source)
        self.assertIn('pull_request/promotion) flags=(--pr-measurement --tier full '
                      '--score-output "$GITHUB_OUTPUT")', source)
        self.assertEqual(source.count("--score-output"), 1)
        self.assertIn('workflow_dispatch/manual) flags=(--tier "$TIER")', source)
        self.assertIn('pull_request/maintenance) mv build/review build/pr', source)
        self.assertIn('run: &verify_live', source)
        self.assertIn('test "$actual" = "$expected"', source)
        self.assertIn('test "$tip" = "$BASE"', source)
        self.assertIn('.head.sha, .merge_commit_sha', source)
        self.assertEqual(source.count('--candidate "$MERGE_SHA" --require-head "$HEAD_SHA"'), 2)
        self.assertIn('test "$(git -C ../proposed rev-parse HEAD)" = "$MERGE_SHA"', source)
        self.assertNotIn("working-directory: proposed", source)
        self.assertNotIn("pull_request_target", source)
        self.assertNotIn(": write", source)
        self.assertEqual(source.count("persist-credentials: false"), 3)
        self.assertIn("steps.reuse.outputs.artifact || format('hack-af-public-pr-{0}-{1}-{2}-{3}-{4}-{5}', "
                      "env.PR_NUMBER, env.MODE, env.TIER, env.MERGE_SHA, github.run_id, github.run_attempt)", source)
        self.assertIn('git -C ../proposed diff --quiet "$BASE" "$MERGE_SHA" -- records/experiments', source)
        self.assertIn("pull_request/experiment|pull_request/promotion)", source)
        self.assertIn("if: env.MODE == 'experiment'", source)
        self.assertIn('python3 -IB tools/round_scores.py >> "$GITHUB_OUTPUT"', source)
