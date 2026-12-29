"""Build, check and synchronize the private improvement task from a trusted dev checkout."""
import argparse
import asyncio
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import re
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ORG, NAME = "zhoubay", "hack-af-improve"
PACKAGE = "0188f2be-8cce-4924-87ae-64380b4ca7b6"
DEST = dict(organization_name=ORG, name=NAME)
SCRIPTS = {"solution/solve.sh", "tests/test.sh"}


class SyncError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise SyncError(message)


def tag(base):
    require(re.fullmatch("[a-f0-9]{40}", base), "Expected a full dev commit")
    return "0.1.0-g" + base


def checkout(base):
    tag(base)
    for ref in ("HEAD", "refs/remotes/origin/dev"):
        sha = subprocess.check_output(["git", "rev-parse", "--verify", ref], cwd=ROOT, text=True)
        require(sha.strip() == base, "Checkout and origin/dev must match the requested commit")
    dirty = subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=normal"], cwd=ROOT)
    require(not dirty, "Use a clean checkout for the task generator")


def build(out, base):
    from tools import improve_task

    checkout(base)
    improve_task.build(ROOT, base, out)
    card = (ROOT / "improve/hub-readme.md").read_text()
    with (out / "README.md").open("x") as stream:
        stream.write(card.replace("@BASE@", base).replace("@SHORT@", base[:7]))
    return inventory(out, base)[0]


def inventory(task, base):
    from harbor.lint.runner import lint_task
    from harbor.models.task.task import Task
    from harbor.publisher.packager import Packager

    require(version("harbor") == "0.31.0" and version("harbor-framework-client") == "0.11.0",
            "Install the pinned Harbor and client versions")
    require(task.is_dir() and not task.is_symlink() and task.name == NAME, "Unexpected task directory")
    task = task.resolve()
    files = {}
    for path in task.rglob("*"):
        require(not path.is_symlink(), "Unexpected symlink")
        if path.is_dir():
            continue
        name = path.relative_to(task).as_posix()
        stat = path.stat()
        mode = 0o755 if name in SCRIPTS else 0o644
        require(path.is_file() and stat.st_nlink == 1 and stat.st_mode & 0o7777 == mode,
                "Unexpected file type or permissions in task")
        files[name] = sha256(path.read_bytes()).hexdigest()
    require(SCRIPTS | {"README.md"} <= files.keys(), "Missing scripts or task card")
    config = Task(task).config
    pin = json.loads((task / "environment/base.json").read_text())
    metadata = tomllib.loads((task / "task.toml").read_text())["metadata"]
    if "history_sha256" in pin or {"environment/history.py", "environment/history.json"} & files.keys():
        require("environment/history.py" in files and "history_sha256" in pin
                and pin["history_sha256"] == files.get("environment/history.json")
                and json.loads((task / "environment/history.json").read_text())["base_commit"] == base,
                "History does not match the selected baseline")
    require(config.task.name == ORG + "/" + NAME and config.task.version == tag(base)
            and pin["base_commit"] == metadata["base_commit"] == base
            and pin["development_sha256"] == files["environment/dev.tar.gz"]
            and (pin["tier"], pin["limit"], pin["seed"]) == ("quick", 12, 42),
            "Wrong destination, revision or development panel")
    require(config.artifacts == ["/app/proposal"] and config.agent.user == "contestant"
            and config.verifier.environment_mode == "separate"
            and config.environment.network_mode == config.verifier.environment.network_mode == "no-network",
            "Task isolation or artifacts changed")
    require(not lint_task(task), "Harbor lint failed")
    digest, packaged = Packager.compute_content_hash(task)
    require({p.relative_to(task).as_posix() for p in packaged} == files.keys(), "Unexpected package exclusions")
    return digest, files


def check_oracle(jobs, base):
    tag(base)
    trials = list(jobs.glob("*/*/result.json"))
    require(len(trials) == 1, "Expected one Oracle trial")
    trial = json.loads(trials[0].read_text())
    require(trial["exception_info"] is None and trial["reward_valid"] is True, "Oracle failed")
    result = json.loads((trials[0].parent / "verifier/improvement.json").read_text())
    require(result.get("base_commit") == base and result.get("total_cases") == 12
            and result.get("split") == "development" and result.get("seed") == 42
            and result.get("reward") == result.get("delta") == 0, "Unexpected Oracle result")
    a, b = result["base"], result["candidate"]
    rows = a["cases"]
    require(a == b and a["valid_rate"] == 1 and len(rows) == len({r["id"] for r in rows}) == 12
            and all(r["status"] == "ok" and 0 <= r["score"] <= 1 for r in rows),
            "Oracle requires twelve identical valid pairs")


async def private_latest(api):
    acl = await api.get_access(**DEST)
    require(acl.package_id == PACKAGE and acl.owner_organization.name == ORG
            and acl.package_type == "task" and acl.visibility == "private"
            and not acl.direct_public and not acl.public_grants,
            "Expected the existing private improvement task without public access")
    latest = await api.get_version(**DEST, ref="latest")
    require(latest.package_id == PACKAGE and latest.type == "task" and latest.task_name == NAME
            and latest.organization_name == ORG and latest.yanked_at is None,
            "Unexpected latest revision")
    return latest


async def synchronize(api, publish_task, task, base, digest, files, missing):
    """Keep previous tags intact. Only recover a failed write after a full readback."""
    label = tag(base)
    latest = await private_latest(api)
    changed = latest.content_hash != digest
    if changed:
        require(latest.metadata.get("base_commit") != base, "This commit already has different content")
        for ref in (label, "sha256:" + digest):
            try:
                await api.get_version(**DEST, ref=ref)
            except missing:
                continue
            raise SyncError("A previous version already owns this tag or digest. Inspect Hub.")
        try:
            await publish_task(task, tags={label}, visibility="private")
        except Exception:
            # A timeout may come after the registry has already accepted the upload.
            if (await private_latest(api)).content_hash != digest:
                raise
        latest = await private_latest(api)

    require(latest.content_hash == digest and latest.metadata["base_commit"] == base,
            "Hub latest does not match this build")
    for ref in (label, str(latest.revision), "sha256:" + digest):
        item = await api.get_version(**DEST, ref=ref)
        require(item.id == latest.id and item.content_hash == digest, "Hub references disagree")
    remote = [f async for f in api.list_version_files(**DEST, ref=label, page_size="100")]
    require(len(remote) == len(files) and {f.path: f.content_hash for f in remote} == files,
            "Hub file inventory differs from the checked task")
    return dict(revision=latest.revision, version_id=latest.id, package_id=PACKAGE, base=base,
                tag=label, content_hash=digest, visibility="private", file_count=len(files),
                status="published" if changed else "unchanged")


async def publish(task, base, digest):
    from harbor.api.client import api_base_url, create_client
    from harbor.publisher.publisher import Publisher
    from harbor_client.errors import NotFoundError
    from harbor_client.validation import DEFAULT_BASE_URL

    require(api_base_url() == DEFAULT_BASE_URL, "Unexpected Harbor registry")
    actual, files = inventory(task, base)
    require(actual == digest, "The verified build and release differ")
    async with create_client(require_auth=True) as client:
        return await synchronize(client.packages, Publisher().publish_task, task, base,
                                 digest, files, NotFoundError)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for action, path in (("build", "--out"), ("oracle", "--jobs"), ("publish", "--task")):
        sub = actions.add_parser(action)
        sub.add_argument("--base", required=True)
        sub.add_argument(path, type=Path, required=True)
        if action == "publish":
            sub.add_argument("--digest", required=True)
    args = parser.parse_args()
    if args.action == "build":
        print("digest=" + build(args.out, args.base))
    elif args.action == "oracle":
        check_oracle(args.jobs, args.base)
        print("Oracle passed with 12 valid ties")
    else:
        checkout(args.base)
        try:
            result = asyncio.run(publish(args.task, args.base, args.digest))
        except Exception as error:
            # Never print API headers, signed URLs or response bodies in Actions.
            detail = str(error) if isinstance(error, SyncError) else type(error).__name__
            raise SystemExit(f"Hub synchronization failed ({detail}). Check access and remote state before retrying.") from None
        print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
