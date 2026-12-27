"""Check the portable HTML view without a browser or external packages."""
from base64 import b64encode
from hashlib import sha256
from html import escape
import re
from unittest import TestCase

from tools.timeline import render


def version(index=0, kind="baseline", panel="dev12-a", score=0.18):
    return {
        "commit": str(index) * 40, "parents": ["a" * 40] if index else [],
        "subject": f"Change {index}", "date": "2026-12-01T10:00:00+00:00",
        "contributors": ["A. Author", "R. Reviewer"], "prs": [23],
        "rules": {"added": ["R001"], "modified": [], "removed": []},
        "submission_sha256": "b" * 64, "kind": kind, "score": score,
        "panel": panel, "number": index if kind in ("baseline", "record") else None,
        "delta": None if kind != "record" else 0.01,
        "valid_rate": 1.0 if score is not None else None,
    }


class TimelineTests(TestCase):
    def test_single_baseline_and_unscored_maintenance(self):
        page = render({"versions": [version(), version(1, "unscored", None, None)]})
        self.assertLess(page.index("Change 1"), page.index("Change 0"))
        self.assertIn("Baseline #0", page)
        self.assertIn("1 unscored", page)
        self.assertIn("One evaluation", page)
        self.assertNotIn("<polyline", page)
        for term in ("R001", "PR #23", "R. Reviewer", "b" * 64, "0" * 40):
            self.assertIn(term, page)

    def test_panel_isolation_and_numeric_zero(self):
        rows = [version(score=0), version(1, "baseline", "dev3-b"),
                version(2, "record", score=0.01)]
        page = render({"versions": rows})
        self.assertEqual(page.count("<polyline"), 1)
        self.assertEqual(page.count("<circle "), 2)
        self.assertIn("0.000000", page)
        self.assertIn("0.010000</strong> best", page)
        self.assertIn("0.180000</strong> best", page)
        self.assertIn("+0.010000 vs prior best", page)
        self.assertEqual(page.count("One evaluation"), 1)

    def test_no_scores_and_non_record(self):
        self.assertIn("No development scores", render({"versions": []}))
        page = render({"versions": [version(kind="evaluated")]})
        self.assertIn("No record yet", page)

    def test_multiple_panels_share_one_credit_and_keep_independent_trends(self):
        first = version()
        second = version(1, "evaluated", score=.17)
        first["evaluations"] = [version(), version(panel="dev100-b", score=.24)]
        second["evaluations"] = [version(1, "evaluated", score=.17),
                                 version(1, "record", "dev100-b", .25)]
        page = render({"versions": [first, second]})
        self.assertEqual(page.count("<article "), 2)
        self.assertEqual(page.count("A. Author"), 2)
        self.assertIn("2 commits · 0 unscored · 2 development panels", page)
        self.assertEqual(page.count("<polyline"), 2)
        self.assertEqual(page.count("<circle "), 4)
        self.assertIn("0.180000</strong> best", page)
        self.assertIn("0.250000</strong> best", page)
        self.assertIn('data-kind="evaluated record"', page)
        self.assertIn("Record #1", page)
        self.assertIn("0.170000", page)
        self.assertIn("0.240000", page)

    def test_untrusted_text_is_inert_and_script_hash_is_valid(self):
        value = """</option></script><script>alert("x")</script><img src=x>"""
        row = version(panel=value)
        row.update(subject=value, contributors=[value], ignored="private annotation")
        page = render({"versions": [row]})
        self.assertIn(escape(value), page)
        self.assertNotIn("private annotation", page)
        self.assertNotIn("<img", page)
        self.assertEqual(page.count("<script"), 1)
        script = re.search(r"<script>(.*?)</script>", page, re.S)[1]
        digest = b64encode(sha256(script.encode()).digest()).decode()
        self.assertIn(f"script-src 'sha256-{digest}'", page)
        self.assertIn("default-src 'none'", page)
        self.assertNotIn("innerHTML", page)
