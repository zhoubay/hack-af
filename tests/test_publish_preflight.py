"""Offline checks for the read-only GitHub publication diagnostic."""
import http.client
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from tools import publish_preflight as checks

UPSTREAM = "zhoubay/hack-af"


def repository(name, *, push=True):
    return {"full_name": name, "private": True, "disabled": False, "archived": False,
            "permissions": {"push": push}}


class Reads:
    """No push method, no POST argument and no automatic fork creation."""

    def __init__(self, base, login):
        self.values = {
            "user": {"login": login, "email": "never-return@example.invalid"},
            f"repos/{UPSTREAM}": repository(UPSTREAM),
            f"repos/{UPSTREAM}/git/ref/heads/dev": {
                "ref": "refs/heads/dev", "object": {"type": "commit", "sha": base}},
            f"repos/{UPSTREAM}/pulls?base=dev&per_page=1": [{"title": "sensitive PR title"}],
        }
        self.calls = []

    def api(self, path, *, missing=False):
        self.calls.append(path)
        if path not in self.values and not (missing and path == "repos/contributor/hack-af"):
            raise AssertionError(f"Unexpected request {path}")
        value = self.values.get(path)
        if isinstance(value, Exception):
            raise value
        return value


class PreflightTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        git = checks.publish._git
        git(self.root, "init", "--quiet", "--template=")
        git(self.root, "symbolic-ref", "HEAD", "refs/heads/dev")
        git(self.root, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
            "commit", "-qm", "fixture", "--allow-empty")
        self.base = git(self.root, "rev-parse", "HEAD").decode().strip()
        git(self.root, "update-ref", "refs/remotes/origin/dev", self.base)
        self.client = Reads(self.base, "ZhouBay")

    def report(self, **kwargs):
        return checks.inspect(self.root, client=self.client, **kwargs)

    def test_owner_reads_only_and_never_confirms_writes(self):
        report = self.report()
        self.assertEqual(report["status"], "read_checks_passed")
        self.assertEqual(report["target"], "upstream")
        self.assertTrue(report["dev_matches"])
        self.assertEqual(report["base_branch"], "dev")
        self.assertEqual(report["remote_dev"], self.base)
        self.assertEqual(report["local_dev"], self.base)
        self.assertTrue(report["account_push_role"])
        self.assertEqual(report["branch_write"], "unverified")
        self.assertEqual(report["pull_request_write"], "unverified")
        self.assertEqual(self.client.calls, list(self.client.values))
        rendered = json.dumps(report)
        for private in ("ZhouBay", "never-return@", "sensitive PR", str(self.root)):
            self.assertNotIn(private, rendered)

    def test_missing_auth_uses_no_transport_and_reports_failure(self):
        with patch.dict(os.environ, {}, clear=False), patch.object(checks, "ROOT", self.root), \
                patch.object(sys, "argv", ["publish_preflight.py"]), \
                patch.object(sys, "stdout", new_callable=io.StringIO) as out, \
                patch.object(http.client, "HTTPSConnection") as connect:
            os.environ.pop("GH_TOKEN", None)
            os.environ.pop("GITHUB_TOKEN", None)
            self.assertEqual(checks.main(), 1)
            report = json.loads(out.getvalue())
            self.assertEqual(report["status"], "blocked")
            self.assertIsNone(report["dev_matches"])
            self.assertIn("GH_TOKEN", report["reason"])
            connect.assert_not_called()

    def test_malformed_and_stale_dev(self):
        checks.publish._git(self.root, "update-ref", "refs/remotes/origin/main", self.base)
        checks.publish._git(self.root, "update-ref", "refs/heads/main", self.base)
        for name in ("main", "origin/main", "HEAD", "--help", "unknown/dev", "origin/another"):
            self.assertEqual(self.report(main=name)["status"], "blocked")
        self.assertEqual(self.report(base="f" * 40)["status"], "blocked")
        self.assertEqual(self.client.calls, [])
        tip = self.client.values[f"repos/{UPSTREAM}/git/ref/heads/dev"]
        tip["object"]["sha"] = "0" * 40
        self.assertFalse(self.report(main="dev")["dev_matches"])
        self.assertFalse(any("pulls" in path for path in self.client.calls))
        tip["object"]["sha"] = "malformed"
        self.assertEqual(self.report()["reason"], "remote_dev_check_failed")

    def test_dev_ref_requires_a_commit_before_api_lookup(self):
        git = checks.publish._git
        tree = git(self.root, "rev-parse", "HEAD^{tree}").decode().strip()
        git(self.root, "update-ref", "refs/remotes/upstream/dev", tree)
        git(self.root, "update-ref", "refs/tags/upstream/dev", self.base)
        self.assertEqual(self.report(main="upstream/dev")["reason"], "local_dev_invalid")
        self.assertEqual(self.client.calls, [])

    def test_api_errors_report_stage_and_http_status_without_private_details(self):
        self.client.values[f"repos/{UPSTREAM}/pulls?base=dev&per_page=1"] = (
            checks.publish.PublishError("sensitive error HTTP 403."))
        report = self.report()
        self.assertEqual(report["reason"], "pull_requests_check_failed")
        self.assertEqual(report["http_status"], 403)
        self.assertNotIn("sensitive", json.dumps(report))
        self.assertFalse(report["pull_requests_read"])
        self.client.values["user"]["login"] = "../../forbidden"
        self.assertEqual(self.report()["reason"], "invalid_identity")

    def test_repository_and_account_permission_fail_closed(self):
        upstream = self.client.values[f"repos/{UPSTREAM}"]
        for role in (None, False, 1, "yes"):
            upstream["permissions"] = {"push": role}
            self.assertEqual(self.report()["status"], "blocked")
        upstream.pop("permissions")
        self.assertEqual(self.report()["reason"], "unknown_push_role")
        for key, value in [("full_name", "another/project"), ("archived", True), ("disabled", True)]:
            with patch.dict(upstream, {key: value}):
                self.assertEqual(self.report()["reason"], "upstream_mismatch_or_inactive")

    @patch("http.client.HTTPSConnection")
    def test_first_public_submission_is_nonblocking_without_verifying_writes(self, connect):
        self.client = Reads(self.base, "contributor")
        upstream = self.client.values[f"repos/{UPSTREAM}"]
        upstream.update(private=False, visibility="public")
        upstream["permissions"]["push"] = False
        connect.return_value.getresponse.side_effect = [
            Mock(status=200, **{"read.return_value": json.dumps(value).encode()})
            for value in self.client.values.values()
        ] + [Mock(status=404)]
        with patch.dict(os.environ, GH_TOKEN="token-placeholder"), \
                patch.object(checks, "ROOT", self.root), \
                patch.object(sys, "argv", ["publish_preflight.py"]), \
                patch.object(sys, "stdout", new_callable=io.StringIO) as out:
            self.assertEqual(checks.main(), 0)
            report = json.loads(out.getvalue())
        self.assertEqual(report["status"], "fork_creation_possible")
        self.assertEqual(report["target"], "personal_fork")
        self.assertIsNone(report["account_push_role"])
        self.assertTrue(report["dev_matches"])
        self.assertTrue(report["pull_requests_read"])
        for key in ("fork_creation", "branch_write", "pull_request_write"):
            self.assertEqual(report[key], "unverified")
        self.assertNotIn("contributor", out.getvalue())
        requests = connect.return_value.request.call_args_list
        self.assertEqual([request.args[:3] for request in requests],
                         [("GET", "/" + path, None)
                          for path in [*self.client.values, "repos/contributor/hack-af"]])

    def test_missing_fork_respects_visibility_policy_and_api_failures(self):
        self.client = Reads(self.base, "contributor")
        upstream = self.client.values[f"repos/{UPSTREAM}"]
        self.assertEqual(self.report()["status"], "blocked")
        upstream["allow_forking"] = True
        self.assertEqual(self.report()["status"], "fork_creation_possible")
        with patch.dict(upstream, visibility="public"):
            self.assertEqual(self.report()["status"], "blocked")
        upstream["private"] = False
        self.assertEqual(self.report()["status"], "fork_creation_possible")
        for value in (False, None, 1, "true"):
            with patch.dict(upstream, allow_forking=value):
                self.assertEqual(self.report()["status"], "blocked")
        with patch.dict(upstream, visibility="internal"):
            self.assertEqual(self.report()["status"], "blocked")
        self.client.values["repos/contributor/hack-af"] = checks.publish.PublishError("HTTP 403.")
        report = self.report()
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["reason"], "fork_check_failed")
        self.assertEqual(report["http_status"], 403)

    def test_nonowner_validates_existing_fork_and_push_role(self):
        self.client = Reads(self.base, "contributor")
        upstream = self.client.values[f"repos/{UPSTREAM}"]
        upstream["permissions"]["push"] = False
        self.assertEqual(self.report()["reason"], "fork_missing_or_inaccessible")
        upstream["allow_forking"] = False
        self.assertEqual(self.report()["fork_creation"], "disabled")
        target = "contributor/hack-af"
        fork = dict(repository(target), parent=upstream, fork=True)
        self.client.values["repos/" + target] = fork
        report = self.report()
        self.assertEqual(report["target"], "personal_fork")
        self.assertEqual(report["status"], "read_checks_passed")
        for change in ({"private": False}, {"fork": False}, {"permissions": {"push": False}},
                       {"full_name": "another/hack-af"}, {"parent": repository("other/hack-af")}):
            with patch.dict(fork, change):
                self.assertEqual(self.report()["status"], "blocked")
        self.assertNotIn("contributor", json.dumps(self.report()))

    @patch("http.client.HTTPSConnection")
    def test_real_transport_sends_get_only(self, connect):
        response = connect.return_value.getresponse.return_value
        response.status = 200
        response.read.side_effect = [json.dumps(v).encode() for v in self.client.values.values()]
        with patch.dict(os.environ, GH_TOKEN="token-placeholder"):
            report = checks.inspect(self.root)
        self.assertEqual(report["status"], "read_checks_passed")
        self.assertNotIn("token-placeholder", json.dumps(report))
        requests = connect.return_value.request.call_args_list
        self.assertEqual(len(requests), 4)
        for request in requests:
            self.assertEqual(request.args[0], "GET")
            self.assertIsNone(request.args[2])
