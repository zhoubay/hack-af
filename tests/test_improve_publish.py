"""Offline publication tests with a local Git receiver and simulated GitHub API."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from tools import improve_publish as publish
from tools import attempt_archive, improve_review, pr_credit, research_refs, rounds
from tools import trial_links as links


UPSTREAM = "owner/hack-af"


class CommentTransportTests(unittest.TestCase):
    def test_only_update_one_comment_body_on_the_project(self):
        path = "repos/zhoubay/hack-af/issues/comments/123"
        client = object.__new__(publish.GitHub)
        client._token = "fixture"
        with patch.object(publish.http.client, "HTTPSConnection") as connection:
            for url, data, method in (
                    (path, {"body": "x", "title": "x"}, "PATCH"),
                    (path, {"body": "x"}, "DELETE"),
                    (path.replace("zhoubay", "other"), {"body": "x"}, "PATCH"),
                    (path.replace("issues/comments", "pulls"), {"body": "x"}, "PATCH")):
                with self.assertRaises(publish.PublishError):
                    client.api(url, data, method=method)
            connection.assert_not_called()
            response = connection.return_value.getresponse.return_value
            response.status, response.read.return_value = 200, b'{"id":123}'
            self.assertEqual(client.api(path, {"body": "review"}, method="PATCH"), {"id": 123})
            self.assertEqual(connection.return_value.request.call_args.args[:2], ("PATCH", "/" + path))


class OfflineGitHub:
    def __init__(self, remote, base, login="owner"):
        self.login = login
        self.remote = remote
        self.dev = base
        self.fork = None
        self.prs = []
        self.comments = []
        self.writes = []
        self.move_after_push = False

    def push(self, repo, head_repo, branch, candidate):
        self.writes.append(("push", head_repo))
        publish._git(repo, "push", str(self.remote), f"{candidate}:refs/heads/{branch}")
        if self.move_after_push:
            self.dev = "a" * 40

    def api(self, path, data=None, *, missing=False):
        if path == "user":
            return {"login": self.login}
        if path == f"repos/{self.login}/hack-af":
            return self.fork
        if path == f"repos/{UPSTREAM}/forks":
            self.writes.append(("fork", data))
            self.fork = {"full_name": f"{self.login}/hack-af", "private": True, "fork": True,
                         "parent": {"full_name": UPSTREAM, "private": True}}
            return self.fork
        if path.startswith(f"repos/{self.login}/hack-af/git/commits/"):
            sha = path.rsplit("/", 1)[1]
            fields = publish._git(self.remote, "show", "-s", "--format=%H%n%P%n%B", sha)
            oid, parents, message = fields.decode().split("\n", 2)
            return {"sha": oid, "parents": [{"sha": p} for p in parents.split()],
                    "message": message.strip()}
        if "/git/ref/heads/" in path:
            branch = path.split("/git/ref/heads/")[1]
            ref = "refs/heads/" + branch
            try:
                sha = self.dev if branch == "dev" else publish._git(
                    self.remote, "rev-parse", "--verify", ref).decode().strip()
            except publish.PublishError:
                if missing:
                    return None
                raise
            return {"ref": ref, "object": {"type": "commit", "sha": sha}}
        if path.startswith(f"repos/{UPSTREAM}/pulls?"):
            query = parse_qs(urlsplit(path).query)
            matches = [
                pr for pr in self.prs
                if query.get("head") == [f"{self.login}:{pr['head']['ref']}"]
                and query.get("state", ["open"]) in (["all"], [pr["state"]])
                and ("base" not in query or query["base"] == [pr["base"]["ref"]])
            ]
            return matches[:int(query.get("per_page", ["30"])[0])]
        if path.startswith("search/issues?"):
            return {"incomplete_results": False, "total_count": 1, "items": [{"number": 7}]}
        if path == f"repos/{UPSTREAM}/pulls/7":
            return self.prs[0]
        if path.startswith(f"repos/{UPSTREAM}/issues/7/comments"):
            if not data:
                return self.comments
            self.writes.append(("comment", data))
            self.comments.append({"user":{"login":self.login}, "body":data["body"]})
            return self.comments[-1]
        if path == f"repos/{UPSTREAM}/pulls":
            self.writes.append(("pr", data))
            branch = data["head"].split(":")[-1]
            sha = publish._git(self.remote, "rev-parse", "refs/heads/" + branch).decode().strip()
            pr = {
                "number": 7, "state": "open", "body": data.get("body", ""), "user": {"login": self.login},
                "base": {"repo": {"full_name": UPSTREAM}, "ref": data["base"], "sha": self.dev},
                "head": {"repo": {"full_name": f"{self.login}/hack-af"}, "ref": branch, "sha": sha},
            }
            self.prs.append(pr)
            return pr
        raise AssertionError(path)


class PublishTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.repo = self.root / "producer"
        self.remote = self.root / "receiver.git"
        self.bundle = self.root / "candidate.bundle"
        publish._git(self.root, "init", "--quiet", "--template=", str(self.repo))
        publish._git(self.repo, "symbolic-ref", "HEAD", "refs/heads/proposal")
        publish._git(self.root, "init", "--bare", "--quiet", "--template=", str(self.remote))
        for name in (*rounds.EVALUATOR, "submission/predict.py", "rules/README.md",
                     "tests/test_predictor_example.py", "tests/test_engineering.py"):
            path = self.repo / ("benchmark/kit" if name == "benchmark" else name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"# baseline fixture\n")
        self.opening = self.commit("base")
        path, data = rounds.next_round(self.repo, self.opening)
        (self.repo / path).parent.mkdir(parents=True)
        (self.repo / path).write_bytes(data)
        self.base = self.commit("base")
        publish._git(self.repo, "branch", "dev", self.base)
        (self.repo / "submission/predict.py").write_bytes(b"# reviewed fixture\n")
        (self.repo / "tests/test_predictor_new.py").write_bytes(b"# reviewed test\n")
        self.candidate = self.commit("proposal")
        publish._git(self.repo, "bundle", "create", str(self.bundle), "refs/heads/proposal", "^" + self.base)
        self.source = self.root / "checkout"
        publish._git(self.root, "init", "--bare", "--quiet", "--template=", str(self.source))
        publish._git(self.source, "fetch", str(self.repo), self.base + ":refs/heads/dev")
        digest = hashlib.sha256(improve_review.patch_bytes(self.repo, self.base, self.candidate)).hexdigest()
        self.review = {
            "eligible": True, "status": "improved", "tier": "full", "total_cases": 1000,
            "base_score": .125, "candidate_score": .25, "delta": .125, "reward": .125,
            "base_valid_rate": 1.0, "candidate_valid_rate": 1.0,
            "base_commit": self.base, "candidate_commit": self.candidate, "patch_sha256": digest,
            "wins": 650, "ties": 100, "losses": 250, "base_median_runtime_sec": .1,
            "candidate_median_runtime_sec": .2, "rules": {"added": [], "modified": ["R001"], "removed": []},
        }
        self.client = OfflineGitHub(self.remote, self.base)

    def commit(self, value):
        (self.repo / "submission").mkdir(exist_ok=True)
        (self.repo / "submission" / "RULES.md").write_text(value)
        publish._git(self.repo, "add", ".")
        publish._git(self.repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                     "commit", "-qm", value)
        return publish._git(self.repo, "rev-parse", "HEAD").decode().strip()

    def submit(self, **changes):
        return publish.publish(self.source, {**self.review, **changes}, bundle=self.bundle,
                               agent="Agent / v1", upstream=UPSTREAM, client=self.client)

    def test_published_task_id_must_come_from_trusted_catalog(self):
        with self.assertRaises(publish.PublishError):
            self.submit(research_task="unknown")
        self.assertFalse(self.client.writes)
        self.assertTrue(self.submit(research_task="T001")["created"])
        self.assertIn("Community research task `T001`", self.client.prs[0]["body"])

    def test_trial_record_reuse_and_reverse_lookup(self):
        proof = dict(source="hosted", task=links.TASK, task_revision=3, task_digest="f"*64,
                     trial_id="11111111-2222-4333-8444-111111111111",
                     job_id="22222222-1111-4333-8444-111111111111", base_commit=self.base)
        self.assertTrue(self.submit(harbor=proof)["created"])
        pr = self.client.prs[0]
        for value in (proof["trial_id"], proof["job_id"], proof["task_digest"], "@3",
                      "https://hub.harborframework.com/jobs/" + proof["job_id"]):
            self.assertIn(value, pr["body"])
        self.assertFalse(self.submit(harbor=proof)["created"])
        self.assertEqual(len(self.client.writes), 2)
        other = dict(proof, source="uploaded", trial_id="77777777-1111-4333-8444-111111111111")
        self.assertFalse(self.submit(harbor=other)["created"])
        self.assertFalse(self.submit(harbor=other)["created"])
        self.assertEqual([kind for kind, _ in self.client.writes], ["push", "pr", "comment"])
        self.client.comments.append(dict(user={"login": "outsider"}, body=pr["body"].replace(
            proof["trial_id"], "99999999-1111-4333-8444-111111111111")))
        with patch.object(links, "PROJECT", UPSTREAM):
            found = links.lookup(self.client, trial_id=other["trial_id"])
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0]["pull_request"], "https://github.com/owner/hack-af/pull/7")
            self.assertEqual(found[0]["source"], "uploaded")
            self.assertEqual(found[0]["candidate_commit"], self.candidate)
            self.assertEqual(len(links.lookup(self.client, pr_number=7)), 2)
        pr["base"]["ref"] = "main"
        with self.assertRaises(publish.PublishError):
            self.submit(harbor=other)
        self.assertEqual(len(self.client.writes), 3)

    def test_local_trial_can_gain_one_matching_uploaded_link(self):
        local = dict(task=links.TASK, source="local", task_revision=None, task_digest="f"*64,
                     trial_id="11111111-2222-4333-8444-111111111111",
                     job_id="22222222-1111-4333-8444-111111111111", base_commit=self.base)
        uploaded = dict(local, source="uploaded", task_revision=3)
        self.submit(harbor=local)
        for proof in (uploaded, uploaded, local):
            self.assertFalse(self.submit(harbor=proof)["created"])
        self.assertEqual(len(self.client.comments), 1)
        for change in ({"task_digest": "a"*64}, {"task_revision":4}, {"source":"hosted"}):
            with self.assertRaises(publish.PublishError):
                self.submit(harbor=dict(uploaded, **change))
        self.assertEqual(len(self.client.comments), 1)

    def test_reject_untrusted_provenance_before_writing(self):
        proof = dict(source="uploaded", task=links.TASK, task_revision=2, task_digest="f"*64,
                     trial_id="11111111-2222-4333-8444-111111111111",
                     job_id="22222222-1111-4333-8444-111111111111", base_commit=self.base)
        for bad in (dict(source="forged"), dict(task="other/task"), dict(task_revision=True),
                    dict(job_id="link](https://other.invalid/)"), dict(trial_id="0"*36),
                    dict(base_commit="a"*40), dict(task_digest="not a digest"),
                    dict(job_url="https://other.invalid")):
            with self.subTest(bad=bad), self.assertRaises(publish.PublishError):
                self.submit(harbor=dict(proof, **bad))
        self.assertFalse(self.client.writes)

    def test_owner_pushes_only_the_verified_snapshot_once_and_reuses_pr(self):
        (self.repo / "submission/predict.py").write_bytes(b"# unsaved change\n")
        result = self.submit(notes="secret untrusted prose")
        self.assertTrue(result["created"])
        self.assertEqual(result["url"], "https://github.com/owner/hack-af/pull/7")
        self.assertEqual(result["candidate"], self.candidate)
        head = result["experiment_commit"]
        self.assertNotEqual(head, self.candidate)
        self.assertEqual(self.client.prs[0]["head"]["sha"], head)
        self.assertEqual(publish._git(self.remote, "show", "-s", "--format=%P", head).decode().strip(),
                         self.base)
        plan = rounds.review(self.remote, self.base, head, require_promotion=True)
        self.assertEqual((plan["kind"], plan["number"], plan["experiment"]),
                         ("experiment", "000001", result["experiment"]))
        self.assertEqual(rounds.official(self.remote, head), rounds.official(self.repo, self.base))
        package = rounds.package(self.remote, head, result["experiment"], "000001")
        expected = rounds.official(self.repo, self.candidate)
        del expected["tests/test_predictor_example.py"]  # inherited from dev
        self.assertEqual(package, expected)
        self.assertIn("tests/test_predictor_new.py", package)
        self.assertNotIn("tests/test_engineering.py", package)
        self.assertIn("records/experiments/" + result["experiment"], self.client.prs[0]["body"])
        with patch("tools.submit.new_identifier", side_effect=AssertionError):
            self.assertEqual(self.submit(), dict(result, created=False))
        self.assertEqual([kind for kind, _ in self.client.writes], ["push", "pr"])
        data = self.client.writes[-1][1]
        self.assertEqual(data["head"], "harbor/" + self.candidate)
        self.assertEqual(data["base"], "dev")
        self.assertEqual(result["base_branch"], "dev")
        for field in ("Agent / v1", "R001", "650 / 100 / 250", "0.125000", self.base, self.candidate):
            self.assertIn(field, data["body"])
        self.assertNotIn("secret", data["body"])
        self.assertEqual(publish._git(self.source, "branch", "--list", "proposal"), b"")

    def test_publisher_rejects_no_round_and_changed_archive_before_writing(self):
        with patch.object(rounds, "current", side_effect=ValueError("No round")), \
                self.assertRaisesRegex(publish.PublishError, "open round"):
            self.submit()
        self.assertFalse(self.client.writes)
        result = self.submit()
        # Even a convincing message cannot substitute for the exact reviewed tree.
        archive = result["experiment_commit"]
        message = publish._git(self.remote, "show", "-s", "--format=%B", archive).decode().strip()
        forged = improve_review._git(self.remote, "commit-tree", self.base + "^{tree}", "-p",
                                     self.base, "-m", message, timestamp=1700000000).decode().strip()
        publish._git(self.remote, "update-ref", "refs/heads/" + result["branch"], forged)
        with self.assertRaisesRegex(publish.PublishError, "overwrite"):
            self.submit()
        self.assertEqual([kind for kind, _ in self.client.writes], ["push", "pr"])

    @unittest.skipIf(os.name == "nt", "The proposal reader requires descriptor-relative Linux paths")
    def test_auto_pr_from_export_through_bundle_to_round_validation(self):
        """Real CLI, proposal capture, Git bundle and local receiver. Stub only scores and GitHub."""
        from tools import improve

        proposal = self.root / "export"
        out = self.root / "run"
        for name, content in {
            "submission/predict.py": "# proposal from the reviewed bundle",
            "submission/RULES.md": "Candidate description",
            "tests/test_engineering_only.py": "# Never include engineering tests",
            "base_commit.txt": self.base, "proposal.md": "local only",
            "experiments.json": '{"test":1}', "ablation.json": '{"test":2}',
        }.items():
            path = proposal / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content + "\n")
        args = improve.options().parse_args(["improve", "--branch", "dev", "--repo", str(self.source),
                                             "--out", str(out), "--proposal", str(proposal), "--auto-pr"])
        def fixture_scores(repo, base, candidate, *args):
            scores = dict(total_cases=1000, wins=1000, ties=0, losses=0)
            for side, score in [("base", .2), ("candidate", .21)]:
                scores[side] = dict(reward=score, valid_rate=1, median_runtime_sec=.1,
                                    submission_sha256=side)
            return dict(tier="full", scores=scores, review_required=False, rules=self.review["rules"],
                        sources={"base": {"commit": base}, "candidate": {"commit": candidate}})
        self.client.login = links.PROJECT.split("/")[0]
        with patch(__name__ + ".UPSTREAM", links.PROJECT), patch.object(publish, "GitHub", return_value=self.client), \
                patch.object(improve_review, "_compare", fixture_scores):
            row, = improve.run(args)["rounds"]
        self.assertEqual(row, json.loads((out / "run.json").read_bytes())["rounds"][0])
        self.assertEqual(row["publication"], "created")
        pr = row["pull_request"]
        self.assertEqual(pr["candidate"], row["candidate_commit"])
        head = self.client.prs[0]["head"]["sha"]
        self.assertEqual(head, pr["experiment_commit"])
        self.assertEqual(rounds.review(self.remote, self.base, head)["kind"], "experiment")
        prefix = rounds.experiment_path(pr["experiment"])
        self.assertEqual(publish._git(self.remote, "show", head + ":" + prefix + "/submission/predict.py"),
                         (proposal / "submission/predict.py").read_bytes())
        files = rounds.package(self.remote, head, pr["experiment"], pr["round"])
        self.assertFalse(any(p.startswith("tests/") for p in files))
        self.assertNotIn("tests/test_engineering_only.py", files)
        self.assertNotIn("proposal.md", files)
        self.assertEqual(rounds.official(self.remote, head), rounds.official(self.repo, self.base))
        self.assertNotIn(b"test_engineering_only", (out / "review/changes.patch").read_bytes())
        self.assertTrue((proposal / "tests/test_engineering_only.py").is_file())

        # Supply the trusted task metadata of a research PR at the API boundary.
        # The receiver has the archive only. Stage credit from its real Git objects.
        metadata = self.client.prs[0]
        metadata["user"]["id"] = 31
        metadata["created_at"] = "2026-12-31T12:00:00Z"
        binding = dict(task="T001", base_commit=self.base, references=[],
                       candidate_commit=row["candidate_commit"], patch_sha256=row["patch_sha256"])
        metadata["body"] += "\n\n" + research_refs.section(binding)
        proposal_id = dict(proposal="Q001", reason="Reviewed this program and its implementation.")
        with patch(__name__ + ".UPSTREAM", links.PROJECT), patch.object(pr_credit, "ROOT", self.remote), \
                patch.object(attempt_archive, "ROOT", self.source):
            preview = attempt_archive.stage_pr(self.client, pr["number"], branch="dev", proposal=proposal_id)
        self.assertFalse(preview["written"])
        self.assertEqual(preview["record"]["experiment_commit"], head)
        self.assertEqual(preview["record"]["candidate_commit"], row["candidate_commit"])
        self.assertEqual(preview["record"]["patch_sha256"], row["patch_sha256"])

    # Patch only the publisher clock. Git subprocess polling also sleeps.
    @patch("tools.improve_publish.time")
    def test_fork_then_retry_after_interruption(self, clock):
        self.client.login = "alice"
        self.client.move_after_push = True
        with self.assertRaisesRegex(publish.PublishError, "dev moved"):
            self.submit()
        self.client.dev = self.base
        self.assertEqual(self.submit()["head_repo"], "alice/hack-af")
        self.assertFalse(self.submit()["created"])
        self.assertEqual([kind for kind, _ in self.client.writes], ["fork", "push", "pr"])
        self.assertEqual(self.client.writes[-1][1]["head"], "alice:harbor/" + self.candidate)
        self.assertEqual(self.client.writes[-1][1]["base"], "dev")
        clock.sleep.assert_called_once_with(1)

    def test_invalid_review_or_wrong_bundle_before_network(self):
        self.client = Mock()
        for change in ({"eligible": False}, {"tier": "quick", "total_cases": 12},
                       {"tier": "extended", "total_cases": 100}, {"archive_only": True},
                       {"delta": 0}, {"candidate_valid_rate": .99}, {"status": "failed"},
                       {"candidate_commit": self.base}, {"patch_sha256": "0" * 64}):
            with self.subTest(change=change), self.assertRaises(publish.PublishError):
                self.submit(**change)
        self.bundle.write_bytes(b"corrupt")
        with self.assertRaises(publish.PublishError):
            self.submit()
        self.client.api.assert_not_called()

    def test_stale_dev_unrelated_fork_or_changed_visibility(self):
        self.client.dev = "a" * 40
        with self.assertRaisesRegex(publish.PublishError, "dev moved"):
            self.submit()
        self.client.dev = self.base
        self.client.login = "alice"
        for owner, visibility in (("other/hack-af", True), (UPSTREAM, False)):
            self.client.fork = {"fork": True, "private": visibility, "full_name": "alice/hack-af",
                                "parent": {"full_name": owner, "private": True}}
            with self.assertRaisesRegex(publish.PublishError, "direct fork"):
                self.submit()
        self.assertEqual(self.client.writes, [])

    def test_main_pr_must_never_be_reused_even_when_sha_matches(self):
        self.submit()
        self.client.prs[0]["base"]["ref"] = "main"
        with self.assertRaisesRegex(publish.PublishError, "mismatched"):
            self.submit()
        self.assertEqual([kind for kind, _ in self.client.writes], ["push", "pr"])

    def test_ambiguous_history_blocks_even_one_matching_open_dev_pr(self):
        self.submit()
        pr = self.client.prs[0]
        self.client.prs.append({**pr, "number": 6, "state": "closed",
                                "base": {**pr["base"], "ref": "main"}})
        with self.assertRaisesRegex(publish.PublishError, "Check it manually"):
            self.submit()
        self.assertEqual([kind for kind, _ in self.client.writes], ["push", "pr"])

    @patch("tools.improve_publish.time")
    def test_retargeted_pr_with_missing_fork_does_not_recreate_it(self, clock):
        self.client.login = "alice"
        self.submit()
        self.client.prs[0]["base"]["ref"] = "main"
        self.client.fork = None
        with self.assertRaisesRegex(publish.PublishError, "fork is missing"):
            self.submit()
        self.assertEqual([kind for kind, _ in self.client.writes], ["fork", "push", "pr"])
        clock.sleep.assert_called_once_with(1)

    def test_rechecks_for_pr_created_during_push(self):
        push = self.client.push

        def publish_concurrently(repo, head_repo, branch, candidate):
            push(repo, head_repo, branch, candidate)
            self.client.api(f"repos/{UPSTREAM}/pulls", {"base": "main", "head": branch})

        with patch.object(self.client, "push", publish_concurrently):
            with self.assertRaisesRegex(publish.PublishError, "mismatched"):
                self.submit()
        self.assertEqual([kind for kind, _ in self.client.writes], ["push", "pr"])

    def test_never_overwrite_or_reopen(self):
        result = self.submit()
        self.client.prs[0]["state"] = "closed"
        with self.assertRaisesRegex(publish.PublishError, "Closed"):
            self.submit()
        self.client.prs.clear()
        publish._git(self.remote, "update-ref", "refs/heads/" + result["branch"], self.base)
        with self.assertRaisesRegex(publish.PublishError, "overwrite"):
            self.submit()
        self.assertEqual(len(self.client.writes), 2)


class TransportTests(unittest.TestCase):
    @patch("tools.improve_publish.http.client.HTTPSConnection")
    @patch("tools.improve_publish.os.getenv", return_value="fake-token")
    def test_null_response_is_not_a_missing_fork(self, getenv, connect):
        response = connect.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b"null"
        with self.assertRaisesRegex(publish.PublishError, "HTTP 404"):
            publish.GitHub().api("repos/alice/hack-af", missing=True)
        response.status = 404
        self.assertIsNone(publish.GitHub().api("repos/alice/hack-af", missing=True))

    @patch("tools.improve_publish.http.client.HTTPSConnection")
    @patch("tools.improve_publish.os.getenv", return_value="fake-token")
    def test_api_rejects_redirects_and_hides_errors(self, getenv, connect):
        response = connect.return_value.getresponse.return_value
        response.status = 307
        response.read.return_value = b"fake-token"
        with self.assertRaisesRegex(publish.PublishError, "HTTP 307") as failed:
            publish.GitHub().api("user")
        self.assertNotIn("fake-token", str(failed.exception))
        connect.assert_called_once_with("api.github.com", timeout=30)
        response.read.assert_not_called()

    @patch("tools.improve_publish.subprocess.check_output")
    @patch("tools.improve_publish.os.getenv", return_value="fake-token")
    def test_push_keeps_credential_out_of_argv_and_drops_parent_env(self, getenv, run):
        run.side_effect = subprocess.CalledProcessError(1, "fake-token")
        with self.assertRaises(publish.PublishError) as failed:
            publish.GitHub().push(".", UPSTREAM, "harbor/test", "a" * 40)
        argv = run.call_args.args[0]
        self.assertNotIn("fake-token", str(argv) + str(failed.exception))
        self.assertNotIn("--force", str(argv))
        self.assertIn("http.followRedirects=false", argv)
        self.assertNotIn("GITHUB_TOKEN", run.call_args.kwargs["env"])
