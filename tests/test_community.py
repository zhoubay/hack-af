"""Offline board, claim and retry tests. All GitHub responses are local fixtures."""
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from tools import community as board


NOW = datetime(2026, 11, 1, 12, 0, 0, tzinfo=timezone.utc)
URL = f"https://api.github.com/repos/{board.PROJECT}"
UNTRUSTED = "never-include-this-remote-content"


def issue(n, task="T001", **fields):
    return {"number": n, "title": board.issue_title(task), "state": "open", "locked": False,
            "user": {"login": "Zhoubay"}, "repository_url": URL, "body": UNTRUSTED, **fields}


class FakeGitHub:
    def __init__(self, rows):
        self.rows, self.writes, self.comments = rows, [], {}
        self.actor, self.now = 10, NOW
        self.live, self.fail_after_post = None, False

    def comment(self, n, body):
        date = self.now.strftime("%Y-%m-%dT%H:%M:%SZ")
        rows = self.comments.setdefault(n, [])
        row = {"created_at": date, "updated_at": date, "id": 300 + len(rows),
               "issue_url": f"{URL}/issues/{n}", "user": {"id": self.actor, "login": UNTRUSTED},
               "body": body}
        rows.append(row)
        return row

    def api(self, path, data=None):
        if path == "user":
            return {"id": self.actor, "login": UNTRUSTED}
        if path == f"repos/{board.PROJECT}/git/ref/heads/dev":
            assert data is None
            return {"object": {"sha": "a" * 40}}
        parsed = urlsplit(path)
        query = parse_qs(parsed.query)
        assert parsed.path.startswith(board.ISSUES)
        if data is not None:
            self.writes.append((path, data))
            n = int(path.split("/")[-2])
            assert path == f"{board.ISSUES}/{n}/comments"
            saved = self.comment(n, data["body"])
            if self.fail_after_post:
                raise board.improve_publish.PublishError(UNTRUSTED)
            return saved
        if parsed.path == board.ISSUES:
            assert query["state"] == ["all"]
            rows = self.rows
        elif parsed.path.endswith("/comments"):
            rows = self.comments.get(int(parsed.path.split("/")[-2]), [])
        else:
            return self.live or next(row for row in self.rows if row["number"] == int(path.split("/")[-1]))
        assert query["per_page"] == ["100"]
        start = 100 * (int(query["page"][0]) - 1)
        return rows[start:start + 100]


class CommunityTests(unittest.TestCase):
    def run_cli(self, *args):
        out = StringIO()
        with patch.object(sys, "argv", ["hack-af", *args]), redirect_stdout(out), redirect_stderr(StringIO()):
            board.main()
        return json.loads(out.getvalue())

    def test_offline_defaults_and_reviewed_templates(self):
        with patch.object(board.improve_publish, "GitHub", side_effect=AssertionError):
            data = self.run_cli("brief")
            self.assertEqual(data["suggested_task"], "T001")
            self.assertIsNone(data["open_prs"])
            self.assertEqual([t["related_prs"] for t in data["tasks"]], [[8], [2], []])
            for task in data["tasks"]:
                self.assertEqual(board.issue_title(task["id"]), f"[Research] {task['id']} — {task['title']}")
                self.assertEqual(task["kind"], board.task_spec(task["id"])["kind"])
                self.assertIn(task["prompt"], board.task_prompt(task["id"]))
                self.assertIn(task["prompt"], board.issue_body(task["id"]))
                preview = self.run_cli("claim", task["id"])
                self.assertFalse(preview["written"])
                self.assertEqual(preview["required_title"], board.issue_title(task["id"]))
            with self.assertRaises(SystemExit):
                self.run_cli("claim", "T001", "--pub")

    def test_catalog_pin_and_task_validation(self):
        for bad in ["T000", "T001\n", "../files", "T001 #8"]:
            with self.assertRaises(ValueError):
                board.task_prompt(bad)
        with TemporaryDirectory() as root:
            name = Path(root).resolve() / "tasks.json"
            name.write_text("[]")
            with patch.object(board, "TASKS", name), self.assertRaisesRegex(ValueError, "Unreviewed"):
                board.brief()

    def test_seeds_when_no_research_issues_never_inject_external_prose(self):
        client = FakeGitHub([issue(1, pull_request={}), issue(2, title=UNTRUSTED),
                             issue(3, user={"login": "other"}), issue(4, repository_url=UNTRUSTED)])
        data = board.brief(client)
        self.assertEqual(data["open_prs"], [1])
        self.assertEqual(data["suggested_task"], "T001")
        self.assertEqual(data["tasks"][0]["status"], "seed")
        self.assertNotIn(UNTRUSTED, json.dumps(data))
        with self.assertRaisesRegex(ValueError, "offline brief"):
            board.claim("T001", client=client)
        self.assertEqual(client.writes, [])

    def test_review_prefers_a_live_discussion_to_a_seed_without_changing_trial_order(self):
        client = FakeGitHub([issue(14, "T002")])
        client.comment(14, board._body("T002", "claim"))
        client.actor = 20
        data = board.brief(client, now=NOW)
        self.assertEqual(data["suggested_review"], "T002")
        self.assertEqual(data["suggested_task"], "T001")
        self.assertEqual(data["suggested_submission"], "T001")
        client.rows[0]["locked"] = True
        self.assertEqual(board.brief(client, now=NOW)["suggested_review"], "T001")
        self.assertFalse(client.writes)

    def test_own_work_then_free_then_parallel(self):
        client = FakeGitHub([issue(4, "T001"), issue(5, "T002"), issue(6, "T003", state="closed")])
        board.claim("T002", client=client, now=NOW)
        self.assertEqual(board.brief(client, now=NOW)["suggested_task"], "T002")
        client.actor = 20
        data = board.brief(client, now=NOW)
        self.assertEqual(data["suggested_task"], "T001")
        self.assertEqual(data["tasks"][1]["status"], "active")
        board.claim("T002", client=client, now=NOW)
        board.claim("T002", client=client, action="release", now=NOW)
        self.assertEqual(board.claim("T002", client=client, action="release", now=NOW)["status"],
                         "already_released")
        data = board.brief(client, now=NOW)
        self.assertEqual([c["author_id"] for c in data["tasks"][1]["claims"]], [10])
        self.assertNotIn(UNTRUSTED, json.dumps(data))
        self.assertEqual(len(client.writes), 3)

    def test_free_topics_first_then_parallel_until_all_retired(self):
        client = FakeGitHub([issue(1), issue(2, "T002", state="closed"), issue(3, "T003", locked=True)])
        board.claim("T001", client=client, now=NOW)
        client.actor = 12
        self.assertEqual(board.brief(client, now=NOW)["suggested_task"], "T001")
        client.rows[0]["state"] = "closed"
        self.assertIsNone(board.brief(client, now=NOW)["suggested_task"])

    def test_renewal_window_and_expiry(self):
        client = FakeGitHub([issue(4)])
        with self.assertRaisesRegex(ValueError, "No current claim"):
            board.claim("T001", client=client, action="renew", now=NOW)
        self.assertTrue(board.claim("T001", issue=4, client=client, now=NOW)["written"])
        self.assertFalse(board.claim("T001", client=client, action="renew", now=NOW)["written"])
        client.now += timedelta(minutes=45)
        self.assertTrue(board.claim("T001", client=client, action="renew", now=client.now)["written"])
        self.assertFalse(board.claim("T001", client=client, action="renew", now=client.now)["written"])
        self.assertEqual(board.brief(client, now=NOW + board.TTL)["tasks"][0]["status"], "mine")
        self.assertEqual(board.brief(client, now=client.now + board.TTL)["tasks"][0]["status"], "available")
        self.assertEqual(len(client.writes), 2)

    def test_lost_response_and_idempotent_retry(self):
        client = FakeGitHub([issue(22)])
        client.fail_after_post = True
        with self.assertRaisesRegex(ValueError, "unconfirmed") as ctx:
            board.claim("T001", client=client, now=NOW)
        self.assertNotIn(UNTRUSTED, str(ctx.exception))
        self.assertEqual(board.claim("T001", client=client, now=NOW)["status"], "already_active")
        self.assertEqual(len(client.writes), 1)

    def test_locked_closed_ambiguous_moved_and_wrong_number_stop_before_write(self):
        for rows in [[issue(3, locked=True)], [issue(3, state="closed")], [issue(3), issue(4)]]:
            client = FakeGitHub(rows)
            self.assertEqual(board.brief(client)["tasks"][0]["status"], "unavailable")
            with self.assertRaises(ValueError):
                board.claim("T001", client=client)
            self.assertEqual(client.writes, [])
        client = FakeGitHub([issue(4)])
        for live in [issue(4, "T002"), issue(4, state="closed"), issue(4, pull_request={}),
                     issue(4, title="[Research] T001 — " + UNTRUSTED)]:
            client.live = live
            with self.assertRaisesRegex(ValueError, "changed"):
                board.claim("T001", client=client)
        for bad in (5, True, -3):
            with self.assertRaises(ValueError):
                board.claim("T001", issue=bad, client=client)
        self.assertFalse(client.writes)

    def test_paginated_comments_and_issues_ignore_forged_or_edited_markers(self):
        client = FakeGitHub([issue(n, title=UNTRUSTED) for n in range(1, 101)] + [issue(101)])
        for _ in range(100):
            client.comment(101, UNTRUSTED)
        client.comment(101, board._body("T001", "claim"))["issue_url"] = "other"
        client.comment(101, board._body("T001", "claim"))["updated_at"] = "edited"
        client.comment(101, board._body("T002", "claim"))
        self.assertEqual(board.brief(client, now=NOW)["tasks"][0]["status"], "available")
        client.comment(101, board._body("T001", "claim"))
        self.assertEqual(board.brief(client, now=NOW)["tasks"][0]["status"], "mine")
        self.assertFalse(client.writes)

    def test_online_cli_requires_separate_publish_flag(self):
        client = FakeGitHub([issue(4)])
        with patch.object(board.improve_publish, "GitHub", return_value=client):
            self.assertEqual(self.run_cli("brief", "--online")["mode"], "online")
            self.assertFalse(client.writes)
            self.assertTrue(self.run_cli("claim", "T001", "--issue", "4", "--publish")["written"])
            self.assertEqual(len(client.writes), 1)
