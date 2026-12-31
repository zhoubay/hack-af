"""Real Git merges of competing experiments, with no network, Docker or live predictor."""
from __future__ import annotations

from contextlib import redirect_stdout
from datetime import date
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from test_paired import case, write_report
from tools import compare, evidence, pr_gate, revisions, round_scores, rounds, submit


class ExperimentTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.repo = self.root / "research"
        self.repo.mkdir()
        self.git("init", "-q", "--template=")
        self.git("symbolic-ref", "HEAD", "refs/heads/research")
        for key, value in (("user.name", "Researcher"), ("user.email", "fixture@example.invalid"),
                           ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
            self.git("config", key, value)
        for name in rounds.EVALUATOR:
            self.write("benchmark/kit" if name == "benchmark" else name, "fixture\n")
        self.write("submission/predict.py", "X = 1\n")
        self.write("submission/RULES.md", "Shared approach\n")
        self.write("submission/model/data.json", "[1, 2]\n")
        self.write("rules/provenance.md", "Fixture\n")
        self.write("tests/test_predictor_rule.py", "raise RuntimeError('never import on host')\n")
        self.write("tests/test_engineering.py", "# unrelated test\n")
        self.write("records/experiments/pr-2.json", "{}\n")
        self.initial = self.save("Official baseline")
        _, opening = submit.open_round(self.repo, self.initial)
        self.base = self.merge(self.initial, opening)

    def git(self, *args, repo=None):
        return subprocess.check_output(["git", "-C", str(repo or self.repo), *args]).decode().strip()

    def write(self, name, text, repo=None):
        path = (repo or self.repo) / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(text.encode())

    def save(self, message, repo=None):
        self.git("add", "-A", repo=repo)
        self.git("commit", "-qm", message, repo=repo)
        return self.git("rev-parse", "HEAD", repo=repo)

    def edit(self, base, changes):
        with TemporaryDirectory() as directory:
            work = Path(directory)
            self.git("worktree", "add", "-q", "--detach", str(work), base)
            for path, text in changes.items():
                if text is None:
                    (work / path).unlink()
                else:
                    self.write(path, text, work)
            return self.save("Edited proposal", work)

    def merge(self, base, head):
        with TemporaryDirectory() as directory:
            work = Path(directory)
            self.git("worktree", "add", "-q", "--detach", str(work), base)
            self.git("merge", "-q", "--no-ff", "-m", "Proposed merge", head, repo=work)
            return self.git("rev-parse", "HEAD", repo=work)

    def proposal(self, x=2, **kw):
        self.write("submission/predict.py", f"X = {x}\n")
        branch, head = submit.submit(self.repo, self.base, **kw)
        return branch.split("/")[1], head

    def test_preview_captures_uncommitted_files_and_preserves_the_first_local_date(self):
        self.write("submission/predict.py", "X = 9\n")
        self.git("add", "submission/predict.py")
        index = self.git("write-tree")
        self.write("unrelated.txt", "Never include me")
        self.write("tests/test_predictor_extra.py", "# a new regression\n")
        self.write("submission/extra.py", "Y = 5\n")
        with patch("tools.submit.date") as calendar, patch("tools.submit.improve_publish.GitHub") as network:
            calendar.today.return_value = date(2026, 12, 31)
            identifier, first = self.proposal(method="A short method", sources=["PR #42"])
            self.assertRegex(identifier, "^20261231-[a-f0-9]{8}$")
            calendar.today.return_value = date(2027, 1, 1)
            same, revised = self.proposal(3, update=identifier)
            network.assert_not_called()
        self.assertEqual(same, identifier)
        self.assertEqual(revisions.parents(self.repo, revised), [self.base, first])
        self.assertEqual(self.git("symbolic-ref", "HEAD"), "refs/heads/research")
        self.assertEqual(self.git("rev-parse", "HEAD"), self.initial)
        self.assertEqual(self.git("write-tree"), index)
        self.assertEqual((self.repo / "submission/predict.py").read_bytes(), b"X = 3\n")
        prefix = rounds.experiment_path(identifier)
        self.assertEqual(self.git("show", f"{first}:{prefix}/submission/predict.py"), "X = 2")
        files = rounds.package(self.repo, revised, identifier, "000001")
        self.assertIn("tests/test_predictor_extra.py", files)
        self.assertIn("submission/extra.py", files)
        self.assertIn("rules/provenance.md", files)
        self.assertNotIn("unrelated.txt", files)
        self.assertNotIn("tests/test_engineering.py", files)
        note = json.loads(self.git("show", f"{revised}:{prefix}/experiment.json"))
        self.assertEqual(note, dict(round="000001", method="A short method", sources=["PR #42"]))
        with self.assertRaisesRegex(ValueError, "Preview changed"):
            submit.publish(self.repo, self.base, first, client=Mock())

    def test_confirmation_binds_the_exact_branch_and_dev_and_lets_github_assign_the_pr(self):
        identifier, head = self.proposal()
        client = Mock()
        project = {"full_name": "zhoubay/hack-af"}
        branch = "experiment/" + identifier
        opened = []

        def api(path, data=None, *, missing=False):
            if "git/ref/heads/" in path:
                ref = path.split("git/ref/heads/")[1]
                if missing and not client.push.called:
                    return None
                return {"ref": "refs/heads/" + ref,
                        "object": {"type": "commit", "sha": self.base if ref == "dev" else head}}
            if path.endswith("/pulls/123"):
                return opened[0]
            if data is None:
                return opened
            self.assertEqual(data["base"], "dev")
            self.assertEqual(data["head"], branch)
            opened.append(dict(number=123, state="open", base=dict(repo=project, ref="dev"),
                               head=dict(repo=project, ref=branch, sha=head)))
            return opened[0]

        client.api.side_effect = api
        for _ in range(2):
            self.assertTrue(submit.publish(self.repo, self.base, head, client=client).endswith("/123"))
        opened[0]["state"] = "closed"
        with self.assertRaises(ValueError):
            submit.publish(self.repo, self.base, head, client=client)
        self.assertEqual(len(opened), 1)
        client.push.assert_called_once_with(self.repo, "zhoubay/hack-af", branch, head)

    def test_publish_to_a_direct_fork_checks_the_parent_before_pushing(self):
        identifier, head = self.proposal()
        client = Mock()
        project = {"full_name": "zhoubay/hack-af", "private": True}
        fork = {"full_name": "alice/hack-af", "fork": True, "private": True,
                "parent": {"full_name": "other/hack-af", "private": True}}
        branch = "experiment/" + identifier

        def api(path, data=None, *, missing=False):
            if path == "repos/alice/hack-af":
                return fork
            if path.endswith("/git/ref/heads/dev"):
                return {"ref": "refs/heads/dev", "object": {"type": "commit", "sha": self.base}}
            if path.endswith("/git/ref/heads/" + branch):
                if missing:
                    return None
                return {"ref": "refs/heads/" + branch, "object": {"type": "commit", "sha": head}}
            if "/pulls?" in path:
                return []
            self.assertEqual(path, "repos/zhoubay/hack-af/pulls")
            self.assertEqual(data["head"], "alice:" + branch)
            return dict(number=45, state="open", base=dict(repo=project, ref="dev"),
                        head=dict(repo=fork, ref=branch, sha=head))

        client.api.side_effect = api
        for parent in (fork["parent"], dict(project, private=False)):
            fork["parent"] = parent
            with self.assertRaisesRegex(submit.improve_publish.PublishError, "direct fork"):
                submit.publish(self.repo, self.base, head, fork="alice", client=client)
        client.push.assert_not_called()
        fork["parent"] = project
        self.assertTrue(submit.publish(self.repo, self.base, head, fork="alice", client=client).endswith("/45"))
        client.push.assert_called_once_with(self.repo, "alice/hack-af", branch, head)

    def test_same_line_in_both_orders_only_promotion_changes_the_official_tree(self):
        a, first = self.proposal(2)
        b, second = self.proposal(3)
        initial = rounds.official(self.repo, self.initial)
        for left, right in ((first, second), (second, first)):
            one = self.merge(self.base, left)
            both = self.merge(one, right)
            plan = rounds.review(self.repo, one, both)
            self.assertEqual(plan["kind"], "experiment")
            self.assertEqual(plan["frozen"]["base"], self.initial)
            self.assertEqual(rounds.official(self.repo, both), initial)
            for identifier, value in [(a, 2), (b, 3)]:
                prefix = rounds.experiment_path(identifier)
                self.assertEqual(self.git("show", f"{both}:{prefix}/submission/predict.py"), f"X = {value}")
        _, win = submit.promote(self.repo, both, b)
        promoted = self.merge(both, win)
        self.assertEqual(rounds.review(self.repo, both, promoted)["experiment"], b)
        self.assertEqual(rounds.official(self.repo, promoted), rounds.package(self.repo, both, b, "000001"))
        self.assertEqual(self.git("show", f"{promoted}:submission/predict.py"), "X = 3")
        self.assertEqual(self.git("show", f"{promoted}:tests/test_engineering.py"), "# unrelated test")
        with self.assertRaisesRegex(ValueError, "closed"):
            submit.promote(self.repo, promoted, a)
        _, opening = submit.open_round(self.repo, promoted)
        self.assertEqual(rounds.current(self.repo, opening)[1]["base"], promoted)
        with self.assertRaises(ValueError):
            submit.promote(self.repo, opening, a)

    def test_scope_and_append_only_records(self):
        identifier, head = self.proposal()
        prefix = rounds.experiment_path(identifier)
        note = dict(method="candidate", round="000001", sources=["fixture"])
        for changes in [
                {"tools/compare.py": "# modified evaluator"}, {"submission/predict.py": "X = 10\n"},
                {"records/experiments/pr-2.json": None}, {prefix + "/scores.json": "{}"},
                {prefix + "/experiment.json": json.dumps(dict(note, score=.99))},
                {prefix + "/experiment.json": json.dumps(dict(note, round="000002"))},
                {prefix + "/tests/test_predictor_rule.py": None},
                {prefix + "/submission/RULES.md": None},
                {"records/experiments/20260101-00001111/experiment.json": "{}"}]:
            with self.subTest(paths=list(changes)), self.assertRaises(ValueError):
                rounds.review(self.repo, self.base, self.edit(head, changes))
        archive = self.merge(self.base, head)
        for changes in [{prefix + "/submission/predict.py": "X = 7\n"},
                        {prefix + "/submission/new.py": "X = 7\n"},
                        {"records/rounds/000001/round.json": "{}"}, {"submission/predict.py": "X = 8\n"}]:
            with self.assertRaises(ValueError):
                rounds.review(self.repo, archive, self.edit(archive, changes))
        _, promotion = submit.promote(self.repo, archive, identifier)
        for path in ("submission/predict.py", "tests/test_predictor_rule.py", "rules/provenance.md",
                     "tests/test_engineering.py", "tools/paired.py", "records/rounds/000001/promotion.json"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                rounds.review(self.repo, archive, self.edit(promotion, {path: "Rewritten"}))

    def test_engineering_does_not_regrade_but_evaluator_change_requires_a_new_round(self):
        _, head = self.proposal()
        plan = rounds.review(self.repo, self.base, head)
        docs = self.edit(self.base, {"CONTRIBUTING.md": "updated"})
        self.assertIsNone(rounds.review(self.repo, self.base, docs))
        self.assertEqual(rounds.review(self.repo, docs, self.merge(docs, head)), plan)
        for name in ("benchmark/kit", "tools/paired.py", ".github/workflows/compare.yml"):
            moved = self.edit(self.base, {name: "new conditions"})
            self.assertIsNone(rounds.review(self.repo, self.base, moved))
            with self.assertRaisesRegex(ValueError, "scoring conditions"):
                rounds.review(self.repo, moved, self.merge(moved, head))
        _, new = submit.open_round(self.repo, self.base)
        self.assertEqual(rounds.current(self.repo, new)[0], "000002")
        self.assertEqual(rounds.official(self.repo, new), rounds.official(self.repo, self.base))
        with self.assertRaises(ValueError):
            rounds.review(self.repo, new, self.merge(new, head))

    @unittest.skipIf(os.name == "nt", "Linux evaluator uses descriptor-relative paths")
    def test_measure_once_then_reuse_after_the_other_experiment_lands(self):
        _, first = self.proposal(2)
        identifier, second = self.proposal(3)
        updated = self.merge(self.base, first)
        samples = [SimpleNamespace(id=f"dev{i:04d}", sequence="A"*70) for i in range(1000)]
        panel = ("fixture", [(item.id, 70) for item in samples])
        env = dict(GITHUB_ACTIONS="true", GITHUB_EVENT_NAME="pull_request", GITHUB_REPOSITORY="zhoubay/hack-af",
                   PR_NUMBER="77", GITHUB_RUN_ATTEMPT="1", MODE="experiment", HEAD_SHA=second)
        calls, tests = [], []
        original = subprocess.run

        def isolated(cmd, **kwargs):
            if cmd[0] != "docker":
                return original(cmd, **kwargs)
            self.assertIn("none", cmd)
            self.assertIn("--read-only", cmd)
            source = cmd[cmd.index("--mount") + 1].split("src=")[1].split(",dst=")[0]
            tests.append((Path(source) / "tests/test_predictor_rule.py").read_text())
            return SimpleNamespace(returncode=0)

        def evaluate(source, meta, cases, out, **options):
            calls.append((out.name, len(cases), (source / "predict.py").read_text()))
            rows = [case(s.id, .5 if out.name == "base" else .4) for s in cases]
            digest = compare.package.pack(source, source.parent / "checked.zip")["submission_sha256"]
            record = write_report(out, rows, digest)
            record["index_sha256"] = compare.install_dev.INDEX
            (out / "report.json").write_text(json.dumps(record))

        with patch.object(compare, "image_id", side_effect=lambda name: name), redirect_stdout(StringIO()), \
                patch.object(compare.install_dev, "install"), patch.object(evidence, "panel", return_value=panel), \
                patch.object(compare.public, "development_sample", return_value=({"version": "fixture"}, samples)), \
                patch.object(round_scores, "REVIEW", self.root), patch.object(compare.contest, "evaluate", evaluate), \
                patch("tools.compare.subprocess.run", side_effect=isolated):
            for run, base in enumerate((self.base, updated), start=98):
                merge = self.merge(base, second)
                env.update(BASE=base, GITHUB_SHA=merge, GITHUB_RUN_ID=str(run))
                args = SimpleNamespace(repo=self.repo, base=base, candidate=merge, require_head=second,
                                       limit=1000, check_only=False, pr_measurement=True,
                                       score_output=self.root / f"output-{run}", out=self.root / f"result-{run}",
                                       runner_image="sha256:" + "1"*64, scorer_image="sha256:" + "2"*64)
                with patch.dict(os.environ, env):
                    self.assertEqual(compare.run(args), 0)
                fields = dict(line.split("=", 1) for line in args.score_output.read_text().splitlines())
                result = json.loads((args.out / "comparison.json").read_text())
                self.assertTrue(result["archive_passed"])
                self.assertNotIn("promotion_passed", result)
                self.assertEqual(result["round"]["experiment"], identifier)
                self.assertEqual(result["sources"]["base"]["commit"], self.initial)
                self.assertEqual(result["candidate_parents"], [base, second])
                self.assertIn("-0.1000000", fields["score"])
                self.assertTrue(pr_gate.decide(dict(env, MEASUREMENT=fields["measurement"]))[0])
                if run == 98:
                    # The separate API/ZIP verifier is covered by test_round_scores.
                    (self.root / "verified.json").write_text(json.dumps(dict(run=run, report=result)))
                else:
                    self.assertEqual(result["reused"], 98)
        self.assertEqual(len(tests), 2)
        self.assertEqual(calls, [("base", 1000, "X = 1\n"), ("candidate", 1000, "X = 3\n")])
