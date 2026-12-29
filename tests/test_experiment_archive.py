"""Exercise create-only archival with separate Git clones, a bare origin and a contributor fork."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import experiment_archive as archive, experiment_inputs, improve_publish, improve_review
from test_improve_review import proposal


git = improve_review._git


class ExperimentArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.remote = self.root / "official.git"
        self.remote.mkdir()
        git(self.remote, "init", "--bare", "--quiet", "--template=")
        self.repo = proposal(self.root / "researcher", "0" * 40)
        git(self.repo, "init", "--quiet", "--template=")
        git(self.repo, "add", "submission", "rules")
        git(self.repo, "commit", "-qm", "Official baseline", timestamp=1700000000)
        self.base = self.head()
        git(self.repo, "push", str(self.remote), "HEAD:refs/heads/dev")
        self.researcher = self.root / "second researcher"
        git(self.root, "clone", "--quiet", "--no-tags", "--branch", "dev",
            str(self.remote), str(self.researcher))
        (self.repo / "submission/predict.py").write_bytes(b"X = 2\n")
        (self.repo / "rules/catalog.json").unlink()  # Commits need no rule IDs.
        self.candidate = self.save()

    def head(self):
        return git(self.repo, "rev-parse", "HEAD").decode().strip()

    def save(self):
        git(self.repo, "commit", "-qam", "An experimental rewrite", timestamp=1700000001)
        return self.head()

    def publish(self, **kw):
        if "review" not in kw:
            kw.setdefault("commit", self.candidate)
        return archive.publish(self.repo, author="researcher", remote=self.remote, **kw)

    def share(self, **kw):
        preview = self.publish(**kw)
        return self.publish(confirm=preview["confirm"], **kw)

    def records(self):
        return archive.list_records(self.researcher, remote=self.remote)

    def fetch(self, key):
        return archive.fetch(self.researcher, key, remote=self.remote)

    def test_consent_concurrent_publication_and_reuse_from_an_independent_clone(self):
        preview = self.publish(show_patch=True)
        self.assertIn("An experimental rewrite", preview["commit_metadata"])
        self.assertIn("+X = 2", preview["diff"])
        self.assertEqual(self.records(), [])
        key = preview["confirm"]
        with self.assertRaisesRegex(ValueError, "Preview"):
            self.publish(confirm=key, summary="Changed after preview")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.publish(confirm=key), range(2)))
        self.assertTrue(all(item["record"] == preview["record"] for item in results))
        self.assertEqual(self.publish(confirm=key)["status"], "existing")
        self.assertEqual(self.records(), [preview["record"]])
        self.assertEqual(git(self.remote, "rev-parse", "refs/heads/dev").decode().strip(), self.base)
        self.assertEqual(git(self.remote, "branch", "--list").decode().split(), ["dev"])
        with self.assertRaises(ValueError):
            git(self.researcher, "cat-file", "-e", self.candidate)
        dirty = self.researcher / "submission/predict.py"
        dirty.write_bytes(b"Uncommitted local work")
        self.assertEqual(self.fetch(key), self.fetch(self.candidate))
        self.assertEqual(git(self.researcher, "show", self.candidate + ":submission/predict.py"), b"X = 2\n")
        self.assertEqual(dirty.read_bytes(), b"Uncommitted local work")
        self.assertEqual(git(self.researcher, "tag", "-l"), b"")
        with self.assertRaises(ValueError):
            self.fetch("--upload-pack=other")

    def test_failed_control_can_be_archived_without_inventing_a_code_change(self):
        git(self.repo, "checkout", "-q", "--detach", self.base)
        git(self.repo, "commit", "--allow-empty", "-qm", "Unchanged control", timestamp=1700000002)
        oid = self.head()
        with self.assertRaisesRegex(ValueError, "unchanged control"):
            self.publish(commit=oid)
        record = self.share(commit=oid, failed=True, summary="Evaluation timed out.")["record"]
        self.assertEqual(self.fetch(record["id"])["candidate_commit"], oid)
        self.assertEqual(record["measurement"], {"status": "failed"})

    def test_fork_consent_and_owner_relay_are_distinct(self):
        fork = self.root / "contributor.git"
        fork.mkdir()
        git(fork, "init", "--bare", "--quiet", "--template=")
        tag = self.share(via_fork=True, fork=fork)
        self.assertEqual(tag["destination"], "fork")
        self.assertEqual(self.records(), [])
        key = tag["record"]["id"]
        options = dict(remote=self.remote, fork=fork)
        with self.assertRaisesRegex(ValueError, "permission"):
            archive.relay(self.researcher, key, author="other", **options)
        preview = archive.relay(self.researcher, key, author="researcher", show_patch=True, **options)
        self.assertEqual(preview["status"], "preview")
        self.assertEqual(self.records(), [])
        result = archive.relay(self.researcher, key, author="researcher", confirm=key, **options)
        self.assertEqual(result["record"], tag["record"])
        self.assertEqual(self.fetch(key), tag["record"])
        self.assertEqual(git(self.remote, "rev-parse", tag["ref"]), git(fork, "rev-parse", tag["ref"]))

    def test_failed_attempt_and_scientific_parents_are_separate_from_git_parent(self):
        first = self.share(failed=True, summary="The baseline comparison timed out.")
        self.assertEqual(first["record"]["measurement"], {"status": "failed"})
        git(self.repo, "checkout", "-q", "--detach", self.base)
        (self.repo / "submission/predict.py").write_bytes(b"X = 3\n")
        later = self.save()
        result = self.share(commit=later, parents=[self.candidate], start_commit=self.candidate)
        selected = experiment_inputs.resolve(self.researcher, self.base, [later], [], remote=self.remote)
        self.assertEqual(selected["parents"], [later])
        self.assertEqual(result["record"]["base_commit"], self.base)
        self.assertEqual(result["record"]["parent_experiments"], [first["record"]["id"]])
        self.assertEqual(len(self.records()), 2)
        for invalid in ([later], ["0" * 40], [self.candidate] * 2):
            with self.assertRaises(ValueError):
                self.publish(commit=later, parents=invalid)

    def test_unrelated_history_sensitive_changes_and_out_of_scope_files_rejected(self):
        (self.repo / "submission/predict.py").write_bytes(b"X = 4\n")
        with self.assertRaisesRegex(ValueError, "directly atop"):
            self.publish(commit=self.save())
        git(self.repo, "checkout", "-q", "--detach", self.base)
        (self.repo / "unrelated.txt").write_bytes(b"private")
        git(self.repo, "add", "unrelated.txt")
        with self.assertRaisesRegex(ValueError, "Only submission"):
            self.publish(commit=self.save())
        git(self.repo, "checkout", "-q", "--detach", self.base)
        (self.repo / "submission/predict.py").write_bytes(b"password = 'sensitive-data'\n")
        with self.assertRaisesRegex(ValueError, "credential"):
            self.publish(commit=self.save())
        self.assertEqual(self.records(), [])

    def test_altered_tag_cannot_be_imported_or_repaired_by_overwrite(self):
        published = self.share()
        git(self.remote, "update-ref", published["ref"], self.base)
        with self.assertRaisesRegex(ValueError, "annotated"):
            self.fetch(self.candidate)
        with self.assertRaisesRegex(ValueError, "overwrite"):
            self.publish(confirm=published["record"]["id"])
        self.assertEqual(git(self.remote, "rev-parse", published["ref"]).decode().strip(), self.base)

    def comparison(self):
        def source(oid, catalog):
            digest = sha256()
            for name in ("RULES.md", "predict.py"):
                data = git(self.repo, "show", oid + ":submission/" + name)
                digest.update(name.encode() + b"\0" + len(data).to_bytes(8, "big") + data)
            return dict(commit=oid, submission_sha256=digest.hexdigest(), catalog_sha256=catalog)

        catalog = sha256(git(self.repo, "show", self.base + ":rules/catalog.json")).hexdigest()
        sources = {"base": source(self.base, catalog), "candidate": source(self.candidate, None)}
        settings = dict(split="development", dataset_version="synthetic", index_sha256="1"*64,
                        runner_image="sha256:" + "2"*64, scorer_image="sha256:" + "3"*64,
                        seed=42, timeout_sec=120, evaluator_version="0.1.0")
        scores = dict(settings=settings, total_cases=12, wins=0, ties=11, losses=1)
        for side, value in zip(("base", "candidate"), (0.2, 0.19)):
            scores[side] = dict(submission_sha256=sources[side]["submission_sha256"],
                                reward=value, valid_rate=1., median_runtime_sec=1.2)
        return dict(candidate_parents=[self.base], sources=sources, review_required=False, scores=scores,
                    tier="quick", mode="development")

    def test_multiple_measurements_negative_result_and_rejected_tamper(self):
        data = self.comparison()
        path = self.root / "comparison.json"
        path.write_text(json.dumps(data))
        first = self.share(comparison=path)["record"]
        self.assertLess(first["measurement"]["delta"], 0)
        self.assertEqual(first["measurement"]["reward"], 0)
        data["scores"]["settings"]["seed"] = 43
        path.write_text(json.dumps(data))
        second = self.share(comparison=path)["record"]
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(len(self.records()), 2)
        self.assertEqual(self.fetch(first["id"]), first)
        for side in ("base", "candidate"):
            original = data["sources"][side]["submission_sha256"]
            data["sources"][side]["submission_sha256"] = "0" * 64
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "fingerprints"):
                self.publish(comparison=path)
            data["sources"][side]["submission_sha256"] = original

    def test_remeasurement_of_same_candidate_from_reviewed_bundle_keeps_exact_parent_id(self):
        first = self.share()["record"]
        review = self.root / "host-review"
        (review / "comparison").mkdir(parents=True)
        git(self.repo, "update-ref", "refs/heads/proposal", self.candidate)
        git(self.repo, "bundle", "create", str(review / "candidate.bundle"),
            "refs/heads/proposal", "^" + self.base)
        data = self.comparison()
        (review / "comparison/comparison.json").write_text(json.dumps(data))
        host = dict(improve_review._measure(data, "quick"), base_commit=self.base,
                    candidate_commit=self.candidate, start_commit=self.candidate, parents=[self.candidate],
                    combined_commits=[self.candidate], parent_experiments=[first["id"]], tier="quick",
                    patch_sha256=first["patch_sha256"], sources=data["sources"])
        receipt = review / "review.json"
        receipt.write_text(json.dumps(host))
        second = self.share(review=review)["record"]
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(self.fetch(second["id"])["parent_experiments"], [first["id"]])
        host["delta"] = 1
        receipt.write_text(json.dumps(host))
        with self.assertRaisesRegex(ValueError, "metrics"):
            self.publish(review=review)

    @unittest.skipUnless(os.name == "posix", "Host review requires Linux descriptor checks")
    def test_real_host_review_bundle_with_unchanged_working_tree(self):
        root = proposal(self.root / "proposal", self.base)
        (root / "submission/predict.py").write_bytes(b"X = 9\n")
        (root / "rules/catalog.json").unlink()
        review = self.root / "review"
        evidence = improve_review.review(self.repo, self.base, root, review, check_only=True)
        result = self.share(review=review)["record"]
        self.assertEqual(result["candidate_commit"], evidence["candidate_commit"])
        self.assertEqual(result["measurement"], {"status": "checked"})
        self.assertNotIn("UNTRUSTED", json.dumps(result))
        self.assertEqual(self.head(), self.candidate)
        saved = review / "review.json"
        evidence["patch_sha256"] = "0" * 64
        saved.write_text(json.dumps(evidence))
        with self.assertRaisesRegex(ValueError, "patch"):
            self.publish(review=review)

    def test_transport_does_not_accept_arbitrary_credential_destinations(self):
        with patch.dict(os.environ, {"GH_TOKEN": "fixture"}), patch.object(improve_publish, "_git") as call:
            with self.assertRaises(ValueError):
                archive._remote(self.repo, "https://example.invalid", "ls-remote")
            call.assert_not_called()
            archive._remote(self.repo, "researcher", "push", "object:refs/tags/exp/test")
            self.assertIn("https://github.com/researcher/hack-af.git", call.call_args.args)
            self.assertNotIn("fixture", str(call.call_args.args))
            self.assertNotIn("--force", call.call_args.args)
