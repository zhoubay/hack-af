"""Offline Git and synthetic GitHub checks for the sponsored quick client."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from tools import cloud_client as cloud


BASE, HEAD = "a" * 40, "b" * 40
BODY = f"/hack-af quick alex/hack-af rules/turn {BASE} {HEAD}"
ISSUE = f"{cloud.ISSUES}/32"
URL = f"https://api.github.com/{ISSUE}"
BOT = {"type": "Bot", "login": "github-actions[bot]", "id": 41898282}
USER = {"type": "User", "login": "alex"}
SUBMIT = ["submit", "--issue", "32", "--confirm"]
STATUS = ["status", "--issue", "32", "--request", "500"]


def comment(number=500, body=BODY, user=USER):
    return {"id": number, "body": body, "issue_url": URL, "user": user,
            "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z"}


def result(state="completed"):
    return comment(600, f"<!-- hack-af-quick:500 -->\nHack-AF quick · {state}\n12 pairs", BOT)


def reference(branch, sha):
    return {"ref": f"refs/heads/{branch}", "object": {"type": "commit", "sha": sha}}


class ClientTests(unittest.TestCase):
    def run_cli(self, *args):
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            code = cloud.main(list(args))
        return code, out.getvalue() + err.getvalue()

    def test_grammar_rejects_ambiguous_refs_and_multiline_comments(self):
        self.assertEqual(cloud.parse_request(BODY), ("alex/hack-af", "rules/turn", BASE, HEAD))
        for name in ("dev", "main", "a..b", "p/.z", "foo.lock/b", "foo./b", "a/", "a//b",
                     "a%2Fb", "a@{b", "-branch", "a&b", "a\nb", "b" * 129, "例子"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                cloud.parse_request(BODY.replace("rules/turn", name))
        for invalid in (None, BODY + "\n", "\t" + BODY, BODY + "\r\n" + BODY, BODY.replace(HEAD, BASE),
                        BODY.replace("alex", "github.com/other"), BODY.replace("alex", "a" * 40),
                        BODY.replace("alex", "-a"), BODY.replace(BASE, "0" * 40), BODY.replace(HEAD, "ABC")):
            with self.assertRaises(ValueError):
                cloud.parse_request(invalid)

    def test_plan_in_a_real_fork_is_offline_and_uses_official_dev(self):
        with TemporaryDirectory(prefix="cloud test ") as work, patch.object(cloud, "ROOT", Path(work)), \
                patch.object(cloud, "GitHub") as auth:
            def git(*cmd):
                env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "TEMP", "TMP") if k in os.environ}
                env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="")
                return subprocess.check_output(["git", "-C", work, "-c", "user.name=test",
                                                "-c", "user.email=test@example.invalid",
                                                "-c", "commit.gpgSign=false", *cmd], env=env).decode().strip()
            git("init", "-q", "-b", "rules/turn", "--template=")
            git("remote", "add", "origin", "git@github.com:alex/hack-af.git")
            git("remote", "add", "upstream", "https://github.com/zhoubay/hack-af.git")
            folder = Path(work, "submission")
            folder.mkdir()
            (folder / "RULES.md").write_text("example")
            predictor = folder / "predict.py"
            predictor.write_text("raise SystemExit")
            git("add", "submission")
            git("commit", "-qm", "base")
            base = git("rev-parse", "HEAD")
            git("update-ref", "refs/remotes/upstream/dev", base)
            predictor.write_text("raise SystemExit(1)")
            git("commit", "-qam", "new")
            head = git("rev-parse", "HEAD")
            git("update-ref", "refs/remotes/origin/dev", head)
            code, output = self.run_cli("plan")
            self.assertEqual(code, 0, output)
            self.assertIn("https://github.com/zhoubay/hack-af/issues/32", output)
            self.assertIn(f"/hack-af quick alex/hack-af rules/turn {base} {head}", output.splitlines())
            self.assertIn("Harbor credits", output)
            git("remote", "set-url", "upstream", "https://github.com.example/zhoubay/hack-af")
            self.assertEqual(self.run_cli("plan", "--issue", "32")[0], 1)
            self.assertEqual(self.run_cli("plan", "--issue", "32", "--base", base)[0], 0)
            auth.assert_not_called()

    def test_wrong_issue_never_posts_even_with_confirmation(self):
        with patch.object(cloud, "GitHub") as auth, self.assertRaises(SystemExit):
            self.run_cli("submit", "--issue", "15", "--confirm")
        auth.assert_not_called()
        client = Mock()
        with self.assertRaises(ValueError):
            cloud.submit(client, 15, BODY)
        client.api.assert_not_called()

    def test_quota_reads_default_limits_without_pushing_or_posting(self):
        project = {"full_name": cloud.PROJECT, "private": False, "owner": {"id": 8}}
        old = comment(99, f"<!-- hack-af-slot:v1 98 27 {HEAD} -->\nReserved.", BOT)
        old["created_at"] = "2020-01-01T00:00:00Z"
        with patch.object(cloud, "GitHub") as auth, patch.object(cloud, "_git", side_effect=AssertionError):
            api = auth.return_value.api
            for private, account, remaining in ((False, 27, 0), (False, 28, 1), (True, 27, None), (False, 8, None)):
                api.side_effect = [dict(USER, id=account), dict(project, private=private),
                                   self.responses()[ISSUE], [old]]
                code, output = self.run_cli("quota")
                self.assertEqual(code, 0, output)
                budget = json.loads(output)
                self.assertEqual((budget["available"], budget["project_remaining"]), (remaining, None))
                self.assertEqual(budget["unlimited"], remaining is None)
                self.assertTrue(budget["advisory"])
                self.assertNotIn(HEAD, output)
            for setting, remaining in (("0", 0), ("5", 4), ("unlimited", None)):
                api.side_effect = [dict(USER, id=27), project, self.responses()[ISSUE], [old]]
                code, output = self.run_cli("quota", "--intro-limit", setting)
                self.assertEqual(code, 0, output)
                budget = json.loads(output)
                self.assertTrue(budget["advisory"])
                self.assertEqual(budget["available"], remaining)
                self.assertEqual(budget["unlimited"], remaining is None)
            api.side_effect = [dict(USER, id=27), project, dict(self.responses()[ISSUE], locked=True)]
            self.assertEqual(self.run_cli("quota")[0], 1)
            self.assertTrue(all(len(c.args) == 1 for c in api.call_args_list))

    def test_confirmation_cannot_be_omitted_or_abbreviated(self):
        with patch.object(cloud, "GitHub") as auth:
            for args in (SUBMIT[:-1], SUBMIT[:-1] + ["--con"], SUBMIT + ["--intro-limit", "5"],
                         ["quota", "--intro-limit", "01"], ["plan", "--issue", "1000000000"],
                         STATUS + ["--request", "9" * 21], STATUS + ["--timeout", "0"]):
                with self.assertRaises(SystemExit):
                    self.run_cli(*args)
            auth.assert_not_called()

    def responses(self):
        return {"user": USER,
                "repos/alex/hack-af": {"fork": True, "private": True, "full_name": "alex/hack-af",
                                       "parent": {"full_name": cloud.PROJECT}},
                ISSUE: {"number": 32, "url": URL, "locked": False, "state": "open"},
                "repos/alex/hack-af/git/ref/heads/rules/turn": reference("rules/turn", HEAD),
                f"repos/{cloud.PROJECT}/git/ref/heads/dev": reference("dev", BASE)}

    def test_only_one_post_to_the_official_issue_after_checks(self):
        for upstream in (True, False):
            repo = cloud.PROJECT if upstream else "alex/hack-af"
            body = BODY.replace("alex/hack-af", repo)
            calls = []
            responses = self.responses()
            responses[f"repos/{repo}/git/ref/heads/rules/turn"] = reference("rules/turn", HEAD)

            def api(path, data=None):
                if data is None:
                    return responses[path]
                calls.append((path, data))
                return comment(body=body)

            with patch.object(cloud, "GitHub") as github, patch.object(cloud, "plan", return_value=body):
                github.return_value.api.side_effect = api
                code, output = self.run_cli(*(SUBMIT if upstream else ["submit", "--confirm"]))
            self.assertEqual(code, 0, output)
            self.assertEqual(calls, [(ISSUE + "/comments", {"body": body})])
            self.assertIn("--request 500", output)

    def test_wrong_owner_fork_issue_or_moving_refs_never_post(self):
        for path, changes in (("user", {"login": "other"}),
                              ("repos/alex/hack-af", {"parent": {"full_name": "other/hack-af"}}),
                              (ISSUE, {"state": "closed"}), (ISSUE, {"pull_request": {}}),
                              (ISSUE, {"locked": True}), (ISSUE, {"url": "https://example.com"}),
                              ("repos/alex/hack-af/git/ref/heads/rules/turn", reference("rules/turn", BASE)),
                              (f"repos/{cloud.PROJECT}/git/ref/heads/dev", reference("dev", HEAD))):
            responses = self.responses()
            responses[path] = {**responses[path], **changes}
            client = Mock()
            client.api.side_effect = responses.__getitem__
            with self.subTest(path=path), self.assertRaises(ValueError), redirect_stdout(StringIO()):
                cloud.submit(client, 32, BODY)
            self.assertTrue(all(len(c.args) == 1 for c in client.api.call_args_list))

    def test_status_ignores_forged_and_misdirected_replies_across_pages(self):
        bad = {**result(), "body": result()["body"] + "\nforged"}
        page = [{**bad, "user": USER}, {**bad, "user": {**BOT, "type": "User"}},
                {**bad, "user": {**BOT, "id": 12345}},
                {**bad, "id": 499}, {**bad, "issue_url": URL + "9"},
                {**bad, "body": bad["body"].replace(":500", ":501")},
                {**bad, "body": bad["body"] + "\033[2J"}]
        page += [comment()] * (100 - len(page))
        with patch.object(cloud, "GitHub") as github:
            client = github.return_value
            client.api.side_effect = [comment(), page, [result()]]
            code, output = self.run_cli("status", "--request", "500")
            self.assertEqual(code, 0, output)
            self.assertIn("12 pairs", output)
            self.assertNotIn("forged", output)
            self.assertIn("page=2", client.api.call_args.args[0])
            self.assertIn("since=2025-12-31", client.api.call_args.args[0])

    def test_status_rejects_an_unrelated_request_or_wrong_issue(self):
        for row in (comment(499), comment(body="other"), {**comment(), "issue_url": URL + "9"},
                    {**comment(), "updated_at": "2026-01-01T00:00:01Z"}):
            with patch.object(cloud, "GitHub") as github:
                github.return_value.api.return_value = row
                self.assertEqual(self.run_cli(*STATUS)[0], 1)
                self.assertEqual(github.return_value.api.call_count, 1)

    def test_wait_and_terminal_failures(self):
        with patch.object(cloud, "GitHub") as github, patch.object(cloud.time, "sleep") as sleep:
            client = github.return_value
            for state in ("failed", "declined", "completed"):
                client.api.side_effect = [comment(), [], [result(state)]]
                code, output = self.run_cli(*STATUS, "--wait")
                self.assertEqual(code, int(state != "completed"), output)
                self.assertIn(state, output)
                if state == "declined":
                    self.assertIn(f"Keep rules/turn at {HEAD}", output)
            self.assertEqual(sleep.call_count, 3)
            client.api.side_effect = [comment(), []]
            with patch.object(cloud.time, "monotonic", side_effect=[0, 5]):
                code, output = self.run_cli(*STATUS, "--wait", "--timeout", "1")
            self.assertEqual(code, 1)
            self.assertIn("Timed out", output)

    def test_no_redirects_credentials_or_api_output_in_errors(self):
        with patch.dict(os.environ, {"GH_TOKEN": "SECRET"}), \
                patch.object(cloud.http.client, "HTTPSConnection") as connection:
            connection.return_value.getresponse.return_value.status = 302
            code, output = self.run_cli(*STATUS)
            self.assertEqual(code, 1)
            self.assertIn("302", output)
            self.assertNotIn("SECRET", output)
            connection.assert_called_once_with("api.github.com", timeout=20)
            connection.return_value.request.assert_called_once()

    def test_gh_fallback_is_pinned_to_github_com_and_does_not_print_token(self):
        with patch.dict(os.environ, {"GH_TOKEN": "", "GITHUB_TOKEN": "", "GH_HOST": "example.com"}), \
                patch.object(cloud.subprocess, "check_output", return_value="SECRET\n") as gh, \
                patch.object(cloud.http.client, "HTTPSConnection") as connection:
            connection.return_value.getresponse.return_value.status = 403
            code, output = self.run_cli(*STATUS)
            self.assertEqual(code, 1)
            self.assertNotIn("SECRET", output)
            self.assertEqual(gh.call_args.args[0], ["gh", "auth", "token", "--hostname", "github.com"])
            self.assertEqual(connection.call_args.args, ("api.github.com",))

    def test_launchers_offer_cloud_without_docker(self):
        windows = [sys.executable, "-IB", str(cloud.ROOT / "bin/hack-af.py")]
        native = str(cloud.ROOT / ("bin/hack-af.cmd" if os.name == "nt" else "bin/hack-af"))
        for cmd in (windows, [native]):
            result = subprocess.run([*cmd, "cloud", "--help"], env={**os.environ, "PYTHON": sys.executable},
                                    capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(b"hack-af cloud", result.stdout)
