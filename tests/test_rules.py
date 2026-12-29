"""Rule catalog checks. Exercise future edits without binding tests to V0 IDs."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from tools.rules import catalog_digest, catalog_status, diff, validate


class CatalogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "candidate"
        self.base = Path(tmp.name) / "base"
        self.sub = self.root / "submission"
        self.sub.mkdir(parents=True)
        self.file = self.root / "rules" / "catalog.json"
        self.file.parent.mkdir()
        # Simply importing the fixture would fail. The parser must not execute it.
        (self.sub / "predict.py").write_text(
            "raise RuntimeError('do not import')\n\ndef predict():\n    return 1\n")
        (self.sub / "data.json").write_bytes(b"[1]")
        rule = {
            "id": "R101", "name": "constant", "when": "testing",
            "basis": "test fixture", "limits": "fixed output",
            "code": {"predict.py": ["predict"]}, "depends_on": [],
            "tables": [{"path": "data.json", "sha256": hashlib.sha256(b"[1]").hexdigest(),
                        "source": "test authors", "method": "hand estimate"}],
        }
        self.first = rule
        self.rows = [rule]
        self.save()
        shutil.copytree(self.root, self.base)

    def save(self):
        self.file.write_text(json.dumps({"version": 1, "rules": self.rows}))

    def invalid(self, pattern):
        self.save()
        with self.assertRaisesRegex(ValueError, pattern):
            validate(self.root)

    def test_checked_in_catalog(self):
        root = Path(__file__).resolve().parents[1]
        index = validate(root, allow_stale=True)
        self.assertIsInstance(index, dict)

    def test_without_catalog_even_when_the_rules_directory_is_missing(self):
        self.file.unlink()
        self.file.parent.rmdir()
        self.assertIsNone(catalog_digest(self.root))
        self.assertEqual(validate(self.root), {})
        self.assertEqual(diff(self.base, self.root), {"added": [], "modified": [], "removed": []})
        self.assertEqual(diff(self.root, self.base), {"added": [], "modified": [], "removed": []})
        (self.sub / "data.json").write_text('{"dup": 1, "dup": 2}')
        with self.assertRaisesRegex(ValueError, "Duplicate JSON"):
            validate(self.root)

    def test_only_identical_catalog_can_be_outdated(self):
        (self.sub / "predict.py").write_text("from other import solve\n")
        (self.sub / "other.py").write_text("def solve(): return 0\n")
        (self.sub / "data.json").unlink()
        index = validate(self.root, allow_stale=True)
        self.assertEqual(catalog_status(catalog_digest(self.root), index), "stale")
        self.assertFalse(any(diff(self.base, self.root).values()))
        self.first["name"] = "edited"
        self.save()
        with self.assertRaisesRegex(ValueError, "missing symbol"):
            diff(self.base, self.root)
        self.first["depends_on"] = ["R999"]
        self.save()
        with self.assertRaisesRegex(ValueError, "missing dependency"):
            validate(self.root, allow_stale=True)

    def test_unregistered_json_does_not_require_new_rule_ids(self):
        (self.sub / "extra.json").write_text('{"weight": 1}')
        self.assertFalse(any(diff(self.base, self.root).values()))
        self.first["name"] = "edited"
        self.save()
        with self.assertRaisesRegex(ValueError, "Undocumented JSON"):
            diff(self.base, self.root)

    def test_no_import_and_comment_only_change(self):
        src = self.sub / "predict.py"
        src.write_text("# note\n" + src.read_text())
        self.assertEqual(diff(self.base, self.root), {"added": [], "modified": [], "removed": []})

    def test_change_to_function_with_unchanged_catalog(self):
        src = self.sub / "predict.py"
        src.write_text(src.read_text().replace("return 1", "return 0"))
        self.assertEqual(diff(self.base, self.root)["modified"], ["R101"])

    def test_rule_added_modified_and_removed(self):
        self.first["name"] = "new name"
        self.save()
        self.assertEqual(diff(self.base, self.root)["modified"], ["R101"])
        self.first["id"] = "R123"
        self.save()
        self.assertEqual(diff(self.base, self.root),
                         {"added": ["R123"], "removed": ["R101"], "modified": []})

    def test_moved_symbol_and_valid_dependency(self):
        lib = self.sub / "lib"
        lib.mkdir()
        (lib / "helpers.py").write_text("X, Y = 1, 2\nclass Helper: pass\n")
        self.rows.append({**self.first, "id": "R102", "depends_on": ["R101"], "tables": [],
                          "code": {"lib/helpers.py": ["X", "Y", "Helper"]}})
        self.save()
        self.assertEqual(diff(self.base, self.root)["added"], ["R102"])
        self.first["depends_on"] = ["R102"]
        self.invalid("cycle")

    def test_missing_dependency(self):
        self.first["depends_on"] = ["R999"]
        self.invalid("missing dependency")

    def test_missing_code(self):
        self.first["code"] = {"predict.py": ["deleted"]}
        self.invalid("missing symbol")

    def test_invalid_fields(self):
        for field, value in (("id", "untrusted!"), ("limits", ""), ("basis", None),
                             ("code", []), ("depends_on", [[1]]), ("tables", [None])):
            with self.subTest(field=field):
                self.rows[0] = {**self.first, field: value}
                self.invalid("Invalid rule catalog")

    def test_dupes(self):
        self.rows.append(self.first)
        self.invalid("Duplicate ID")
        self.file.write_text('{"version":1,"version":1,"rules":[]}')
        with self.assertRaisesRegex(ValueError, "Duplicate JSON key"):
            validate(self.root)

    def test_untrusted_code_path(self):
        self.first["code"] = {"../predict.py": ["fn"]}
        self.invalid("Unsafe")
        self.first["code"] = {"predict.py": ["predict"]}
        (self.sub / "predict.py").rename(self.root / "original.py")
        (self.sub / "predict.py").symlink_to(self.root / "original.py")
        self.invalid("Links")

    def test_unverified_or_undocumented_table(self):
        (self.sub / "data.json").write_text("[2]")
        self.invalid("SHA-256 mismatch")
        self.first["tables"][0]["source"] = ""
        self.invalid("missing table provenance")
        del self.first["tables"]
        self.invalid("Undocumented JSON")

    def test_manifest_size_and_syntax(self):
        self.file.write_bytes(b" " * (256 * 1024 + 1))
        with self.assertRaisesRegex(ValueError, "256 KiB"):
            validate(self.root)
        (self.sub / "predict.py").write_text("def broken(")
        self.invalid("Invalid rule catalog")


if __name__ == "__main__":
    unittest.main()
