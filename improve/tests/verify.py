"""Re-measure a Harbor artifact in a separate environment on public data."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from feedback import BASE, DATA, MANIFEST, compare
from finish import capture


def verify(proposal, logs):
    if os.geteuid() != 0:
        raise RuntimeError("The verifier requires root to drop prediction privileges")
    pin = json.loads(MANIFEST.read_text())
    logs.mkdir(parents=True, exist_ok=True)
    logs.chmod(0o755)
    with TemporaryDirectory() as tmp:
        source = Path(tmp)
        try:
            for name, data in capture(proposal, pin).items():
                path = source / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            report = compare(pin, BASE, source, DATA, pin["limit"], verifier=True)
        except ValueError as error:
            report = {"base_commit": pin["base_commit"], "official": False, "status": "rejected",
                      "error": str(error)[:250], "reward": 0.0}
    (logs / "improvement.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    (logs / "reward.txt").write_text(str(report["reward"]) + "\n")


if __name__ == "__main__":
    # The verifier alone needs to read the development references.
    # Lock the image directory above the read-only development mount.
    DATA.parent.chmod(0o700)
    verify(Path("/app/proposal"), Path("/logs/verifier"))
