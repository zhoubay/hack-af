"""Offline tests of the projected first-parent history and reviewed experiments."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import improve_task, research_history as research, static_review
from test_attempts import isolate_credits


class ResearchHistoryTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name) / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "--template=")
        self.git("symbolic-ref", "HEAD", "refs/heads/dev")
        self.src = self.repo / "submission/predict.py"
        self.src.parent.mkdir()
        self.src.write_text("X = 1\nraise RuntimeError('private-fixture must never run')\n")
        (self.src.parent / "RULES.md").write_text("private-fixture")
        (self.repo / "rules").mkdir()
        (self.repo / "rules/catalog.json").write_text(json.dumps({"version": 1, "rules": [{
            "id": "R001", "name": "private-fixture", "when": "a@example.invalid",
            "basis": "private-fixture", "limits": "none", "depends_on": [],
            "code": {"predict.py": ["X"]}}]}))
        other = self.repo / "records/experiments/pr-2.json"
        other.parent.mkdir(parents=True)
        other.write_text("private-fixture untrusted study")
        (other.parent / "pr-8.json").write_bytes((research.ROOT / "records/experiments/pr-8.json").read_bytes())
        self.first = self.commit("private-fixture")
        self.git("checkout", "-qb", "side")
        self.src.write_text("X = 2\n")
        self.side = self.commit("private-fixture")
        self.git("checkout", "-q", "dev")
        self.git("merge", "--no-ff", "-qm", "Merge pull request #25 from private-fixture", "side")
        self.tip = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/remotes/origin/dev", self.tip)

    def git(self, *args):
        return subprocess.check_output([
            "git", "-C", str(self.repo), "-c", "user.name=private-fixture",
            "-c", "user.email=private-fixture@example.invalid",
            "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args],
            text=True).strip()

    def commit(self, message):
        self.git("add", ".")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def cli(self, *args):
        return json.loads(subprocess.check_output([
            sys.executable, "-IB", str(research.ROOT / "tools/research_history.py"),
            "--repo", str(self.repo), *args]))

    def test_first_parent_only_no_unreviewed_text_or_stale_inputs(self):
        self.src.write_text("X = 0\n")
        newer = self.commit("private-fixture")
        data = research.build(self.repo, self.tip)
        self.assertEqual([v["commit"] for v in data["versions"]], [self.first, self.tip])
        self.assertEqual(data["versions"][-1]["prs"], [25])
        self.assertEqual(data["experiments"], [])
        encoded = json.dumps(data)
        for banned in ("private-fixture", "@example.invalid", self.side, newer):
            self.assertNotIn(banned, encoded)
        selected = self.cli("--rule", "R001")
        self.assertEqual(selected["base_commit"], self.tip)
        self.assertEqual(len(selected["changes"]), 2)
        self.assertEqual(selected["changes"][1]["rules"]["modified"], ["R001"])

    def test_diff_and_single_commit_agree_on_symbol_changes(self):
        row = self.cli("--commit", self.tip[:8])
        result = self.cli("--diff", self.first, self.tip)
        self.assertEqual(result["rule_patch"], row["rule_patch"])
        change = result["rule_patch"]["R001"]
        self.assertEqual(change["before"]["code_first_seen"], self.first)
        self.assertEqual(change["after"]["code_first_seen"], self.tip)
        self.assertEqual(change["before"]["field_sha256"], change["after"]["field_sha256"])
        self.assertEqual(row["version"]["evaluations"], [])

    def test_historical_ids_survive_unindexed_rewrites(self):
        self.src.write_text("def rewrite(): pass\n")
        rewrite = self.commit("A new approach")
        (self.repo / "rules/catalog.json").unlink()
        end = self.commit("Remove annotations")
        self.git("update-ref", "refs/remotes/origin/dev", end)
        view = self.cli("--diff", self.tip, rewrite)
        self.assertTrue(view["submission_changed"])
        self.assertEqual(view["after"]["catalog_status"], "stale")
        self.assertEqual(view["rule_patch"], {})
        self.assertEqual(self.cli("--commit", end)["version"]["catalog_status"], "absent")
        self.assertEqual(len(self.cli("--rule", "R001")["changes"]), 2)
        self.git("checkout", self.tip, "--", "rules/catalog.json")
        self.src.write_text("X = 3\n")
        restored = self.commit("Restore the index")
        self.git("update-ref", "refs/remotes/origin/dev", restored)
        selected = self.cli("--rule", "R001")
        self.assertEqual(len(selected["changes"]), 2)
        self.assertEqual(selected["reindexed"][0]["commit"], restored)

    def test_only_unambiguous_known_object_ids(self):
        reader = research._viewer()
        rows = [{"commit": "a" * 40}, {"commit": "a" * 39 + "b"}]
        for ref in ("HEAD", "--help", "a"*6, "a"*7, "b"*40, "../private-fixture"):
            with self.subTest(ref), self.assertRaises(ValueError):
                reader.resolve(rows, ref)

    def test_harbor_attempt_ancestry_and_credit(self):
        ids = [f"A{i:020x}" for i in range(7)]

        def note(i, who, base, *parents, status="negative_result"):
            improved = status == "positive_result"
            measurement = dict(
                evaluation_tier="extended", result="improved" if improved else "no_improvement",
                trial_id=f"11111111-1111-1111-1111-{i:012x}", candidate_commit=f"{i+1:040x}",
                task_digest="c" * 64, patch_sha256=f"{i+1:064x}", total_cases=100,
                base_score=0.5, candidate_score=0.625 if improved else 0.375,
                base_valid_rate=1, candidate_valid_rate=1, delta=0.125 if improved else -0.125,
                wins=100 if improved else 0, ties=0, losses=0 if improved else 100)
            return dict(format=1, attempt_id=ids[i], contributor=f"agent-{who}", author_id=who,
                        task="T001", base_commit=base, parent_attempts=list(parents),
                        issue=15, comment=100 + i, created_at=f"2026-12-0{i+1}T00:00:00Z",
                        status=status, hypothesis="Try a change", experiments=["Probe"],
                        findings=["Observed outcome"], limitations=["One panel"],
                        next_steps=["Verify"], evidence=measurement)

        review_id = static_review.identifier(99)
        ref = dict(path="records/experiments/pr-8.json", start=17, end=25)
        text = f"""### hack-af static review v1
- Task: T001
- Status: open_question
- Question: Can we isolate the effect of panel size?
- Source: https://github.com/zhoubay/hack-af/blob/{self.tip}/records/experiments/pr-8.json#L17-L25
- Finding: The first run covers twelve cases.
- Limit: Read only.
- Next: Compare measurements on the same host."""
        review = research.attempts.from_comment(dict(
            id=99, user=dict(login="reviewer", id=5), body=text,
            issue_url="https://api.github.com/repos/zhoubay/hack-af/issues/15",
            created_at="2026-11-30T00:00:00Z", updated_at="2026-11-30T00:00:00Z"), "T001", 15)
        self.assertEqual(review["attempt_id"], review_id)
        static_review.verify_sources(self.repo, review)
        records = [note(0, 1, self.first),
                   note(1, 2, self.tip, ids[0], review_id, status="replication"),
                   note(2, 2, self.tip, ids[0], review_id),
                   note(3, 3, self.tip, ids[1], ids[2], status="positive_result"),
                   note(4, 4, self.side),
                   note(5, 4, self.tip, ids[0], ids[4]),
                   note(6, 4, self.tip, ids[5]),
                   review]
        records[3]["evidence"]["pr"] = 18
        task = self.repo.parent / "task"
        archive = self.repo.parent / "archive"
        archive.mkdir()
        isolate_credits(self, self.repo.parent)
        pins = {}
        for row in records:
            raw = research.attempts.encode(row)
            pins[row["attempt_id"]] = hashlib.sha256(raw).hexdigest()
            (archive / (row["attempt_id"] + ".json")).write_bytes(raw)
        with patch.object(research.attempts, "ARCHIVE", archive), patch.object(research.attempts, "REVIEWED", pins):
            replay = research.build(self.repo, self.first)
            self.assertEqual([a["attempt_id"] for a in replay["attempts"]], ids[:1])
            improve_task.build(self.repo, self.tip, task)
        history = (task / "environment/history.json").read_text()
        self.assertNotIn("private-fixture", history)
        self.assertNotIn("trial_id", history)
        self.assertNotIn("agent-4", history)
        view = [sys.executable, "-IB", str(task / "environment/history.py")]
        people = json.loads(subprocess.check_output(view + ["--contributors"]))["contributors"]
        self.assertEqual(len(people), 4)
        self.assertTrue(all(person["external_citations"] == 0 for person in people))
        profile = json.loads(subprocess.check_output(view + ["--contributor", "id:1"]))
        self.assertEqual([w["id"] for w in profile["works"]], [ids[0]])
        self.assertEqual([r["kind"] for r in profile["incoming"]], ["context", "context"])
        index = json.loads(subprocess.check_output(view))["attempts"]
        self.assertEqual([row["attempt_id"] for row in index], [ids[0], review_id, *ids[1:4]])
        self.assertEqual(index[1]["kind"], "static_review")
        self.assertFalse(any(row["ranked"] for row in index))
        self.assertEqual(json.loads(subprocess.check_output(view + ["--experiments"]))["experiments"], [])
        data = json.loads(subprocess.check_output(view + ["--task", "T001"]))
        a, b, c, reviewer = data["contributors"]
        self.assertEqual((a["negative_results"], a["cited_attempts"], a["citations"]), (1, 1, 2))
        self.assertEqual((a["linked_prs"], a["descendant_prs"]), ([], [18]))
        self.assertEqual((b["replications"], b["attempts"], b["descendant_prs"]), (1, 2, [18]))
        self.assertEqual((c["linked_prs"], c["descendant_prs"]), ([18], []))
        self.assertEqual((b["static_reviews"], reviewer["static_reviews"], reviewer["attempts"]), (0, 1, 0))
        self.assertEqual((reviewer["citations"], reviewer["linked_prs"], reviewer["descendant_prs"]),
                         (2, [], [18]))
        observation = json.loads(subprocess.check_output(view + ["--attempt", review_id]))["attempt"]
        self.assertEqual(observation["kind"], "static_review")
        self.assertEqual(observation["status"], "open_question")
        self.assertEqual(observation["base_commit"], self.tip)
        self.assertEqual(observation["evidence"], {"references": [ref]})
        self.assertNotIn("experiments", observation)
        self.assertEqual(observation["child_attempts"], ids[1:3])
        row = json.loads(subprocess.check_output(view + ["--attempt", ids[1]]))["attempt"]
        self.assertEqual(row, data["attempts"][2])
        self.assertEqual(row["parent_attempts"], [ids[0], review_id])
        self.assertEqual(row["child_attempts"], [ids[3]])
        self.assertEqual(row["findings"], ["Observed outcome"])
        self.assertEqual(json.loads(subprocess.check_output(view + ["--task", "T002"]))["attempts"], [])
        self.assertNotEqual(subprocess.run(view + ["--attempt", ids[5]], capture_output=True).returncode, 0)

    def test_history_without_attempts_is_still_readable(self):
        reader = research._viewer()
        parser = argparse.ArgumentParser()
        reader.add_queries(parser)
        legacy = {"base_commit": self.first, "versions": [], "experiments": [], "catalogs": {}}
        self.assertEqual(reader.select(legacy, parser.parse_args(["--task", "T001"]))["attempts"], [])
        for args in (["--task", "../bad"], ["--attempt", "unknown"]):
            with self.assertRaises(ValueError):
                reader.select(legacy, parser.parse_args(args))


class ExperimentTests(unittest.TestCase):
    def test_pinned_cards_and_matching_baselines(self):
        studies = {}
        for name in research.REVIEWED:
            path = research._study_path(name)
            commits = {run["base"] for run in json.loads(path.read_text())["runs"]}
            study = research._study(path, commits)
            self.assertFalse(study["ranked"])
            self.assertTrue(study["predictor_patch"])
            self.assertIsNone(research._study(path, set()))
            studies[study["pr"]] = study
        self.assertEqual(studies[2]["rules"], ["R008", "R009"])
        self.assertEqual(studies[8]["rules"], ["R005"])
        self.assertIn("actions-owner-summary", {run["source"] for run in studies[2]["runs"]})
        hundred = {run["source"]: run["delta"] for run in studies[8]["runs"] if run["count"] == 100}
        self.assertEqual(hundred, {"actions": -0.000976, "local-no-avx512-avx2": -0.001227})

    def test_additional_studies_use_their_own_pinned_namespace(self):
        record = json.loads(research._study_path("pr-2.json").read_bytes())
        record["pr"] = 81
        commits = [run["base"] for run in record["runs"]]
        with TemporaryDirectory() as temp, patch.object(research, "ROOT", Path(temp).resolve()), \
                patch.dict(research.REVIEWED, {}, clear=True):
            path = research._study_path("pr-81.json")
            self.assertEqual(path.parent.name, "studies")
            self.assertEqual(research._study_path("pr-2.json").parent.name, "experiments")
            path.parent.mkdir(parents=True)
            path.write_bytes(json.dumps(record).encode())
            self.assertFalse(research._notes(commits)["experiments"])
            research.REVIEWED[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
            study, = research._notes(commits)["experiments"]
            self.assertEqual(study["pr"], 81)
            path.write_bytes(path.read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "Unreviewed"):
                research._notes(commits)

    def test_changed_or_linked_study_must_be_reviewed(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "pr-2.json"
            source = research.ROOT / "records/experiments/pr-2.json"
            path.write_bytes(source.read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "Unreviewed"):
                research._study(path, set())
            path.unlink()
            path.symlink_to(source)
            with self.assertRaisesRegex(ValueError, "regular"):
                research._study(path, set())
