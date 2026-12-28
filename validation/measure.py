"""Run with the reviewed main checkout as the only project import path."""
import json
from pathlib import Path
import os
import subprocess
import sys
from tempfile import TemporaryDirectory

root=Path.cwd()
sys.path.insert(0,str(root))
from tools import improve_review, improve_publish

base="7e23f7626a109d05944129c8935b9f4873e74434"
candidate="91b2fe9092696bb637be4484514e0b0095a49867"
patch="b90138f3a54280e7a5ab32554b32b8a63ba4b7d1b8ca06b83041dc9ef4dd714d"
out=root/"build/full"
proposal=Path(__file__).resolve().parent/"proposal"


def check(ok):
    if not ok:
        raise SystemExit("Unexpected revision, proposal or evaluation settings.")


def git(*args):
    return subprocess.check_output(["git",*args],text=True).strip()


def confirm(row):
    check([row["base_commit"],row["candidate_commit"],row["patch_sha256"]]==[base,candidate,patch])
    check(row["rules"]==dict(added=[],modified=["R005"],removed=[]))
    check(row["tier"]=="full")


check(git("rev-parse","HEAD")==base and git("rev-parse","origin/main")==base)
pre=improve_review.review(root,base,proposal,root/"build/static",tier="full",check_only=True)
confirm(pre)
check(pre["total_cases"]==0 and not pre["eligible"])
if sys.argv[1:]==["--static-only"]:
    print("Exact patch verified")
    sys.exit(0)
check(not sys.argv[1:])
subprocess.run(["make","setup"],check=True)
row=improve_review.review(root,base,proposal,out,tier="full")
confirm(row)
check(row["total_cases"]==1000 and row["eligible"]==improve_review.eligible(row))
if row["eligible"]:
    with TemporaryDirectory() as tmp:
        improve_publish._verify_bundle(root,out/"candidate.bundle",Path(tmp),row)
    check(row["delta"]>0 and row["candidate_valid_rate"]==row["base_valid_rate"]==1.0)
    check(row["wins"]+row["ties"]+row["losses"]==1000)
report=dict(row,run_id=os.environ["GITHUB_RUN_ID"],attempt=os.environ["GITHUB_RUN_ATTEMPT"],
            gate_commit=os.environ["GITHUB_SHA"])
print("HACK_AF_FULL_RESULT="+json.dumps(report,separators=(",",":"),allow_nan=False))
with open(os.environ['GITHUB_STEP_SUMMARY'],"a",encoding="utf-8") as f:
    print((out/"review.md").read_text(),file=f)
    print((out/"comparison/comparison.md").read_text(),file=f)
if row["eligible"]:
    print("HACK_AF_FULL_ACCEPTED",flush=True)
else:
    print("HACK_AF_FULL_REJECTED",flush=True)
