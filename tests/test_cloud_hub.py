"""Synthetic proposal, SDK and archive. No credentials or network access."""
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Row
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from tools import cloud_hub as hub


ORG = "00000000-0000-4000-8000-000000000001"
JOB = "00000000-0000-4000-8000-000000000002"
TRIAL = "00000000-0000-4000-8000-000000000003"
BASE, HEAD = "a" * 40, "b" * 40
DIGEST, SOURCE = "c" * 64, "d" * 64
PACKAGE = "zhoubay/temporary-quick"
PATH = "/tmp/hosted-123/task"
STAMP = "2026-12-29T00:00:00Z"


@unittest.skipUnless(os.name == "posix", "Linux proposal capture")
class CloudHubTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, HARBOR_API_KEY="test-only-key"))
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.task = self.root / "task"
        self.files = {"base_commit.txt": BASE, "proposal.md": "Proposal", "experiments.json": '{"a":1}',
                      "ablation.json": '{"x":2}', "submission/predict.py": "raise Exception('do not import')",
                      "submission/RULES.md": "Example"}
        for name, data in self.files.items():
            file = self.task / "solution/proposal" / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(data)
        self.digest = hub.submission_digest({k: v.encode() for k, v in self.files.items()})
        self.args = dict(organization="zhoubay", request_id="123", base=BASE, candidate=HEAD,
                         submission_sha256=self.digest)
        (self.task / "environment").mkdir()
        (self.task / "environment/base.json").write_text(json.dumps(
            dict(tier="quick", base_commit=BASE, limit=12, seed=42, submission_sha256=SOURCE)))
        (self.task / "task.toml").write_bytes(hub.cloud_task._config(BASE, HEAD, self.digest))
        (self.task / "solution/solve.sh").write_bytes(hub.cloud_task._ORACLE)
        self.packed = [p for p in self.task.rglob("*") if p.is_file()]
        self.owner = Row(name="zhoubay", id=ORG)
        metadata = dict(base_commit=BASE, candidate_commit=HEAD, candidate_submission_sha256=self.digest)
        self.version = Row(organization_name="zhoubay", package_id="temp", task_name="temporary-quick",
                           visibility="private", archive_path="private/archive",
                           type="task", content_hash=DIGEST, metadata=metadata, yanked_at=None)
        self.config = dict(tasks=[dict(name=PACKAGE, ref="sha256:" + DIGEST)], agents=[dict(name="oracle")])
        self.job = Row(id=JOB, organization_id=ORG, is_hosted=True, state="finished", config=self.config,
                       n_errors=0, n_retries=0, finished_at=STAMP, rollouts=Row(n_total=1, n_finished=1))
        self.lock = dict(task=dict(name="task", path=PATH, digest="sha256:" + DIGEST, type="local",
                                   version="0.1.0-g" + HEAD))
        self.result = dict(id=TRIAL, task_name=hub.cloud_task.TASK, config=dict(job_id=JOB, task=dict(path=PATH)),
                           task_id=dict(path=PATH), finished_at=STAMP, exception_info=None, reward_valid=True,
                           verifier_environment_mode="separate", verifier_result=dict(rewards=dict(reward=.25)))
        self.trial = Row(id=TRIAL, job_id=JOB, state="finished", finished_at=STAMP, retry_ids=[],
                         task=Row(name=PACKAGE, digest=DIGEST), agent=Row(name="oracle"), model=Row(name=None),
                         storage_error=None, error_type=None, artifacts={"archive": "redacted"},
                         lock=deepcopy(self.lock), result=deepcopy(self.result), rewards={"reward": .25})
        dataset, cases = hub.evidence.panel(12)
        self.report = dict(base_commit=BASE, official=False, split="development", seed=42, dataset=dataset,
                           total_cases=12, delta=.25, reward=.25)
        for side, score, sha in (("base", .25, SOURCE), ("candidate", .5, self.digest)):
            rows = [dict(id=name, status="ok", score=score) for name, _ in cases]
            self.report[side] = dict(submission_sha256=sha, valid_rate=1, mean_tm_fixed=score, cases=rows)
        client = self.client = MagicMock()
        client.__aenter__.return_value = client
        client.organizations.get_by_name = AsyncMock(return_value=self.owner)
        client.packages.get_version = AsyncMock(return_value=self.version)
        client.jobs.get = AsyncMock(return_value=Row(job=self.job))
        client.jobs.submit = AsyncMock(return_value=Row(job_id=JOB, n_trials=1, owner_organization=self.owner,
                                                      selected_secrets=[]))
        client.trials.list.return_value.__aiter__.return_value = [self.trial]
        client.trials.get = AsyncMock(return_value=Row(trial=self.trial))
        self.publish = AsyncMock(return_value=Row(name=PACKAGE, content_hash=DIGEST, tags=[],
                                                 archive_path="private/archive"))
        sdk = Row(_api=client, publish_task=self.publish), lambda _: (DIGEST, self.packed), dict
        self.sdk = self.enterContext(patch.object(hub, "_sdk", return_value=sdk))
        self.download = self.enterContext(patch.object(hub.trial_archive, "download_archive",
                                                      AsyncMock(side_effect=self.archive)))

    def archive(self, client, trial_id, dest):
        with tarfile.open(dest, "w:gz") as tar:
            items = {"result.json": json.dumps(self.result), "lock.json": json.dumps(self.lock),
                     "verifier/improvement.json": json.dumps(self.report),
                     **{"artifacts/app/proposal/" + k: v for k, v in self.files.items()}}
            for name, value in items.items():
                entry = tarfile.TarInfo(name)
                data = value.encode()
                entry.size = len(data)
                tar.addfile(entry, io.BytesIO(data))

    def check(self, **kwargs):
        return hub.run(self.task, **{**self.args, **kwargs})

    def reject(self, **kwargs):
        with self.assertRaises(ValueError):
            self.check(**kwargs)

    def test_private_pinned_one_shot_and_stable_request(self):
        for _ in range(2):
            self.assertEqual(self.check(), dict(base_mean=.25, candidate_mean=.5, delta=.25, base_valid=12,
                             candidate_valid=12, win=12, tie=0, loss=0, job_id=JOB, trial_id=TRIAL,
                             task_digest=DIGEST))
        first, second = self.publish.await_args_list
        self.assertEqual(first, second)
        self.assertEqual(first.kwargs["visibility"], "private")
        self.assertEqual(first.kwargs["organization"], "zhoubay")
        self.assertTrue(first.kwargs["temporary_key"])
        a, b = self.client.jobs.submit.await_args_list
        self.assertEqual(a, b)
        self.assertEqual(a.kwargs["organization_id"], ORG)
        self.assertTrue(a.kwargs["idempotency_key"])
        self.assertFalse(a.kwargs["relay_inference"])
        self.assertNotIn("test-only-key", repr(a))
        self.assertNotIn("job_secrets", a.kwargs)
        self.assertEqual(a.kwargs["config"], {**self.config, "agents": [dict(name="oracle", secrets=[])],
                         "job_name": "hack-af-quick-123", "n_attempts": 1, "n_concurrent_trials": 1,
                         "credential_mode": "gateway", "retry": {"max_retries": 0}})
        self.check(request_id="124")
        self.assertNotEqual(self.client.jobs.submit.await_args.kwargs["idempotency_key"], a.kwargs["idempotency_key"])

    def test_invalid_request_or_missing_key_fails_before_sdk(self):
        for change in (dict(request_id="0"), dict(request_id="12\n"), dict(organization="other"),
                       dict(base=HEAD), dict(candidate="dev"), dict(submission_sha256="e" * 64)):
            self.reject(**change)
        with patch.dict(os.environ, HARBOR_API_KEY=" "):
            self.reject()
        (self.task / "solution/solve.sh").write_bytes(b"modified")
        self.reject()
        self.sdk.assert_not_called()

    def test_wrong_package_prevents_spend(self):
        for attr, value in (("archive_path", "other"), ("visibility", "public"), ("content_hash", "f" * 64)):
            with patch.object(self.version, attr, value), self.assertRaisesRegex(hub.QuickHubError, "publish"):
                self.check()
        with patch.dict(self.version.metadata, candidate_commit=BASE):
            self.reject()
        self.packed.pop()
        self.reject()
        self.client.jobs.submit.assert_not_awaited()

    def test_wrong_origin_or_extra_trial_prevents_download(self):
        for item, attr, value in [(self.job, "is_hosted", False), (self.job, "organization_id", TRIAL),
                                  (self.job, "n_retries", 1), (self.trial, "storage_error", {}),
                                  (self.trial.task, "digest", SOURCE), (self.trial.agent, "name", "codex"),
                                  (self.trial, "retry_ids", [TRIAL, JOB]),
                                  (self.trial.model, "name", "some-model")]:
            with patch.object(item, attr, value):
                self.reject()
        with patch.dict(self.config["tasks"][0], ref="latest"):
            self.reject()
        self.client.trials.list.return_value.__aiter__.return_value = [self.trial, self.trial]
        self.reject()
        self.download.assert_not_awaited()

    def test_hosted_self_attempt_without_embedded_result(self):
        self.trial.retry_ids = [TRIAL]
        self.trial.result = None
        self.assertEqual(self.check()["trial_id"], TRIAL)
        self.client.trials.get.assert_awaited_once_with(trial_id=TRIAL)

    def test_package_identity_and_invalid_case_count(self):
        self.trial.result = None
        self.trial.lock = None
        self.lock["task"] = dict(type="package", name=PACKAGE, digest=DIGEST)
        self.result["config"]["task"] = dict(name=PACKAGE, ref="sha256:" + DIGEST)
        self.result["task_id"] = dict(org="zhoubay", name="temporary-quick", ref="sha256:" + DIGEST)
        side = self.report["candidate"]
        side["cases"][0].update(status="timeout", score=0)
        side.update(valid_rate=11 / 12, mean_tm_fixed=5.5 / 12)
        self.report.update(reward=0, delta=5.5 / 12 - .25)
        self.result["verifier_result"]["rewards"]["reward"] = self.trial.rewards["reward"] = 0
        scores = self.check()
        self.assertEqual((scores["candidate_valid"], scores["win"], scores["loss"]), (11, 11, 1))

    def test_archive_and_summary_must_match(self):
        side = self.report["candidate"]
        for row, changes in [(self.lock["task"], dict(path="/elsewhere/task")), (self.result, dict(id=JOB)),
                             (self.result, dict(verifier_environment_mode="shared")),
                             (self.files, {"submission/predict.py": "different"}),
                             (side, dict(submission_sha256=SOURCE)), (side, dict(valid_rate=True)),
                             (self.report, dict(delta=float("nan"))), (side, dict(mean_tm_fixed=.6)),
                             (side["cases"][0], dict(id="other")), (side["cases"][0], dict(score=False)),
                             (self.trial.rewards, dict(reward=0.0))]:
            with self.subTest(field=list(changes)), patch.dict(row, changes):
                self.reject()

    def test_polling_deadline_and_errors_are_sanitized(self):
        with patch.object(hub.asyncio, "sleep", side_effect=TimeoutError), patch.object(self.job, "state", "running"):
            with self.assertRaisesRegex(hub.QuickHubError, "receipt.*timed out.*" + JOB):
                self.check()
        self.client.jobs.submit.assert_awaited_once()
        self.download.assert_not_awaited()
        self.client.jobs.submit.side_effect = RuntimeError("test-only-key")
        with self.assertRaisesRegex(hub.QuickHubError, r"\[job\]") as exc:
            self.check()
        self.assertNotIn("test-only-key", str(exc.exception))
        self.client.jobs.submit.side_effect = None
        self.download.side_effect = ValueError("sensitive download URL")
        with self.assertRaisesRegex(hub.QuickHubError, r"\[archive\]") as exc:
            self.check()
        self.assertNotIn("sensitive", str(exc.exception))
        self.download.side_effect = self.archive
        self.report["delta"] = 0
        with self.assertRaisesRegex(hub.QuickHubError, r"\[validation\]"):
            self.check()
