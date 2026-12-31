"""Pure-stdlib provenance check for submission/ss_counts.json (reproduced from V0-420)."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import verify_ss_counts


class SecondaryStructureCountsTests(unittest.TestCase):
    def test_v0_420_ss_counts_reproduction(self):
        table = verify_ss_counts.ROOT / "submission/ss_counts.json"
        if not table.is_file():
            self.skipTest("submission/ss_counts.json is not present")
        result = verify_ss_counts.verify()
        self.assertEqual(result["cases"], 420)
        self.assertEqual(result["centers"], 67661)
        self.assertEqual(result["centers_by_class"], {"H": 26793, "E": 12864, "C": 28004})
        self.assertEqual(result["selection_order_sha256"], verify_ss_counts.ORDER)
        self.assertEqual(result["table_sha256"], verify_ss_counts.TABLE)
        self.assertLess(result["bytes"], 1 << 20)

    def test_reject_tampered_table_or_order(self):
        with TemporaryDirectory() as tmp:
            wrong = Path(tmp) / "wrong.json"
            wrong.write_bytes(b"{}")
            with self.assertRaises(ValueError):
                verify_ss_counts.verify(table=wrong)
            with patch.object(verify_ss_counts, "TABLE", sha256(b"{}").hexdigest()):
                with self.assertRaisesRegex(ValueError, "public archive"):
                    verify_ss_counts.verify(table=wrong, archive=wrong)
        with patch.object(verify_ss_counts, "ORDER", "0" * 64):
            with self.assertRaisesRegex(ValueError, "sample order"):
                verify_ss_counts.verify()
