"""No network, Hub login, Harbor installation or Docker required."""
import copy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

from tools import hub_sync as sync


BASE = "a" * 40
DIGEST = "b" * 64
FILES = {"README.md": "d" * 64}


class Registry:
    def __init__(self):
        self.acl = SimpleNamespace(package_id=sync.PACKAGE, owner_organization=SimpleNamespace(name=sync.ORG),
                                   package_type="task", visibility="private", direct_public=False, public_grants=[])
        self.latest = SimpleNamespace(id="previous", revision=1, type="task", package_id=sync.PACKAGE,
                                      task_name=sync.NAME, organization_name=sync.ORG, yanked_at=None,
                                      content_hash="c" * 64, metadata={"base_commit": "f" * 40})
        self.refs = {}
        self.files = FILES.copy()

    async def get_access(self, **kwargs):
        if kwargs != sync.DEST:
            raise AssertionError("wrong package")
        return self.acl

    async def get_version(self, ref, **kwargs):
        return self.latest if ref == "latest" else self.refs[ref]

    async def list_version_files(self, **kwargs):
        for name, digest in self.files.items():
            yield SimpleNamespace(path=name, content_hash=digest)

    async def publish(self, task, *, tags, visibility):
        if tags != {"0.1.0-g" + BASE} or visibility != "private":
            raise AssertionError("wrong publication settings")
        self.latest = copy.copy(self.latest)
        self.latest.id = "current"
        self.latest.revision = 2
        self.latest.content_hash = DIGEST
        self.latest.metadata = {"base_commit": BASE}
        self.refs.update(dict.fromkeys(tags | {"2", "sha256:" + DIGEST}, self.latest))


class HubTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.api = Registry()
        self.write = AsyncMock(side_effect=self.api.publish)

    async def sync(self):
        return await sync.synchronize(self.api, self.write, Path("task"), BASE, DIGEST, FILES, KeyError)

    async def test_repeat_is_read_only_but_still_checks_every_file(self):
        self.assertEqual((await self.sync())["status"], "published")
        self.assertEqual((await self.sync())["status"], "unchanged")
        self.api.files["extra"] = "unexpected"
        with self.assertRaisesRegex(ValueError, "inventory"):
            await self.sync()
        self.write.assert_awaited_once()

    async def test_public_or_replaced_package_is_never_written(self):
        for key, value in (("direct_public", True), ("public_grants", ["grant"]),
                           ("visibility", "public"), ("package_id", "other"), ("package_type", "dataset")):
            self.api = Registry()
            setattr(self.api.acl, key, value)
            with self.assertRaisesRegex(ValueError, "private"):
                await self.sync()
        self.write.assert_not_awaited()

    async def test_never_retarget_a_previous_tag_or_digest(self):
        for ref in (sync.tag(BASE), "sha256:" + DIGEST):
            self.api.refs = {ref: self.api.latest}
            with self.assertRaisesRegex(ValueError, "previous version"):
                await self.sync()
        self.api.latest.metadata["base_commit"] = BASE
        with self.assertRaisesRegex(ValueError, "different content"):
            await self.sync()
        self.write.assert_not_awaited()

    async def test_check_tag_after_success_and_on_retry(self):
        await self.sync()
        self.api.refs[sync.tag(BASE)] = SimpleNamespace(id="other")
        with self.assertRaisesRegex(ValueError, "disagree"):
            await self.sync()
        self.write.assert_awaited_once()

    async def test_timeout_after_server_commit_reads_back_without_writing_again(self):
        async def timeout(*args, **kwargs):
            await self.api.publish(*args, **kwargs)
            raise TimeoutError

        self.write.side_effect = timeout
        self.assertEqual((await self.sync())["revision"], 2)
        self.write.assert_awaited_once()

    async def test_timeout_without_confirmation_fails(self):
        self.write.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            await self.sync()
        self.write.assert_awaited_once()


class OracleTests(unittest.TestCase):
    def test_oracle_requires_valid_pairs_not_just_zero_reward(self):
        with tempfile.TemporaryDirectory() as tmp:
            jobs = Path(tmp)
            trial = jobs / "job/trial"
            (trial / "verifier").mkdir(parents=True)
            (trial / "result.json").write_text(json.dumps(dict(exception_info=None, reward_valid=True)))
            report = trial / "verifier/improvement.json"
            side = dict(valid_rate=1, cases=[dict(id=i, status="ok", score=.2) for i in range(12)])
            data = dict(base_commit=BASE, seed=42, split="development", total_cases=12,
                        delta=0, reward=0, base=side, candidate=copy.deepcopy(side))
            report.write_text(json.dumps(data))
            sync.check_oracle(jobs, BASE)
            with self.assertRaises(ValueError):
                sync.check_oracle(jobs, "d" * 40)
            for key, value in (("status", "timeout"), ("id", 1), ("score", .1)):
                bad = copy.deepcopy(data)
                bad["candidate"]["cases"][0][key] = value
                report.write_text(json.dumps(bad))
                with self.assertRaises(ValueError):
                    sync.check_oracle(jobs, BASE)
