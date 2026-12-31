"""Real Git merges of competing experiments, with no network, Docker or live predictor."""
from __future__ import annotations

from contextlib import redirect_stdout
from datetime import date
from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from test_paired import case, write_report
from test_round_scores import runtime
from tools import (attribution_gate, cloud_task, combination_review, compare, evidence, improve_review,
                   leaderboard_page, leaderboard_profiles,
                   lineage, open_credit, pr_credit, pr_gate, pr_inputs, promotions, revisions, round_scores,
                   rounds, rules, submit)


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

    def merge(self, base, head, message="Proposed merge"):
        with TemporaryDirectory() as directory:
            work = Path(directory)
            self.git("worktree", "add", "-q", "--detach", str(work), base)
            self.git("merge", "-q", "--no-ff", "-m", message, head, repo=work)
            return self.git("rev-parse", "HEAD", repo=work)

    def proposal(self, x=2, **kw):
        self.write("submission/predict.py", f"X = {x}\n")
        branch, head = submit.submit(self.repo, self.base, **kw)
        return branch.split("/")[1], head

    def test_portable_experiment_paths_check_every_component(self):
        prefix = rounds.experiment_path("20261231-1234abcd") + "/"
        inner = "submission/" + "a"*65 + "/" + "b"*62 + ".py"
        self.assertEqual(len(prefix + inner), 180)
        self.assertTrue(rounds.package_path(inner))
        self.assertFalse(rounds.package_path(inner.replace("/", "/c", 1)))
        for name in ("helpers.py", "auxiliary.py", "models/V1.0/x.json", "com10.py"):
            self.assertTrue(rounds.package_path("submission/" + name), name)
        for name in ("aux.py", "COM1.py", "a/NuL.data.py", "Lpt9/data.json", "data./v.json",
                     "prn.py", "code/con.json", "sub/aux/data.py"):
            self.assertFalse(rounds.package_path("submission/" + name), name)

    @unittest.skipIf(os.name == "nt", "Do not create reserved filenames on Windows")
    def test_local_and_trusted_archive_checks_reject_nonportable_paths(self):
        self.write("submission/helpers.py", "# helper\n")
        identifier, head = self.proposal()
        self.assertEqual(rounds.review(self.repo, self.base, head)["experiment"], identifier)
        for name in ("submission/aux.py", "submission/com1.py", "submission/data./v.json",
                     "submission/" + "a"*110 + "/" + "b"*110 + "/v.json"):
            self.write(name, "{}\n")
            with self.assertRaisesRegex(ValueError, "ordinary submission"):
                self.proposal()
            (self.repo / name).unlink()
            invalid = self.edit(head, {rounds.experiment_path(identifier) + "/" + name: "{}\n"})
            with self.assertRaisesRegex(ValueError, "Unexpected experiment file"):
                rounds.review(self.repo, self.base, self.merge(self.base, invalid))

    @unittest.skipIf(os.name == "nt", "Linux evaluator uses descriptor-relative paths")
    def test_round_accepts_only_unchanged_official_catalogs_without_moving_the_baseline(self):
        path = "rules/catalog.json"
        rule = dict(id="R001", name="a", when="x", basis="x", limits="x", code={"predict.py": ["X"]},
                    depends_on=[], tables=[dict(path="model/data.json", sha256=sha256(b"[1, 2]\n").hexdigest(),
                                                source="x", method="x")])
        catalog = json.dumps(dict(version=1, rules=[rule]))
        dev = self.edit(self.base, {path: catalog})
        self.git("checkout", "-q", "--detach", dev)
        self.assertTrue(rules.validate(self.repo))
        self.write("submission/predict.py", "Y = 7\n")
        _, head = submit.submit(self.repo, dev)
        # The second dev update replaces the catalog after the submission.
        newer = self.merge(dev, self.edit(dev, {path: catalog + "\n"}))
        for base in (dev, newer):
            with TemporaryDirectory() as directory:
                report = compare.prepare(self.repo, base, self.merge(base, head), Path(directory), head=head)
            self.assertEqual(report["sources"]["base"]["commit"], self.initial)
            self.assertEqual(report["sources"]["candidate"]["catalog_sha256"], sha256(catalog.encode()).hexdigest())
            self.assertEqual(report["rules"], dict(added=[], modified=[], removed=[]))
        self.write(path, catalog + "  ")
        _, edited = submit.submit(self.repo, dev)
        with TemporaryDirectory() as directory, self.assertRaisesRegex(ValueError, "missing symbol"):
            compare.prepare(self.repo, dev, self.merge(dev, edited), Path(directory), head=edited)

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
        self.assertNotIn("tests/test_predictor_rule.py", files)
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

    def test_excluding_a_test_cannot_publish_an_earlier_private_preview(self):
        test = "tests/test_predictor_local.py"
        self.write(test, "# local only\n")
        identifier, first = self.proposal()
        _, second = self.proposal(update=identifier, include_tests=False)
        _, third = self.proposal(4, update=identifier, include_tests=False)
        for tip in (second, third):
            self.assertNotIn(test, rounds.package(self.repo, tip, identifier, "000001"))
            self.assertEqual(submit.history_only(self.repo, self.base, tip, identifier), [test])
            self.assertEqual(submit.history_only(self.repo, self.base, tip, identifier, published=first), [])
        client = Mock()
        client.api.return_value = []
        with patch.object(submit.improve_publish, "_tip", side_effect=[self.base, None]), \
                self.assertRaisesRegex(ValueError, test):
            submit.publish(self.repo, self.base, third, client=client)
        client.push.assert_not_called()
        fresh, clean = self.proposal(4, include_tests=False)
        self.assertEqual(submit.history_only(self.repo, self.base, clean, fresh), [])
        self.assertEqual(revisions.parents(self.repo, clean), [self.base])

    def test_confirm_update_after_merging_official_dev_into_the_proposal(self):
        identifier, first = self.proposal()
        branch = "experiment/" + identifier
        _, other = self.proposal(3)
        dev = self.merge(self.base, other)
        sync = self.merge(first, dev)
        self.git("update-ref", "refs/heads/" + branch, sync, first)
        self.write("submission/predict.py", "X = 4\n")
        _, preview = submit.submit(self.repo, dev, update=identifier)
        project = {"full_name": "zhoubay/hack-af"}

        def pr(oid):
            return dict(number=82, state="open", head=dict(sha=oid, repo=project, ref=branch),
                        base=dict(ref="dev", repo=project))

        client = Mock()
        client.api.side_effect = [[pr(sync)], pr(preview)]
        with patch.object(submit.improve_publish, "_tip", side_effect=[dev, sync, preview, dev]):
            submit.publish(self.repo, dev, preview, client=client)
        client.push.assert_called_once_with(self.repo, project["full_name"], branch, preview)
        # A different remote sync has to be inspected and incorporated locally first.
        remote = self.merge(first, dev, "Another merge")
        client = Mock()
        client.api.return_value = [pr(remote)]
        with patch.object(submit.improve_publish, "_tip", side_effect=[dev, remote]), \
                self.assertRaisesRegex(ValueError, "Branch changed"):
            submit.publish(self.repo, dev, preview, client=client)
        client.push.assert_not_called()

    def test_confirm_rejects_unrelated_or_edited_sync_history_before_network(self):
        identifier, first = self.proposal()
        _, other = self.proposal(3)
        dev = self.merge(self.base, other)
        sync = self.merge(first, dev)
        path = rounds.experiment_path(identifier) + "/submission/predict.py"
        edited = self.edit(sync, {path: "X = 7\n"})
        changed_sync = self.git("commit-tree", edited + "^{tree}", "-p", first, "-p", dev, "-m", "Edited")
        unrelated = self.edit(self.base, {"notes": "private\n"})
        hidden = self.git("commit-tree", sync + "^{tree}", "-p", first, "-p", unrelated, "-m", "Other")
        client = Mock()
        for prior in (changed_sync, hidden):
            self.git("update-ref", "refs/heads/experiment/" + identifier, prior)
            _, preview = submit.submit(self.repo, dev, update=identifier)
            with self.subTest(prior=prior), self.assertRaisesRegex(ValueError, "preserve|Unexpected dev history"):
                submit.publish(self.repo, dev, preview, client=client)
        self.assertFalse(client.mock_calls)

    def test_migrate_only_the_reviewed_git_program_tests_and_sources(self):
        test = "tests/test_predictor_shared.py"
        extras = {"tests/test_stats.py": "# maintenance", "tools/stats.py": "# verify separately"}
        changes = {"submission/predict.py": "X = 42\n", "submission/model/stats.json": "[3]",
                   "rules/catalog.json": "{}", test: "# regression", **extras}
        original = self.edit(self.initial, changes)
        self.write("submission/predict.py", "X = 999\n")
        self.write("tests/test_predictor_local.py", "# local only")
        options = dict(from_pr="78", from_commit=original)
        for bad in (dict(from_commit=original[:8]), dict(from_pr=None), dict(include_tests=False),
                    dict(separate=["tools/stats.py"]), dict(separate=[*extras, test])):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                submit.submit(self.repo, self.base, **(options | bad))
        with self.assertRaisesRegex(ValueError, "tests/test_stats.py, tools/stats.py"):
            submit.submit(self.repo, self.base, **options)
        branch, tip = submit.submit(self.repo, self.base, separate=list(extras), sources=["Article"], **options)
        identifier = branch.split("/")[1]
        self.assertEqual(revisions.parents(self.repo, tip), [self.base])
        files = rounds.package(self.repo, tip, identifier, "000001")
        expected = {p: item for p, item in rounds.official(self.repo, original).items()
                    if not p.startswith("tests/") or p == test}
        self.assertEqual(files, expected)
        note = json.loads(self.git("show", f"{tip}:{rounds.experiment_path(identifier)}/experiment.json"))
        self.assertIn("https://github.com/zhoubay/hack-af/pull/78", note["sources"])
        self.assertIn("Source commit " + original, note["sources"])
        self.assertIn("Article", note["sources"])
        for path in extras:
            self.assertIn("Separate review: " + path, note["sources"])
        for base in (self.initial, self.base):
            merge = self.merge(base, original)
            for measurement in (False, True):
                with self.assertRaisesRegex(ValueError, "submit --from-pr"):
                    compare.prepare(self.repo, base, merge, self.root, original, measurement)

    def test_credit_reconstructs_candidate_and_patch_after_branch_sync(self):
        identifier = "20261231-1234abcd"
        work = self.root / "proposal.git"
        files = {"submission/predict.py": b"X = 42\n", "submission/RULES.md": b"Method\n",
                 "tests/test_predictor_new.py": b"# author's test\n"}
        candidate, _ = improve_review._candidate(self.repo, self.base, files, work)
        digest = pr_credit.sha256(improve_review.patch_bytes(work, self.base, candidate)).hexdigest()
        row = dict(pr=71, base_commit=self.base, candidate_commit=candidate, patch_sha256=digest)
        number, frozen = rounds.current(work, self.base)
        archive = submit.from_review(work, row, identifier, number, frozen)
        self.git("fetch", "-q", str(work), archive)
        updated = self.merge(archive, self.edit(self.base, {"README.md": "updated"}))
        for head in (archive, updated):
            pr_credit._verify_archive(self.repo, archive, head, identifier, number, row)
        for key, value in (("candidate_commit", "a"*40), ("patch_sha256", "c"*64)):
            with self.assertRaisesRegex(ValueError, "reproduce"):
                pr_credit._verify_archive(self.repo, archive, updated, identifier, number, dict(row, **{key: value}))
        for file in files:
            changed = self.edit(updated, {rounds.experiment_path(identifier) + "/" + file: "# other\n"})
            with self.assertRaisesRegex(ValueError, "changed"):
                pr_credit._verify_archive(self.repo, archive, changed, identifier, number, row)
        with self.assertRaisesRegex(ValueError, "ancestry"):
            pr_credit._verify_archive(self.repo, archive, self.base, identifier, number, row)

    def test_round_bundle_filters_only_engineering_tests_before_hashing(self):
        engineering = "tests/test_local_tool.py"
        predictor = "tests/test_predictor_extra.py"
        files = {"submission/predict.py": b"X = 4\n", "submission/RULES.md": b"Method\n",
                 predictor: b"# author test\n", engineering: b"# stay local\n"}
        number, frozen = rounds.current(self.repo, self.base)
        identifier = "20261231-87654321"
        for local in (False, True):
            work = self.root / f"proposal-{local}.git"
            candidate, _ = improve_review._candidate(self.repo, self.base, files, work, include_engineering=local)
            patch_data = improve_review.patch_bytes(work, self.base, candidate)
            self.assertEqual(engineering.encode() in patch_data, local)
            self.assertIn(predictor.encode(), patch_data)
            row = dict(pr=72, base_commit=self.base, candidate_commit=candidate,
                       patch_sha256=sha256(patch_data).hexdigest())
            if local:
                with self.assertRaisesRegex(ValueError, "engineering tests"):
                    submit.from_review(work, row, identifier, number, frozen)
            else:
                archive = submit.from_review(work, row, identifier, number, frozen)
                pr_credit._verify_archive(work, archive, archive, identifier, number, row)

    @unittest.skipIf(os.name == "nt", "The proposal reader requires descriptor-relative Linux paths")
    def test_local_replay_retains_engineering_tests_on_an_open_round(self):
        from tools import replay

        test = "tests/test_local_tool.py"
        files = {"submission/predict.py": b"X = 4\n", "submission/RULES.md": b"Method\n",
                 test: b"# local replay only\n"}
        work = self.root / "local.git"
        candidate, _ = improve_review._candidate(self.repo, self.base, files, work, include_engineering=True)
        change = improve_review.patch_bytes(work, self.base, candidate)
        row = dict(base_commit=self.base, attempt_id="A" + "1"*20, evidence=dict(candidate_commit=candidate))
        with patch.object(replay, "ROOT", self.repo), TemporaryDirectory() as folder:
            _, proposal = replay.reconstruct(row, change, Path(folder))
            self.assertEqual((proposal / test).read_bytes(), files[test])

    def test_preview_rejects_whitespace_and_counts_directories_and_catalog_bytes(self):
        for name in ("submission/predict.py", "submission/RULES.md", "tests/test_predictor_local.py"):
            self.write(name, " \t\n")
            with self.assertRaisesRegex(ValueError, "empty"):
                submit.submit(self.repo, self.base)
            self.write(name, "# restored\n")
        self.write("rules/catalog.json", " " * ((256 << 10) + 1))
        with self.assertRaisesRegex(ValueError, "Catalog exceeds"):
            submit.submit(self.repo, self.base)
        (self.repo / "rules/catalog.json").unlink()
        for n in range(127):
            self.write(f"submission/sub{n}/extra.py", "pass\n")
        with self.assertRaisesRegex(ValueError, "directories"):
            submit.submit(self.repo, self.base)
        (self.repo / "submission/sub126/extra.py").unlink()
        self.proposal()  # 256 entries, including directories.
        self.write("submission/" + "sub/" * 8 + "deep.py", "pass\n")
        with self.assertRaisesRegex(ValueError, "ordinary submission"):
            submit.submit(self.repo, self.base)

    @unittest.skipIf(os.name == "nt", "Linux evaluator uses descriptor-relative paths")
    def test_local_review_uses_the_same_nested_program_as_ci_and_never_promotes_it(self):
        identifier, head = self.proposal()
        merge = self.merge(self.base, head)
        plans = []
        for i, (candidate, required) in enumerate(((merge, head), (merge, None),
                                                  ("experiment/" + identifier, None))):
            folder = self.root / f"check-{i}"
            folder.mkdir()
            plan = compare.prepare(self.repo, self.base, candidate, folder, required)
            self.assertEqual(plan["sources"]["base"]["commit"], self.initial)
            self.assertEqual((folder / "candidate/submission/predict.py").read_text(), "X = 2\n")
            self.assertIn(identifier, compare.summary(plan))
            plans.append(plan["sources"]["candidate"]["submission_sha256"])
        self.assertEqual(len(set(plans)), 1)
        _, other = self.proposal(3)
        with self.assertRaisesRegex(ValueError, "one new experiment"):
            compare.prepare(self.repo, self.base, self.merge(merge, other), self.root)
        args = SimpleNamespace(repo=self.repo, base=self.base, candidate=merge, require_head=head,
                               check_only=False, promotion=True, limit=1000, out=self.root / "never")
        with patch.object(compare, "image_id") as docker, self.assertRaisesRegex(ValueError, "cannot be promoted"):
            compare.run(args)
        docker.assert_not_called()

    @unittest.skipIf(os.name == "nt", "Linux evaluator uses descriptor-relative paths")
    def test_local_review_uses_branch_changes_but_preserves_requested_baseline_and_pr_gate(self):
        direct = self.edit(self.base, {"submission/predict.py": "X = 7\n"})
        identifier, proposal = self.proposal(2)
        _, other = self.proposal(3)
        dev = self.merge(self.base, other)
        for tip, expected, baseline in ((direct, 7, dev), (proposal, 2, self.initial)):
            folder = self.root / tip
            folder.mkdir()
            result = compare.prepare(self.repo, dev, tip, folder)
            self.assertEqual(result["sources"]["base"]["commit"], baseline)
            self.assertEqual((folder / "candidate/submission/predict.py").read_text(), f"X = {expected}\n")
            if tip == proposal:
                self.assertEqual(result["round"]["experiment"], identifier)
            else:
                self.assertNotIn("round", result)
        merged = self.merge(dev, direct)
        with self.assertRaisesRegex(ValueError, "Direct predictor PRs"):
            compare.prepare(self.repo, dev, merged, self.root, head=direct)
        mixed = self.edit(proposal, {"submission/predict.py": "X = 9\n"})
        with self.assertRaisesRegex(ValueError, "only add one experiment"):
            compare.prepare(self.repo, dev, mixed, self.root)
        edited = self.edit(proposal, {rounds.experiment_path(identifier) + "/submission/predict.py": "X = 9\n"})
        collision = self.git("commit-tree", edited + "^{tree}", "-p", self.base, "-m", "Independent proposal")
        with self.assertRaisesRegex(ValueError, "different archive"):
            compare.prepare(self.repo, self.merge(dev, proposal), collision, self.root)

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
        self.assertEqual(self.git("rev-parse", f"{promoted}:submission"),
                         self.git("rev-parse", f"{both}:{rounds.experiment_path(b)}/submission"))
        self.assertEqual(rounds.trees(self.repo, promoted, "tests", "rules"),
                         rounds.trees(self.repo, both, "tests", "rules"))
        self.assertEqual(self.git("show", f"{promoted}:submission/predict.py"), "X = 3")
        self.assertEqual(self.git("show", f"{promoted}:tests/test_engineering.py"), "# unrelated test")
        with self.assertRaisesRegex(ValueError, "closed"):
            submit.promote(self.repo, promoted, a)
        _, opening = submit.open_round(self.repo, promoted)
        self.assertEqual(rounds.current(self.repo, opening)[1]["base"], promoted)
        with self.assertRaises(ValueError):
            submit.promote(self.repo, opening, a)

    def test_optional_tests_belong_to_the_experiment_even_when_names_collide(self):
        name = "tests/test_predictor_rule.py"
        # Shared tests can change after the author branched off. Do not collect the old copy.
        self.base = self.edit(self.base, {name: "# updated shared test\n"})
        identifier, head = self.proposal()
        self.assertFalse(any(p.startswith("tests/") for p in rounds.package(self.repo, head, identifier, "000001")))
        self.write(name, "# Alice\n")
        a, first = self.proposal()
        self.write(name, "# Bob\n")
        b, second = self.proposal(3)
        both = self.merge(self.merge(self.base, first), second)
        for experiment, expected in ((a, "# Alice"), (b, "# Bob")):
            path = rounds.experiment_path(experiment)
            self.assertEqual(self.git("show", f"{both}:{path}/{name}"), expected)
        self.assertEqual(self.git("show", f"{both}:{name}"), "# updated shared test")
        self.write("tests/test_predictor_local.py", "# only on my machine\n")
        identifier, head = self.proposal(4, include_tests=False)
        files = rounds.package(self.repo, head, identifier, "000001")
        self.assertFalse(any(p.startswith("tests/") for p in files))
        self.assertEqual((self.repo / name).read_text(), "# Bob\n")

    def test_promotion_retains_original_experiment_authors_and_both_pr_numbers(self):
        identifier, head = self.proposal()
        head = self.git("commit-tree", head + "^{tree}", "-p", self.base,
                        "-m", "Experiment for issue (#74)\n\nPR: #75")
        self.git("config", "user.name", "Maintainer")
        archived = self.merge(self.base, head, "Merge pull request #81 from researcher\n\nPR: #76")
        later = self.edit(archived, {"README.md": "updated"})
        _, promotion = submit.promote(self.repo, later, identifier)
        merged = self.merge(later, promotion, "Merge pull request #83 from maintainer\n\nPR: #81, #74")
        metadata = lineage.metadata(self.repo, merged)
        self.assertEqual(metadata["prs"], [83])
        self.assertEqual(metadata["experiment_prs"], [81])
        self.assertEqual(metadata["experiment_merge"], archived)
        self.assertNotIn("/pull/74", leaderboard_page._pulls(metadata))
        self.assertIn("/pull/81", leaderboard_page._pulls(metadata))
        self.assertIn("/pull/83", leaderboard_page._pulls(metadata))
        # The experiment number is for attribution only, never for a promotion receipt.
        wrong = dict(format=1, pr=81, run=1, attempt=1, base={})
        with self.assertRaisesRegex(ValueError, "matching PR"):
            promotions.summarize(wrong, dict(metadata, submission_sha256="b"*64),
                                 dict(commit=later, submission_sha256="a"*64), {}, {})
        self.assertIn("Researcher", metadata["contributors"])
        self.assertIn("Maintainer", metadata["contributors"])
        trace = {}
        with patch.object(leaderboard_profiles, "ROOT", self.repo):
            self.assertEqual(leaderboard_profiles._sources(merged, trace), [head])
            self.assertEqual(trace, {merged: archived})
            self.assertEqual(leaderboard_profiles._sources(later), [later])
        marker = "records/rounds/000001/promotion.json"
        forged = self.edit(later, {marker: self.git("show", f"{merged}:{marker}"), "submission/predict.py": "X=3"})
        with self.assertRaisesRegex(ValueError, "archived program"):
            lineage.metadata(self.repo, forged)

    def test_only_a_recognizable_integration_subject_can_label_an_archive(self):
        identifier, head = self.proposal()
        for title, expected in (("Archive for (#74) (#81)", [81]), ("Study PR #74", [])):
            archive = self.git("commit-tree", head + "^{tree}", "-p", self.base, "-m", title + "\n\nPR: #75")
            _, promotion = submit.promote(self.repo, archive, identifier)
            merged = self.merge(archive, promotion, "Custom merge message\n\nPR: #81, #74")
            meta = lineage.metadata(self.repo, merged)
            self.assertEqual(meta["experiment_prs"], expected)
            self.assertEqual(meta["prs"], [])
            self.assertEqual(meta["experiment_merge"], archive)

    def test_empty_git_subtrees_cannot_disappear_between_review_promotion_and_history(self):
        # Git can merge an empty tree that a checkout and a file-only diff omit.
        def insert(tree, parts):
            if not parts:
                return improve_review._git(self.repo, "mktree").strip()
            rows = improve_review._git(self.repo, "ls-tree", "-z", tree).split(b"\0")[:-1]
            children = {p: meta for meta, p in (row.split(b"\t", 1) for row in rows)}
            name = parts[0].encode()
            subtree = children.get(name, b"").split(b" ")[-1]
            children[name] = b"040000 tree " + insert(subtree, parts[1:])
            data = b"".join(meta + b"\t" + p + b"\0" for p, meta in children.items())
            return improve_review._git(self.repo, "mktree", "-z", data=data).strip()

        def merge_with_empty(base, head, path):
            tree = insert(head, path.split("/")).decode()
            tip = self.git("commit-tree", tree, "-p", base, "-m", "Proposal")
            return self.git("commit-tree", tree, "-p", base, "-p", tip, "-m", "Merge pull request #71")

        identifier, head = self.proposal()
        path = rounds.experiment_path(identifier) + "/submission/empty"
        bad = merge_with_empty(self.base, head, path)
        with self.assertRaisesRegex(ValueError, "Empty Git"):
            rounds.review(self.repo, self.base, bad)
        with self.assertRaisesRegex(ValueError, "Empty Git"):
            submit.promote(self.repo, bad, identifier)
        dev = self.merge(self.base, head)
        _, promote = submit.promote(self.repo, dev, identifier)
        for extra in ("submission/empty", "records/rounds/000001/empty", "unrelated"):
            merge = merge_with_empty(dev, promote, extra)
            with self.assertRaisesRegex(ValueError, "Empty Git"):
                rounds.review(self.repo, dev, merge)
            self.assertIsNone(attribution_gate.integration_patch(self.repo, dev, merge))

    def test_quick_patch_ignores_only_the_verified_promotion_marker_even_in_a_shallow_gate(self):
        identifier, head = self.proposal()
        dev = self.merge(self.base, head)
        _, promote = submit.promote(self.repo, dev, identifier)
        merge = self.merge(dev, promote)
        direct = self.edit(self.base, {"submission/predict.py": "X = 2\n"})
        digest = sha256(improve_review.patch_bytes(self.repo, self.base, direct)).hexdigest()
        self.assertEqual(attribution_gate.integration_patch(self.repo, dev, merge), digest)
        with self.assertRaisesRegex(ValueError, "Only submission"):
            cloud_task.validate(self.repo, dev, merge)
        self.git("update-ref", "refs/pull/12/merge", merge)
        remote = attribution_gate.experiment_archive._remote
        work = self.root / "inspection.git"
        work.mkdir()
        pr = dict(number=12, base=dict(sha=dev), head=dict(sha=promote), merge_commit_sha=merge)

        def local(work, origin, action, *args):
            self.assertIsNone(origin)
            return remote(work, self.repo, action, *args)

        with patch.object(attribution_gate.experiment_archive, "_remote", side_effect=local) as fetch:
            self.assertEqual(attribution_gate._inspect(work, pr, []), {})
            self.assertEqual(fetch.call_args.args[-2:], ("--depth=1", self.initial))
            self.assertEqual(pr["attribution_patch"], digest)
            self.assertFalse((work / "submission").exists())
        for changes in ({"records/rounds/000001/promotion.json": "{}\n"},
                        {"submission/predict.py": "X = 3\n"}, {"README.md": "extra\n"},
                        {"tests/test_extra.py": "# test"}, {"rules/catalog.json": "{}"}):
            wrong = self.merge(dev, self.edit(promote, changes))
            self.assertIsNone(attribution_gate.integration_patch(self.repo, dev, wrong))
        extra = self.edit(direct, {"tests/test_extra.py": "# also reviewed in Quick"})
        full = sha256(improve_review.patch_bytes(self.repo, self.base, extra)).hexdigest()
        self.assertNotEqual(full, digest)
        self.assertEqual(attribution_gate.integration_patch(self.repo, self.base, extra), full)

    @unittest.skipIf(os.name == "nt", "Linux evaluator uses descriptor-relative paths")
    def test_pr_reference_stages_the_archived_submission_and_rechecks_the_digest(self):
        identifier, head = self.proposal(42)
        self.git("update-ref", "refs/heads/pr-81", head)
        pin = dict(number=81, repository=pr_inputs.PROJECT, base_commit=self.base, head_commit=head)
        record = pr_inputs._verify(self.repo, self.base, pin)
        self.assertEqual(record["merge_base"], self.base)
        root = self.root / "refs"
        pr_inputs.stage(self.repo, [record], root, self.root)
        self.assertEqual((root / "pr/81/submission/predict.py").read_text(), "X = 42\n")
        self.assertEqual([p.name for p in (root / "pr/81").iterdir()], ["submission"])
        self.assertEqual(rounds.reference(self.repo, self.base, head),
                         head + ":" + rounds.experiment_path(identifier))
        with TemporaryDirectory() as temp, self.assertRaisesRegex(ValueError, "pinned digest"):
            pr_inputs.stage(self.repo, [dict(record, submission_sha256="f"*64)], self.root / "bad", Path(temp))

    def test_combination_review_sees_conflicts_inside_two_archives(self):
        _, a = self.proposal(2)
        _, b = self.proposal(3)
        after_a = self.merge(self.base, a)
        for base, left in ((self.base, a), (after_a, a), (after_a, after_a)):
            with self.subTest(base=base, left=left):
                report = combination_review.review(self.repo, base, left, b)
                self.assertEqual(report["text_conflicts"]["A_then_B"], ["submission/predict.py"])
                self.assertEqual(report["text_conflicts"]["B_then_A"], ["submission/predict.py"])
        with self.assertRaisesRegex(ValueError, "one new experiment"):
            combination_review.review(self.repo, self.base, self.merge(after_a, b), b)

    def test_synced_source_keeps_its_program_before_and_after_integration(self):
        identifier, a = self.proposal(2)
        _, b = self.proposal(3)
        after_b = self.merge(self.base, b)
        sync = self.merge(a, after_b)
        docs = self.edit(after_b, {"README.md": "updated\n"})
        again = self.merge(sync, docs)
        integrated = self.merge(docs, again)
        for dev, head, origin in ((after_b, sync, after_b), (integrated, sync, after_b),
                                  (integrated, again, docs), (integrated, integrated, docs)):
            with self.subTest(dev=dev, head=head):
                report = combination_review.review(self.repo, dev, head, b)
                self.assertEqual(report["diff_bases"]["A"], origin)
                for order in ("A_then_B", "B_then_A"):
                    self.assertEqual(report["text_conflicts"][order], ["submission/predict.py"])
                if dev != head:
                    self.assertEqual(rounds.local_experiment(self.repo, dev, head)["experiment"], identifier)
        with self.assertRaisesRegex(ValueError, "diff base changes"):
            combination_review.review(self.repo, integrated, sync, b, left_base=a)
        with self.assertRaisesRegex(ValueError, "original diff base"):
            rounds.reference(self.repo, sync, sync)

    def test_concurrent_sync_cannot_swap_archives_or_block_a_direct_edit(self):
        _, a = self.proposal(2)
        _, b = self.proposal(3)
        dev = self.merge(self.base, b)
        sync = self.merge(a, dev)
        integrated = self.merge(dev, a)
        self.assertCountEqual(self.git("merge-base", "--all", integrated, sync).split(), [a, dev])
        with self.assertRaisesRegex(ValueError, "diff base changes"):
            combination_review.review(self.repo, integrated, sync, b, left_base=a)
        report = combination_review.review(self.repo, integrated, sync, b, left_base=dev)
        self.assertEqual(report["text_conflicts"]["A_then_B"], ["submission/predict.py"])
        direct = self.edit(sync, {"submission/predict.py": "X = 8\n"})
        _, other = self.proposal(4)
        for tip in (integrated, self.merge(integrated, other)):
            self.assertIsNone(rounds.local_experiment(self.repo, tip, direct))
            report = combination_review.review(self.repo, tip, direct, b, left_base=sync)
            self.assertEqual(report["text_conflicts"]["A_then_B"], ["submission/predict.py"])
            combined = combination_review.review(self.repo, tip, a, b, combined=direct)
            self.assertEqual(combined["commits"]["C"], direct)
        with self.assertRaisesRegex(ValueError, "diff base changes"):
            combination_review.review(self.repo, integrated, direct, b, left_base=a)
        for source in (a, b):
            paths = rounds.changed(self.repo, self.base, source)
            path = next(p for p in paths if p.endswith("/predict.py"))
            for edits in ({path: "X = 9\n"}, dict.fromkeys(paths)):
                mixed = self.edit(direct, edits)
                with self.assertRaisesRegex(ValueError, "preserve the shared experiment"):
                    rounds.local_experiment(self.repo, integrated, mixed)
        docs = self.edit(self.base, {"README.md": "independent changes\n"})
        research = self.edit(self.merge(docs, dev), {"submission/predict.py": "X = 8\n"})
        current = self.merge(dev, self.merge(dev, docs))
        self.assertCountEqual(self.git("merge-base", "--all", current, research).split(), [docs, dev])
        self.assertIsNone(rounds.local_experiment(self.repo, current, research))

    def test_preview_and_actual_merge_share_the_proposal_as_their_only_common_base(self):
        identifier, a = self.proposal(2)
        _, refresh = self.proposal(2, update=identifier)
        _, b = self.proposal(3)
        preview = self.merge(self.base, a, "Test merge")
        integrated = self.merge(self.base, a, "Actual merge")
        for head in (preview, refresh):
            with self.subTest(head=head):
                self.assertEqual(self.git("merge-base", "--all", integrated, head), a)
                report = combination_review.review(self.repo, integrated, head, b)
                self.assertEqual(report["diff_bases"]["A"], self.base)
                self.assertEqual(report["text_conflicts"]["A_then_B"], ["submission/predict.py"])
                self.assertEqual(rounds.local_experiment(self.repo, integrated, head)["experiment"], identifier)
        direct = self.edit(a, {"submission/predict.py": "X = 8\n"})
        self.assertIsNone(rounds.local_experiment(self.repo, integrated, direct))

    def test_historical_study_notes_do_not_turn_into_round_experiments(self):
        path = "records/experiments/pr-2.json"
        legacy = self.edit(self.initial, {"tools/rounds.py": None, path: None})
        study = self.edit(legacy, {path: "{}\n", "README.md": "Pre-round studies\n"})
        recorded = self.merge(legacy, study)
        later = self.edit(recorded, {"tools/rounds.py": "installed\n"})
        self.assertIsNone(rounds.local_experiment(self.repo, later, recorded))
        with self.assertRaisesRegex(ValueError, "only add one experiment"):
            rounds.review(self.repo, legacy, recorded)
        with self.assertRaisesRegex(ValueError, "only add one experiment"):
            rounds.local_experiment(self.repo, legacy, study)

    @unittest.skipIf(os.name == "nt", "Linux evaluator uses descriptor-relative paths")
    def test_round_comparison_reports_reopen_against_the_requested_dev(self):
        _, a = self.proposal(2)
        _, b = self.proposal(3)
        dev = self.merge(self.base, b)
        sync = self.merge(a, dev)
        integrated = self.merge(dev, sync)
        catalog = self.edit(dev, {"rules/catalog.json": "{}\n"})
        merge = self.merge(catalog, sync)
        version, panel = evidence.panel(12)
        settings = dict(split="development", seed=42, timeout_sec=120, evaluator_version="0.1.0",
                        dataset_version=version, index_sha256=compare.install_dev.INDEX,
                        scorer_image="sha256:" + "4" * 64, runner_image="sha256:" + "5" * 64)
        cases = [dict(id=k, length=n, base_score=.25, candidate_score=.5,
                      base_status="ok", candidate_status="ok") for k, n in panel]
        path = self.root / "comparison.json"
        for tip, left, candidate, head in ((dev, a, a, None), (dev, sync, sync, None),
                                           (integrated, sync, sync, None), (dev, sync, integrated, None),
                                           (catalog, sync, merge, sync)):
            with self.subTest(tip=tip, candidate=candidate), TemporaryDirectory() as folder:
                data = compare.prepare(self.repo, tip, candidate, Path(folder), head=head)
                scores = dict(total_cases=12, settings=settings, cases=cases)
                for side, value in (("base", .25), ("candidate", .5)):
                    scores[side] = dict(submission_sha256=data["sources"][side]["submission_sha256"],
                                        valid_rate=1, successful_cases=12, median_runtime_sec=.2, reward=value)
                data.update(mode="development", tier="quick", scores=scores)
                path.write_text(json.dumps(data))
                report = combination_review.review(self.repo, tip, left, b, comparisons=[path])
                self.assertEqual(report["evidence"]["rows"]["A"]["score"], .5)
                if head is None:
                    self.assertEqual(data["comparison_base"], tip)
                    path.write_text(json.dumps(dict(data, comparison_base=self.base)))
                    with self.assertRaisesRegex(ValueError, "different baseline"):
                        combination_review.review(self.repo, tip, left, b, comparisons=[path])
                else:
                    self.assertNotIn("comparison_base", data)
                    path.write_text(json.dumps(dict(data, comparison_base=tip, origin=dict(base=dev))))
                    with self.assertRaisesRegex(ValueError, "CI measurement"):
                        combination_review.review(self.repo, tip, left, b, comparisons=[path])
                if candidate != left:
                    path.write_text(json.dumps(data))
                    with self.assertRaisesRegex(ValueError, "Comparison must measure"):
                        combination_review.review(self.repo, tip, a, b, comparisons=[path])
                data["round"]["experiment"] = "20261231-00000000"
                path.write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, "Unverified round"):
                    combination_review.review(self.repo, tip, left, b, comparisons=[path])

    def test_open_credit_accepts_archives_as_targets_and_sources_and_binds_the_whole_tree(self):
        identifier, a = self.proposal(2)
        _, b = self.proposal(3)
        dev = self.merge(self.base, b)
        sync = self.merge(a, dev)
        integrated = self.merge(dev, sync)
        _, promotion = submit.promote(self.repo, integrated, identifier)
        final = self.merge(integrated, promotion)
        client = Mock()
        prs = {}

        def pr(n, head, merge=None):
            prs[n] = dict(number=n, base=dict(repo=dict(full_name="zhoubay/hack-af"), ref="dev"),
                          head=dict(sha=head), merged=bool(merge), merge_commit_sha=merge,
                          merged_at="2026-12-31T02:00:00Z", user=dict(type="User", login=f"user{n}", id=n))

        client.api.side_effect = lambda path: prs[int(path.split("/")[-1])]
        source = dict(pr=82, head=sync, base=dev)
        decision = dict(id=1, target=source, roles=["implementation"], reason="Reviewed program.", sources=[])

        def prepare(tip, **changes):
            return open_credit.prepare(self.repo, client, dict(decision, **changes),
                                       lineage.first_parent(self.repo, None, tip))

        pr(82, sync)
        patch_hash = sha256(improve_review.patch_bytes(self.repo, dev, sync)).hexdigest()
        self.assertEqual(prepare(dev)["target"]["patch_sha256"], patch_hash)
        pr(82, sync, integrated)
        pinned = dict(source, merge=integrated)
        self.assertEqual(prepare(integrated, target=pinned)["target"]["patch_sha256"], patch_hash)
        pr(84, promotion, final)
        row = prepare(final, target=dict(pr=84, head=promotion, base=integrated, merge=final),
                      sources=[dict(source=source, kind="uses", reason="Adopted the archived program.")])
        self.assertEqual(row["sources"][0]["source"]["contributor"], "user82")
        with self.assertRaisesRegex(ValueError, "Quick adoption"):
            open_credit._identity(self.repo, client, pinned, lineage.first_parent(self.repo, None, final),
                                  submitted="2026-12-31T01:00:00Z")
        # Even if the program matches, a changed method, rule or test cannot inherit this credit.
        path = rounds.experiment_path(identifier) + "/tests/test_predictor_extra.py"
        edited = self.edit(integrated, {path: "# different\n"})
        altered = self.git("commit-tree", edited + "^{tree}", "-p", dev, "-p", sync, "-m", "Edited")
        pr(82, sync, altered)
        with self.assertRaisesRegex(ValueError, "exact experiment"):
            prepare(altered)
        self.write("tests/test_predictor_repeat.py", "# test only\n")
        _, repeat = self.proposal(1)
        for base, head, error in ((self.base, repeat, "predictor change"),
                                  (dev, self.edit(dev, {"README.md": "docs"}), "predictor change"),
                                  (dev, self.edit(sync, {"README.md": "mixed"}), "only add one experiment"),
                                  (self.base, self.merge(a, b), "one new experiment")):
            pr(82, head)
            with self.subTest(head=head), self.assertRaisesRegex(ValueError, error):
                prepare(base, target=dict(source, head=head, base=base))

    def test_promotion_keeps_later_shared_tests_and_provenance_and_rejects_rollbacks(self):
        self.write("submission/RULES.md", "New program explanation\n")
        (self.repo / "submission/model/data.json").unlink()
        self.write("rules/provenance.md", "Experiment sources\n")
        self.write("tests/test_predictor_rule.py", "# author's own version\n")
        self.write("tests/test_predictor_extra.py", "# author's new test\n")
        identifier, head = self.proposal(sources=["An earlier experiment"])
        archive = self.merge(self.base, head)
        # The maintainer updates shared files while the experiment awaits selection.
        additions = {"tests/test_predictor_after.py": "# shared regression\n",
                     "tests/test_predictor_rule.py": "# updated shared regression\n",
                     "rules/provenance.md": "Credit for another contributor\n",
                     "rules/README.md": "Reviewed documentation\n"}
        latest = self.edit(archive, additions)
        self.assertIsNone(rounds.review(self.repo, archive, latest))
        _, tip = submit.promote(self.repo, latest, identifier)
        merged = self.merge(latest, tip)
        self.assertEqual(rounds.review(self.repo, latest, merged, require_promotion=True)["kind"], "promotion")
        self.assertEqual(set(self.git("diff", "--name-only", latest, merged).splitlines()),
                         {"submission/predict.py", "submission/RULES.md", "submission/model/data.json",
                          "records/rounds/000001/promotion.json"})
        prefix = rounds.experiment_path(identifier)
        self.assertEqual(rounds.trees(self.repo, merged, "tests", "rules", prefix),
                         rounds.trees(self.repo, latest, "tests", "rules", prefix))
        self.assertEqual(self.git("show", f"{merged}:{prefix}/tests/test_predictor_extra.py"), "# author's new test")
        self.assertEqual(self.git("show", f"{merged}:{prefix}/rules/provenance.md"), "Experiment sources")
        self.assertEqual(self.git("show", f"{merged}:submission/RULES.md"), "New program explanation")
        for changes in ({"tests/test_predictor_after.py": None},
                        {"tests/test_predictor_extra.py": "# author's new test\n"},
                        {"rules/provenance.md": "Experiment sources\n"},
                        {"rules/README.md": None}, {"rules/catalog.json": "{}"}):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, "Review tests"):
                rounds.review(self.repo, latest, self.edit(merged, changes), require_promotion=True)
        # A later maintenance PR can adopt a reviewed test without editing history.
        adoption = self.edit(merged, {"tests/test_predictor_extra.py": "# reviewed test\n"})
        self.assertIsNone(rounds.review(self.repo, merged, adoption))

    def test_scope_and_append_only_records(self):
        identifier, head = self.proposal()
        prefix = rounds.experiment_path(identifier)
        note = dict(method="candidate", round="000001", sources=["fixture"])
        for changes in [
                {"tools/compare.py": "# modified evaluator"}, {"submission/predict.py": "X = 10\n"},
                {"records/experiments/pr-2.json": None}, {prefix + "/scores.json": "{}"},
                {prefix + "/experiment.json": json.dumps(dict(note, score=.99))},
                {prefix + "/experiment.json": json.dumps(dict(note, round="000002"))},
                {prefix + "/tests/test_predictor_rule.py": ""},
                {prefix + "/tests/test_engineering.py": "# not a predictor test"},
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

    def test_reviewed_studies_can_land_with_pins_and_do_not_change_archives(self):
        path = "records/studies/pr-81.json"
        tip = self.edit(self.base, {path: "{}", "tools/research_history.py": "# new digest"})
        self.assertIsNone(rounds.review(self.repo, self.base, tip))
        self.assertEqual(rounds.current(self.repo, tip), rounds.current(self.repo, self.base))
        for changes in ({path: None}, {path: "new"}, {"records/studies/pr-2.json": "{}"},
                        {"records/experiments/pr-81.json": "{}"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                rounds.review(self.repo, tip, self.edit(tip, changes))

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

    def _recover_full(self, record, plan, associations):
        # Only the transport is synthetic. Resolve every historical parent,
        # workflow and program tree against the actual test repository.
        stream = BytesIO()
        with ZipFile(stream, "w") as archive:
            archive.writestr("comparison.json", json.dumps(record))
            archive.writestr("comparison.md", "public report")
        raw = stream.getvalue()
        origin = record["origin"]
        name = round_scores.artifact(plan, origin["pr"])
        def get(path):
            if path == f"/actions/artifacts?name={name}&per_page=10":
                run = dict(id=origin["run"], head_sha=origin["head"], repository_id=origin["repository_id"])
                return dict(artifacts=[dict(id=56, name=name, expired=False, workflow_run=run,
                                            size_in_bytes=len(raw), digest="sha256:" + sha256(raw).hexdigest())])
            if path == f"/actions/runs/{origin['run']}":
                return dict(id=origin["run"], run_attempt=1, head_sha=origin["head"], path=round_scores.WORKFLOW,
                            event="pull_request", repository=dict(id=origin["repository_id"]),
                            pull_requests=associations)
            oid = path.rsplit("/", 1)[1]
            if path.startswith("/git/commits/"):
                return dict(sha=oid, tree=dict(sha=self.git("rev-parse", oid + "^{tree}")),
                            parents=[dict(sha=p) for p in revisions.parents(self.repo, oid)])
            self.assertTrue(path.startswith("/git/trees/"))
            rows = []
            for line in self.git("ls-tree", oid).splitlines():
                mode, _, sha, key = line.split(maxsplit=3)
                rows.append(dict(mode=mode, path=key, sha=sha))
            return dict(sha=oid, tree=rows, truncated=False)
        return round_scores.lookup(self.repo, plan, origin["pr"], get=get, download=lambda _: raw)

    @unittest.skipIf(os.name == "nt", "Linux evaluator uses descriptor-relative paths")
    def test_measure_once_then_reuse_after_the_other_experiment_lands(self):
        _, first = self.proposal(2)
        identifier, second = self.proposal(3)
        updated = self.merge(self.base, first)
        self.write("tests/test_predictor_author.py", "# author's regression\n")
        _, revised = self.proposal(3, update=identifier)
        samples = [SimpleNamespace(id=f"dev{i:04d}", sequence="A"*70) for i in range(1000)]
        panel = ("fixture", [(item.id, 70) for item in samples])
        env = dict(GITHUB_ACTIONS="true", GITHUB_EVENT_NAME="pull_request", GITHUB_REPOSITORY="zhoubay/hack-af",
                   GITHUB_REPOSITORY_ID=str(round_scores.reports.REPO_ID),
                   GITHUB_REF="refs/pull/77/merge", GITHUB_BASE_REF="dev",
                   PR_NUMBER="77", GITHUB_RUN_ATTEMPT="1", MODE="experiment", HEAD_SHA=second)
        calls, tests = [], []
        original = subprocess.run

        def isolated(cmd, **kwargs):
            if cmd[0] != "docker":
                return original(cmd, **kwargs)
            self.assertIn("none", cmd)
            self.assertIn("--read-only", cmd)
            source = cmd[cmd.index("--mount") + 1].split("src=")[1].split(",dst=")[0]
            self.assertEqual([p.name for p in (Path(source) / "tests").iterdir()], ["test_predictor_author.py"])
            tests.append((Path(source) / "tests/test_predictor_author.py").read_text())
            return SimpleNamespace(returncode=1 if run == 100 else 0)

        def evaluate(source, meta, cases, out, **options):
            calls.append((out.name, len(cases), (source / "predict.py").read_text()))
            rows = [case(s.id, .5 if out.name == "base" else .4) for s in cases]
            digest = compare.package.pack(source, source.parent / "checked.zip")["submission_sha256"]
            record = write_report(out, rows, digest)
            record["index_sha256"] = compare.install_dev.INDEX
            (out / "report.json").write_text(json.dumps(record))

        with patch.object(compare, "image_id", side_effect=lambda name: name), redirect_stdout(StringIO()), \
                patch("tools.round_runtime.measure", side_effect=runtime), \
                patch.object(compare.install_dev, "install"), patch.object(evidence, "panel", return_value=panel), \
                patch.object(compare.public, "development_sample", return_value=({"version": "fixture"}, samples)), \
                patch.object(round_scores, "REVIEW", self.root), patch.object(compare.contest, "evaluate", evaluate), \
                patch("tools.compare.subprocess.run", side_effect=isolated):
            for run, (base, head) in enumerate([(self.base, second)] + [(updated, revised)] * 3, start=98):
                merge = self.merge(base, head)
                env.update(BASE=base, HEAD_SHA=head, GITHUB_SHA=merge, GITHUB_RUN_ID=str(run))
                args = SimpleNamespace(repo=self.repo, base=base, candidate=merge, require_head=head,
                                       limit=1000, check_only=False, pr_measurement=True,
                                       score_output=self.root / f"output-{run}", out=self.root / f"result-{run}",
                                       runner_image="sha256:" + "1"*64, scorer_image="sha256:" + "2"*64)
                with patch.dict(os.environ, env):
                    if run == 99:
                        folder = self.root / "review"
                        folder.mkdir()
                        plan = compare.prepare(self.repo, base, merge, folder, head)
                        changed = dict(number=77, head=dict(sha=head), base=dict(ref="dev", sha=base,
                                       repo=dict(id=round_scores.reports.REPO_ID)))
                        for associations in ([changed], []):
                            previous = self._recover_full(initial, plan, associations)
                            self.assertEqual(previous["run"], 98)
                        (self.root / "verified.json").write_text(json.dumps(previous))
                    if run == 100:
                        # A verified Full score never excuses a failing author suite.
                        with patch.object(round_scores, "verified_result") as reuse, \
                                self.assertRaisesRegex(ValueError, "regressions failed"):
                            compare.run(args)
                        reuse.assert_not_called()
                        self.assertFalse(args.score_output.exists())
                        continue
                    if run == 101:
                        different = runtime(args.runner_image, args.scorer_image)
                        different["scorer"]["runtime_sha256"] = "7"*64
                        with patch("tools.round_runtime.measure", return_value=different):
                            self.assertEqual(compare.run(args), 0)
                        fresh = json.loads((args.out / "comparison.json").read_text())
                        self.assertNotIn("reused", fresh)
                        self.assertIn("equivalence", fresh["fresh_reason"])
                        continue
                    self.assertEqual(compare.run(args), 0)
                fields = dict(line.split("=", 1) for line in args.score_output.read_text().splitlines())
                result = json.loads((args.out / "comparison.json").read_text())
                self.assertTrue(result["archive_passed"])
                self.assertNotIn("promotion_passed", result)
                self.assertEqual(result["round"]["experiment"], identifier)
                self.assertEqual(result["sources"]["base"]["commit"], self.initial)
                self.assertEqual(result["candidate_parents"], [base, head])
                self.assertIn("-0.1000000", fields["score"])
                self.assertTrue(pr_gate.decide(dict(env, MEASUREMENT=fields["measurement"]))[0])
                if run == 98:
                    self.assertEqual(result["author_test_files"], 0)
                    self.assertIn("No author tests supplied", fields["measurement"])
                    self.assertFalse(tests)
                    initial = result
                else:
                    self.assertEqual(result["reused"], 98)
                    self.assertEqual(result["author_test_files"], 1)
                    self.assertIn("Author tests passed in isolation", fields["measurement"])
                    self.assertEqual(len(calls), 2)
        self.assertEqual(len(tests), 3)
        self.assertEqual(calls, [("base", 1000, "X = 1\n"), ("candidate", 1000, "X = 3\n")] * 2)
