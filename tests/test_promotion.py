"""Use synthetic paired data and GitHub metadata. No model, Docker or network."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from textwrap import dedent
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_paired import case, write_report
from tools import compare


class PromotionTests(unittest.TestCase):
    def test_score_output_is_exclusive_to_pr_promotions(self):
        with TemporaryDirectory() as temp:
            output = Path(temp) / "step-output"
            with self.assertRaisesRegex(ValueError, "Full PR promotion"):
                compare.run(SimpleNamespace(promotion=False, score_output=output))
            self.assertFalse(output.exists())

    def test_requires_fresh_full_measurements_of_merge(self):
        with TemporaryDirectory() as temp, patch.object(compare, "prepare") as prepare:
            args = dict(limit=1000, require_head="b" * 40, promotion=True, check_only=False, out=Path(temp) / "out")
            for invalid in ({"limit": 12}, {"limit": 100}, {"limit": 999}, {"require_head": None},
                            {"check_only": True}):
                with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "exact PR merge"):
                    compare.run(SimpleNamespace(**{**args, **invalid}))
            prepare.assert_not_called()

    def test_gate_distinguishes_real_gains_from_prefix_gains_and_failures(self):
        sample = [SimpleNamespace(id=f"case{i:04d}", sequence="A" * 70) for i in range(1000)]
        images = ["sha256:" + c * 64 for c in "12"]
        plan = {"sources": {k: {"commit": c * 40, "submission_sha256": c * 64}
                            for k, c in zip(compare.SIDES, "ac")},
                "candidate_parents": ["a"*40, "b"*40], "rules": {"modified": []}}

        def evaluate(source, meta, cases, out, **options):
            rows = []
            for i, item in enumerate(cases):
                if out.name == failed_side and i == 999:
                    rows.append(case(item.id, 0, "timeout"))
                else:
                    score = 0.5 if out.name == "base" else prefix if i < 100 else tail
                    rows.append(case(item.id, score))
            write_report(out, rows, plan["sources"][out.name]["submission_sha256"])

        with TemporaryDirectory() as temp, redirect_stdout(StringIO()), \
                patch.object(compare, "prepare", side_effect=lambda *a: plan.copy()), \
                patch.object(compare.install_dev, "install"), patch.object(compare.install_dev, "INDEX", "b"*64), \
                patch.object(compare.public, "development_sample", return_value=({"version": "fixture"}, sample)), \
                patch.object(compare.contest, "evaluate", side_effect=evaluate), \
                patch.object(compare, "image_id", side_effect=lambda value: value):
            for i, (prefix, tail, failed_side, allowed) in enumerate([
                    (0.7, 0.45, None, False), (0.5, 0.5, None, False), (0.5, 0.6, "candidate", False),
                    (0.5, 0.6, "base", False), (0.4, 0.6, None, True), (0.5, 0.500000001, None, True)]):
                with self.subTest(prefix=prefix, tail=tail, failed=failed_side):
                    out = Path(temp) / str(i)
                    output = Path(temp) / f"step-{i}"
                    output.write_text("existing=value\n")
                    args = SimpleNamespace(repo=Path(temp), base="a"*40, candidate="c"*40, promotion=True,
                                           require_head="b"*40, runner_image=images[0], scorer_image=images[1],
                                           check_only=False, limit=1000, out=out, score_output=output)
                    self.assertEqual(compare.run(args), int(not allowed))
                    data = json.loads((out / "comparison.json").read_text())
                    self.assertIs(data["promotion_passed"], allowed)
                    self.assertIs(data["review_required"], not allowed)
                    self.assertNotIn("advisory", (out / "comparison.md").read_text())
                    existing, label = output.read_text(encoding="utf-8").splitlines()
                    self.assertEqual(existing, "existing=value")
                    base, candidate = (data["scores"][k]["reward"] for k in compare.SIDES)
                    change = "+9e-10" if tail == 0.500000001 else f"{candidate - base:+.7f}"
                    self.assertEqual(label, f"score=Full 1000 · TM {base:.7f} → {candidate:.7f} ({change})"
                                     f" · valid {1000 - (failed_side == 'base')} → "
                                     f"{1000 - (failed_side == 'candidate')} · dev aaaaaaa")


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        source = (compare.ROOT / ".github/workflows/promotion-integrity.yml").read_text(encoding="utf-8")
        self.assertIn("pull_request_target:", source)
        self.assertIn("permissions: {}", source)
        self.assertIn("github.ref == 'refs/heads/dev'", source)
        self.assertEqual(source.count(": write"), 1)
        self.assertIn("statuses: write", source)
        for unsafe in (" uses:", "git checkout", "secrets.", "artifacts/", "eval(", "exec("):
            self.assertNotIn(unsafe, source)
        script = source.split("python3 -IB - <<'PY'\n")[1].split("\n          PY")[0]
        self.assertNotIn("${{", script)
        self.script = compile(dedent(script), "promotion-integrity.yml", "exec")
        self.base, self.head, self.merge = ("a"*40, "b"*40, "c"*40)
        self.env = {"GITHUB_SHA": self.base, "HEAD_SHA": self.head, "PR_NUMBER": "27"}

    def run_guard(self, *, program=True, workflows=False, evaluator=False, records=None, stale=None):
        calls = []
        root = "repos/zhoubay/hack-af/"
        reads = 0

        def fake(cmd, timeout):
            nonlocal reads
            self.assertEqual(cmd[:2], ["gh", "api"])
            self.assertTrue(cmd[2].startswith(root))
            path = cmd[2][len(root):]
            if path == "statuses/" + self.head:
                self.assertEqual(cmd[3:6], ["-f", "context=Trusted promotion workflow", "-f"])
                calls.append(cmd[6])
                return "{}"
            if path == "pulls/27":
                reads += 1
                return json.dumps(dict(number=27, state="open", mergeable=True,
                                       base=dict(repo=dict(full_name="zhoubay/hack-af"), ref="dev"),
                                       head=dict(sha="e"*40 if stale == "head" and reads > 1 else self.head),
                                       merge_commit_sha="e"*40 if stale == "merge" and reads > 1 else self.merge))
            if path == "git/ref/heads/dev":
                tip = "e"*40 if stale == "base" and reads > 1 else self.base
                return json.dumps(dict(ref="refs/heads/dev", object=dict(type="commit", sha=tip)))
            if path.startswith("git/commits/"):
                oid = path.split("/")[-1]
                self.assertIn(oid, (self.base, self.merge))
                parents = ["e"*40, self.head] if stale == "parents" else [self.base, self.head]
                return json.dumps(dict(sha=oid, tree=dict(sha="1"*40 if oid == self.base else "2"*40),
                                       parents=[dict(sha=p) for p in parents]))
            self.assertTrue(path.startswith("git/trees/"))
            oid = path.split("/")[-1]
            tree = {"1": {"submission": "5", ".github": "3"},
                    "2": {"submission": "6" if program else "5", ".github": "4"},
                    "3": {"workflows": "7"}, "4": {"workflows": "8" if workflows else "7"},
                    "a": {"experiments": "1", "rounds": "2"},
                    "b": {"experiments": "1", "rounds": "2", records: "9"}}[oid[0]]
            if "submission" in tree:
                tree.update({"benchmark": "1", "benchmark.sha256": "2", "Makefile": "3",
                             "records": "a" if oid[0] == "1" or not records else "b",
                             "tools": "4" if evaluator and oid[0] == "2" else "5"})
            return json.dumps(dict(sha=oid, truncated=stale == "truncated",
                                   tree=[dict(path=k, mode="040000", sha=v*40) for k, v in tree.items()]))

        protected = program or records in ("experiments", "rounds")
        allowed = stale is None and not (protected and (workflows or evaluator))
        with patch.dict(os.environ, self.env, clear=True), patch("subprocess.check_output", side_effect=fake), \
                patch("time.sleep"):
            if allowed:
                exec(self.script, {})
            else:
                with self.assertRaises(ValueError):
                    exec(self.script, {})
        self.assertEqual(calls, ["state=pending", "state=success" if allowed else "state=failure"])

    def test_isolate_prediction_and_workflow_changes(self):
        self.run_guard()
        self.run_guard(program=False, workflows=True)
        self.run_guard(program=True, workflows=True)
        self.run_guard(program=True, evaluator=True)
        self.run_guard(program=False, evaluator=True)
        self.run_guard(program=False, workflows=False)
        for records in ("experiments", "rounds", "credits"):
            self.run_guard(program=False, records=records)
            self.run_guard(program=False, records=records, evaluator=True)
            self.run_guard(program=False, records=records, workflows=True)

    def test_fail_closed_on_stale_or_incomplete_metadata(self):
        for stale in ("head", "merge", "base", "parents", "truncated"):
            with self.subTest(stale=stale):
                self.run_guard(stale=stale)
