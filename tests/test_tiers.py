"""Exercise tier selection and paired reports without executing any submission."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_paired import case, write_report
from tools import compare, tiers


def row(i, change=0):
    return {"id": f"case{i:04d}", "base_score": 0.5, "candidate_score": 0.5 + change,
            "delta": change, "base_status": "ok", "candidate_status": "ok"}


class TierTests(unittest.TestCase):
    def run_cli(self, *args):
        command = ["compare.py", "--base", "main", "--out", "unused", *args]
        with patch("sys.argv", command), patch.object(compare, "run", return_value=0) as run, \
                redirect_stderr(StringIO()):
            try:
                return compare.main(), run.call_args
            except SystemExit as error:
                return error.code, run.call_args

    def test_cli_preserves_quick_default_and_custom_limits(self):
        for args, count in [((), 12), (("--limit", "72"), 72), (("--tier", "quick"), 12),
                            (("--tier", "extended"), 100), (("--tier", "full"), 1000)]:
            with self.subTest(args=args):
                status, called = self.run_cli(*args)
                self.assertEqual(status, 0)
                self.assertEqual(called.args[0].limit, count)
        for args in [("--tier", "private"), ("--tier", "full", "--limit", "12")]:
            self.assertEqual(self.run_cli(*args), (2, None))

    def test_reversal_and_invalid_output_even_if_prefix_stays_positive(self):
        rows = [row(i, 0.25 if i < 12 else -0.01) for i in range(100)]
        rows[-1].update(candidate_status="timeout", candidate_score=0, delta=-0.5)
        report = tiers.breakdown(rows)
        self.assertGreater(report["cumulative"][-1]["delta"], 0)
        added = report["increments"][1]
        self.assertEqual((added["first"], added["last"]), (13, 100))
        self.assertEqual((added["base_valid"], added["candidate_valid"]), (88, 87))
        self.assertEqual(added["losses"], 88)
        self.assertTrue(report["mixed_direction"])
        self.assertIn("Mixed results", tiers.markdown(report))
        self.assertNotIn("case0000", tiers.markdown(report))

    def test_incomplete_reordered_or_duplicate_rows_are_rejected(self):
        for rows in [[], [row(3), row(2)], [row(2), row(2)], [row(i) for i in range(1001)]]:
            with self.assertRaises(ValueError):
                tiers.breakdown(rows)

    def test_full_comparison_scores_each_side_once_and_preserves_failure_policy(self):
        # Replace only the inputs and Docker boundary. Exercise the actual pair
        # reader, size checks, summary, JSON encoding and exit status.
        images = ["sha256:" + c * 64 for c in "12"]
        plan = {"sources": {side: {"commit": c * 40, "submission_sha256": c * 64}
                            for side, c in zip(compare.SIDES, "ac")},
                "candidate_parents": ["a"*40, "b"*40], "rules": {"modified": []}}
        sample = [SimpleNamespace(id=f"case{i:04d}", sequence="A" * 70) for i in range(1000)]
        calls = []

        def synthetic(source, meta, cases, out, **options):
            calls.append((out.name, len(cases)))
            rows = []
            for i, item in enumerate(cases):
                if out.name == "base":
                    rows.append(case(item.id, 0.5))
                elif i == 999:
                    rows.append(case(item.id, 0, "timeout"))
                else:
                    rows.append(case(item.id, 0.6 if i < 12 else 0.4))
            write_report(out, rows, plan["sources"][out.name]["submission_sha256"])

        with TemporaryDirectory() as temp, \
                patch.object(compare, "prepare", side_effect=lambda *a: plan.copy()), \
                patch.object(compare.install_dev, "install"), \
                patch.object(compare.install_dev, "INDEX", "b"*64), \
                patch.object(compare.public, "development_sample", side_effect=lambda dev, n:
                             ({"version": "fixture"}, sample[:n])), \
                patch.object(compare.contest, "evaluate", side_effect=synthetic), \
                patch.object(compare, "image_id", side_effect=lambda value: value), \
                redirect_stdout(StringIO()):
            for count, tier, sizes in [(12, "quick", [12]), (72, "custom", [12, 60]),
                                       (100, "extended", [12, 88]), (1000, "full", [12, 88, 900])]:
                with self.subTest(tier=tier):
                    calls.clear()
                    out = Path(temp) / tier
                    args = SimpleNamespace(repo=Path(temp), base="main", candidate="HEAD",
                                           require_head=None, runner_image=images[0],
                                           scorer_image=images[1], check_only=False, limit=count, out=out)
                    self.assertEqual(compare.run(args), int(count == 1000))
                    self.assertEqual(calls, [("base", count), ("candidate", count)])
                    data = json.loads((out / "comparison.json").read_text())
                    self.assertEqual(data["tier"], tier)
                    self.assertEqual(len(data["scores"]["cases"]), count)
                    self.assertEqual(data["review_required"], count == 1000)
                    info = data["breakdown"]
                    self.assertEqual([g["total_cases"] for g in info["increments"]], sizes)
                    self.assertEqual(info["mixed_direction"], count > 12)
                    self.assertAlmostEqual(info["cumulative"][-1]["delta"],
                                           data["scores"]["delta"]["reward"])
                    self.assertIn(f"**{tier}**", (out / "comparison.md").read_text())
                    if count == 1000:
                        self.assertEqual(data["scores"]["regressions"], ["case0999"])
                        self.assertLess((out / "comparison.json").stat().st_size, 2**20)
