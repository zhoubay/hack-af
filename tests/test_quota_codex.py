"""Offline Codex quota fixtures and a disposable app-server test double."""
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import quota_codex as codex
from tools.quota import QuotaError, Snapshot, Window


class CodexQuotaTests(unittest.TestCase):
    def test_multi_bucket_response_keeps_every_window_once(self):
        primary = {"usedPercent": 31, "windowDurationMins": 300, "resetsAt": 9900}
        default = {"primary": primary, "secondary": {"usedPercent": 72, "windowDurationMins": 10080}}
        other = {"primary": None, "secondary": {"usedPercent": 86}}
        result = codex.parse({"rateLimits": default,
                              "rateLimitsByLimitId": {"codex": default, "another": other}}, 1000)
        self.assertEqual(result, Snapshot((Window(69, 9900, 18000), Window(28, None, 604800),
                                           Window(14, None)), 1000))

    def test_scope_only_pins_an_opaque_digest_when_the_profile_is_known(self):
        data = {"rateLimits": {"primary": {"usedPercent": 5}}}
        self.assertIsNone(codex.parse(data, 1000).scope)
        self.assertIsNone(codex.parse({**data, "accountId": None}, 1000).scope)
        first = codex.parse({**data, "accountId": "private"}, 1000)
        self.assertEqual(first.scope, hashlib.sha256(b"private").hexdigest())
        self.assertNotIn("private", repr(first))
        self.assertNotEqual(first.scope, codex.parse({**data, "accountId": "other"}, 1000).scope)
        for invalid in ("", False, "\ud800"):
            with self.subTest(value=invalid), self.assertRaises(QuotaError):
                codex.parse({**data, "accountId": invalid}, 1000)

    def test_legacy_view_does_not_mix_credit_balances_with_included_usage(self):
        bucket = {"primary": {"usedPercent": 100}, "secondary": None,
                  "credits": {"balance": "100", "hasCredits": True, "unlimited": True},
                  "individualLimit": {"limit": "unlimited", "remainingPercent": 100}}
        self.assertEqual(codex.parse({"rateLimits": bucket, "rateLimitsByLimitId": None}, 1000),
                         Snapshot((Window(0, None),), 1000, None))

    def test_bad_or_blocked_read_is_not_available(self):
        default = {"primary": {"usedPercent": 0}}
        for data in (None, {}, {"rateLimits": {"credits": {"hasCredits": True}}},
                     {"rateLimits": default, "rateLimitsByLimitId": []},
                     {"rateLimits": default, "rateLimitsByLimitId": {"valid": default, "bad": {}}},
                     {"rateLimits": default, "ordinaryUsageAllowed": False},
                     {"rateLimits": {**default, "spendControlReached": True}},
                     {"rateLimits": {**default, "rateLimitReachedType": "rate_limit_reached"}}):
            with self.subTest(data=data), self.assertRaises(QuotaError):
                codex.parse(data, 1000)

    def test_malformed_secondary_cannot_disappear(self):
        for window in ([], {}, {"usedPercent": True}, {"usedPercent": -1},
                       {"usedPercent": "20"}, {"usedPercent": 101},
                       {"usedPercent": 0, "resetsAt": False},
                       {"usedPercent": 0, "resetsAt": 1800000000000},
                       {"usedPercent": 0, "windowDurationMins": -1}):
            with self.subTest(window=window), self.assertRaises(QuotaError):
                codex.parse({"rateLimits": {"primary": {"usedPercent": 0}, "secondary": window}}, 1000)


class CodexProtocolTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.binary = self.root / "codex"
        env = patch.dict(os.environ, {"PATH": str(self.root), "HOME": str(self.root),
                                      "CODEX_HOME": str(self.root), "GH_TOKEN": "secret",
                                      "OPENAI_API_KEY": "secret", "HARBOR_API_KEY": "secret"},
                         clear=True)
        env.start()
        self.addCleanup(env.stop)

    def fake(self, body):
        self.binary.write_text(f"#!{sys.executable} -IB\nimport os, sys, json, time\n" + body)
        self.binary.chmod(0o700)

    def test_only_initialize_and_read_with_no_model_or_secrets(self):
        self.fake(r"""
assert sys.argv[1:] == ["app-server"]
assert os.getcwd() == "/"
assert not any(key in os.environ for key in ("GH_TOKEN", "OPENAI_API_KEY", "HARBOR_API_KEY"))
first = json.loads(input())
assert first["method"] == "initialize" and first["params"]["capabilities"]["explicitGatewayOauth"]
print(json.dumps({"id": first["id"], "result": {}}), flush=True)
assert json.loads(input()) == {"method": "initialized"}
read = json.loads(input())
assert read["method"] == "account/rateLimits/read"
assert read["params"] == {"excludeResetCreditDetails": True}
print(json.dumps({"method": "account/rateLimits/updated", "params": {"usedPercent": 0}}))
print(json.dumps({"id": read["id"], "result": {
    "accountId": "private", "rateLimits": {"primary": {"usedPercent": 80}}}}), flush=True)
assert sys.stdin.read() == ""
open(os.path.join(os.environ["HOME"], "done"), "w").close()
""")
        with patch.object(codex.time, "time", return_value=1234):
            self.assertEqual(codex.probe(), Snapshot((Window(20, None),), 1234,
                                                     scope=hashlib.sha256(b"private").hexdigest()))
        self.assertTrue((self.root / "done").exists())

    def test_failure_diagnostics_are_redacted(self):
        for response in ('{"id":1,"error":{"message":"secret"}}', '{"id":2,"result":{}}',
                         '{"id":1,"method":"account/login/start","result":{}}',
                         '{"id":1,"id":1,"result":{}}', 'not JSON secret'):
            self.fake(f'input()\nprint("secret", file=sys.stderr)\nprint({response!r}, flush=True)')
            with self.subTest(response=response), self.assertRaises(QuotaError) as error:
                codex.probe()
            self.assertNotIn("secret", str(error.exception))

    def test_missing_cli(self):
        with self.assertRaises(QuotaError):
            codex.probe()

    def test_host_proxy_for_live_reads_without_expanding_credential_access(self):
        proxies = {key: "http://proxy.example.invalid:1234" for key in
                   ("HTTP_PROXY", "https_proxy", "ALL_PROXY", "all_proxy")}
        proxies.update(NO_PROXY="localhost", no_proxy="localhost")
        with patch.dict(os.environ, {**proxies, "SECRET_PROXY": "secret",
                                     "CODEX_THREAD_ID": "private"}):
            env = codex._environment()
        self.assertTrue(proxies.items() <= env.items())
        self.assertTrue({"SECRET_PROXY", "CODEX_THREAD_ID", "GH_TOKEN",
                         "OPENAI_API_KEY", "HARBOR_API_KEY"}.isdisjoint(env))

    def test_partial_line_has_a_deadline_and_a_total_size_limit(self):
        for timeout, size in ((0.2, 1000), (10, 8)):
            self.fake('input()\nprint("incomplete", end="", flush=True)\ntime.sleep(12)')
            with self.subTest(timeout=timeout), patch.object(codex, "_TIMEOUT", timeout), \
                    patch.object(codex, "_MAX_OUTPUT", size), self.assertRaises(QuotaError):
                start = codex.time.monotonic()
                codex.probe()
            self.assertLess(codex.time.monotonic() - start, 5)
