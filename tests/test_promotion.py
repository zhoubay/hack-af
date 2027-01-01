"""Use synthetic paired data and GitHub metadata. No model, Docker or network."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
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
