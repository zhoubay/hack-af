"""Check the cached baseline and dependencies without starting an agent."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
from tools import dev_branch


def probe(*command):
    # Do not forward provider or GitHub tokens or show raw diagnostics containing URLs.
    allow = {"PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "DOCKER_CONFIG", "DOCKER_CONTEXT",
             "DOCKER_HOST", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH", "XDG_RUNTIME_DIR",
             "NO_PROXY", "SSL_CERT_FILE"}
    env = {key: val for key, val in os.environ.items() if key in allow}
    env.update(GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1",
               HARBOR_TELEMETRY="0", LITELLM_LOCAL_MODEL_COST_MAP="True", PYTHONDONTWRITEBYTECODE="1")
    try:
        result = subprocess.run(command, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=45)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode == 0:
        return result.stdout.decode("utf-8", errors="replace").strip()
    return None


def sqlite_available():
    try:
        import sqlite3
    except ImportError:
        return False
    return hasattr(sqlite3.Connection, "deserialize")


def check(branch, trial):
    errors = []

    def require(ok, label, remedy):
        print(f"OK    {label}" if ok else f"FAIL  {label}. {remedy}")
        if not ok:
            errors.append(label)

    require(sys.version_info >= (3, 11) and sqlite_available(),
            "Python 3.11+ with SQLite deserialize", "Select a compatible Python interpreter.")
    ref = dev_branch.ref(branch)
    oid = probe("git", "--no-replace-objects", "show-ref", "--verify", "--hash", ref)
    found = bool(re.fullmatch("[0-9a-f]{40}", oid or ""))
    require(found, f"Cached {branch}" + (f" {oid}" if found else ""),
            "Check Git and the selected branch. Fetch your trusted remote first.")
    if branch == dev_branch.DEFAULT and "upstream" in (probe("git", "remote") or "").splitlines():
        print("NOTE  For a fork with the project at upstream, use --branch upstream/dev.")
    require(probe("sha256sum", "-c", "--quiet", "benchmark.sha256") is not None,
            "Public kit checksums", "Check GNU coreutils and run make kit in a trusted checkout.")
    if trial:
        print("NOTE  Remote Docker requires shared checkout, output and temporary directories "
              "at identical absolute paths. Bind mounts are not tested.")
        if any(probe(cmd, "--version") is None for cmd in ("make", "tar")):
            print("NOTE  Install GNU Make and tar to build the images with make setup.")
        version = probe("harbor", "--version") or ""
        require(bool(re.fullmatch(r"\d+\.\d+\.\d+", version)),
                "Harbor CLI", "Activate the Harbor environment described in docs/improve.md.")
        if version and version != "0.31.0":
            print("NOTE  This project was tested with Harbor 0.31.0.")
        compose = probe("docker", "compose", "version", "--short") or ""
        require(bool(re.match(r"^v?(?:[2-9]|\d{2,})\.", compose)),
                "Docker Compose v2+", "Check the Compose plugin in your Docker CLI.")
        daemon = probe("docker", "info", "--format", "{{.OSType}}")
        require(daemon == "linux", "Linux Docker daemon",
                "Check docker info and access to the local Docker service.")
        if daemon == "linux":
            images = probe("docker", "image", "inspect", "--format", "{{.Os}}/{{.Architecture}}",
                           "hack-af-runner:rc1", "hack-af-scorer:rc1")
            require((images or "").splitlines() == ["linux/amd64"] * 2,
                    "Default runner and scorer images for linux/amd64", "Run make setup.")
    if errors:
        print("See docs/improve.md or docs/improve.zh-CN.md for setup steps.")
    elif trial:
        print(f"Next  bin/hack-af improve --branch {branch} --agent oracle")
    else:
        print(f"Next  bin/hack-af improve --branch {branch} --no-fetch --prepare-only")
    return 1 if errors else 0


def main():
    parser = argparse.ArgumentParser(prog="hack-af doctor", description=__doc__)
    parser.add_argument("--branch", "--main", default=dev_branch.DEFAULT,
                        help="Cached remote/dev (default origin/dev) or dev. Use main only for replay.")
    parser.add_argument("--trial", action="store_true",
                        help="Also check Harbor, the configured Docker service and local images")
    args = parser.parse_args()
    try:
        return check(args.branch, args.trial)
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
