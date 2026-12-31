"""Contribution controller contracts. No live credentials, models or network."""
from contextlib import redirect_stderr
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

from tools import contribute as app, community, improve


BASE = "a" * 40
CANDIDATE = "b" * 40


def cli(*argv):
    return app.options().parse_args(list(argv))


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.refresh = self.swap(app, "refresh")
        self.github = self.swap(app.improve_publish, "GitHub")
        self.pin = self.swap(app.improve, "pin", return_value=BASE)
        self.check = self.swap(app.doctor, "check", return_value=0)
        self.preflight = self.swap(app.publish_preflight, "inspect")
        self.probe = self.swap(app.doctor, "probe", side_effect=self.git)

    def swap(self, module, name, **kwargs):
        mock = patch.object(module, name, **kwargs)
        self.addCleanup(mock.stop)
        return mock.start()

    @staticmethod
    def git(*args):
        if args[-1] == "refs/remotes/upstream/dev":
            return BASE
        if args[-1] == "--is-shallow-repository":
            return "false"
        if args[-1] == "upstream":
            return "git@github.com:zhoubay/hack-af.git"
        if args[-1] == "origin":
            return "https://github.com/other/hack-af"
        raise AssertionError(args)

    def test_selects_trusted_upstream_and_refreshes_before_pin_and_checks(self):
        order = Mock()
        for attr in ("refresh", "pin", "check"):
            order.attach_mock(getattr(self, attr), attr)
        plan = app.prepare(cli("plan"))
        self.assertEqual([c[0] for c in order.mock_calls], ["refresh", "pin", "check"])
        self.assertEqual(plan["base_commit"], BASE)
        self.assertEqual(plan["branch"], "upstream/dev")
        self.assertEqual(plan["status"], "planned")
        self.assertIsNone(plan["task"])
        self.assertEqual(plan["coordination"], "independent")
        self.assertEqual(plan["tier"], "full")
        self.assertIn("improve/prompt.md", plan["assignment"])
        self.assertIn("improve/explore-policy/SKILL.md", plan["assignment"])
        self.github.assert_not_called()
        self.preflight.assert_not_called()

    def test_plan_and_start_default_to_full_and_quick_is_opt_in(self):
        for action in ("plan", "start"):
            self.assertEqual(app.prepare(cli(action))["tier"], "full")
            self.assertEqual(app.prepare(cli(action, "--tier", "quick"))["tier"], "quick")
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                cli(action, "--tier", "extended")

    def test_auto_pr_rejects_quick_before_preflight(self):
        for action in ("plan", "start"):
            with self.assertRaisesRegex(ValueError, "--tier full"):
                app.prepare(cli(action, "--auto-pr", "--tier", "quick"))
        self.refresh.assert_not_called()
        self.preflight.assert_not_called()
        self.github.assert_not_called()

    def test_rejects_fork_main_unknown_task_and_secret_bearing_url(self):
        for args in [("--branch", "origin/dev"), ("--branch", "main"), ("--branch", "dev"),
                     ("--task", "free text")]:
            with self.assertRaises(ValueError):
                app.prepare(cli("plan", *args))
        self.probe.side_effect = None
        for url in ("https://secret@github.com/zhoubay/hack-af.git",
                    "https://github.com/zhoubay/hack-af.evil", "file:///srv/local"):
            self.probe.return_value = url
            with self.assertRaisesRegex(ValueError, "trusted remote") as ctx:
                app.prepare(cli("plan"))
            self.assertNotIn("secret", str(ctx.exception))
        self.refresh.assert_not_called()

    def test_open_research_does_not_require_a_curated_task(self):
        selection = ("--from-commit", CANDIDATE, "--reference-commit", "c" * 64)
        with patch.object(community, "brief", side_effect=AssertionError):
            plan = app.prepare(cli("plan", *selection))
            self.assertIsNone(plan["task"])
            self.assertEqual(plan["starts"], [CANDIDATE])
            self.assertEqual(plan["references_only"], ["c" * 64])
            with self.assertRaisesRegex(ValueError, "archived predictor"):
                app.prepare(cli("plan", "--level", "1", *selection))
        with self.assertRaisesRegex(ValueError, "Read-only"):
            app.prepare(cli("plan", "--task", "T003", *selection))

    def test_reference_pr_plan_pins_head_and_drops_untrusted_fields(self):
        self.github.return_value.api.return_value = {
            "number": 8, "state": "open", "body": "untrusted prose",
            "base": {"sha": BASE, "ref": "dev", "repo": {"full_name": app.PROJECT}},
            "head": {"sha": CANDIDATE, "repo": {"full_name": "other/hack-af"}},
        }
        plan = app.prepare(cli("plan", "--reference-pr", "8"))
        self.assertEqual(plan["pinned_pr_args"], ["--reference-pr 8@" + CANDIDATE])
        self.assertEqual(plan["reference_prs"][0]["head_commit"], CANDIDATE)
        self.assertNotIn("untrusted", json.dumps(plan))
        with self.assertRaisesRegex(ValueError, "head changed"):
            app.prepare(cli("start", "--reference-pr", "8@" + "c" * 40))
        with self.assertRaisesRegex(ValueError, "Read-only"):
            app.prepare(cli("plan", "--task", "T003", "--reference-pr", "8"))

    def test_cached_is_read_only_and_no_flag_abbreviation(self):
        args = cli("plan", "--no-fetch", "--task", "T002")
        self.assertEqual(app.prepare(args)["status"], "cached")
        self.refresh.assert_not_called()
        for flag in ("--online", "--auto-pr"):
            with self.assertRaisesRegex(ValueError, "Cached"):
                app.prepare(cli("plan", "--no-fetch", flag))
        with redirect_stderr(StringIO()):
            for flag in ("--no-fetch", "--auto"):
                with self.assertRaises(SystemExit):
                    cli("start", flag)
        self.github.assert_not_called()

    def test_readiness_and_publication_fail_closed(self):
        current = self.swap(app.rounds, "current")
        with patch.object(app.supervisor, "start") as start:
            self.check.return_value = 1
            self.assertEqual(app.dispatch(cli("start"))["status"], "blocked")
            self.check.return_value = 0
            self.preflight.return_value = {"status": "blocked"}
            self.assertEqual(app.dispatch(cli("start", "--auto-pr"))["status"], "blocked")
            self.preflight.assert_called_once_with(app.ROOT, main="upstream/dev", base=BASE)
            start.assert_not_called()
        for kind in ("fork_creation_possible", "read_checks_passed"):
            self.preflight.return_value = {"status": kind}
            plan = app.prepare(cli("plan", "--auto-pr"))
            self.assertEqual((plan["status"], plan["tier"]), ("planned", "full"))
        current.assert_called_with(app.ROOT, BASE)

    def test_auto_pr_requires_a_verified_open_round_before_github_or_launch(self):
        current = self.swap(app.rounds, "current")
        self.preflight.return_value = {"status": "read_checks_passed"}
        with patch.object(app.supervisor, "start") as start:
            for error in (ValueError("No round yet"), ValueError("This round has closed"),
                          ValueError("Scoring conditions changed"), subprocess.CalledProcessError(1, "git")):
                current.side_effect = error
                for action in ("plan", "start"):
                    plan = app.dispatch(cli(action, "--auto-pr"))
                    self.assertEqual(plan["status"], "blocked")
                    self.assertIn(str(error) if isinstance(error, ValueError) else "complete upstream history",
                                  plan["checks"][-1])
            self.preflight.assert_not_called()
            start.assert_not_called()
        with patch.object(app, "_select", side_effect=AssertionError):
            plan = app.prepare(cli("plan", "--guided", "--online", "--auto-pr"))
            self.assertEqual(plan["status"], "blocked")
            self.assertIn("complete upstream history", plan["reason"])
        current.reset_mock()
        self.assertEqual(app.prepare(cli("plan"))["status"], "planned")
        current.assert_not_called()

    def test_submission_avoids_read_only_work_even_for_existing_claim(self):
        self.swap(app.rounds, "current")
        with self.assertRaisesRegex(ValueError, "Read-only"):
            app.prepare(cli("start", "--task", "T003", "--auto-pr"))
        self.refresh.assert_not_called()
        self.preflight.assert_not_called()
        self.preflight.return_value = {"status": "read_checks_passed"}
        board = community.brief()
        board["suggested_task"] = "T003"
        with patch.object(community, "brief", return_value=board):
            self.assertEqual(app.prepare(cli("plan", "--guided", "--auto-pr"))["task"], "T001")
            self.assertEqual(app.prepare(cli("plan", "--guided"))["task"], "T003")
            board["suggested_submission"] = None
            with self.assertRaisesRegex(ValueError, "available"):
                app.prepare(cli("plan", "--guided", "--auto-pr"))

    def test_no_remote_prose_enters_session_or_plan(self):
        board = community.brief()
        board["tasks"][0].update(prompt="private arbitrary instructions", status="active", issue=22)
        with patch.object(community, "brief", return_value=board):
            plan = app.prepare(cli("plan", "--guided", "--online"))
            self.assertNotIn("private arbitrary", json.dumps(plan))
            self.assertEqual((plan["coordination"], plan["issue"]), ("active", 22))
            board["tasks"][0]["status"] = "unavailable"
            with self.assertRaisesRegex(ValueError, "No available"):
                app.prepare(cli("plan", "--task", "T001", "--online"))

    def test_explicit_browser_and_short_auto_never_require_a_clone_or_start_a_trial(self):
        with patch.object(app.doctor, "trial_gap", side_effect=AssertionError), \
                patch.object(app, "workspace", side_effect=AssertionError):
            for level, budget in (("1", "2h"), ("auto", "10m"), ("auto", "900s")):
                plan = app.dispatch(cli("plan", "--level", level, "--budget", budget, "--task", "T003"))
                self.assertEqual((plan["status"], plan["level"], plan["task"]), ("static_review", 1, "T003"))
                self.assertEqual(plan["assignment"], community.task_spec("T003")["static_review"])
                self.assertEqual(plan["budget_sec"], improve.seconds(budget))
                self.assertEqual(plan["guide"], "docs/browser.md")
                self.assertEqual(plan["required_title"], community.issue_title("T003"))
                self.assertIsNone(plan["issue"])
                self.assertEqual(plan["coordination"], "offline")
                self.assertFalse(plan["auto_pr"])
                self.assertTrue({"base_commit", "tier", "run"}.isdisjoint(plan))
                self.assertEqual(app.launch(plan), plan)
        for check in (self.github, self.preflight, self.refresh, self.pin, self.probe, self.check):
            check.assert_not_called()

    def test_online_static_plan_uses_only_approved_assignment_and_checks_availability(self):
        board = community.brief()
        board["suggested_review"] = "T002"
        board["tasks"][1].update(status="mine", issue=14, static_review={"prompt": "untrusted"},
                                 pending_attempts=[{"text": "untrusted"}])
        with patch.object(community, "brief", return_value=board) as load:
            plan = app.prepare(cli("plan", "--level", "1", "--online"))
            load.assert_called_once_with(self.github.return_value)
            self.assertEqual((plan["coordination"], plan["issue"], plan["task"]), ("mine", 14, "T002"))
            self.assertEqual(plan["required_title"], community.issue_title("T002"))
            self.assertNotIn("untrusted", json.dumps(plan))
            self.assertEqual(plan["assignment"], community.task_spec("T002")["static_review"])
            board["tasks"][1]["status"] = "unavailable"
            with self.assertRaisesRegex(ValueError, "No available"):
                app.prepare(cli("plan", "--level", "1", "--task", "T002", "--online"))
            board["suggested_review"] = None
            with self.assertRaisesRegex(ValueError, "No available"):
                app.prepare(cli("plan", "--level", "1", "--online"))
        self.refresh.assert_not_called()
        self.check.assert_not_called()

    def test_automatic_cli_returns_a_draft_plan_with_no_external_programs_or_credentials(self):
        with tempfile.TemporaryDirectory() as empty:
            output = subprocess.check_output(
                [sys.executable, "-IB", "-X", "utf8", str(app.ROOT / "tools/contribute.py"),
                 "plan", "--level", "auto", "--budget", "30m"],
                cwd=empty, env={"PATH": empty, "HOME": empty}, timeout=20)
            plan = json.loads(output)
            self.assertEqual((plan["level"], plan["status"]), (1, "static_review"))
            self.assertEqual(plan["task"], community.brief()["suggested_review"])
            self.assertTrue(plan["assignment"]["paths"])
            self.assertEqual(list(Path(empty).iterdir()), [])

    def test_auto_uses_cloud_without_fetching_publishing_or_launching(self):
        with patch.object(app.doctor, "trial_gap", return_value="Docker unavailable.") as gap, \
                patch.object(app.cloud_client, "GitHub", side_effect=AssertionError):
            plan = app.dispatch(cli("plan", "--level", "auto", "--budget", "901s"))
            self.assertEqual((plan["level"], plan["status"], plan["reason"]), (2, "cloud_full", "Docker unavailable."))
            self.assertEqual((plan["base_commit"], plan["branch"], plan["sponsor_issue"]), (BASE, "upstream/dev", 32))
            self.assertEqual(plan["tier"], "full")
            self.assertEqual(plan["assignment"], app.OPEN_RESEARCH)
            self.assertIn("Run on Harbor", plan["next"])
            self.assertIn("hack-af harbor plan --tier full", plan["next"])
            self.assertIn("#32 explicitly offers full", plan["next"])
            self.assertIn("hack-af harbor quota", plan["next"])
            self.assertFalse(plan["auto_pr"])
            self.assertIsNone(plan["sponsor_quota"])
            self.assertEqual(app.launch(plan), plan)
            gap.assert_called_once_with()
            quick = app.dispatch(cli("plan", "--level", "auto", "--tier", "quick"))
            self.assertEqual((quick["status"], quick["tier"]), ("cloud_quick", "quick"))
            self.assertIn("hack-af harbor plan --tier quick", quick["next"])
            self.assertIn("#32 explicitly offers quick", quick["next"])
            self.assertEqual(app.launch(quick), quick)
            for task, status in (("T001", "cloud_full"), ("T003", "static_review")):
                plan = app.dispatch(cli("plan", "--level", "auto", "--task", task, "--no-fetch"))
                self.assertEqual((plan["task"], plan["status"]), (task, status))
            for selection in (("--from-commit", BASE), ("--reference-pr", "8"), ("--reference-commit", BASE)):
                with self.assertRaisesRegex(ValueError, "Linux experiment"):
                    app.dispatch(cli("plan", "--level", "auto", *selection))
            self.probe.side_effect = lambda *a: None if a[-1].startswith("refs/") else self.git(*a)
            self.assertEqual(app.dispatch(cli("plan", "--level", "auto"))["status"], "static_review")
        for check in (self.refresh, self.github, self.preflight, self.check):
            check.assert_not_called()

    def test_auto_defers_on_exhausted_sponsorship_with_no_fallback_post(self):
        with patch.object(app.doctor, "trial_gap", return_value="Docker unavailable."), \
                patch.object(app.cloud_client, "GitHub") as auth, patch.object(app.cloud_client, "quota") as quota:
            quota.return_value = {"available": 0, "reason": "Daily limit."}
            plan = app.dispatch(cli("plan", "--level", "auto", "--online"))
            quota.assert_called_once_with(auth.return_value)
            self.assertEqual((plan["status"], plan["reason"]), ("cloud_deferred", "Daily limit."))
            self.assertEqual(plan["tier"], "full")
            self.assertIn("local topic branch", plan["next"])
            self.assertIn("hack-af harbor quota", plan["next"])
            self.assertEqual(app.launch(plan), plan)
            quota.return_value = {"available": 1}
            self.assertEqual(app.dispatch(cli("plan", "--level", "auto", "--online"))["status"], "cloud_full")
            quota.return_value = {"available": None, "unlimited": True}
            plan = app.dispatch(cli("plan", "--level", "auto", "--online", "--intro-limit", "unlimited"))
            self.assertEqual(plan["status"], "cloud_full")
            quota.assert_called_with(auth.return_value)
            quota.side_effect = ValueError("private details")
            plan = app.dispatch(cli("plan", "--level", "auto", "--online"))
            self.assertEqual(plan["status"], "cloud_deferred")
            self.assertIsNone(plan["sponsor_quota"]["available"])
            self.assertNotIn("private details", str(plan))
        self.refresh.assert_not_called()
        self.github.assert_not_called()

    def test_auto_detects_missing_trusted_remote_before_fetch(self):
        self.probe.side_effect = lambda *a: ("false" if a[-1] == "--is-shallow-repository"
                                             else "https://private@github.com/other/hack-af")
        for gap in (None, "Docker unavailable."):
            with patch.object(app.doctor, "trial_gap", return_value=gap):
                plan = app.dispatch(cli("plan", "--level", "auto"))
                self.assertEqual(plan["level"], 1)
                self.assertIn("trusted upstream", plan["reason"])
                self.assertNotIn("private@", str(plan))
                with self.assertRaisesRegex(ValueError, "trusted remote"):
                    app.dispatch(cli("plan", "--level", "auto", "--branch", "origin/dev"))
        self.refresh.assert_not_called()
        self.check.assert_not_called()
        self.github.assert_not_called()

    def test_auto_does_not_replace_the_host_preflight_or_weaken_explicit_goals(self):
        self.swap(app.rounds, "current")
        with patch.object(app.doctor, "trial_gap", return_value=None):
            plan = app.dispatch(cli("plan", "--level", "auto"))
            self.assertEqual((plan["level"], plan["status"], plan["tier"]), (2, "planned", "full"))
            self.check.assert_called_once_with("upstream/dev", True)
            self.check.return_value = 1
            self.assertEqual(app.dispatch(cli("plan", "--level", "auto"))["status"], "blocked")
        with patch.object(app.doctor, "trial_gap", side_effect=AssertionError):
            self.preflight.return_value = {"status": "read_checks_passed"}
            for level in ("auto", "3"):
                plan = app.dispatch(cli("plan", "--level", level, "--auto-pr", "--budget", "10m"))
                self.assertEqual((plan["level"], plan["status"], plan["tier"]), (3, "blocked", "full"))
            self.assertEqual(self.preflight.call_count, 2)
            plan = app.dispatch(cli("plan", "--level", "2", "--budget", "1m", "--task", "T003"))
            self.assertEqual((plan["level"], plan["status"]), (2, "blocked"))

    def test_level_does_not_grant_permissions_or_change_start(self):
        for args in (("1", "--auto-pr"), ("2", "--auto-pr"), ("3",), ("1", "--online", "--no-fetch"),
                     ("auto", "--auto-pr", "--task", "T003"), ("1", "--task", "T000")):
            with self.subTest(args=args), self.assertRaises(ValueError):
                app.dispatch(cli("plan", "--level", *args))
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            cli("start", "--level", "1")
        for check in (self.github, self.preflight, self.refresh, self.pin, self.probe, self.check):
            check.assert_not_called()


class RunTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        root = patch.object(app, "ROOT", self.root)
        root.start()
        self.addCleanup(root.stop)
        self.plan = dict(status="planned", task="T001", issue=20, branch="origin/dev",
                         base_commit=BASE, budget_sec=90, auto_pr=False, tier="quick")

    def start(self, auto=False):
        if auto:
            self.plan.update(auto_pr=True, tier="full")
        with patch.object(app.supervisor, "start", return_value=dict(status="starting")) as start:
            result = app.launch(self.plan)
            directory, command = start.call_args.args
            self.assertEqual(command[:4], [app.sys.executable, "-IB",
                                           str(self.root / "tools/improve.py"), "improve"])
            args = improve.options().parse_args(command[3:])
            improve.validate(args)
            self.assertEqual(args.out, directory / "trial")
            self.assertEqual((args.agent, args.budget, args.research_task), ("session", 90, "T001"))
            self.assertEqual((args.base, args.no_fetch, args.auto_pr), (BASE, True, auto))
            self.assertEqual(args.tier, self.plan["tier"])
            self.assertEqual(result["tier"], self.plan["tier"])
            self.assertFalse(result["reconnected"])
            self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
            self.directory = directory
            self.run_id = result["run"]

    def test_supervised_worker_pins_sources_and_does_not_reuse_another_exploration(self):
        self.plan.update(task=None, issue=None, starts=[CANDIDATE, "c" * 40],
                         references_only=["d" * 64])
        with patch.object(app.supervisor, "start", return_value={"status": "starting"}) as start, \
                patch.object(app.supervisor, "status", return_value={"status": "ready"}):
            first = app.launch(self.plan)
            command = start.call_args.args[1]
            args = improve.options().parse_args(command[3:])
            improve.validate(args)
            self.assertEqual(args.starts, self.plan["starts"])
            self.assertEqual(args.references_only, self.plan["references_only"])
            self.assertEqual(args.base, BASE)
            self.assertIsNone(args.research_task)
            self.assertTrue(app.launch(self.plan)["reconnected"])
            second = app.launch(dict(self.plan, starts=[CANDIDATE]))
            self.assertNotEqual(first["run"], second["run"])
            self.assertEqual(start.call_count, 2)

    def test_supervised_worker_pins_pr_and_reconnects_only_to_the_selected_head(self):
        source = dict(repository=app.PROJECT, number=8, base_commit=BASE, head_commit=CANDIDATE)
        self.plan.update(reference_prs=[source])
        with patch.object(app.supervisor, "start", return_value={"status": "starting"}) as start, \
                patch.object(app.supervisor, "status", return_value={"status": "ready"}):
            first = app.launch(self.plan)
            args = improve.options().parse_args(start.call_args.args[1][3:])
            improve.validate(args)
            self.assertEqual(args.reference_prs, ["8@" + CANDIDATE])
            self.assertTrue(app.launch(self.plan)["reconnected"])
            next_source = dict(source, head_commit="c" * 40)
            second = app.launch(dict(self.plan, reference_prs=[next_source]))
            self.assertNotEqual(first["run"], second["run"])
            self.assertEqual(start.call_count, 2)

    def test_full_session_without_publication(self):
        self.plan.update(tier="full")
        self.start()
        self.assertFalse(app.receipt(self.directory)["auto_pr"])

    def test_reconnect_never_silently_changes_publication_budget_or_tier(self):
        self.start()
        with patch.object(app.supervisor, "status", return_value={"status": "ready"}), \
                patch.object(app.supervisor, "start") as start:
            self.assertTrue(app.launch(self.plan)["reconnected"])
            for changes in ({"budget_sec": 10}, {"auto_pr": True}, {"tier": "full"}):
                with self.assertRaisesRegex(ValueError, "different budget"):
                    app.launch(dict(self.plan, **changes))
            row, = app.dispatch(cli("list"))["runs"]
            self.assertEqual(row["run"], self.run_id)
            start.assert_not_called()

    def test_private_directories_and_traversal(self):
        for run in ("../../other", ".", "ANY", "0" * 13):
            with self.assertRaisesRegex(ValueError, "run ID"):
                app.dispatch(cli("status", run))
        other = self.root / "private"
        other.mkdir(mode=0o700)
        (app.workspace() / ("f" * 12)).symlink_to(other)
        with self.assertRaisesRegex(ValueError, "private run"):
            app.dispatch(cli("status", "f" * 12))

    def test_online_ci_matches_fork_source_when_pr_associations_are_empty(self):
        pr = dict(number=19, state="open", merged=False, base=dict(ref="dev", repo=dict(full_name=app.PROJECT, id=10)),
                  head=dict(sha=CANDIDATE, ref="experiment/abc", repo=dict(id=20)))
        run = dict(head_sha=CANDIDATE, event="pull_request", path=".github/workflows/compare.yml", id=31,
                   status="completed", conclusion="success", pull_requests=[],
                   head_branch="experiment/abc", head_repository=dict(id=20))
        jobs = [run, dict(run, head_sha=BASE), dict(run, head_branch="another"),
                dict(run, head_repository=dict(id=21)), dict(run, pull_requests=[dict(number=25)])]
        with patch.object(app.improve_publish, "GitHub") as client:
            client.return_value.api.side_effect = [pr, {"workflow_runs": jobs}]
            self.assertEqual(app.ci(19, CANDIDATE)["checks"], [
                dict(id=31, status="completed", conclusion="success")])

    def test_status_returns_unconfirmed_without_resubmitting_and_handles_changed_pr(self):
        self.start(auto=True)
        trial = self.directory / "trial"
        trial.mkdir(mode=0o700)
        row = dict(base_commit=BASE, research_task="T001", status="improved", delta=0.01,
                   candidate_commit=CANDIDATE, eligible=True, publication="unconfirmed")
        data = dict(start=BASE, rounds=[row], tier="full")
        (trial / "run.json").write_text(json.dumps(data))
        with patch.object(app.supervisor, "status", return_value={"status": "failed"}), \
                patch.object(app.improve_publish, "GitHub") as client:
            failed = app.dispatch(cli("status", self.run_id))
            self.assertIn("before retrying", failed["attention"])
            client.assert_not_called()
            row.update(publication="created", pull_request=dict(candidate=CANDIDATE,
                                                               base_branch="dev", number=19))
            (trial / "run.json").write_text(json.dumps(data))
            self.assertTrue(app.dispatch(cli("status", self.run_id))["pr"].endswith("/pull/19"))
            client.assert_not_called()
            client.return_value.api.return_value = {
                "number": 19, "base": {"repo": {"full_name": app.PROJECT}, "ref": "main"}}
            moved = app.dispatch(cli("status", self.run_id, "--online"))
            self.assertEqual(moved["github"], {"status": "pr_changed"})
            client.return_value.api.assert_called_once_with("repos/zhoubay/hack-af/pulls/19")
            row["pull_request"].update(experiment_commit="e" * 40, round="000001", experiment="20261231-11223344")
            (trial / "run.json").write_text(json.dumps(data))
            with patch.object(app, "ci", return_value={"checks": []}) as check:
                status = app.dispatch(cli("status", self.run_id, "--online"))
                self.assertEqual(status["experiment"], "20261231-11223344")
                self.assertEqual(status["round"], "000001")
            check.assert_called_once_with(19, "e" * 40)
            with patch.dict(row["pull_request"], experiment_commit=CANDIDATE):
                (trial / "run.json").write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, "Invalid experiment receipt"):
                    app.dispatch(cli("status", self.run_id))
            row["research_task"] = "T003"
            (trial / "run.json").write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "does not match"):
                app.dispatch(cli("status", self.run_id))

    def test_local_instructions_keep_handoff_and_distinguish_audit_and_replication(self):
        path = self.root / "instruction.md"
        source = (improve.ROOT / "improve/instruction.md").read_text().replace("@BASE@", BASE)
        for task in ("T001", "T002", "T003"):
            path.write_text(source)
            improve._assign(path, task, BASE)
            content = path.read_text()
            self.assertIn(community.task_prompt(task), content)
            self.assertIn("## Handoff", content)
            self.assertIn(BASE, content)
            if task == "T003":
                self.assertNotIn("Edit `submission/", content)
                self.assertIn("unchanged", content)
            if task == "T002":
                self.assertIn("replication", content)
