"""Measure the trusted Docker runtimes, independently of builder timestamps."""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys


def contents(role):
    """Run inside a freshly built image without mounting any submitted files."""
    required = ("/entrypoint.py", "/tmp/requirements.txt") if role == "runner" else (
        "/usr/local/bin/TMalign", "/tests/test.sh", "/opt/af/evaluator/scoring.py")
    if not all(Path(p).is_file() for p in required):
        raise ValueError("Incomplete scoring image")
    # Include actual Python/NumPy, native libraries, entry point and scorer.
    # pip writes timestamped caches. Their source and extension modules are
    # covered below, as are the pinned base image and build recipes in round.json.
    return _digest(("/usr/local", "/usr/lib", "/opt/af", "/tests", "/entrypoint.py", "/tmp/requirements.txt"))


def _digest(roots):
    digest = sha256()
    for root in roots:
        path = Path(root)
        for p in sorted(path.rglob("*")) if path.is_dir() else [path]:
            if "__pycache__" in p.parts:
                continue
            if p.is_symlink():
                value = str(p.readlink())
            elif p.is_file():
                value = sha256(p.read_bytes()).hexdigest()
            else:
                continue
            # Both evaluator containers use a read-only root. Git archives
            # and working trees can differ in their otherwise inert write bits.
            mode = p.lstat().st_mode & ~0o222
            digest.update(json.dumps([str(p), mode, value]).encode() + b"\n")
    return digest.hexdigest()


def _inspect(role, image):
    info, = json.loads(subprocess.check_output(["docker", "image", "inspect", image], timeout=30))
    if (info["Id"] != image or (info["Os"], info["Architecture"]) != ("linux", "amd64")):
        raise ValueError("Unexpected image or platform")
    result = subprocess.check_output([
        "docker", "run", "--rm", "-i", "--pull=never", "--network=none", "--read-only",
        "--cap-drop=ALL", "--security-opt=no-new-privileges", "--user=65534:65534",
        "--pids-limit=64", "--memory=512m", "--cpus=1", "--entrypoint=python",
        image, "-IB", "-", role,
    ], input=Path(__file__).read_bytes(), timeout=90).decode("ascii").strip()
    if not re.fullmatch("[0-9a-f]{64}", result):
        raise ValueError("Missing image content digest")
    config = json.dumps(info["Config"], sort_keys=True, allow_nan=False).encode()
    return dict(image=image, runtime_sha256=sha256(config + b"\n" + result.encode()).hexdigest())


def measure(runner, scorer):
    try:
        return dict(runner=_inspect("runner", runner), scorer=_inspect("scorer", scorer))
    except (OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError):
        # Image introspection is an optimization. Keep a fresh comparison available.
        return None


if __name__ == "__main__":
    print(contents(sys.argv[1]))
