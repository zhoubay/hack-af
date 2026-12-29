"""Offline host-side quota policy, storage, CLI and preflight tests."""
from dataclasses import asdict
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import contribute as app, quota, quota_codex, quota_host
from tools.quota import QuotaError, Policy, Snapshot, Window


def cli(*args):
    return app.options().parse_args(args)


def reading(*values, at=1000, overage=False, scope=None):
    return Snapshot(tuple(Window(x, 1400) for x in values), at, overage, scope)


class QuotaPolicyTests(unittest.TestCase):
    def test_window_semantics_and_boundaries(self):
        p = Policy("acp")
        for value, action in ((0, "stop"), (25, "stop"), (25.1, "review"),
                              (34.99, "review"), (35, "trial"), (100, "trial")):
            with self.subTest(value=value):
                d = p.decide(reading(100, value), 1000)
                self.assertEqual((d["action"], d["remaining_percent"]), (action, value))
        self.assertEqual(Policy("acp", 60, 4).decide(reading(64, 99), 1000)["action"], "stop")
        self.assertEqual(Policy("acp", 100, 0).decide(reading(100), 1000)["action"], "stop")
        # Remaining, not used. The earlier reset does not relax the weekly window.
        snapshot = Snapshot((Window(64, 1100, 18000), Window(27, 2000, 604800)), 1000, False)
        self.assertEqual(p.decide(snapshot, 1000)["limiting_resets_at"], [2000])
        with self.assertRaises(QuotaError):
            p.decide(snapshot, 1100)

    def test_unknown_overage_needs_explicit_confirmation_and_enabled_always_stops(self):
        self.assertEqual(Policy("codex").decide(reading(90, overage=None), 1000)["action"], "stop")
        p = Policy("codex", confirm_no_overage=True)
        self.assertEqual(p.decide(reading(90, overage=None), 1000)["action"], "trial")
        self.assertEqual(p.decide(reading(90, overage=True), 1000)["action"], "stop")

    def test_invalid_duplicate_or_untrusted_data(self):
        for raw in (b'{"left":10,"left":99}', b'{"a":{"x":0,"x":1}}', b'{"secret":Infinity}',
                    b"[]", b"null", b"\xff", b"secret" * quota.MAX_INPUT):
            with self.assertRaises(QuotaError) as raised:
                quota.decode(raw)
            self.assertNotIn("secret", str(raised.exception))
        for val in (-1, 101, float("nan"), float("inf"), True, None, "90", 10**500):
            with self.assertRaises(QuotaError):
                Window(val, None)
        with self.assertRaises(QuotaError):
            Snapshot((), 1000)
        for at in (1001, 1000 - quota.MAX_AGE):
            with self.assertRaises(QuotaError):
                Policy("manual").decide(reading(75, at=at), 1000)


class HostTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        for target, attr, value in ((app, "ROOT", self.root), (quota_host.time, "time", lambda: 1000)):
            mock = patch.object(target, attr, value)
            self.addCleanup(mock.stop)
            mock.start()
        self.base = ("--quota-source", "manual", "--confirm-no-overage")

    def update(self, *values, at=999):
        args = ["quota-update", "manual", "--observed-at", str(at)]
        for value in values:
            args.extend(["--remaining-percent", str(value)])
        return quota_host.update(self.root, cli(*args), BytesIO())

    def test_account_check_only_on_explicit_request(self):
        with patch.object(quota_codex, "probe", side_effect=AssertionError):
            result = app.dispatch(cli("quota"))
            self.assertEqual(result["status"], "capabilities")
            self.assertFalse(result["account_checked"])
            for flag in ("--reserve-percent", "--margin-percent"):
                with self.assertRaises(QuotaError):
                    app.dispatch(cli("plan", flag, "20"))
            with self.assertRaises(ValueError):
                app.dispatch(cli("plan", "--no-fetch", "--quota-source", "codex"))
            self.assertEqual(app.dispatch(cli("start", "--strict-reserve",
                                              "--quota-source", "codex"))["status"], "blocked")
            self.assertEqual(app.dispatch(cli("plan", "--level", "1"))["status"], "static_review")
            self.assertEqual(app.dispatch(cli("plan", *self.base))["status"], "blocked")
        self.assertEqual(list(self.root.iterdir()), [])

    def test_feed_minimization_permissions_refresh_and_channel_separation(self):
        args = cli("quota-update", "claude", "--quota-channel", "desk", "--observed-at", "994")
        data = {"untrusted": "PRIVATE", "rate_limits": {
            "five_hour": {"used_percentage": 19, "resets_at": 1500},
            "seven_day": {"used_percentage": 71, "resets_at": 3000}}}
        result = quota_host.update(self.root, args, BytesIO(json.dumps(data).encode()))
        path = self.root / "build/quota/claude.desk.json"
        self.assertNotIn("PRIVATE", path.read_text() + str(result))
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(app.dispatch(cli("quota", "--quota-source", "claude"))["status"], "blocked")
        query = cli("quota", "--quota-source", "claude", "--quota-channel", "desk", "--confirm-no-overage")
        self.assertEqual(app.dispatch(query)["remaining_percent"], 29)
        args.observed_at = 996
        with self.assertRaises(QuotaError) as ex:
            quota_host.update(self.root, args, BytesIO(b'{"PRIVATE": "wrong"}'))
        self.assertNotIn("PRIVATE", str(ex.exception))
        self.assertEqual(app.dispatch(query)["status"], "blocked")
        self.assertNotIn("PRIVATE", path.read_text())

    def test_ordered_updates_and_staleness(self):
        self.update(55, 20, at=950)
        with self.assertRaises(QuotaError):
            self.update(90, at=940)
        self.assertEqual(app.dispatch(cli("quota", *self.base))["remaining_percent"], 20)
        self.update(75, at=980)
        self.assertEqual(app.dispatch(cli("quota", *self.base))["status"], "available")
        with patch.object(quota_host.time, "time", return_value=980 + quota.MAX_AGE):
            self.assertEqual(app.dispatch(cli("quota", *self.base))["status"], "blocked")

    def test_invalid_policy_and_untrusted_paths(self):
        for args in (("--margin-percent", "-1"), ("--reserve-percent", "101"),
                     ("--quota-channel", "../bad"), ("--quota-channel", "")):
            with self.assertRaises(QuotaError):
                app.dispatch(cli("quota", *self.base, *args))
        self.update(75)
        path = self.root / "build/quota/manual.default.json"
        path.chmod(0o644)
        self.assertEqual(app.dispatch(cli("quota", *self.base))["status"], "blocked")
        path.rename(path.with_suffix(".bak"))
        path.symlink_to(path.with_suffix(".bak"))
        self.assertEqual(app.dispatch(cli("quota", *self.base))["status"], "blocked")
        with self.assertRaises(OSError):
            self.update(99, at=1000)

    def test_low_quota_never_launches_or_silently_substitutes_explicit_work(self):
        with patch.object(app, "refresh", side_effect=AssertionError), \
                patch.object(app.doctor, "trial_gap", side_effect=AssertionError), \
                patch.object(app.supervisor, "start", side_effect=AssertionError):
            self.update(92, 24)
            plan = app.dispatch(cli("plan", "--level", "auto", "--budget", "10m", *self.base))
            self.assertEqual(plan["status"], "blocked")
            self.update(90, 27, at=1000)
            plan = app.dispatch(cli("plan", "--level", "auto", "--task", "T002", *self.base))
            self.assertEqual((plan["level"], plan["task"]), (1, "T002"))
            for args in (("plan", "--level", "2"), ("plan", "--level", "auto", "--auto-pr"),
                         ("start",), ("start", "--auto-pr")):
                self.assertEqual(app.dispatch(cli(*args, *self.base))["status"], "blocked")

    def test_abundant_quota_still_checks_time_and_environment(self):
        self.update(81)
        with patch.object(app.doctor, "trial_gap", return_value="Missing runtime.") as gap, \
                patch.object(app.doctor, "probe", return_value=None) as git:
            short = app.dispatch(cli("plan", "--level", "auto", "--budget", "10m", *self.base))
            self.assertEqual(short["level"], 1)
            gap.assert_not_called()
            git.assert_not_called()
            auto = app.dispatch(cli("plan", "--level", "auto", *self.base))
            self.assertEqual(auto["status"], "static_review")
            self.assertEqual(auto["reason"], "Missing runtime.")
            gap.assert_called_once()
            git.assert_called_once_with("git", "rev-parse", "--is-shallow-repository")

    def test_recheck_after_preflight_and_block_profile_drift(self):
        key = "a" * 64
        with patch.object(quota_codex, "probe", return_value=reading(75, scope=key)):
            _, binding = quota_host.inspect(self.root, Policy("codex"))
        plan = dict(status="planned", task="T001", base_commit="b"*40, auto_pr=False,
                    quota_policy=asdict(Policy("codex")), quota_scope=binding)
        with patch.object(app.supervisor, "start", side_effect=AssertionError), \
                patch.object(quota_codex, "probe", side_effect=[
                    reading(81, scope="c"*64), reading(25, scope=key), reading(75, at=850, scope=key)]):
            for _ in range(3):
                self.assertEqual(app.launch(plan)["status"], "blocked")
        self.assertEqual(list(app.workspace().iterdir()), [])
        with patch.object(quota_codex, "probe", return_value=reading(75, scope="c"*64)):
            quota_host.checkpoint(self.root, paused=False, reason="ok")
            result = quota_host.gate(self.root, self.root, plan)
            self.assertEqual(result["status"], "paused")
            self.assertNotIn(key, str(result))

    def test_disappearing_window_cannot_look_like_recovery(self):
        self.update(82, 60, at=997)
        p = Policy("manual", confirm_no_overage=True)
        _, binding = quota_host.inspect(self.root, p)
        plan = dict(quota_policy=asdict(p), quota_scope=binding)
        quota_host.checkpoint(self.root, paused=False, reason="ok")
        self.update(71, at=998)
        self.assertEqual(quota_host.gate(self.root, self.root, plan)["status"], "paused")
        self.update(71, 58, at=999)
        self.assertEqual(quota_host.gate(self.root, self.root, plan, resume=True)["status"], "ready")
