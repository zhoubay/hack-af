"""Native host quota observations, synthetic and independent of installed clients."""
import unittest

from tools.quota import QuotaError, Snapshot, Window
from tools.quota_providers import parse


RESET = "2030-01-01T00:00:00.000Z"
EPOCH = 1893456000
OBSERVED = EPOCH - 300


class ProviderTests(unittest.TestCase):
    def invalid(self, source, data):
        with self.assertRaises(QuotaError) as caught:
            parse(source, data, OBSERVED)
        self.assertNotIn("private-value", str(caught.exception))

    def test_acp_multiple_pools_and_calendar_month(self):
        data = {"pools": [
            {"poolId": "plan", "meters": [
                {"meterId": "primary", "usedPercent": 32.5, "window": "P7D", "resetsAt": RESET},
                {"meterId": "secondary", "usedPercent": 10, "window": "PT5H"}]},
            {"poolId": "model", "meters": [
                {"meterId": "primary", "usedPercent": 81, "window": "P1M", "status": "warning"}]},
            {"poolId": "extra_usage", "state": "unavailable", "meters": []}]}
        expected = Snapshot((Window(67.5, EPOCH, 604800), Window(90, None, 18000),
                             Window(19, None)), OBSERVED, False)
        for value in (data, {"jsonrpc": "2.0", "id": 2, "result": data},
                      {"jsonrpc": "2.0", "method": "quota/status_update", "params": data}):
            self.assertEqual(parse("acp", value, OBSERVED), expected)

    def test_acp_overage_cannot_rescue_exceeded_or_exhausted_limits(self):
        plan = {"poolId": "plan", "meters": [{"meterId": "primary", "usedPercent": 5}]}
        paid = {"poolId": "extra_usage", "state": "available", "meters": [
            {"meterId": "monthly_cap", "unit": "USD", "usedPercent": 3}]}
        data = {"pools": [plan, paid]}
        plan["state"] = "exhausted"
        expected = Snapshot((Window(0, None),), OBSERVED, True)
        self.assertEqual(parse("acp", data, OBSERVED), expected)
        plan["state"] = "available"
        plan["meters"][0]["status"] = "exceeded"
        self.assertEqual(parse("acp", data, OBSERVED), expected)
        self.invalid("acp", {"pools": [paid]})

    def test_acp_credit_balance_is_neither_overage_permission_nor_a_window(self):
        data = {"pools": [
            {"poolId": "codex", "meters": [{"meterId": "primary", "usedPercent": 25}]},
            {"poolId": "credits", "state": "available",
             "meters": [{"meterId": "balance", "unit": "credits", "remaining": 50}]}]}
        self.assertEqual(parse("acp", data, OBSERVED), Snapshot((Window(75, None),), OBSERVED))

    def test_acp_rejects_unknown_states_units_duplicates_and_amounts(self):
        meter = {"meterId": "weekly", "usedPercent": 5}
        plan = {"poolId": "plan", "meters": [meter]}
        self.invalid("acp", {"pools": [plan, plan]})
        self.invalid("acp", {"pools": [dict(plan, state="unavailable")]})
        for bad in [meter, dict(meter, meterId="x", status="_private"),
                    dict(meter, meterId="x", unit="USD"), {"meterId": "x", "remaining": 30}]:
            self.invalid("acp", {"pools": [dict(plan, meters=[meter, bad])]})
        self.invalid("acp", {"jsonrpc": "2.0", "method": "session/update",
                             "params": {"pools": [plan]}})

    def test_claude_status_line_uses_percent_and_epoch_seconds(self):
        limits = {"five_hour": {"used_percentage": 41, "resets_at": EPOCH},
                  "seven_day": {"used_percentage": 76.5, "resets_at": EPOCH}}
        data = {"rate_limits": limits, "session_id": "private-value",
                "context_window": {"remaining_percentage": 99}}
        self.assertEqual(parse("claude", data, OBSERVED),
                         Snapshot((Window(59, EPOCH, 18000), Window(23.5, EPOCH, 604800)), OBSERVED))
        limits["five_hour"]["resets_at"] *= 1000
        self.invalid("claude", data)
        del limits["five_hour"]
        self.invalid("claude", data)

    def test_opencode_go_all_three_windows_and_no_paid_fallback_assumption(self):
        usage = {key: {"percent": 23, "resetsAt": RESET, "status": "ok"}
                 for key in ("rolling", "weekly", "monthly")}
        usage["weekly"]["status"] = "rate-limited"
        self.assertEqual(parse("opencode", {"usage": usage}, OBSERVED),
                         Snapshot((Window(77, EPOCH, 18000), Window(0, EPOCH, 604800),
                                   Window(77, EPOCH)), OBSERVED))
        del usage["monthly"]
        self.invalid("opencode", {"usage": usage})

    def test_antigravity_fraction_never_interprets_counts_as_percent(self):
        quota = {"gemini-weekly": {"remaining_fraction": 0.375, "reset_time": RESET}}
        data = {"quota": quota, "email": "private-value"}
        self.assertEqual(parse("antigravity", data, OBSERVED), Snapshot((Window(37.5, EPOCH),), OBSERVED))
        for other in [dict(remaining_amount=8), dict(remaining_fraction=30),
                      dict(remaining_fraction=0.8, disabled=True)]:
            quota["bucket"] = dict(other, reset_time=RESET)
            self.invalid("antigravity", data)

    def test_copilot_monthly_snapshots_use_remaining_and_merge_overage_flags(self):
        premium = {"remainingPercentage": 25, "overageAllowedWithExhaustedQuota": True,
                   "resetDate": "2030-01-01T01:00:00+01:00"}
        chat = {"remainingPercentage": 70, "overageAllowedWithExhaustedQuota": False}
        data = {"quotaSnapshots": {"premium_interactions": premium, "chat": chat,
                                  "completions": {"isUnlimitedEntitlement": True}}}
        self.assertEqual(parse("copilot", data, OBSERVED),
                         Snapshot((Window(25, EPOCH), Window(70, None)), OBSERVED, True))
        del premium["overageAllowedWithExhaustedQuota"]
        self.assertIsNone(parse("copilot", data, OBSERVED).overage)
        premium["remainingPercentage"] = None
        self.invalid("copilot", data)

    def test_copilot_new_meters_and_details(self):
        details = {"provider": "copilot", "snapshots": {"premium_interactions": {
            "remainingPercentage": 23, "resetDateEpochMs": EPOCH * 1000,
            "overageAllowedWithExhaustedQuota": False}}}
        data = {"meters": [{"id": "premium_interactions", "unlimited": False,
                            "percentRemaining": 23, "resetsAt": RESET, "windowDuration": "P1W"}],
                "details": details}
        self.assertEqual(parse("copilot", data, OBSERVED), Snapshot((Window(23, EPOCH, 604800),),
                                                                   OBSERVED, False))
        self.assertEqual(parse("copilot", {"details": details}, OBSERVED),
                         Snapshot((Window(23, EPOCH),), OBSERVED, False))
        data["meters"][0]["percentRemaining"] = None
        self.invalid("copilot", data)

    def test_copilot_keeps_restrictive_view_and_requires_all_overage_flags(self):
        data = {"meters": [{"id": "chat", "percentRemaining": 70, "unlimited": False},
                           {"id": "weekly", "percentRemaining": 40, "unlimited": False}],
                "quotaSnapshots": {"chat": {"remainingPercentage": 10,
                                            "overageAllowedWithExhaustedQuota": False}}}
        self.assertEqual(parse("copilot", data, OBSERVED),
                         Snapshot((Window(70, None), Window(40, None), Window(10, None)), OBSERVED))
        data["quotaSnapshots"]["chat"]["overageAllowedWithExhaustedQuota"] = True
        self.assertTrue(parse("copilot", data, OBSERVED).overage)

    def test_invalid_readings_fail_without_echoing_identifiers(self):
        for source in ("acp", "claude", "opencode", "antigravity", "copilot", "private-value"):
            for data in (None, [], {}, {"email": "private-value"}):
                self.invalid(source, data)
        for bad in (True, False, None, "private-value", -1, 101, float("nan"), float("inf")):
            self.invalid("copilot", {"quotaSnapshots": {"chat": {"remainingPercentage": bad}}})
        for bad in ("2030-01-01T00:00:00", "", None, EPOCH, "private-value"):
            self.invalid("antigravity", {"quota": {"x": {"remaining_fraction": 1, "reset_time": bad}}})
