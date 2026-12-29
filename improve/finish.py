"""Package the agent's proposal for Harbor. The verifier repeats every check."""
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from evaluator.submission import freeze_submission
from improve_contract import CATALOG, PIN, REPORTS, collect
import rules


def capture(folder, pin):
    files = collect(folder, pin["base_commit"])
    reserved = {name.lower() for name in pin["reserved_tests"]}
    for name in files:
        if name.startswith("tests/"):
            if name.lower() in reserved:
                raise ValueError("Choose new test file names")
            reserved.add(name.lower())
    return files


def finish(repo: Path, proposal: Path, pin: dict):
    if proposal.is_symlink() or any(proposal.iterdir()):
        raise ValueError("Use an empty /app/proposal directory")
    with TemporaryDirectory() as tmp:
        stage = Path(tmp) / "stage"
        stage.mkdir()
        freeze_submission(repo / "submission", stage / "submission")
        (stage / PIN).write_text(pin["base_commit"] + "\n")
        for path in (repo / "rules", repo / "tests"):
            if path.is_symlink():
                raise ValueError("Do not link proposal directories")
        catalog = rules.catalog_digest(repo)
        optional = (CATALOG,) if catalog is not None else ()
        for path in [*(repo / name for name in (*REPORTS, *optional)),
                     *(repo / "tests").glob("test_*.py")]:
            if not path.is_file() or path.is_symlink() or path.stat().st_size > 256 << 10:
                raise ValueError(f"Expected a regular, bounded file at {path}")
            target = stage / path.relative_to(repo)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
        files = capture(stage, pin)
        rules.validate(stage, allow_stale=rules.catalog_digest(stage) == pin["catalog_sha256"])
        for name, data in files.items():
            target = proposal / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as output:
                output.write(data)
    return sorted(files)


if __name__ == "__main__":
    pin = json.loads(Path("/opt/af/base.json").read_text())
    print(json.dumps(finish(Path("/app/repo"), Path("/app/proposal"), pin), indent=2))
