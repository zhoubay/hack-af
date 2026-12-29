"""Bounded, credential-free storage transfer and selective Harbor trial import."""
from __future__ import annotations

import asyncio
from contextlib import closing
import gzip
import http.client
from pathlib import Path
import re
import stat
import tarfile
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from tools import improve_contract as contract


MAX_DOWNLOAD = 64 << 20
MAX_UNPACKED = 128 << 20
MAX_MEMBERS = 4096
CHUNK = 64 << 10
PROPOSAL = "artifacts/app/proposal"
REQUIRED = {"result.json", "verifier/improvement.json"}


def _store(grant, path):
    # The authenticated API returns a short-lived storage grant. Never reuse
    # the API session, send its token or follow redirects to another host.
    url = urlsplit(grant.url)
    size = grant.size_bytes
    if (grant.method != "GET" or grant.protocol != "http" or grant.archive_member is not None
            or url.scheme != "https" or not url.hostname or url.port not in (None, 443)
            or url.username is not None or url.password is not None or url.fragment
            or (size is not None and (type(size) not in (int, float)
                                      or not 0 < size <= MAX_DOWNLOAD or int(size) != size))):
        raise ValueError
    target = (url.path or "/") + ("?" + url.query if url.query else "")
    with closing(http.client.HTTPSConnection(url.hostname, timeout=30)) as connection:
        connection.request("GET", target, headers=dict(grant.headers))
        with connection.getresponse() as response:
            if response.status != 200:
                raise ValueError
            length = response.getheader("Content-Length")
            if length is not None:
                length = int(length)
                if not 0 < length <= MAX_DOWNLOAD or (size is not None and size != length):
                    raise ValueError
            count = 0
            with path.open("xb") as stream:
                while chunk := response.read(CHUNK):
                    count += len(chunk)
                    if count > MAX_DOWNLOAD:
                        raise ValueError
                    stream.write(chunk)
            if not count or any(n is not None and count != n for n in (size, length)):
                raise ValueError


def _download(grant, dest):
    with TemporaryDirectory(dir=dest.parent) as tmp:
        staged = Path(tmp) / "archive"
        _store(grant, staged)
        staged.chmod(0o600)
        dest.hardlink_to(staged)


async def download_archive(client, trial_id: str, dest: Path) -> None:
    """Fetch one API-authorized archive without exposing the signed URL in errors."""
    try:
        grant = await client.trials.get_artifact_download(trial_id=trial_id, artifact_type="archive")
        await asyncio.to_thread(_download, grant, dest)
    except Exception:
        raise ValueError("Cannot download a valid Harbor trial archive. Check trial access and size.") from None


class _BoundedReader:
    """Count all inflated bytes, including logs, headers, padding and skipped files."""

    def __init__(self, raw):
        self.raw = raw
        self.remaining = MAX_UNPACKED

    def read(self, size):
        block = self.raw.read(min(size, self.remaining + 1))
        self.remaining -= len(block)
        if self.remaining < 0:
            raise ValueError
        return block


def _limit(name, directory):
    """Select files under a single trial root. Never materialize logs or config."""
    if name in REQUIRED or name == "lock.json":
        if directory:
            raise ValueError
        return 4 << 20
    if name in ("artifacts", "artifacts/app", PROPOSAL, "verifier"):
        if not directory:
            raise ValueError
        return None
    if not name.startswith(PROPOSAL + "/"):
        return None
    key = name[len(PROPOSAL) + 1:]
    if directory and key in ("submission", "rules", "tests"):
        return None
    if key.startswith("submission/"):
        parts = key.split("/")[1:]
        if not all(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", s) for s in parts):
            raise ValueError
        if directory:
            return None
        if key == "submission/RULES.md" or key.endswith((".py", ".json")):
            return 1 << 20
    if not directory:
        if key == contract.CATALOG:
            return 256 << 10
        if key in (*contract.REPORTS, contract.PIN) or re.fullmatch(r"tests/test_[A-Za-z0-9_]+\.py", key):
            return 64 << 10
    raise ValueError


def _unpack(tar, root):
    seen = set()
    for member in tar:
        name = member.name
        if (len(seen) >= MAX_MEMBERS or name in seen or len(name) > 2048
                or "\\" in name or "\0" in name or any(p in ("", ".", "..") for p in name.split("/"))
                or member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE)
                or member.sparse is not None or member.linkname or member.size < 0
                or member.size > MAX_UNPACKED or (member.isdir() and member.size)):
            raise ValueError
        seen.add(name)
        limit = _limit(name, member.isdir())
        if limit is None:
            continue
        if member.size > limit:
            raise ValueError
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with tar.extractfile(member) as src, path.open("xb") as dest:
            data = src.read(limit + 1)
            if len(data) != member.size:
                raise ValueError
            dest.write(data)
    # Consume padding to verify gzip integrity and refuse hidden trailing archives.
    while chunk := tar.fileobj.read(CHUNK):
        if chunk.strip(b"\0"):
            raise ValueError
    if not REQUIRED <= seen:
        raise ValueError


def extract_trial(archive: Path, out: Path) -> None:
    """Publish only a complete, bounded proposal and its trial metadata to a fresh directory."""
    try:
        info = archive.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_size > MAX_DOWNLOAD
                or out.exists() or out.is_symlink()):
            raise ValueError
        with TemporaryDirectory(dir=out.parent) as tmp:
            trial = Path(tmp) / "trial"
            trial.mkdir(mode=0o700)
            with gzip.open(archive, "rb") as raw:
                with tarfile.open(fileobj=_BoundedReader(raw), mode="r|") as tar:
                    _unpack(tar, trial)
            # Reuse the contract for structural checks. The caller must independently
            # compare the pinned commit to the trusted task and current dev revision.
            proposal = trial / PROPOSAL
            contract.collect(proposal, (proposal / contract.PIN).read_text().strip())
            trial.rename(out)
    except Exception:
        raise ValueError("Invalid, incomplete or oversized Harbor trial archive.") from None
