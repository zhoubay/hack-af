"""Read a Hub trial as untrusted proposal input. Never publish or execute its files."""
import asyncio
from datetime import datetime
import json
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory

from tools import hub_sync as registry, trial_links


TASK = trial_links.TASK


class TrialError(ValueError):
    """Only fixed, non-sensitive messages may cross the importer boundary."""


def _require(ok, message):
    if not ok:
        raise TrialError(message)


def _client():
    try:
        from harbor.api.client import api_base_url, create_client
        from harbor_client.validation import DEFAULT_BASE_URL
    except ImportError:
        raise TrialError("Use Python 3.12+ with harbor==0.31.0 and harbor-framework-client==0.11.0") from None
    _require(api_base_url() == DEFAULT_BASE_URL, "Unexpected Harbor registry")
    return create_client(require_auth=True)


def _digest(value):
    _require(isinstance(value, str) and re.fullmatch(r"(?:sha256:)?[0-9a-f]{64}", value),
             "Invalid Harbor task digest")
    return value.removeprefix("sha256:")


def _original(data):
    _require(trial_links.original(data),
             "Expected an original trial, not a regrade or installation")


def _lock(lock, proof):
    if lock is None:
        return
    _original(lock)
    task = lock["task"]
    _require(_digest(task["digest"]) == proof["task_digest"]
             and task.get("version") in (None, registry.tag(proof["base_commit"])),
             "Trial lock does not match the official task")
    if task["type"] == "package":
        _require(task["name"] == TASK, "Unexpected trial package")
        return None
    # Hosted Harbor 0.31 materializes the resolved package as a local
    # directory. Treat its path only as a label, never as a filesystem input.
    _require(proof["source"] == "hosted" and task["type"] == "local" and task["name"] == "task"
             and isinstance(task.get("path"), str) and task["path"].endswith("/task"),
             "Expected the original package or a hosted task lock")
    return task["path"]


async def _resolve(client, trial_id, base):
    trial = (await client.trials.get(trial_id=trial_id)).trial
    _require(trial.id == trial_id and trial.state == "finished" and trial.finished_at
             and trial.error_type is None and trial.storage_error is None and trial.artifacts.get("archive"),
             "Expected the requested completed trial with a readable archive")
    _require(trial.task.name == TASK, "Unexpected Harbor task")
    digest = _digest(trial.task.digest)
    label = registry.tag(base)

    job_id = trial_links.identifier(trial.job_id)
    job = (await client.jobs.get(job_id=job_id)).job
    _require(job.id == job_id and type(job.is_hosted) is bool, "Unexpected Harbor job identity")
    _original(job.config)

    # The task lock and user-supplied results are insufficient evidence for a
    # registry revision. Resolve the content within the pinned official package.
    version = await client.packages.get_version(**registry.DEST, ref="sha256:" + digest)
    _require(version.type == "task" and version.package_id == registry.PACKAGE
             and version.organization_name == registry.ORG and version.task_name == registry.NAME
             and version.yanked_at is None and type(version.revision) is int and version.revision > 0
             and version.content_hash == digest, "Unexpected Harbor task revision")
    _require(version.metadata["base_commit"] == base, "The trial uses a different dev commit")
    tagged = await client.packages.get_version(**registry.DEST, ref=label)
    _require(tagged.id == version.id and tagged.content_hash == digest
             and tagged.revision == version.revision, "Task digest and dev tag disagree")
    proof = dict(source="hosted" if job.is_hosted else "uploaded", task=TASK,
                 task_revision=version.revision, task_digest=digest, job_id=job_id,
                 trial_id=trial_id, base_commit=base)
    hosted_path = _lock(trial.lock, proof)
    if hosted_path:
        _require(any(item.get("name") == TASK and item.get("ref") == "sha256:" + digest
                     for item in job.config.get("tasks", [])), "Hosted job does not pin the task digest")
    return trial, proof, hosted_path


def _read(path):
    def unique(pairs):
        obj = dict(pairs)
        _require(len(obj) == len(pairs), "Duplicate JSON fields in Harbor archive")
        return obj

    _require(path.is_file() and not path.is_symlink(), "Missing Harbor trial record")
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)


def _validate_result(result, proof, hosted_path):
    # In Harbor 0.31 the job UUID belongs to TrialConfig. The legacy
    # task_checksum uses a different hash algorithm from the package digest.
    config = result["config"]
    _original(config)
    _original(result)
    _require(result["id"] == proof["trial_id"] and result["task_name"] == TASK
             and config["job_id"] == proof["job_id"]
             and result.get("job_id", proof["job_id"]) == proof["job_id"],
             "Archived result belongs to a different trial or job")
    identity, task = result["task_id"], config["task"]
    if hosted_path:
        _require(all(item.get("path") == hosted_path and not item.get("git_url")
                     and item.get("name") is None and item.get("ref") is None for item in (identity, task)),
                 "Hosted trial path differs from the authorized lock")
    else:
        refs = (None, "latest", str(proof["task_revision"]), registry.tag(proof["base_commit"]),
                "sha256:" + proof["task_digest"])
        _require(identity["org"] == registry.ORG and identity["name"] == registry.NAME
                 and task["name"] == TASK and all(not item.get("git_url") and not item.get("path")
                                                 and item.get("ref") in refs for item in (identity, task)),
                 "Archived trial did not use the expected package revision")
    reward = result["verifier_result"]["rewards"]["reward"]
    _require(result["reward_valid"] is True and result["exception_info"] is None
             and result["verifier_environment_mode"] == "separate" and result["finished_at"]
             and type(reward) in (float, int) and 0 <= reward <= 1,
             "Archived trial has no valid independent verifier result")
    return reward


def _validate_archive(folder, trial, proof, hosted_path):
    base = proof["base_commit"]
    lock_path = folder / "lock.json"
    if lock_path.exists():
        _require(_lock(_read(lock_path), proof) == hosted_path, "Archived and Hub locks disagree")
    run = _read(folder / "result.json")
    reward = _validate_result(run, proof, hosted_path)
    if trial.result is not None:
        _require(_validate_result(trial.result, proof, hosted_path) == reward, "Hub and archived results disagree")
    if trial.rewards is not None:
        _require(trial.rewards.get("reward") == reward, "Hub and archived rewards disagree")
    report = _read(folder / "verifier/improvement.json")
    proposal = folder / "artifacts/app/proposal"
    _require(report["base_commit"] == base and report["reward"] == reward
             and (proposal / "base_commit.txt").read_text().strip() == base,
             "Proposal or verifier does not match the selected dev baseline")

    # Never export model configuration, storage grants, machine paths or logs.
    return dict(id=proof["trial_id"], config={"job_id": proof["job_id"]}, task_name=TASK,
                finished_at=datetime.fromisoformat(run["finished_at"]).isoformat(),
                exception_info=None, reward_valid=True, verifier_environment_mode="separate",
                verifier_result={"rewards": {"reward": reward}})


async def _import(trial_id, base, out):
    from tools import trial_archive

    with TemporaryDirectory(prefix=".hub-trial-", dir=out.parent) as temp:
        archive, folder = Path(temp) / "trial.tar.gz", Path(temp) / "raw"
        async with _client() as client:
            trial, proof, hosted_path = await _resolve(client, trial_id, base)
            await trial_archive.download_archive(client, trial_id, archive)
        trial_archive.extract_trial(archive, folder)
        result = _validate_archive(folder, trial, proof, hosted_path)
        out.mkdir(mode=0o700)
        try:
            (out / "result.json").write_text(json.dumps(result, allow_nan=False) + "\n")
            (folder / "artifacts").rename(out / "artifacts")
            (folder / "verifier").rename(out / "verifier")
        except BaseException:
            shutil.rmtree(out)
            raise
        return proof


def import_trial(trial_id: str, base: str, out: Path) -> dict:
    """Stage a single authorized trial. Independent host review is still required."""
    trial_links.identifier(trial_id)
    _require(isinstance(base, str) and re.fullmatch("[0-9a-f]{40}", base), "Expected a full dev commit")
    _require(not out.exists() and not out.is_symlink(), "Choose a new output directory for the trial")
    try:
        return asyncio.run(_import(trial_id, base, out))
    except TrialError:
        raise
    except Exception:
        # Do not expose HTTP errors, signed download URLs or untrusted JSON.
        raise TrialError("Could not verify the Harbor trial. Check the Hub login, access and archive.") from None
