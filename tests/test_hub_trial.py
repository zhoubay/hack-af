"""Hub provenance checks with a fake authenticated client and synthetic trial."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Record
import unittest
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import tools
from tools import hub_trial as hub


TRIAL = "00000000-0000-4000-8000-000000000001"
JOB = "00000000-0000-4000-8000-000000000002"
BASE = "a" * 40
DIGEST = "b" * 64
LABEL = "0.1.0-g" + BASE
STAMP = "2026-12-28T06:00:00+00:00"


class HubTrialTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.out = Path(directory.name) / "trial"
        self.lock = dict(task=dict(type="package", name=hub.TASK, version=LABEL, digest="sha256:" + DIGEST))
        self.trial = Record(id=TRIAL, job_id=JOB, state="finished", finished_at=STAMP, error_type=None,
                            storage_error=None, artifacts={"archive": "private/path"},
                            task=Record(name=hub.TASK, digest=DIGEST), lock=deepcopy(self.lock),
                            result=None, rewards={"reward": 0.0})
        self.job = Record(id=JOB, is_hosted=True, config={})
        self.version = Record(id="version-id", type="task", package_id=hub.registry.PACKAGE,
                              organization_name="zhoubay", task_name="hack-af-improve",
                              revision=3, content_hash=DIGEST, metadata={"base_commit": BASE}, yanked_at=None)
        self.tagged = deepcopy(self.version)
        self.config = dict(job_id=JOB, task=dict(name=hub.TASK, ref="3"), agent={"secret": "sensitive"})
        self.result = dict(id=TRIAL, config=self.config, task_name=hub.TASK, trial_name="untrusted",
                           task_id=dict(org="zhoubay", name="hack-af-improve", ref="3"),
                           task_checksum="c" * 64, exception_info=None, finished_at=STAMP,
                           reward_valid=True, verifier_environment_mode="separate",
                           verifier_result={"rewards": {"reward": 0.0}})
        self.report = dict(base_commit=BASE, reward=0.0, official=False, total_cases=12)
        self.proposal_base = BASE
        self.client = MagicMock()
        self.client.__aenter__.return_value = self.client
        self.client.trials.get = AsyncMock(return_value=Record(trial=self.trial))
        self.client.jobs.get = AsyncMock(return_value=Record(job=self.job))
        self.client.packages.get_version = AsyncMock(side_effect=self.resolve)
        self.connection = self.enterContext(patch.object(hub, "_client", return_value=self.client))
        self.archive = Record(download_archive=AsyncMock(), extract_trial=Mock(side_effect=self.extract))
        self.enterContext(patch.object(tools, "trial_archive", self.archive, create=True))

    def resolve(self, organization_name, name, ref):
        self.assertEqual((organization_name, name), ("zhoubay", "hack-af-improve"))
        return {"sha256:" + DIGEST: self.version, LABEL: self.tagged}[ref]

    def extract(self, archive, dest):
        self.assertEqual(archive.parent.stat().st_mode & 0o777, 0o700)
        proposal = dest / "artifacts/app/proposal"
        proposal.mkdir(parents=True)
        (proposal / "base_commit.txt").write_text(self.proposal_base + "\n")
        (dest / "verifier").mkdir()
        (dest / "verifier/improvement.json").write_text(json.dumps(self.report))
        (dest / "result.json").write_text(json.dumps(self.result))
        if self.lock:
            (dest / "lock.json").write_text(json.dumps(self.lock))

    def run_import(self):
        return hub.import_trial(TRIAL, BASE, self.out)

    def reject(self):
        with self.assertRaises(ValueError):
            self.run_import()
        self.assertEqual(list(self.out.parent.iterdir()), [])

    def test_hosted_receipt_uses_registry_revision_and_safe_result(self):
        self.trial.result = deepcopy(self.result)
        self.assertEqual(self.run_import(), dict(source="hosted", task=hub.TASK, task_revision=3,
                         task_digest=DIGEST, job_id=JOB, trial_id=TRIAL, base_commit=BASE))
        self.client.trials.get.assert_awaited_once_with(trial_id=TRIAL)
        self.client.jobs.get.assert_awaited_once_with(job_id=JOB)
        self.assertEqual(self.client.packages.get_version.await_count, 2)
        self.assertEqual(self.archive.download_archive.await_args.args[:2], (self.client, TRIAL))
        self.assertEqual(self.out.stat().st_mode & 0o777, 0o700)
        self.assertEqual(list(self.out.parent.iterdir()), [self.out])
        self.assertFalse((self.out / "lock.json").exists())
        self.assertNotIn("sensitive", (self.out / "result.json").read_text())
        self.assertEqual(json.loads((self.out / "verifier/improvement.json").read_text()), self.report)
        self.assertEqual((self.out / "artifacts/app/proposal/base_commit.txt").read_text().strip(), BASE)

    def materialized(self):
        # Shape observed in the hosted Harbor 0.31 Oracle control.
        path = "/tmp/hosted-harbor-task-example/task"
        self.trial.task.digest = "sha256:" + DIGEST
        self.job.config = dict(tasks=[dict(name=hub.TASK, ref=self.trial.task.digest)])
        self.lock["task"].update(type="local", name="task", path=path)
        self.trial.lock = deepcopy(self.lock)
        self.result["task_id"] = dict(path=path)
        self.config["task"] = dict(path=path, name=None, git_url=None, ref=None)

    def test_hosted_materialized_package_matches_job_and_locks(self):
        self.materialized()
        self.assertEqual(self.run_import()["source"], "hosted")
        self.assertNotIn("/tmp/", (self.out / "result.json").read_text())

    def test_only_hosted_package_pinned_by_the_job_can_use_a_local_path(self):
        self.materialized()
        with patch.object(self.job, "is_hosted", False):
            self.reject()
        with patch.dict(self.job.config["tasks"][0], ref="latest"):
            self.reject()
        with patch.dict(self.job.config["tasks"][0], name="other/hack-af-improve"):
            self.reject()
        self.archive.download_archive.assert_not_awaited()
        for task in (self.config["task"], self.result["task_id"], self.lock["task"]):
            with patch.dict(task, path="/elsewhere/task"):
                self.reject()

    def test_uploaded_origin_cannot_be_promoted_by_archive_metadata(self):
        self.job.is_hosted = False
        self.trial.lock = self.lock = None
        self.trial.task.digest = "sha256:" + DIGEST
        self.result["is_hosted"] = True
        self.assertEqual(self.run_import()["source"], "uploaded")

    def test_invalid_inputs_and_existing_outputs_stop_before_login(self):
        for value, base in ((TRIAL.replace("-", ""), BASE), ("../trial", BASE), (TRIAL, "dev"),
                            ("00000000-0000-0000-0000-000000000000", BASE)):
            with self.assertRaises(ValueError):
                hub.import_trial(value, base, self.out)
        self.out.mkdir()
        with self.assertRaises(ValueError):
            self.run_import()
        self.connection.assert_not_called()

    def test_foreign_incomplete_or_mismatched_source_stops_before_download(self):
        for obj, attr, bad in [
            (self.trial, "id", JOB), (self.trial, "state", "running"), (self.trial, "finished_at", None),
            (self.trial, "error_type", "timed out"), (self.trial, "storage_error", {"reason": "lost"}),
            (self.trial, "artifacts", {}), (self.trial.task, "name", "other/hack-af-improve"),
            (self.trial.task, "digest", "f" * 64), (self.trial, "job_id", "../job"),
            (self.job, "id", TRIAL), (self.job, "is_hosted", "false"),
            (self.job, "config", {"source_jobs": [{"action": "regrade"}]}),
            (self.version, "package_id", "foreign"), (self.version, "revision", True),
            (self.version, "metadata", {"base_commit": "f" * 40}), (self.version, "yanked_at", STAMP),
            (self.version, "content_hash", "f" * 64), (self.tagged, "id", "other"),
        ]:
            with self.subTest(field=attr), patch.object(obj, attr, bad):
                self.reject()
        self.archive.download_archive.assert_not_awaited()

    def test_validate_both_locks_and_reject_regrades(self):
        for lock in (self.trial.lock, self.lock):
            with patch.dict(lock, source_trial=dict(action="regrade")):
                self.reject()
            for field, value in (("type", "local"), ("digest", "f" * 64), ("version", "other")):
                with patch.dict(lock["task"], {field: value}):
                    self.reject()

    def test_foreign_archive_results_or_proposal_are_not_exported(self):
        for obj, field, bad in [
            (self.config, "job_id", TRIAL), (self.result, "id", JOB),
            (self.config, "source_trial", {"action": "regrade"}),
            (self.result, "reward_valid", False), (self.result, "exception_info", {}),
            (self.result, "verifier_environment_mode", "shared"),
            (self.result["task_id"], "ref", "4"), (self.config["task"], "path", "local"),
            (self.result["task_id"], "org", "fake"), (self.report, "base_commit", "f" * 40),
            (self.report, "reward", 1.0), (self.trial.rewards, "reward", 1.0),
        ]:
            with self.subTest(field=field), patch.dict(obj, {field: bad}):
                self.reject()
        self.proposal_base = "f" * 40
        self.reject()

    def test_errors_do_not_leak_secrets_or_leave_partial_files(self):
        self.archive.download_archive.side_effect = RuntimeError("secret signed URL")
        with self.assertRaises(ValueError) as error:
            self.run_import()
        self.assertNotIn("secret", str(error.exception))
        self.assertEqual(list(self.out.parent.iterdir()), [])
