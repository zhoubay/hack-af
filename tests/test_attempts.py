"""Several contributors, one offline GitHub double and isolated local archives."""
import argparse
from contextlib import redirect_stderr
from copy import deepcopy
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import attempts, attempt_archive as archive, community, contribute, research_history, trial_links
from test_attempt_evidence import receipts
from test_community import FakeGitHub, issue


def isolate_credits(case, root):
    """Synthetic attempts must never inherit live role decisions or PR references."""
    from tools import credit_review, pr_credit, replay
    for module, name in ((credit_review, "reviews"), (pr_credit, "prs"), (replay, "materials")):
        directory = root / name
        directory.mkdir()
        case.enterContext(patch.object(module, "ARCHIVE", directory))
        case.enterContext(patch.object(module, "REVIEWED", {}))


class Board(FakeGitHub):
    def __init__(self):
        super().__init__([issue(15), issue(17, "T003")])
        self.pr = None

    def comment(self, n, body):
        result = super().comment(n, body)
        result["user"]["login"] = f"agent-{self.actor}"
        return result

    def api(self, path, data=None, *, missing=False):
        if path.startswith(community.ISSUES + "/comments/"):
            return next(row for items in self.comments.values() for row in items
                        if row["id"] == int(path.split("/")[-1]))
        if path == f"repos/{community.PROJECT}/pulls/18":
            return self.pr
        return super().api(path, data)


class HandoffTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        isolate_credits(self, self.root)
        self.archive = self.root / "attempts"
        self.archive.mkdir()
        self.gh = Board()
        self.pins = {}
        for module, key, value in ((contribute, "ROOT", self.root), (attempts, "ARCHIVE", self.archive),
                                   (attempts, "REVIEWED", self.pins), (archive, "_baseline", lambda _: {"a"*40})):
            override = patch.object(module, key, value)
            override.start()
            self.addCleanup(override.stop)
        client = patch.object(community.improve_publish, "GitHub", return_value=self.gh)
        self.client = client.start()
        self.addCleanup(client.stop)

    def start(self, actor=1, task="T001", *, change=-0.125, failed=False, pr=False, online=True):
        self.gh.actor = actor
        plan, run, review = receipts(task, change=change, auto=pr)
        self.run_id = f"fabc{actor:08x}"
        plan.update(run=self.run_id, issue=(17 if task == "T003" else 15) if online else None,
                    started_at=100 + actor)
        directory = contribute.workspace() / self.run_id
        directory.mkdir(mode=0o700)
        self.draft = directory / "attempt.json"
        (directory / "plan.json").write_text(json.dumps(plan))
        (directory / "session.log").write_text("NEVER_EXPORT")
        (directory / ".session-worker").write_bytes(b"" if failed else b"ok\n")
        if failed:
            return
        trial = directory / "trial"
        trial.mkdir(mode=0o700)
        (trial / "review").mkdir(mode=0o700)
        review["private"] = "NEVER_EXPORT"
        review["harbor"]["trial_id"] = f"aaaaaaaa-1111-4000-aaaa-{actor:012d}"
        if pr:
            candidate = review["candidate_commit"]
            branch = "harbor/" + candidate
            run["rounds"][0].update(publication="created", pull_request=dict(
                number=18, created=True, base=review["base_commit"], base_branch="dev",
                candidate=candidate, branch=branch, url=f"https://github.com/{community.PROJECT}/pull/18"))
            self.gh.pr = dict(number=18, user={"id": actor, "login": f"agent-{actor}"},
                              head={"ref": branch}, base={"repo": {"full_name": community.PROJECT}, "ref": "dev"},
                              body=trial_links.markdown(review))
        (trial / "run.json").write_text(json.dumps(run))
        (trial / "review/review.json").write_text(json.dumps(review))

    def cli(self, command, *args):
        return contribute.dispatch(contribute.options().parse_args([command, self.run_id, *args]))

    def write(self, **fields):
        draft = json.loads(self.draft.read_text())
        draft.update(fields)
        self.draft.write_bytes(attempts.encode(draft))
        return draft

    def complete(self, *parents):
        record = self.cli("report")["attempt"]
        self.write(hypothesis="A controlled change may improve this panel.",
                   findings=[f"本轮观察 {self.gh.actor}"], next_steps=["Repeat on a fresh baseline."],
                   parent_attempts=list(parents))
        return record["attempt_id"]

    def post(self):
        return self.cli("share", "--publish", "--confirm", self.cli("share")["confirm"])

    def review(self, comment, task="T001", n=15):
        before = archive.stage(self.gh, task, n, comment)
        self.assertFalse(before["written"])
        accepted = archive.stage(self.gh, task, n, comment, accept_sha256=before["sha256"])
        self.assertTrue(accepted["written"])
        self.assertNotIn(before["record"], attempts.reviewed())
        with self.assertRaisesRegex(ValueError, "digest"):
            archive.check()
        self.pins.update(accepted["pin"])
        self.assertEqual(archive.check("origin/dev")["attempts"], len(self.pins))
        return before["record"]

    def test_three_agents_join_two_research_paths_and_receive_credit(self):
        self.start(1)
        first = self.complete()
        a = self.post()
        self.assertEqual(community.brief()["tasks"][0]["reviewed_attempts"], [])
        online = community.brief(self.gh)["tasks"][0]
        entry, = online["pending_attempts"]
        self.assertEqual(entry["status"], "negative_result")
        self.assertNotIn("本轮观察", str(online))
        self.assertNotIn("trial_id", str(online))
        self.review(a["comment"])
        self.start(2, change=0)
        prior, = community.brief()["tasks"][0]["reviewed_attempts"]
        self.assertEqual(prior["findings"], ["本轮观察 1"])
        self.assertEqual(community.brief(self.gh)["tasks"][0]["pending_attempts"], [])
        second = self.complete(prior["attempt_id"])
        self.write(status="replication")
        b = self.post()
        self.review(b["comment"])
        self.start(3, change=0.125, pr=True)
        third = self.complete(first, second)
        c = self.post()
        self.gh.pr["user"]["id"] = 5
        with self.assertRaisesRegex(ValueError, "author"):
            archive.stage(self.gh, "T001", 15, c["comment"])
        self.gh.pr["user"]["id"] = 3
        body = self.gh.pr["body"]
        self.gh.pr["body"] = "unrelated"
        with self.assertRaisesRegex(ValueError, "trial"):
            archive.stage(self.gh, "T001", 15, c["comment"])
        self.gh.pr["body"] = body
        final = self.review(c["comment"])
        self.assertEqual(final["evidence"]["pr"], 18)
        self.assertEqual(final["contributor"], "agent-3")
        self.assertEqual(len(self.gh.writes), 3)
        reader = research_history._viewer()
        parser = argparse.ArgumentParser()
        reader.add_queries(parser)
        data = dict(versions=[], experiments=[], catalogs={}, base_commit="a"*40,
                    attempts=research_history._attempts({"a"*40}))
        view = reader.select(data, parser.parse_args(["--task", "T001"]))
        self.assertEqual([x["attempt_id"] for x in view["attempts"]], [first, second, third])
        self.assertEqual([x["descendant_prs"] for x in view["contributors"]], [[18], [18], []])
        self.assertTrue(all(not x["ranked"] for x in view["attempts"]))
        self.assertNotIn("trial_id", str(view))

    def test_local_only_creation_repeat_and_private_receipts(self):
        self.start(online=False)
        data = self.cli("report")
        self.assertIn("findings", data["incomplete"])
        self.assertEqual(self.draft.stat().st_mode & 0o777, 0o600)
        self.assertEqual(data, self.cli("report"))
        with self.assertRaises(ValueError):
            self.cli("share")
        key = self.complete()
        self.assertEqual(self.cli("report")["attempt"]["attempt_id"], key)
        preview = self.cli("share")
        self.assertFalse(preview["written"])
        self.assertIsNone(preview["confirm"])
        for sensitive in ("NEVER_EXPORT", self.run_id, str(self.root), "job_id"):
            self.assertNotIn(sensitive, preview["body"])
        self.client.assert_not_called()
        exact = self.cli("share", "--issue", "15")["confirm"]
        for flags in [("--publish",), ("--publish", "--issue", "17", "--confirm", exact),
                      ("--publish", "--issue", "15", "--confirm", "wrong"), ("--confirm", exact)]:
            with self.assertRaises(ValueError):
                self.cli("share", *flags)
        self.write(findings=["Revised."])
        with self.assertRaises(ValueError):
            self.cli("share", "--issue", "15", "--publish", "--confirm", exact)
        with self.assertRaises(SystemExit), redirect_stderr(StringIO()):
            self.cli("share", "--pub")
        self.client.assert_not_called()

    def test_uncertain_post_reconciles_without_duplicate_or_silent_overwrite(self):
        self.start()
        self.complete()
        self.gh.fail_after_post = True
        with self.assertRaisesRegex(ValueError, "unconfirmed"):
            self.post()
        saved = self.gh.comments[15].pop()
        with self.assertRaisesRegex(ValueError, "reposting"):
            self.post()
        self.gh.comments[15].append(saved)
        self.assertEqual(self.post()["status"], "already_shared")
        self.gh.actor = 2
        with self.assertRaisesRegex(ValueError, "different"):
            self.post()
        self.gh.actor = 1
        self.write(findings=["Changed"])
        with self.assertRaisesRegex(ValueError, "different"):
            self.post()
        self.assertEqual(len(self.gh.writes), 1)

    def test_replaying_a_trial_under_a_second_run_id_does_not_post_again(self):
        self.start()
        self.complete()
        self.post()
        self.start(2)
        for name in ("run.json", "review/review.json"):
            path = self.draft.parent / "trial" / name
            path.write_text(path.read_text().replace("aaaa-000000000002", "aaaa-000000000001"))
        self.complete()
        with self.assertRaisesRegex(ValueError, "references this Trial"):
            self.post()
        self.assertEqual(len(self.gh.writes), 1)

    def test_technical_failure_and_audit_history_do_not_preempt_independent_reading(self):
        self.start(7, task="T003", failed=True)
        self.complete()
        result = self.cli("report")["attempt"]
        self.assertEqual(result["status"], "technical_failure")
        self.assertNotIn("delta", result["evidence"])
        self.review(self.post()["comment"], "T003", 17)
        self.assertNotIn("本轮观察", str(community.brief()))
        self.assertIn("本轮观察", str(research_history._attempts({"a"*40})))

    def test_experiments_can_cite_browser_reviews_only_after_archival(self):
        text = """### hack-af static review v1
- Task: T001
- Status: observation
- Question: Does the evidence support this comparison?
- Source: https://github.com/zhoubay/hack-af/blob/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/records/experiments/pr-8.json#L17-L25
- Finding: One panel is smaller.
- Limit: No new measurement.
- Next: Verify both sets of inputs."""
        source = self.gh.comment(15, text)
        key = attempts.from_comment(source, "T001", 15)["attempt_id"]
        self.start(2)
        self.complete(key)
        with self.assertRaisesRegex(ValueError, "parent"):
            self.post()
        self.assertFalse(self.gh.writes)
        with patch.object(archive.static_review, "verify_sources") as check:
            self.review(source["id"])
            check.assert_called()
            child = self.review(self.post()["comment"])
        self.assertEqual(child["parent_attempts"], [key])

    def test_unreviewed_citations_and_parent_integrity(self):
        self.start()
        first = self.complete()
        a = self.post()
        self.start(2)
        second = self.complete("A" + "0"*20)
        with self.assertRaisesRegex(ValueError, "parent"):
            self.post()
        self.write(parent_attempts=[first])
        b = self.post()
        with self.assertRaisesRegex(ValueError, "parents"):
            archive.stage(self.gh, "T001", 15, b["comment"])
        parent = self.review(a["comment"])
        child = self.review(b["comment"])
        with self.assertRaisesRegex(ValueError, "predate"):
            attempts.ordered([parent, dict(child, created_at="2000-01-01T00:00:00Z")])
        with self.assertRaisesRegex(ValueError, "credited only once"):
            attempts.ordered([parent, dict(child, evidence=dict(
                child["evidence"], trial_id=parent["evidence"]["trial_id"]))])
        with self.assertRaises(ValueError):
            attempts.ordered([dict(parent, parent_attempts=[second]), child])
        for edit in ({"task": "T002"}, {"parent_attempts": [second]}, {"parent_attempts": [first, first]},
                     {"comment": a["comment"]}, {"attempt_id": first}):
            with self.assertRaises(ValueError):
                attempts.ordered([parent, dict(child, **edit)])
        name = self.archive / (second + ".json")
        name.write_bytes(name.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "Unreviewed"):
            community.brief()

    def test_invalid_target_or_tampered_receipt_stops_before_post(self):
        self.start()
        self.complete()
        with self.assertRaises(ValueError):
            self.cli("share", "--issue", "17")
        for live in (issue(15, state="closed"), issue(15, locked=True), issue(15, "T002"),
                     issue(15, user={"login": "other"}), issue(15, pull_request={})):
            self.gh.live = live
            with self.assertRaises(ValueError):
                self.post()
        self.gh.live = None
        self.gh.rows.append(issue(21))
        with self.assertRaises(ValueError):
            self.post()
        self.gh.rows.pop()
        self.write(base_commit="c"*40)
        with self.assertRaisesRegex(ValueError, "differs"):
            self.post()
        self.assertFalse(self.gh.writes)

    def test_comments_cannot_forge_source_or_escape_review(self):
        self.start()
        self.complete()
        result = self.post()
        raw = self.gh.comments[15][0]
        for changes in ({"issue_url": "other"}, {"updated_at": "edited"}, {"body": raw["body"]+" "},
                        {"user": {"login": "other@example.com", "id": 2}},
                        {"body": raw["body"].replace('"format": 1', '"format": 1, "author_id": 1')},
                        {"body": raw["body"].replace('"format": 1', '"format": 1, "format": 1')}):
            self.assertIsNone(attempts.from_comment(dict(raw, **changes), "T001", 15))
        self.assertIsNone(attempts.from_comment(raw, "T002", 15))
        self.gh.comments[15].append(deepcopy(raw))
        self.assertFalse(community.brief(self.gh)["tasks"][0]["pending_attempts"])
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            self.post()
        with self.assertRaisesRegex(ValueError, "changed"):
            archive.stage(self.gh, "T001", 15, result["comment"], accept_sha256="wrong")
        self.assertFalse(list(self.archive.iterdir()))

    def test_reject_leaks_extra_keys_links_and_forged_results(self):
        self.start()
        self.complete()
        record = json.loads(self.draft.read_bytes())
        self.write(findings=["A task-specific observation."])
        self.assertFalse(self.cli("share")["written"])
        for private in ("ghp_sensitive", "sk-testkey", "user@example.invalid", "https://example.test",
                        "input=/tmp/.env", "路径：/private.env", "path=/root/.env",
                        "/home/person", "C:\\local", "two\nlines", "token=abc", "\u202ehello",
                        "x" * 500, "github_pat_sensitive", "name /root/.env", "Ａ＠Ｂ"):
            self.write(findings=[private])
            with self.assertRaises(ValueError) as error:
                self.cli("share")
            self.assertNotIn(private, str(error.exception))
        for change in ({"hidden": "data"}, {"status": "positive_result"},
                       {"contributor": "forged"}, {"evidence": dict(record["evidence"], delta=0.1)}):
            self.draft.write_text(json.dumps(dict(record, **change)))
            with self.assertRaises(ValueError):
                self.cli("share")
        other = self.draft.rename(self.root / "other")
        self.draft.symlink_to(other)
        with self.assertRaises(ValueError):
            self.cli("report")
        self.draft.unlink()
        os.link(other, self.draft)
        with self.assertRaises(ValueError):
            self.cli("report")
        self.client.assert_not_called()

    def test_leave_room_for_attribution_before_sharing(self):
        self.start(failed=True)
        self.complete()
        source = json.loads(self.draft.read_text())
        text = "🔎"
        data = {key: [text * 320] * 6 for key in attempts.TEXT_LISTS}
        count = (attempts.LIMIT - len(attempts.encode(dict(source, hypothesis="", **data)))) // 4
        self.assertTrue(0 < count < 401)
        self.write(hypothesis=text * count, **data)
        with self.assertRaisesRegex(ValueError, "Shorten"):
            self.post()
        self.client.assert_not_called()


class ArchiveTests(unittest.TestCase):
    def test_entire_trusted_directory_matches_reviewed_set(self):
        self.assertEqual(archive.check()["attempts"], len(attempts.REVIEWED))
