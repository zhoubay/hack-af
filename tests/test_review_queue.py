"""Regression tests with a read-only board and synthetic evidence."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from test_attempt_evidence import receipts
from tools import attempt_evidence, attempts, community, improve_publish, review_queue as queue


BASE = "a" * 40
ISSUE = 123
BODY = f"""### hack-af static review v1
- Task: T001
- Status: observation
- Question: Are the sample counts comparable?
- Source: https://github.com/zhoubay/hack-af/blob/{BASE}/records/experiments/pr-8.json#L1-L2
- Finding: Synthetic note never copied into the queue summary.
- Limit: Only the record was read.
- Next: Compare the panel identifiers.
- Parents: -"""


def comment(cid=7001, body=BODY, actor=47):
    return dict(id=cid, user=dict(login=f"reader{actor}", id=actor),
                issue_url=f"https://api.github.com/{community.ISSUES}/{ISSUE}",
                created_at="2026-01-01T00:00:00Z", updated_at="2026-01-01T00:00:00Z", body=body)


class Board:
    def __init__(self, *comments):
        self.comments = list(comments)
        self.pr_client = None
        self.issue = dict(user={"login": community.OWNER}, number=ISSUE, state="open", locked=False,
                          title=community.issue_title("T001"),
                          repository_url=f"https://api.github.com/repos/{community.PROJECT}")

    def api(self, path, *, missing=False):
        url = path.split("?")[0]
        root = community.ISSUES
        if url == f"repos/{community.PROJECT}/pulls/18" and self.pr_client is not None:
            return self.pr_client.api(path, missing=missing)
        if url == root:
            return [self.issue]
        if url == f"{root}/{ISSUE}":
            return self.issue
        if url == f"{root}/{ISSUE}/comments":
            return self.comments
        for item in self.comments:
            if url == f"{root}/comments/{item['id']}":
                return item
        raise AssertionError(url)


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.verify = self.enterContext(patch.object(queue.static_review, "verify_sources"))
        self.enterContext(patch.object(queue.archive, "_baseline", return_value=[BASE]))
        self.enterContext(patch.object(attempts, "reviewed", return_value=[]))
        self.board = Board(comment())

    def scan(self, reviewed=()):
        return queue.scan(self.board, {BASE}, reviewed)

    def states(self, reviewed=()):
        return {v["comment"]: v["status"] for v in self.scan(reviewed)["entries"]}

    def add_pr_report(self):
        # Exercise the real HTTP status handling, including the missing=True contract.
        conn = self.enterContext(patch("tools.improve_publish.http.client.HTTPSConnection")).return_value
        with patch("tools.improve_publish.os.getenv", return_value="offline-test"):
            self.board.pr_client = improve_publish.GitHub()
        _, _, review = receipts(auto=True, change=0.125)
        evidence = {k: review[k] for k in attempt_evidence.METRICS}
        evidence.update(evaluation_tier=review["tier"], result=review["status"], pr=18,
                        trial_id=review["harbor"]["trial_id"], task_digest=review["harbor"]["task_digest"])
        report = dict(format=1, attempt_id="A" + "1"*20, task="T001", base_commit=BASE,
                      parent_attempts=[], status="positive_result", evidence=evidence,
                      hypothesis="Test the control.", experiments=["Paired run."],
                      findings=["Observed a gain."], limitations=["One panel."], next_steps=["Repeat."])
        self.board.comments.insert(0, comment(7000, attempts.body(report)))
        return conn.getresponse

    def test_missing_pull_request_only_blocks_its_own_report(self):
        self.add_pr_report().return_value.status = 404
        result = self.scan()
        by_id = {e["comment"]: e for e in result["entries"]}
        self.assertEqual(by_id[7000], dict(task="T001", issue=ISSUE, comment=7000,
                                          status="needs-evidence", reason="reference"))
        self.assertEqual(by_id[7001]["status"], "pending")
        self.assertIn(by_id[7001]["digest"], queue.rehearse(self.board, result))
        with self.assertRaisesRegex(ValueError, "PR"):
            queue.archive.stage(self.board, "T001", ISSUE, 7000)

    def test_pr_access_and_service_failures_abort_scan(self):
        getresponse = self.add_pr_report()
        for status in (401, 403, 429, 503):
            getresponse.return_value.status = status
            with self.subTest(status=status), self.assertRaises(improve_publish.PublishError):
                self.scan()
        getresponse.side_effect = TimeoutError()
        with self.assertRaises(improve_publish.PublishError):
            self.scan()

    def test_per_comment_no_raw_body_or_claims(self):
        self.board.comments.extend([comment(7002, "## T001 · old note"), comment(7003, "chat"),
                                    comment(7004, community._body("T001", "claim"))])
        result = self.scan()
        self.assertEqual(self.states(), {7001: "pending", 7002: "needs-format"})
        self.assertNotIn("Synthetic note", queue.markdown(result) + json.dumps(result))
        self.assertNotIn("reader47", queue.markdown(result))

    def test_lock_blocks_preparation(self):
        self.board.issue["locked"] = True
        self.assertIn("T001", self.scan()["unavailable"])
        self.assertEqual(self.states(), {})

    def test_rehearsal_handles_an_empty_queue(self):
        self.board.comments = [comment(7002, "## T001 · legacy")]
        self.assertEqual(queue.rehearse(self.board, self.scan()), "")

    def test_rehearsal_uses_the_same_source_checks_as_manual_preparation(self):
        snapshot = self.scan()
        digest = snapshot["entries"][0]["digest"]
        self.assertEqual(queue.rehearse(self.board, snapshot),
                         queue.prepare(self.board, snapshot, 7001, digest))
        self.board.comments[0]["body"] = BODY.replace("sample counts", "evidence panels")
        with self.assertRaises(ValueError):
            queue.rehearse(self.board, snapshot)

    def test_invalid_references_and_unreviewed_parents(self):
        self.verify.side_effect = ValueError("past EOF")
        self.assertEqual(self.states(), {7001: "needs-evidence"})
        self.board.comments = [comment(body=BODY.replace("Parents: -", "Parents: A" + "8"*20))]
        self.assertEqual(self.scan()["entries"][0]["reason"], "parent")
        self.assertEqual(queue.scan(self.board, set(), [])["entries"][0]["reason"], "baseline")

    def test_duplicate_is_independent_of_arrival_order(self):
        self.board.comments += [comment(7002), comment(7003, actor=48)]
        self.assertEqual(self.states(), {7001: "conflict", 7002: "conflict", 7003: "pending"})
        self.board.comments.reverse()
        self.assertEqual(self.states(), {7001: "conflict", 7002: "conflict", 7003: "pending"})

    def test_skip_exact_archive_flag_repeat_and_changed_source(self):
        record = attempts.from_comment(comment(), "T001", ISSUE)
        digest = self.scan()["entries"][0]["digest"]
        self.board.comments.append(comment(7002))
        self.assertEqual(self.states([record]), {7001: "archived", 7002: "duplicate"})
        queue.verify_pinned(self.scan([record]), [record], 7001, digest)
        self.board.comments[0]["updated_at"] = "2026-01-02T00:00:00Z"
        self.assertEqual(self.states([record])[7001], "source-changed")
        with self.assertRaises(ValueError):
            queue.verify_pinned(self.scan([record]), [record], 7001, digest)

    def test_changed_after_review_or_wrong_hash(self):
        scan = self.scan()
        digest = scan["entries"][0]["digest"]
        with self.assertRaises(ValueError):
            queue.prepare(self.board, scan, 7001, "0"*64)
        self.board.comments[0]["user"]["id"] += 1
        with self.assertRaises(ValueError):
            queue.prepare(self.board, scan, 7001, digest)
        self.board.comments[0]["updated_at"] = "2026-01-02T00:00:00Z"
        self.assertEqual(self.states(), {7001: "needs-format"})
        with self.assertRaises(ValueError):
            queue.prepare(self.board, scan, 7001, digest)

    def test_pins_preserved(self):
        prev, key = "A" + "f"*20, "A" + "e"*20
        pins = {prev: "1"*64}
        text = "REVIEWED = " + json.dumps(pins, indent=4) + "\nNAME = 2\n"
        result = queue.pin_source(text, pins, key, "2"*64)
        self.assertIn(prev, result)
        self.assertIn(key, result)
        self.assertTrue(result.endswith("NAME = 2\n"))
        with self.assertRaises(ValueError):
            queue.pin_source(text, pins, prev, "2"*64)

    def test_two_file_patch_applies_without_repository_changes(self):
        scan = self.scan()
        item = scan["entries"][0]
        diff = queue.prepare(self.board, scan, 7001, item["digest"]).encode()
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "tools").mkdir()
            pin_file = folder / "tools/attempts.py"
            pin_file.write_bytes((queue.ROOT / "tools/attempts.py").read_bytes())
            subprocess.run(["git", "-c", "core.autocrlf=false", "apply", "--no-index", "--whitespace=error", "-"],
                           cwd=folder, input=diff, check=True)
            record = folder / "records/attempts" / (item["attempt"] + ".json")
            self.assertEqual(record.read_bytes(), attempts.encode(attempts.from_comment(comment(), "T001", ISSUE)))
            self.assertIn(item["digest"], pin_file.read_text(encoding="utf-8"))
            self.assertEqual({p for p in folder.rglob("*") if p.is_file()}, {pin_file, record})
