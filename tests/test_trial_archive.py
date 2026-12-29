"""Synthetic Harbor trial archives, no login, network or SDK needed."""
import io
import json
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from tools import improve, improve_review, trial_archive as archive


BASE = "a" * 40
PROPOSAL = "artifacts/app/proposal/"
FILES = {
    "base_commit.txt": (BASE + "\n").encode(),
    "proposal.md": b"Trial proposal",
    "experiments.json": b'{"control": true}',
    "ablation.json": b'{"disabled": true}',
    "rules/catalog.json": b'{"version": 1}',
    "tests/test_example.py": b"pass",
    "submission/RULES.md": b"Example",
    "submission/predict.py": b"raise AssertionError('do not import')",
    "submission/module/table.json": b"[]",
}
REPORT = dict(base_commit=BASE, official=False, total_cases=12, reward=0)
TRIAL = dict(exception_info=None, finished_at="2026-10-01", reward_valid=True,
             verifier_environment_mode="separate", verifier_result={"rewards": {"reward": 0}})


class ExtractTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.src = self.root / "trial.tar.gz"
        self.out = self.root / "extracted"

    def write(self, *extra, lock=True):
        with tarfile.open(self.src, "w:gz") as tar:
            def add(name, data=b"", kind=tarfile.REGTYPE):
                member = tarfile.TarInfo(name)
                member.type = kind
                member.size = len(data)
                if kind in (tarfile.SYMTYPE, tarfile.LNKTYPE):
                    member.linkname = PROPOSAL + "proposal.md"
                tar.addfile(member, io.BytesIO(data))

            add("result.json", json.dumps(TRIAL).encode())
            add("verifier/improvement.json", json.dumps(REPORT).encode())
            if lock:
                add("lock.json", b"{}")
            add("agent/trajectory.json", b"private")
            add("config.json", b"private")
            add("artifacts/app/other.txt", b"private")
            add(PROPOSAL, b"", tarfile.DIRTYPE)
            for name, data in FILES.items():
                add(PROPOSAL + name, data)
            for item in extra:
                add(*item)

    def test_selective_import_compatible_with_host_review(self):
        self.write()
        archive.extract_trial(self.src, self.out)
        proposal, report = improve.read_trial(self.out, BASE)
        self.assertEqual(report, REPORT)
        self.assertEqual(improve_review.collect(proposal, BASE), FILES)
        actual = {p.relative_to(self.out).as_posix() for p in self.out.rglob("*") if p.is_file()}
        self.assertEqual(actual, {"lock.json", "result.json", "verifier/improvement.json",
                                  *(PROPOSAL + name for name in FILES)})
        with self.assertRaises(ValueError):
            archive.extract_trial(self.src, self.out)
        self.assertTrue((self.out / "lock.json").exists())

    def test_real_directory_records_and_optional_lock(self):
        self.write(lock=False)
        archive.extract_trial(self.src, self.out)
        second = self.root / "again"
        with tarfile.open(self.src, "w:gz") as tar:
            for child in self.out.iterdir():
                tar.add(child, arcname=child.name)
        archive.extract_trial(self.src, second)
        self.assertFalse((second / "lock.json").exists())
        self.assertEqual(improve_review.collect(second / PROPOSAL, BASE), FILES)

    def reject(self):
        with self.assertRaises(ValueError) as error:
            archive.extract_trial(self.src, self.out)
        self.assertNotIn("private", str(error.exception))
        self.assertFalse(self.out.exists())

    def test_reject_unsafe_entries_and_duplicates_without_partial_output(self):
        for entry in [("result.json",), (PROPOSAL + "proposal.md",), ("../private",),
                      ("/private",), ("a//b",), ("a/./b",), ("a\\private",),
                      (PROPOSAL + ".env",), (PROPOSAL + "submission/private.pkl",),
                      (PROPOSAL + "tests/test_big.py", b"x" * 65537),
                      *(("private", b"", kind) for kind in (tarfile.LNKTYPE, tarfile.SYMTYPE,
                                                           tarfile.FIFOTYPE, tarfile.CHRTYPE))]:
            with self.subTest(name=entry[0]):
                self.write(entry)
                self.reject()

    def test_member_and_byte_limits_include_ignored_entries(self):
        self.write(("agent/large", b"x" * 100000))
        for name, limit in [("MAX_MEMBERS", 6), ("MAX_DOWNLOAD", 10), ("MAX_UNPACKED", 50000)]:
            with self.subTest(limit=name), patch.object(archive, name, limit):
                self.reject()
        self.src.write_bytes(self.src.read_bytes()[:-4])
        self.reject()
        self.src.write_bytes(b"invalid")
        self.reject()


class DownloadTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dest = Path(temp.name) / "trial.tar.gz"
        self.grant = SimpleNamespace(url="https://cdn.example.com/archive?sig=private",
                                     protocol="http", method="GET", size_bytes=4.0,
                                     headers={"X-Signed": "test"}, archive_member=None)
        self.get = AsyncMock(return_value=self.grant)
        self.client = SimpleNamespace(trials=SimpleNamespace(get_artifact_download=self.get))
        self.connect = self.enterContext(patch.object(archive.http.client, "HTTPSConnection"))
        self.response = MagicMock(status=200)
        self.response.read.side_effect = [b"data", b""]
        self.response.getheader.return_value = None
        self.connect.return_value.getresponse.return_value.__enter__.return_value = self.response

    async def test_signed_storage_grant_only(self):
        await archive.download_archive(self.client, "trial", self.dest)
        self.get.assert_awaited_once_with(trial_id="trial", artifact_type="archive")
        self.connect.return_value.request.assert_called_once_with(
            "GET", "/archive?sig=private", headers=self.grant.headers)
        self.assertEqual(self.dest.read_bytes(), b"data")

    async def reject(self):
        with self.assertRaises(ValueError) as error:
            await archive.download_archive(self.client, "trial", self.dest)
        self.assertNotIn("private", str(error.exception))
        self.assertEqual(list(self.dest.parent.iterdir()), [])

    async def test_invalid_grants_fail_before_request(self):
        for field, value in [("url", "http://private"), ("url", "https://user:private@host/"),
                             ("archive_member", "file"), ("method", "PUT"),
                             ("size_bytes", float("nan")), ("size_bytes", archive.MAX_DOWNLOAD + 1)]:
            with patch.object(self.grant, field, value):
                await self.reject()
        self.get.side_effect = RuntimeError("private")
        await self.reject()
        self.connect.assert_not_called()

    async def test_reject_redirect_size_mismatch_and_unbounded_stream(self):
        with patch.object(self.response, "status", 302):
            await self.reject()
        self.response.read.assert_not_called()
        self.connect.assert_called_once()
        self.grant.size_bytes = 10
        await self.reject()
        self.grant.size_bytes = None
        self.response.read.side_effect = [b"123", b"4", b""]
        with patch.object(archive, "MAX_DOWNLOAD", 3):
            await self.reject()
