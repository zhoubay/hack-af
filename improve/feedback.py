"""Compare two audited predictors on one ID-ordered public development panel."""
import argparse
import json
import os
from pathlib import Path
import signal
import stat
from statistics import fmean
import subprocess
import sys
from tempfile import TemporaryDirectory

from evaluator.cases import digest, read_split
from evaluator.scoring import score_prediction
from evaluator.submission import freeze_submission
from improve_contract import reward
import rules

BASE = Path("/opt/base")
DATA = Path("/data/dev")
MANIFEST = Path("/opt/af/base.json")
MAX_OUTPUT = 2 << 20


def _predict(source, case, work, seed, uid):
    work.mkdir(mode=0o755)
    fasta = work / "sequence.fasta"
    fasta.write_text(f">target\n{case.sequence}\n", encoding="ascii")
    output = work / "output" / "prediction.pdb"
    output.parent.mkdir()
    privileges = {}
    if uid is not None:
        # This case is visible only to root and its dedicated prediction group.
        os.chown(work, 0, uid)
        work.chmod(0o750)
        fasta.chmod(0o644)
        os.chown(output.parent, uid, uid)
        privileges = dict(user=uid, group=uid, extra_groups=[])
    elif os.geteuid() == 0:
        raise RuntimeError("Never run a predictor as root")
    cmd = [sys.executable, "-B", str(source / "predict.py"), "--input", str(fasta),
           "--output", str(output), "--seed", str(seed)]
    env = {"PATH": os.defpath, "HOME": "/tmp", "PYTHONNOUSERSITE": "1",
           "PYTHONHASHSEED": "0", "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"}
    with subprocess.Popen(cmd, cwd=source, env=env, start_new_session=True, **privileges,
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=None if uid is None else subprocess.DEVNULL) as child:
        try:
            if child.wait(timeout=120):
                return {"status": "runtime_error", "score": 0.0}
        except subprocess.TimeoutExpired:
            return {"status": "timeout", "score": 0.0}
        finally:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    try:
        fd = os.open(output, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or uid is not None and info.st_uid != uid):
                return {"status": "output_error", "score": 0.0}
            data = stream.read(MAX_OUTPUT + 1)
    except OSError:
        return {"status": "output_error", "score": 0.0}
    if not 0 < len(data) <= MAX_OUTPUT:
        return {"status": "output_error", "score": 0.0}
    copied = work / "collected.pdb"
    copied.write_bytes(data)
    return score_prediction(copied, case.reference, case.sequence)


def compare(pin, base, candidate, dev, limit, *, verifier):
    if verifier and os.geteuid() != 0:
        raise RuntimeError("Verifier must be able to drop prediction privileges")
    if digest(base / "rules/catalog.json") != pin["catalog_sha256"]:
        raise RuntimeError("Baseline catalog mismatch")
    try:
        meta, cases = read_split(dev, development_limit=limit)
    except ValueError as exc:
        raise RuntimeError("Invalid development panel") from exc
    if len(cases) != limit:
        raise RuntimeError("Incomplete development panel")
    report = {"base_commit": pin["base_commit"], "split": "development", "official": False,
              "dataset": meta["version"], "seed": pin["seed"], "total_cases": limit,
              "rule_changes": rules.diff(base, candidate)}
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        work.chmod(0o755)
        frozen = {key: freeze_submission(path / "submission", work / key)
                  for key, path in (("base", base), ("candidate", candidate))}
        if frozen["base"] != pin["submission_sha256"]:
            raise RuntimeError("Baseline fingerprint mismatch")
        for side, name in enumerate(("base", "candidate")):
            rows = []
            for index, case in enumerate(cases):
                uid = 61000 + side * limit + index if verifier else None
                row = _predict(work / name, case, work / f"{name}-{index}", pin["seed"], uid)
                rows.append({"id": case.id, **row})
            report[name] = {"submission_sha256": frozen[name], "cases": rows,
                            "mean_tm_fixed": fmean(row["score"] for row in rows),
                            "valid_rate": fmean(row["status"] == "ok" for row in rows)}
    a, b = report["base"], report["candidate"]
    report["delta"] = b["mean_tm_fixed"] - a["mean_tm_fixed"]
    report["reward"] = reward(a["mean_tm_fixed"], b["mean_tm_fixed"],
                              a["valid_rate"], b["valid_rate"])
    return report


if __name__ == "__main__":
    pin = json.loads(MANIFEST.read_text())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=pin["limit"])
    args = parser.parse_args()
    if not 1 <= args.limit <= 1000:
        parser.error("Use a limit between 1 and 1000")
    result = compare(pin, BASE, Path("/app/repo"), DATA, args.limit, verifier=False)
    print(json.dumps(result, indent=2, allow_nan=False))
