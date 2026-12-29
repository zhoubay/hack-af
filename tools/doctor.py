"""Check the cached baseline and dependencies without starting an agent."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
from tools import dev_branch

WINDOWS_TRIAL = ("Local experiments and live sessions require Linux amd64. Use WSL2 with "
                 "Docker Compose and Harbor, or use bin\\hack-af.cmd contribute plan --level auto "
                 "for a sponsored quick plan or a native Windows review.")


def _windows_kit():
    """Check the tracked public kit without relying on Unix coreutils on PATH."""
    try:
        lines = (ROOT / "benchmark.sha256").read_text(encoding="ascii").splitlines()
        if not lines:
            return False
        for line in lines:
            match = re.fullmatch(r"([a-f0-9]{64})  (benchmark/[A-Za-z0-9_./-]+)", line)
            if not match or ".." in match[2].split("/"):
                return False
            path = ROOT / match[2]
            if path.resolve(strict=True) != path or not path.is_file():
                return False
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != match[1]:
                    return False
        return True
    except (OSError, ValueError, RuntimeError, AttributeError):
        return False


def probe(*command, timeout=45):
    # Do not forward provider or GitHub tokens or show raw diagnostics containing URLs.
    allow = {"PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "DOCKER_CONFIG", "DOCKER_CONTEXT",
             "DOCKER_HOST", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH", "XDG_RUNTIME_DIR",
             "NO_PROXY", "SSL_CERT_FILE"}
    env = {key: val for key, val in os.environ.items() if key in allow}
    env.update(GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1",
               HARBOR_TELEMETRY="0", LITELLM_LOCAL_MODEL_COST_MAP="True", PYTHONDONTWRITEBYTECODE="1")
    try:
        result = subprocess.run(command, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout)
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


def _docker_checks(run):
    """Yield read-only runtime checks. Automatic routing stops at the first gap."""
    compose = run("docker", "compose", "version", "--short") or ""
    yield (bool(re.match(r"^v?(?:[2-9]|\d{2,})\.", compose)),
           "Docker Compose v2+", "Check the Compose plugin in your Docker CLI.")
    daemon = run("docker", "info", "--format", "{{.OSType}}")
    yield daemon == "linux", "Linux Docker daemon", "Check docker info and access to the local Docker service."
    if daemon == "linux":
        images = run("docker", "image", "inspect", "--format", "{{.Os}}/{{.Architecture}}",
                     "hack-af-runner:rc1", "hack-af-scorer:rc1")
        yield ((images or "").splitlines() == ["linux/amd64"] * 2,
               "Default runner and scorer images for linux/amd64", "Run make setup.")


def trial_gap():
    """Short local capability probes for automatic selection. Full checks still gate trials."""
    if sys.platform == "win32":
        return WINDOWS_TRIAL
    if not sys.platform.startswith("linux") or os.uname().machine != "x86_64":
        return "The local experiment requires a Linux amd64 host."
    if sys.version_info < (3, 12) or not sqlite_available():
        return "Use Python 3.12+ with SQLite deserialize for Harbor."

    def quick(*command):
        return probe(*command, timeout=3)

    if quick("git", "rev-parse", "--is-shallow-repository") != "false":
        return "A full Git checkout is unavailable."
    if quick("sha256sum", "--version") is None:
        return "The local checksum tool is unavailable."
    for ok, label, _ in _docker_checks(quick):
        if not ok:
            return f"{label} unavailable or incompatible."
    # Harbor's cold Python import may outlast the short routing timeout.
    # The full trial check runs the CLI and validates its version once.
    if not shutil.which("harbor"):
        return "The Harbor CLI is unavailable."
    return None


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
    if sys.platform == "win32":
        require(_windows_kit(), "Public kit checksums", "Check the tracked benchmark files.")
        if trial:
            require(False, "Windows trial unavailable", WINDOWS_TRIAL)
        elif not errors:
            print("Next  bin\\hack-af.cmd contribute plan --level auto")
        return int(bool(errors))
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
        for check_result in _docker_checks(probe):
            require(*check_result)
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
