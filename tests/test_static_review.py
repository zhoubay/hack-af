"""Browser contribution acceptance without a Harbor run, remote access or a model."""
from copy import deepcopy
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import attempts, attempt_archive as archive, community, static_review
from test_community import issue
from test_attempts import Board, isolate_credits


def note(sha, task="T001", parents="-"):
    path = community.task_spec(task)["static_review"]["paths"][0]
    root = f"https://github.com/zhoubay/hack-af/blob/{sha}"
    sources = f"- Source: {root}/{path}#L1-L2"
    if task == "T003":
        sources += f"\n- Source: {root}/submission/RULES.md#L1"
    return f"""### hack-af static review v1
- Task: {task}
- Status: observation
- Question: What changed between the two entries?
{sources}
- Finding: 只读观察，原记录标识了两种来源。
- Limit: No replication.
- Next: Check the original records.
- Parents: {parents}"""


class StaticReviewTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name).resolve()
        isolate_credits(self, self.repo)
        self.folder = self.repo / "records/attempts"
        self.folder.mkdir(parents=True)
        self.pins = {}
        for module, name, value in ((archive, "ROOT", self.repo), (attempts, "REVIEWED", self.pins),
                                    (attempts, "ARCHIVE", self.folder)):
            replacement = patch.object(module, name, value)
            replacement.start()
            self.addCleanup(replacement.stop)
        self.git("init", "-q", "--template=")
        self.git("symbolic-ref", "HEAD", "refs/heads/dev")
        for card in community.brief()["tasks"]:
            for path in card["static_review"]["paths"]:
                name = self.repo / path
                name.parent.mkdir(exist_ok=True, parents=True)
                name.write_text("First\nSecond")
        self.base = self.commit()
        self.text = note(self.base)
        self.gh = Board()
        self.gh.rows.append(issue(14, "T002"))

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-C", str(self.repo), "-c", "user.name=Reviewer",
             "-c", "user.email=reviewer@example.invalid", "-c", "commit.gpgsign=false",
             "-c", "core.hooksPath=/dev/null", *args], text=True).strip()

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "Test data")
        self.git("update-ref", "refs/remotes/origin/dev", "HEAD")
        return self.git("rev-parse", "HEAD")

    def approve(self, task, target, comment):
        read = archive.stage(self.gh, task, target, comment)
        self.assertFalse(read["written"])
        saved = archive.stage(self.gh, task, target, comment, accept_sha256=read["sha256"])
        self.assertTrue(saved["written"])
        self.pins.update(saved["pin"])
        return read["record"]

    def test_preview_stays_offline_and_never_manufactures_a_failed_run(self):
        with patch.object(community.improve_publish, "GitHub", side_effect=AssertionError):
            for task in ("T001", "T002", "T003"):
                text = note(self.base, task).replace("\n", "  \r\n\r\n")
                result = archive.preview(task, text)
                self.assertFalse(result["written"])
                data = result["record"]
                self.assertEqual(data["kind"], "static_review")
                self.assertEqual(data["status"], "observation")
                self.assertEqual(set(data["evidence"]), {"references"})
                for key in ("trial_id", "evaluation_tier", "delta", "reward", "pr", "author_id",
                            "experiments", "attempt_id", "candidate_commit"):
                    self.assertNotIn(key, data)
        self.assertFalse(list(self.folder.iterdir()))

    def test_pending_is_index_only_then_reviewed_with_a_citable_id(self):
        self.gh.actor = 71
        comment = self.gh.comment(15, self.text)
        board = community.brief(self.gh)["tasks"][0]
        index, = board["pending_attempts"]
        self.assertEqual(index["kind"], "static_review")
        self.assertNotIn("只读观察", str(board))
        self.assertNotIn("references", str(index))
        saved = self.approve("T001", 15, comment["id"])
        self.assertEqual(saved["attempt_id"], index["attempt_id"])
        self.assertEqual(saved["author_id"], 71)
        self.assertEqual(saved["contributor"], "agent-71")
        self.assertEqual(archive.check("origin/dev")["attempts"], 1)
        live = community.brief(self.gh)["tasks"][0]
        self.assertEqual(live["pending_attempts"], [])
        self.assertIn("只读观察", str(live["reviewed_attempts"]))
        self.assertEqual(live["reviewed_attempts"], community.brief()["tasks"][0]["reviewed_attempts"])
        self.assertFalse(self.gh.writes)
        self.gh.actor = 72
        second = self.gh.comment(15, note(self.base, parents=index["attempt_id"]))
        self.approve("T001", 15, second["id"])
        self.assertEqual(attempts.reviewed()[1]["parent_attempts"], [index["attempt_id"]])

    def test_independent_audit_deferred_and_must_cite_implementation_and_explanation(self):
        text = note(self.base, "T003")
        for suffix in ("predict.py#L1-L2", "RULES.md#L1"):
            missing = "\n".join(line for line in text.splitlines() if suffix not in line)
            with self.assertRaises(ValueError):
                archive.preview("T003", missing)
        comment = self.gh.comment(17, text)
        self.approve("T003", 17, comment["id"])
        self.assertNotIn("只读观察", str(community.brief()))
        self.assertIn("只读观察", str(attempts.reviewed()))

    def test_reject_forged_fields_markers_status_and_authorship(self):
        for old, invalid in (("review v1", "review v2"), ("observation", "positive_result"),
                             ("T001", "T002"), ("No replication.", "see my token=secret"),
                             ("No replication.", "see private@example.com"),
                             ("No replication.", " ".join(["note"] * 100))):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                static_review.parse(self.text.replace(old, invalid), "T001")
        for extra in ("- Actor: owner", "- Trial: abc", "- Score: 1", "- PR: 20", "- Finding: another"):
            forged = self.gh.comment(15, self.text + "\n" + extra)
            self.assertIsNone(attempts.from_comment(forged, "T001", 15))
        original = self.gh.comment(15, self.text)
        record = attempts.from_comment(original, "T001", 15)
        for identifier in ("A" + "0" * 20, record["attempt_id"] + "f"):
            with self.assertRaises(ValueError):
                attempts.validate(dict(record, attempt_id=identifier), archived=True)
        for key in ("trial_id", "pr", "evaluation_tier", "delta", "candidate_score", "eligible", "result"):
            row = deepcopy(record)
            row["evidence"][key] = 1
            with self.assertRaises(ValueError):
                attempts.validate(row, archived=True)

    def test_source_is_fixed_task_scoped_and_never_fetched(self):
        for old, new in (("github.com/", "github.com.other/"), ("zhoubay/", "other/"),
                         ("https:", "http:"), (self.base, "dev"), (self.base, self.base[:8]),
                         ("pr-8.json", "pr-2.json"), ("pr-8.json", "../pr-8.json"),
                         ("pr-8.json", "%2Fprivate"), ("#L1-L2", "#L2-L1"),
                         ("#L1-L2", "#L0"), ("#L1-L2", "?token=x#L1-L2")):
            with self.subTest(new=new), self.assertRaises(ValueError):
                static_review.parse(self.text.replace(old, new), "T001")
        link = self.text.splitlines()[4]
        for other in (link, link.replace(self.base, "b" * 40)):
            with self.assertRaises(ValueError):
                static_review.parse(self.text.replace(link, link + "\n" + other), "T001")
        with self.assertRaisesRegex(ValueError, "Line range"):
            archive.preview("T001", self.text.replace("#L1-L2", "#L3"))
        with self.assertRaisesRegex(ValueError, "baseline"):
            archive.preview("T001", self.text.replace(self.base, "b"*40))

    def test_checks_git_objects_without_following_symlinks_or_working_files(self):
        source = self.repo / "records/experiments/pr-8.json"
        source.unlink()
        missing = self.commit()
        # Create the actual Git symlink object without OS symlink privileges.
        source.write_bytes(b"../private")
        blob = self.git("hash-object", "-w", str(source))
        self.git("update-index", "--add", "--cacheinfo", "120000", blob, source.relative_to(self.repo).as_posix())
        self.git("commit", "-qm", "Symlink")
        self.git("update-ref", "refs/remotes/origin/dev", "HEAD")
        linked = self.git("rev-parse", "HEAD")
        source.unlink()
        source.write_bytes(b"line\nsecond\n")
        for sha in (missing, linked):
            with self.assertRaises(ValueError):
                archive.preview("T001", note(sha))
        self.assertEqual(archive.preview("T001", self.text)["status"], "preview")
        with self.assertRaises(ValueError):
            archive.preview("T001", note(self.commit()).replace("#L1-L2", "#L3"))

    def test_source_rechecked_on_accept_and_archive_check(self):
        item = self.gh.comment(15, self.text)
        preview = archive.stage(self.gh, "T001", 15, item["id"])
        item["body"] = self.text.replace("No replication.", "Another limitation.")
        with self.assertRaisesRegex(ValueError, "changed"):
            archive.stage(self.gh, "T001", 15, item["id"], accept_sha256=preview["sha256"])
        item["updated_at"] = "edited"
        with self.assertRaisesRegex(ValueError, "edited"):
            archive.stage(self.gh, "T001", 15, item["id"])
        invalid = self.gh.comment(15, self.text.replace("#L1-L2", "#L1-L3"))
        with self.assertRaisesRegex(ValueError, "Line range"):
            archive.stage(self.gh, "T001", 15, invalid["id"])
        self.assertFalse(list(self.folder.iterdir()))
        saved = self.approve("T001", 15, self.gh.comment(15, self.text)["id"])
        with patch.object(static_review, "verify_sources", side_effect=ValueError("bad source")):
            with self.assertRaisesRegex(ValueError, "bad source"):
                archive.check("origin/dev")
        with self.assertRaisesRegex(ValueError, "Duplicate static review"):
            archive.stage(self.gh, "T001", 15, self.gh.comment(15, self.text)["id"])
        self.assertIsNone(attempts.from_comment(item, "T002", 14))
        self.assertEqual(len(attempts.reviewed()), 1)
        self.assertEqual(saved["attempt_id"], static_review.identifier(saved["comment"]))

    def test_browser_template_and_suggestions_follow_existing_board(self):
        doc = (community.ROOT / "docs/browser.md").read_text()
        templates = [block.split("\x60\x60\x60", 1)[0] for block in doc.split("\x60\x60\x60markdown\n")[1:]]
        self.assertEqual(len(templates), 2)
        link = self.text.splitlines()[4].split(": ", 1)[1]
        for template in templates:
            filled = template.replace("PASTE_PERMANENT_LINE_LINK", link).replace("粘贴永久行链接", link)
            self.assertEqual(static_review.parse(filled, "T001")["base_commit"], self.base)
        self.assertEqual(community.brief()["suggested_review"], "T001")
        self.gh.rows[0]["state"] = "closed"
        self.assertEqual(community.brief(self.gh)["suggested_review"], "T002")
        for row in self.gh.rows:
            row["locked"] = True
        self.assertIsNone(community.brief(self.gh)["suggested_review"])

    def test_cli_preview_checks_input_without_accessing_github(self):
        if sys.platform == "win32":
            cmd = [sys.executable, "-IB", "-X", "utf8", community.ROOT / "bin/hack-af.py"]
            env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT")}
        else:
            cmd = [community.ROOT / "bin/hack-af"]
            env = {"PATH": str(Path(sys.executable).parent) + ":/bin:/usr/bin"}
        result = subprocess.run([*cmd, "attempts", "preview", "T001"], input=self.text,
                                text=True, encoding="utf-8", env=env,
                                capture_output=True, cwd=self.repo)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("Traceback", result.stderr)
        self.assertNotIn("只读观察", result.stderr)

    def test_utf8_draft_file_with_windows_line_endings(self):
        path = self.repo / "审查 draft.md"
        path.write_bytes(self.text.replace("\n", "\r\n").encode("utf-8-sig"))
        out = io.StringIO()
        with patch.object(sys, "argv", ["hack-af", "preview", "T001", "--file", str(path)]), \
                patch.object(community.improve_publish, "GitHub", side_effect=AssertionError), \
                redirect_stdout(out):
            archive.main()
        self.assertEqual(json.loads(out.getvalue()), archive.preview("T001", self.text))
