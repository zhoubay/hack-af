"""Offline issue-to-result tests. Only the temporary fixture repository is fetched."""
from contextlib import redirect_stdout
from copy import deepcopy
from datetime import datetime, timezone
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs

from tools import cloud_client, cloud_hub, cloud_quota, cloud_workflow as flow


BASE, HEAD = "a" * 40, "b" * 40
FORK, BRANCH = "alex/hack-af", "rules/turn"
THREAD = f"{flow.ISSUES}/32"
COMMENT = f"{flow.ISSUES}/comments/500"
COMMENTS = THREAD + "/comments"
HOST = "https://api.github.com/"
BOT = dict(type="Bot", login="github-actions[bot]", id=41898282)
USER = dict(type="User", login="alex", id=27)
DATE = "2026-01-01T00:00:00Z"
SCORE = dict(base_mean=0.25, candidate_mean=0.375, delta=0.125, base_valid=12,
             candidate_valid=11, win=7, tie=3, loss=2, job_id="internal-only")
PIN = dict(base_commit=BASE, candidate_commit=HEAD, limit=12, seed=42,
           submission_sha256="c" * 64, base_submission_sha256="d" * 64, tier="quick")


def tip(branch, sha):
    return {"ref": "refs/heads/" + branch, "object": {"type": "commit", "sha": sha}}


def slot(cid=105, uid=44, head=HEAD, created=DATE):
    return dict(id=cid + 1, user=BOT, issue_url=HOST + THREAD, created_at=created,
                updated_at=DATE, body=f"<!-- hack-af-slot:v1 {cid} {uid} {head} -->\nReserved.")


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.work = self.root / "cloud-quick"
        self.env = dict(GITHUB_EVENT_NAME="issue_comment", GITHUB_RUN_ATTEMPT="1",
                        GITHUB_REF="refs/heads/dev", GITHUB_REF_PROTECTED="true",
                        GITHUB_REPOSITORY=flow.PROJECT, GITHUB_ACTOR_ID="27", GITHUB_ACTOR="alex",
                        GITHUB_SHA=BASE, QUICK_ISSUE="32", QUICK_USERS="11,27,41",
                        RUNNER_TEMP=str(self.root), GITHUB_EVENT_PATH=str(self.root / "event.json"),
                        GITHUB_OUTPUT=str(self.root / "output"))
        self.populate(BASE, HEAD)
        self.ledger = []
        self.writes = []
        # Stabilize the UTC boundary even if the tests straddle midnight.
        clock = patch.object(flow, "datetime", wraps=datetime)
        clock.start().now.return_value = datetime(2026, 1, 1, 1, tzinfo=timezone.utc)
        self.addCleanup(clock.stop)

    def populate(self, base, head, repo=FORK):
        self.env["GITHUB_SHA"] = base
        comment = dict(id=500, user=USER, body=f"/hack-af quick {repo} {BRANCH} {base} {head}",
                       issue_url=HOST + THREAD, created_at=DATE, updated_at=DATE, author_association="NONE")
        self.event = dict(action="created", sender=USER, comment=comment,
                          issue=dict(number=32, state="open", locked=False, url=HOST + THREAD),
                          repository=dict(default_branch="dev", full_name=flow.PROJECT, owner={"id": 8},
                                          private=True))
        self.rows = {THREAD: deepcopy(self.event["issue"]), COMMENT: deepcopy(comment),
                     "repos/" + FORK: dict(full_name=FORK, fork=True, private=True, owner=USER,
                                          parent=dict(full_name=flow.PROJECT, private=True)),
                     f"repos/{flow.PROJECT}/git/ref/heads/dev": tip("dev", base),
                     f"repos/{repo}/git/ref/heads/{BRANCH}": tip(BRANCH, head)}
        Path(self.env["GITHUB_EVENT_PATH"]).write_text(json.dumps(self.event))

    def api(self, path, data=None, *, missing=False):
        if data is not None:
            self.assertEqual(path, COMMENTS)
            self.assertEqual(set(data), {"body"})
            row = dict(id=501 + len(self.writes), body=data["body"], user=BOT,
                       issue_url=HOST + THREAD, created_at=DATE, updated_at=DATE)
            self.writes.append(row)
            self.ledger.append(row)
            return row
        if "?" in path:
            thread, query = path.split("?", 1)
            self.assertEqual(thread, COMMENTS)
            page = int(parse_qs(query)["page"][0])
            return self.ledger[100 * (page - 1):100 * page]
        if missing and path not in self.rows:
            return None
        return self.rows[path]

    def phase(self, mode):
        keys = {"HARBOR_API_KEY": "fixture-harbor"} if mode == "launch" else {"GH_TOKEN": "fixture-gh"}
        with patch.dict(os.environ, {**self.env, **keys}), patch.object(flow.publish, "GitHub", return_value=self):
            for name in {"GH_TOKEN", "HARBOR_API_KEY", "GITHUB_TOKEN"} - keys.keys():
                os.environ.pop(name, None)
            flow.main(mode)

    def test_only_trusted_created_events_and_explicit_accounts(self):
        self.assertEqual(flow.authorize(self.event, self.env), (FORK, BRANCH, BASE, HEAD))
        for key, other in (("GITHUB_REF_PROTECTED", "false"), ("GITHUB_REPOSITORY", FORK),
                           ("GITHUB_EVENT_NAME", "pull_request"), ("GITHUB_RUN_ATTEMPT", "2"),
                           ("GITHUB_REF", "refs/heads/main"), ("GITHUB_ACTOR_ID", "28"),
                           ("GITHUB_ACTOR", "someone"), ("QUICK_ISSUE", "16")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                flow.request(self.event, {**self.env, key: other})
        for change in (dict(action="edited"), dict(sender=dict(USER, id=99)),
                       dict(issue=dict(self.event["issue"], pull_request={})),
                       dict(comment=dict(self.event["comment"], user=dict(USER, type="Bot")))):
            with self.assertRaises(ValueError):
                flow.request(dict(self.event, **change), self.env)
        for users in ("", "127", "27,", "11, 27", "*"):
            with self.assertRaises(flow.Declined):
                flow.authorize(self.event, dict(self.env, QUICK_USERS=users))
        self.event["repository"]["owner"]["id"] = USER["id"]
        self.assertEqual(flow.authorize(self.event, dict(self.env, QUICK_USERS=""))[0], FORK)
        for body in ("untrusted\ncontent", self.event["comment"]["body"].replace("alex", "someone"),
                     self.event["comment"]["body"].replace(BASE, "c" * 40)):
            with self.assertRaises(flow.Declined):
                flow.authorize(dict(self.event, comment=dict(self.event["comment"], body=body)), self.env)

    def test_live_revalidates_comment_issue_fork_and_both_refs(self):
        for path, changes in (
            (THREAD, dict(state="closed")), (THREAD, dict(locked=True)), (THREAD, dict(pull_request={})),
            (COMMENT, dict(updated_at="2026-01-01T00:00:01Z")), (COMMENT, dict(user=dict(USER, id=28))),
            (COMMENT, dict(body="edited")), (COMMENT, dict(issue_url=HOST + THREAD + "5")),
            ("repos/" + FORK, dict(owner={"id": 28})), ("repos/" + FORK, dict(fork=False)),
            ("repos/" + FORK, dict(parent={"full_name": "other/hack-af", "private": True})),
            (f"repos/{flow.PROJECT}/git/ref/heads/dev", tip("dev", HEAD)),
            (f"repos/{FORK}/git/ref/heads/{BRANCH}", tip(BRANCH, BASE)),
        ):
            with self.subTest(path=path), patch.dict(self.rows, {path: dict(self.rows[path], **changes)}), \
                    self.assertRaises((flow.Declined, flow.publish.PublishError)):
                flow.live(self, self.event, self.env)
        del self.rows["repos/" + FORK]
        with self.assertRaises(flow.Declined):
            flow.live(self, self.event, self.env)
        self.populate(BASE, HEAD, flow.PROJECT)
        del self.rows["repos/" + FORK]
        self.assertEqual(flow.live(self, self.event, self.env), (flow.PROJECT, BRANCH, BASE, HEAD))
        self.assertFalse(self.writes)

    def test_public_pool_is_separate_from_private_members_and_explicit_allowlist(self):
        default = dict(self.env, QUICK_USERS="")
        for association in ("COLLABORATOR", "MEMBER"):
            self.event["comment"]["author_association"] = association
            self.event["repository"]["private"] = True
            self.assertEqual(flow.authorize(self.event, default)[0], FORK)
            for ids in ("127", "11,41", "*", "27,"):
                with self.assertRaises(flow.Declined):
                    flow.authorize(self.event, dict(self.env, QUICK_USERS=ids))
            self.event["repository"]["private"] = False
            self.assertTrue(flow.public_pool(self.event, default))
            self.assertFalse(flow.public_pool(self.event, self.env))
            for ids in ("11,41", "*", " ", "27,"):
                with self.assertRaises(flow.Declined):
                    flow.authorize(self.event, dict(default, QUICK_USERS=ids))
            self.assertEqual(flow.authorize(self.event, self.env)[0], FORK)
        self.event["repository"]["private"] = True
        self.event["comment"]["author_association"] = "CONTRIBUTOR"
        with self.assertRaises(flow.Declined):
            flow.authorize(self.event, default)

    def public(self):
        self.env["QUICK_USERS"] = ""
        self.event["repository"]["private"] = False
        self.rows["repos/" + FORK]["private"] = False
        self.rows["repos/" + FORK]["parent"]["private"] = False
        Path(self.env["GITHUB_EVENT_PATH"]).write_text(json.dumps(self.event))

    def test_newcomer_only_uses_own_public_fork_and_cannot_spend_twice(self):
        self.public()
        self.assertEqual(flow.live(self, self.event, self.env)[0], FORK)
        for repo in (flow.PROJECT, "other/hack-af"):
            body = self.event["comment"]["body"].replace(FORK, repo)
            with patch.dict(self.event["comment"], body=body), self.assertRaises(flow.Declined):
                flow.authorize(self.event, self.env)
        with patch.dict(self.rows["repos/" + FORK], owner={"id": 28}), self.assertRaises(flow.Declined):
            flow.live(self, self.event, self.env)
        with patch.dict(self.rows["repos/" + FORK], private=True, parent={"full_name": flow.PROJECT, "private": True}), \
                self.assertRaises(flow.Declined):
            flow.live(self, self.event, self.env)
        self.work.mkdir()
        (self.work / "pin.json").write_text(json.dumps(PIN))
        self.ledger = [dict(slot(uid=27), user=USER)] * 100  # A fake page cannot spend a grant.
        self.phase("reserve")
        self.assertEqual(len(self.writes), 1)
        # A failed job still spent the introductory grant. Another day, SHA and comment do not reset it.
        self.ledger[-1]["created_at"] = "2025-12-31T23:59:59Z"
        with self.assertRaisesRegex(flow.Declined, "one-time"):
            flow.check_limit(self, self.event, self.env, "c" * 40)

    def test_intro_changes_count_earlier_reservations_without_resetting_the_grant(self):
        self.public()
        self.ledger = [slot(i, 27, f"{i:040x}", "2025-12-31T23:59:59Z") for i in range(1, 5)]
        self.ledger.append(slot(uid=41, head=BASE))
        for env in (dict(self.env, QUICK_USERS="default;intro=5"),
                    dict(self.env, HACK_AF_QUICK_INTRO_LIMIT="5")):
            self.assertEqual(flow.check_limit(self, self.event, env, HEAD), COMMENTS)
            self.ledger.append(slot(6, 27, "6" * 40))
            with self.assertRaisesRegex(flow.Declined, "introductory"):
                flow.check_limit(self, self.event, env, HEAD)
            self.ledger.pop()
        self.env["QUICK_USERS"] = "default;intro=unlimited"
        self.work.mkdir()
        (self.work / "pin.json").write_text(json.dumps(PIN))
        flow.reserve(self, self.event, self.env, self.work)
        self.assertEqual(len(self.writes), 1)
        with self.assertRaisesRegex(flow.Declined, "already"):
            flow.check_limit(self, self.event, self.env, HEAD)
        with patch.dict(self.event["comment"], id=501), self.assertRaisesRegex(flow.Declined, "introductory"):
            flow.check_limit(self, self.event, dict(self.env, QUICK_USERS="default;intro=5"), "c" * 40)

    def test_intro_and_daily_caps_apply_independently(self):
        self.public()
        for intro in ("5", "unlimited"):
            env = dict(self.env, QUICK_USERS=f"default;user=1;project=3;intro={intro}")
            self.ledger = [slot(1, 27, BASE, "2025-12-31T23:59:59Z")]
            self.assertEqual(flow.check_limit(self, self.event, env, HEAD), COMMENTS)
            self.ledger.append(slot(2, 27, "2" * 40))
            with self.assertRaisesRegex(flow.Declined, "user daily limit"):
                flow.check_limit(self, self.event, env, HEAD)
            self.ledger = [slot(i, 41, f"{i:040x}") for i in range(1, 4)]
            with self.assertRaisesRegex(flow.Declined, "project daily limit"):
                flow.check_limit(self, self.event, env, HEAD)

    def test_disabled_intro_affects_only_unreviewed_public_pool(self):
        self.env["QUICK_USERS"] = "default;intro=0"
        self.event["comment"]["author_association"] = "MEMBER"
        self.assertEqual(flow.authorize(self.event, self.env)[0], FORK)
        self.assertEqual(flow.check_limit(self, self.event, self.env, HEAD), COMMENTS)
        self.public()
        self.env["QUICK_USERS"] = "default;intro=0"
        with self.assertRaisesRegex(flow.Declined, "disabled"):
            flow.check_limit(self, self.event, self.env, HEAD)
        with patch.dict(self.event["repository"], owner=USER):
            self.assertEqual(flow.check_limit(self, self.event, self.env, HEAD), COMMENTS)
        with patch.object(cloud_quota.pr_credit, "reviewed", return_value=[{"author_id": 27}]):
            self.assertEqual(flow.check_limit(self, self.event, self.env, HEAD), COMMENTS)
        with self.assertRaises(flow.Declined):
            flow.authorize(self.event, dict(self.env, QUICK_USERS="41;intro=unlimited"))
        listed = dict(self.env, QUICK_USERS="27,41;intro=0")
        self.assertEqual(flow.authorize(self.event, listed)[0], FORK)
        self.assertEqual(flow.check_limit(self, self.event, listed, HEAD), COMMENTS)

    def test_reviewed_history_scales_only_when_capped_and_respects_project_cap(self):
        self.public()
        own = {"author_id": USER["id"]}
        with patch.object(cloud_quota.attempts, "reviewed", return_value=[own, {"author_id": 72}]), \
                patch.object(cloud_quota.pr_credit, "reviewed", return_value=[]) as prs:
            self.assertEqual(cloud_quota.allowance(27, True, None), (False, None))
            self.ledger = [slot(i, 27, f"{i:040x}") for i in (1, 2)]
            self.assertEqual(flow.check_limit(self, self.event, self.env, HEAD), COMMENTS)
            self.env["QUICK_USERS"] = "default;user=5;project=6"
            self.assertTrue(flow.public_pool(self.event, self.env))
            self.assertEqual(cloud_quota.allowance(27, True, 5), (False, 2))
            with self.assertRaisesRegex(flow.Declined, "daily limit"):
                flow.check_limit(self, self.event, self.env, HEAD)
            prs.return_value = [own]
            self.assertEqual(flow.check_limit(self, self.event, self.env, HEAD), COMMENTS)
            prs.return_value = [own] * 10
            self.assertEqual(cloud_quota.allowance(27, True, 5), (False, 5))
            self.ledger += [slot(i, 45, f"{i:040x}") for i in range(3, 7)]
            with self.assertRaisesRegex(flow.Declined, "daily limit"):
                flow.check_limit(self, self.event, self.env, HEAD)
            self.ledger[0]["created_at"] = "2025-12-31T23:59:59Z"
            self.assertEqual(flow.check_limit(self, self.event, self.env, HEAD), COMMENTS)
        self.assertFalse(self.writes)

    def test_intro_grant_rechecked_after_preparation_and_fail_closed_on_incomplete_history(self):
        self.public()
        with patch.object(flow.publish, "_git", side_effect=[BASE.encode(), b"", HEAD.encode()]), \
                patch.object(flow.cloud_task, "build", return_value=PIN):
            self.phase("prepare")
        self.ledger = [slot(uid=27, head=BASE, created="2025-12-31T23:59:59Z")]
        self.phase("reserve")
        self.assertFalse(self.writes)
        self.assertFalse((self.work / "reserved").exists())
        self.assertIn("one-time", (self.work / "declined").read_text())
        self.ledger = [dict(slot(), user=USER)] * 10000
        with self.assertRaisesRegex(flow.Declined, "Too many"):
            flow.check_limit(self, self.event, self.env, HEAD)

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux submission audit")
    def test_full_flow_real_local_fetch_and_package_only_hub_and_github_are_simulated(self):
        repo, fork = self.root / "trusted", self.root / "fork"

        def git(folder, *args):
            return subprocess.check_output([
                "git", "-C", str(folder), "-c", "core.hooksPath=/dev/null", "-c", "user.name=fixture",
                "-c", "user.email=test@example.invalid", "-c", "commit.gpgSign=false", *args]).decode().strip()

        repo.mkdir()
        git(repo, "init", "-q", "-b", "dev", "--template=")
        (repo / "submission").mkdir()
        (repo / "submission/RULES.md").write_text("fixture")
        (repo / "submission/predict.py").write_text("raise RuntimeError('inert base')\n")
        git(repo, "add", "submission")
        git(repo, "commit", "-qm", "base")
        base = git(repo, "rev-parse", "HEAD")
        git(repo, "update-ref", "refs/remotes/origin/dev", base)
        git(self.root, "clone", "-q", "--template=", str(repo), str(fork))
        git(fork, "checkout", "-qb", BRANCH)
        (fork / "submission/predict.py").write_text("raise RuntimeError('inert candidate')\n")
        git(fork, "commit", "-qam", "candidate")
        head = git(fork, "rev-parse", "HEAD")
        self.populate(base, head)
        local = flow.publish._git

        def offline(folder, *args, token=None):
            self.assertEqual(folder, repo)
            if "fetch" in args:
                self.assertEqual(token, "fixture-gh")
                self.assertIn("fetch.fsckObjects=true", args)
                self.assertTrue({"--no-tags", "--no-recurse-submodules", "--no-write-fetch-head"} <= set(args))
                self.assertEqual(args[-2:], (f"https://github.com/{FORK}.git",
                                              f"refs/heads/{BRANCH}:refs/hack-af/cloud-candidate"))
                return local(folder, *args[:-2], str(fork), args[-1])
            self.assertEqual(args[0], "rev-parse")
            return local(folder, *args)

        with patch.object(flow, "ROOT", repo), patch.object(flow.publish, "_git", side_effect=offline), \
                patch.object(cloud_hub, "run", return_value=SCORE) as launch:
            self.phase("prepare")
            self.assertFalse(self.writes)
            self.assertEqual(git(repo, "rev-parse", "HEAD"), base)
            self.assertEqual(git(repo, "rev-parse", "refs/hack-af/cloud-candidate"), head)
            self.assertFalse((repo / ".git/FETCH_HEAD").exists())
            self.assertEqual(git(repo, "status", "--porcelain"), "")
            pin = json.loads((self.work / "pin.json").read_text())
            self.phase("reserve")
            self.assertEqual((self.work / "reserved").read_text(), "500")
            self.assertEqual(Path(self.env["GITHUB_OUTPUT"]).read_text().splitlines(), ["ready=true"] * 2)
            self.assertTrue(self.writes[0]["body"].startswith(f"<!-- hack-af-slot:v1 500 27 {head} -->\n"))
            launch.assert_not_called()
            self.phase("launch")
            launch.assert_called_once_with(self.work / flow.TASK, organization="zhoubay", request_id="500",
                                           base=base, candidate=head, submission_sha256=pin["submission_sha256"])
            self.phase("reply")
        self.assertEqual(len(self.writes), 2)
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(cloud_client._result(self, 32, 500, DATE), "completed")
        for expected in (base, head, "11/12", "+0.1250000", "7 wins", "3 ties", "2 losses"):
            self.assertIn(expected, out.getvalue())
        self.assertNotIn("internal-only", out.getvalue())

    def test_changed_fetch_and_audit_rejection_leave_no_pin_or_launch_signal(self):
        self.work.mkdir()
        for actual in ([HEAD.encode()], [BASE.encode(), b"", BASE.encode()]):
            with patch.object(flow.publish, "_git", side_effect=actual), patch.object(flow.cloud_task, "build") as build, \
                    self.assertRaises(flow.Declined):
                flow.prepare(self, self.event, dict(self.env, GH_TOKEN="fixture"), self.work)
            build.assert_not_called()
        self.work.rmdir()
        with patch.object(flow.publish, "_git", side_effect=[BASE.encode(), b"", HEAD.encode()]), \
                patch.object(flow.cloud_task, "build", side_effect=ValueError("private code")):
            self.phase("prepare")
        self.assertFalse((self.work / "pin.json").exists())
        self.assertFalse(Path(self.env["GITHUB_OUTPUT"]).exists())
        self.phase("reply")
        self.assertIn("Hack-AF quick · declined", self.writes[0]["body"])
        self.assertNotIn("private code", self.writes[0]["body"])

    def test_only_real_bot_reservations_count_across_midnight_and_pages(self):
        fake = [dict(slot(), user=dict(BOT, **changes)) for changes in
                (dict(id=27), dict(type="User"), dict(login="other[bot]"))]
        self.ledger = fake + [slot(created="2025-12-31T23:59:59Z")] * 97 + [slot()]
        midnight = datetime(2026, 1, 1, tzinfo=timezone.utc)
        api = Mock()
        api.api.side_effect = self.api
        self.assertEqual(list(cloud_quota.reservations(api, COMMENTS, midnight)), [(True, "105", "44", HEAD)])
        self.assertEqual(api.api.call_count, 2)
        query = parse_qs(api.api.call_args.args[0].split("?", 1)[1])
        self.assertEqual(query["since"], ["2025-12-31T23:59:59+00:00"])
        self.ledger = fake * 334
        with self.assertRaises(flow.Declined):
            list(cloud_quota.reservations(self, COMMENTS, midnight))

    def test_unlimited_defaults_keep_reservations_and_duplicate_checks(self):
        self.ledger = [slot(i, 27, f"{i:040x}") for i in range(1, 9)]
        for value in ("", "0"):
            env = dict(self.env, HACK_AF_USER_LIMIT=value, HACK_AF_PROJECT_LIMIT=value)
            self.assertEqual(flow.check_limit(self, self.event, env, HEAD), COMMENTS)
        self.work.mkdir()
        (self.work / "pin.json").write_text(json.dumps(PIN))
        flow.reserve(self, self.event, self.env, self.work)
        self.assertEqual(len(self.writes), 1)
        for cid, head in ((500, BASE), (501, HEAD)):
            with patch.dict(self.event["comment"], id=cid), self.assertRaisesRegex(flow.Declined, "already"):
                flow.check_limit(self, self.event, self.env, head)

    def test_independent_limits_count_earlier_reservations_when_enabled(self):
        self.ledger = [slot(1, 27, "1" * 40), slot(2, 31, "2" * 40)]
        for project, user, reason in (("0", "1", "user"), ("2", "0", "project"),
                                      ("3", "1", "user"), ("1", "2", "project")):
            for env in (dict(self.env, HACK_AF_PROJECT_LIMIT=project, HACK_AF_USER_LIMIT=user),
                        dict(self.env, QUICK_USERS=f"27,41;user={user};project={project}")):
                with self.subTest(project=project, user=user), self.assertRaisesRegex(flow.Declined, reason):
                    flow.check_limit(self, self.event, env, HEAD)
        for setting in ("27;user=0;project=0", "27;user=2;project=3", "27;user=0;project=3", "27;user=2;project=0"):
            env = dict(self.env, QUICK_USERS=setting)
            self.assertEqual(flow.check_limit(self, self.event, env, HEAD), COMMENTS)

    def test_limit_settings_do_not_widen_access_or_bypass_intro(self):
        default = dict(self.env, QUICK_USERS="default;user=0;project=0")
        with self.assertRaises(flow.Declined):
            flow.authorize(self.event, default)
        self.event["comment"]["author_association"] = "COLLABORATOR"
        self.assertEqual(flow.authorize(self.event, default)[0], FORK)
        restricted = dict(self.env, QUICK_USERS="127;user=0;project=9")
        with self.assertRaises(flow.Declined):
            flow.authorize(self.event, restricted)
        self.public()
        with self.assertRaises(flow.Declined):
            flow.authorize(self.event, restricted)
        self.assertEqual(flow.authorize(self.event, default)[0], FORK)
        self.ledger = [slot(uid=27, head=BASE, created="2025-12-31T23:59:59Z")]
        with self.assertRaisesRegex(flow.Declined, "one-time"):
            flow.check_limit(self, self.event, default, HEAD)
        listed = dict(self.env, QUICK_USERS="27,41;user=0;project=9")
        self.assertEqual(flow.authorize(self.event, listed)[0], FORK)
        self.assertEqual(flow.check_limit(self, self.event, listed, HEAD), COMMENTS)

    def test_project_cap_applies_to_intro_and_user_cap_applies_to_owner(self):
        self.public()
        env = dict(self.env, QUICK_USERS="default;user=1;project=1")
        self.ledger = [slot(uid=41, head=BASE)]
        with self.assertRaisesRegex(flow.Declined, "project daily limit"):
            flow.check_limit(self, self.event, env, HEAD)
        self.ledger[0]["created_at"] = "2025-12-31T23:59:59Z"
        self.assertEqual(flow.check_limit(self, self.event, env, HEAD), COMMENTS)
        self.event["repository"]["owner"]["id"] = USER["id"]
        self.ledger = [slot(uid=27, head=BASE)]
        env["QUICK_USERS"] = "default;user=1;project=0"
        with self.assertRaisesRegex(flow.Declined, "user daily limit"):
            flow.check_limit(self, self.event, env, HEAD)

    def test_malformed_limits_decline_before_fetch_without_echoing_values(self):
        invalid = [("QUICK_USERS", value) for value in
                   (";user=0;project=0", "default;user=-1;project=3", "27;user=1", "27,;user=1;project=2",
                    "27;user=1;project=2;project=0", "default;user=0;project=untrusted",
                    "default;intro=", "default;intro=01", "default;intro=5;intro=unlimited")]
        invalid.extend((name, value) for name in ("HACK_AF_PROJECT_LIMIT", "HACK_AF_USER_LIMIT",
                                                 "HACK_AF_QUICK_INTRO_LIMIT")
                       for value in ("-1", "  ", "0.5", "00", "1e2", "untrusted\ntext"))
        for name, value in invalid:
            with self.subTest(name=name, value=value), patch.object(flow.publish, "_git") as git, \
                    self.assertRaisesRegex(flow.Declined, name) as caught:
                flow.prepare(self, self.event, {**self.env, name: value}, self.work)
            git.assert_not_called()
            self.assertNotIn(value, str(caught.exception))
        conflict = dict(self.env, QUICK_USERS="default;intro=0", HACK_AF_QUICK_INTRO_LIMIT="unlimited")
        with self.assertRaisesRegex(flow.Declined, "HACK_AF_QUICK_(USERS|INTRO_LIMIT)"):
            flow.authorize(self.event, conflict)
        self.assertFalse(self.writes)

    def test_reserve_rechecks_revision_and_limits_before_any_write(self):
        self.work.mkdir()
        pin = self.work / "pin.json"
        for changes in (dict(base_commit=HEAD), dict(candidate_commit=BASE), dict(seed=0), dict(limit=100)):
            pin.write_text(json.dumps(dict(PIN, **changes)))
            with self.assertRaises(flow.Declined):
                flow.reserve(self, self.event, self.env, self.work)
        pin.write_text(json.dumps(PIN))
        with patch.dict(self.rows, {COMMENT: dict(self.rows[COMMENT], body="edited")}), \
                self.assertRaises(flow.Declined):
            flow.reserve(self, self.event, self.env, self.work)
        self.env["QUICK_USERS"] = "27;user=5;project=6"
        other = [slot(i, 31, f"{i:040x}") for i in range(1, 7)]
        own = [slot(i, 27, f"{i:040x}") for i in range(1, 6)]
        for rows in ([slot(cid=500, head=BASE)], [slot()], other, own):
            self.ledger = rows
            with self.assertRaises(flow.Declined):
                flow.reserve(self, self.event, self.env, self.work)
        self.assertFalse(self.writes)
        self.assertFalse((self.work / "reserved").exists())
        self.ledger = other[:-1]
        self.phase("reserve")
        self.assertEqual(len(self.writes), 1)

    def test_unconfirmed_reservation_blocks_launch_and_repeated_reservation(self):
        self.work.mkdir()
        (self.work / "pin.json").write_text(json.dumps(PIN))
        api = Mock()

        def lost_receipt(path, data=None, **kwargs):
            row = self.api(path, data, **kwargs)
            return dict(row, body="unexpected") if data else row

        api.api.side_effect = lost_receipt
        with self.assertRaises(flow.Declined):
            flow.reserve(api, self.event, self.env, self.work)
        with self.assertRaises(flow.Declined):
            flow.reserve(self, self.event, self.env, self.work)
        self.assertEqual(len(self.writes), 1)
        self.assertFalse((self.work / "reserved").exists())
        with patch.object(cloud_hub, "run") as run, self.assertRaises((OSError, ValueError)):
            self.phase("launch")
        run.assert_not_called()

    def test_launch_separates_credentials_and_failure_does_not_reflect_errors(self):
        self.work.mkdir()
        (self.work / "pin.json").write_text(json.dumps(PIN))
        key = {"HARBOR_API_KEY": "fixture-harbor"}
        with patch.object(cloud_hub, "run", side_effect=ValueError("private failure")) as run:
            for cid, env in (("501", key), ("500", {}), ("500", dict(key, GH_TOKEN="x")),
                             ("500", dict(key, GITHUB_TOKEN="x"))):
                (self.work / "reserved").write_text(cid)
                with self.assertRaises(ValueError):
                    flow.launch(self.event, dict(self.env, **env), self.work)
            run.assert_not_called()
            with self.assertRaises(ValueError):
                self.phase("launch")
            self.phase("reply")
            run.assert_called_once()
        self.assertNotIn("private failure", self.writes[0]["body"])
        self.assertIn("Hack-AF quick · failed", self.writes[0]["body"])

    def test_reject_invalid_public_summary(self):
        for invalid in (dict(loss=0), dict(win=True), dict(candidate_valid=13), dict(base_valid=-1),
                        dict(base_mean=float("nan")), dict(candidate_mean="0.375"), dict(delta=0)):
            with self.assertRaises(ValueError):
                flow.summary(dict(SCORE, **invalid), BASE, HEAD)

    def test_duplicate_request_is_rejected_before_fetch(self):
        self.ledger = [slot()]
        with patch.object(flow.publish, "_git") as git:
            self.phase("prepare")
            git.assert_not_called()
        self.phase("reply")
        self.assertIn("already has a reservation", self.writes[0]["body"])

    def test_issue_workflow_only_exposes_the_project_secret_to_launch(self):
        source = (flow.ROOT / ".github/workflows/cloud-quick.yml").read_text(encoding="utf8")
        self.assertIn("issue_comment:\n    types: [created]", source)
        self.assertIn(f"github.event.issue.number == {cloud_client.SPONSOR_ISSUE}", source)
        self.assertIn("QUICK_USERS: ${{ vars.HACK_AF_QUICK_USERS }}", source)
        self.assertIn("vars.HACK_AF_QUICK_PAUSED != 'true'", source)
        self.assertIn("group: hack-af-sponsored-quick", source)
        self.assertIn("queue: max", source)
        self.assertIn("github.ref_protected", source)
        self.assertIn("github.run_attempt == '1'", source)
        self.assertIn("environment: harbor-private", source)
        self.assertIn("persist-credentials: false", source)
        self.assertNotIn("contents: write", source)
        self.assertNotIn("pull_request_target:", source)
        self.assertNotIn("${{ github.event.comment.body", source)
        self.assertEqual(source.count("secrets."), 1)
        upload, = [s for s in source.split("      - name: ") if "secrets.HARBOR_API_KEY" in s]
        self.assertIn("steps.reserve.outputs.ready == 'true'", upload)
        self.assertIn("cloud_workflow.py launch", upload)
        self.assertNotIn("github.token", upload)
        self.assertNotIn("--auto-pr", source)
