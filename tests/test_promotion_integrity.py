"""Exercise the trusted workflow body with GitHub metadata, never a live token."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from textwrap import dedent
import unittest
from unittest.mock import call, patch

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github/workflows"
SOURCE = (WORKFLOWS / "promotion-integrity-probe.yml").read_text(encoding="utf-8")
SCRIPT = compile(dedent(SOURCE.split("python3 -IB - <<'PY'\n")[1].split("\n          PY")[0]),
                 "promotion-integrity-probe.yml", "exec")
REPO = {"id": 1512530323, "full_name": "zhoubay/hack-af"}
BASE, HEAD, MERGE, OLD, NEW, OTHER = (c * 40 for c in "abcdef")
PULLS = "pulls?state=open&base=dev&per_page=100"
RUN = "actions/runs/450"
WORKFLOW = "actions/workflows/compare.yml"
REF = "git/ref/heads/dev"
TREE = f"git/trees/{NEW}?recursive=1"


def entry(path, oid="1", directory=False):
    return dict(path=path, type="tree" if directory else "blob",
                mode="040000" if directory else "100644", sha=oid * 40)


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        self.summary = Path(self.enterContext(TemporaryDirectory())) / "summary"
        self.env = dict(GITHUB_EVENT_NAME="workflow_run", GITHUB_SHA=BASE, NOTIFIED_HEAD=HEAD,
                        COMPARE_RUN_ID="450", GITHUB_RUN_ID="999", GITHUB_STEP_SUMMARY=str(self.summary))
        self.pr = dict(number=27, state="open", mergeable=True, merge_commit_sha=MERGE,
                       head=dict(sha=HEAD, repo={"id": 81}, ref="topic"),
                       base=dict(sha=OTHER, ref="dev", repo=REPO.copy()))
        path = ".github/workflows/compare.yml"
        self.before = [entry(p, directory=True) for p in ("submission", ".github/workflows", "tools", "benchmark")]
        self.before.extend(entry(p) for p in ("Makefile", "benchmark.sha256", "tools/check.py"))
        self.after = deepcopy(self.before)
        self.data = {
            WORKFLOW: dict(id=400, path=path, state="active"),
            RUN: dict(id=450, event="pull_request", path=path, workflow_id=400, repository=REPO.copy(),
                      head_sha=HEAD, head_repository={"id": 81}, head_branch="topic", pull_requests=[]),
            PULLS: [[dict(number=12, head=dict(sha=OTHER))], [dict(number=27, head=dict(sha=HEAD))]],
            "pulls/27": self.pr,
            REF: dict(ref="refs/heads/dev", object=dict(type="commit", sha=BASE)),
            "git/commits/" + BASE: dict(sha=BASE, tree=dict(sha=OLD)),
            "git/commits/" + MERGE: dict(sha=MERGE, parents=[dict(sha=BASE), dict(sha=HEAD)], tree=dict(sha=NEW)),
            f"git/trees/{OLD}?recursive=1": dict(sha=OLD, truncated=False, tree=self.before),
            TREE: dict(sha=NEW, truncated=False, tree=self.after),
        }

    def check(self, states=(), error=None, *, publish=True, late=None, initial=None, waits=()):
        writes, reads = [], []
        replies = {path: iter(rows) for path, rows in (initial or {}).items()}
        self.summary.write_text("")

        def fake(cmd, *, timeout, stdin):
            self.assertIs(stdin, subprocess.DEVNULL)
            self.assertEqual(cmd[:2], ["gh", "api"])
            prefix = "repos/zhoubay/hack-af/"
            self.assertTrue(cmd[2].startswith(prefix))
            path = cmd[2][len(prefix):]
            if path == "statuses/" + HEAD:
                self.assertEqual(cmd[3::2], ["-f"] * 4)
                fields = dict(item.split("=", 1) for item in cmd[4::2])
                self.assertEqual(fields["context"], "Trusted promotion workflow")
                self.assertEqual(fields["target_url"], "https://github.com/zhoubay/hack-af/actions/runs/999")
                self.assertLessEqual(len(fields["description"]), 140)
                self.assertEqual(reads[-1], REF)
                writes.append(fields["state"])
                return "{}"
            self.assertIn(path, self.data)
            self.assertEqual(cmd[3:], ["--paginate", "--slurp"] if path == PULLS else [])
            reads.append(path)
            row = next(replies[path], self.data[path]) if path in replies else self.data[path]
            response = json.dumps(row)
            if path == TREE and late:
                late()
            return response

        env = dict(self.env, PUBLISH=str(publish).lower())
        with patch.dict(os.environ, env, clear=True), patch("subprocess.check_output", side_effect=fake), \
                patch("time.sleep") as sleep:
            if error:
                with self.assertRaisesRegex(ValueError, error):
                    exec(SCRIPT, {})
            else:
                exec(SCRIPT, {})
                self.assertEqual(reads.count(PULLS), 2 + len(waits))
                self.assertEqual(reads.count("git/commits/" + MERGE), 2)
        self.assertEqual(sleep.call_args_list, [call(delay) for delay in waits])
        self.assertEqual(writes, list(states))
        return self.summary.read_text(encoding="utf-8")

    def change(self, name):
        next(row for row in self.after if row["path"] == name)["sha"] = "2" * 40

    def test_only_the_legacy_workflow_can_write_during_the_probe(self):
        self.assertIn("PUBLISH: 'false'", SOURCE)
        self.assertNotIn(": write", SOURCE)
        self.assertIn("statuses: write", (WORKFLOWS / "promotion-integrity.yml").read_text())
        self.assertIn("Maintenance", self.check(publish=False))
        self.change("submission")
        self.change("Makefile")
        self.check(error="Split", publish=False)

    def test_fixed_trusted_entry_and_unchanged_read_only_comparison(self):
        comparison = (WORKFLOWS / "compare.yml").read_text(encoding="utf-8")
        title = comparison.splitlines()[0].removeprefix("name: ")
        self.assertIn(f'workflow_run:\n    workflows: ["{title}"]\n    types: [requested]', SOURCE)
        for guard in ("workflow_dispatch:", "github.repository == 'zhoubay/hack-af'",
                      "github.ref == 'refs/heads/dev'", "github.ref_protected",
                      "github.event.repository.default_branch == 'dev'", "github.event.workflow_run.event == 'pull_request'",
                      "permissions: {}", "actions: read", "pull-requests: read", "contents: read"):
            self.assertIn(guard, SOURCE)
        for unsafe in ("pull_request_target:", " uses:", "secrets.", "checkout", "artifacts/",
                       "restore-cache", "eval(", "exec(", "github.event.pull_request.", "make ", "docker "):
            self.assertNotIn(unsafe, SOURCE)
        self.assertNotIn("${{", SOURCE.split("run: |")[1])
        self.assertNotIn(": write", comparison)
        self.assertEqual(comparison.count("--pr-measurement"), 1)
        self.assertIn("pull_request/maintenance) mv build/review build/pr", comparison)
        self.assertIn("Public paired evaluation", comparison)

    def test_fork_predictor_with_catalog_and_regressions(self):
        self.change("submission")
        self.after.extend(entry(p) for p in ("submission/predict.py", "submission/RULES.md",
                                             "rules/catalog.json", "tests/test_predictor.py"))
        result = self.check(("pending", "success"))
        for expected in ("PR #27", BASE, HEAD, MERGE, "Predictor changes"):
            self.assertIn(expected, result)

    def test_independent_retry_rechecks_original_automatic_run(self):
        self.env.update(GITHUB_EVENT_NAME="workflow_dispatch", NOTIFIED_HEAD="")
        self.data[RUN].update(head_repository=REPO, pull_requests=[{"number": 123}])
        self.pr["head"]["repo"] = REPO
        self.change(".github/workflows")
        self.change("tools")
        self.assertIn("Maintenance", self.check(("pending", "success")))
        self.data[RUN]["event"] = "workflow_dispatch"
        self.check(error="PR comparison")

    def test_discovery_refreshes_the_listing_and_test_merge(self):
        self.data["git/commits/" + OTHER] = dict(sha=OTHER, parents=[dict(sha=BASE), dict(sha=OLD)])
        # The listing lags one push, then GitHub computes the new merge, then
        # still serves the previous merge once. Only the last attempt is valid.
        initial = {PULLS: [self.data[PULLS][:1]],
                   "pulls/27": [dict(self.pr, mergeable=None, merge_commit_sha=None),
                                dict(self.pr, merge_commit_sha=OTHER)]}
        result = self.check(("pending", "success"), initial=initial, waits=(2, 4, 8))
        self.assertIn(MERGE, result)
        self.assertNotIn(OTHER, result)
        self.assertIn("Maintenance", self.check(publish=False, initial={PULLS: [self.data[PULLS][:1]]}, waits=(2,)))

    def test_discovery_stops_after_three_retries_without_writing(self):
        for obj, key, value, error in (
            (self.data, PULLS, [[]], "exactly one"),
            (self.pr, "mergeable", None, "No current"),
            (self.pr, "merge_commit_sha", None, "No current"),
            (self.data["git/commits/" + MERGE], "parents", [{"sha": BASE}, {"sha": OTHER}], "Outdated"),
            (self.data["git/commits/" + MERGE], "parents", [{"sha": HEAD}, {"sha": BASE}], "Outdated"),
        ):
            with self.subTest(key=key), patch.dict(obj, {key: value}):
                self.check(error=error, waits=(2, 4, 8))

    def test_discovery_never_switches_pr_or_ignores_a_moved_base(self):
        pending = dict(self.pr, mergeable=None, merge_commit_sha=None)
        replacement = [[dict(number=28, head=dict(sha=HEAD))]]
        for listing in (replacement, [[]]):
            self.check(error="PR changed", waits=(2,),
                       initial={PULLS: [self.data[PULLS], listing], "pulls/27": [pending]})
        self.data[REF]["object"]["sha"] = OTHER
        self.check(error="dev moved", initial={"pulls/27": [pending]})

    def test_mixed_reports_paths_including_deletions_and_mode_changes(self):
        for name in ("submission", ".github/workflows", "tools", "benchmark"):
            self.change(name)
        self.after.remove(entry("tools/check.py"))
        self.after.extend([entry(".github/workflows/compare.yml"), entry("benchmark/run\n::warning::oops")])
        next(row for row in self.after if row["path"] == "Makefile")["mode"] = "100755"
        result = self.check(("pending", "failure"), "Split")
        for path in ("tools/check.py", ".github/workflows/compare.yml", "benchmark/run\\n::warning::oops", "Makefile"):
            self.assertIn(path, result)
        self.assertNotIn("\n::warning::", result)

    def test_each_protected_root_blocks_a_mixed_change(self):
        self.before.extend(entry(p, directory=True) for p in ("records/experiments", "records/rounds"))
        for source in ("submission", "records/experiments", "records/rounds"):
            for path in (".github/workflows", "tools", "benchmark", "benchmark.sha256", "Makefile"):
                with self.subTest(source=source, path=path):
                    self.after[:] = deepcopy(self.before)
                    self.change(source)
                    self.change(path)
                    result = self.check(("pending", "failure"), "Split")
                    self.assertIn(source + "/", result)
                    self.assertIn(path, result)

    def test_optional_record_trees_include_first_addition_and_last_deletion(self):
        baseline = deepcopy(self.before)
        for name in ("records/experiments", "records/rounds"):
            for tree in (self.before, self.after):
                with self.subTest(name=name, adding=tree is self.after):
                    self.before[:] = deepcopy(baseline)
                    self.after[:] = deepcopy(baseline)
                    tree.append(entry(name, directory=True))
                    result = self.check(("pending", "success"))
                    self.assertIn(name, result)
                    self.assertNotIn("Maintenance", result)
                    self.change("tools")
                    self.assertIn(name, self.check(error="Split", publish=False))

    def test_other_records_do_not_expand_the_protected_scope(self):
        self.after.extend(entry(p, directory=True) for p in ("records", "records/credits", "records/experiments-old"))
        self.change("tools")
        self.assertIn("Maintenance", self.check(("pending", "success")))

    def test_wrong_run_or_ambiguous_pr_never_writes(self):
        for obj, key, value, error in (
            (self.env, "COMPARE_RUN_ID", "450/../jobs", "run ID"),
            (self.env, "NOTIFIED_HEAD", OTHER, "notification"),
            (self.data[RUN], "id", 451, "PR comparison"),
            (self.data[RUN], "event", "push", "PR comparison"),
            (self.data[RUN], "workflow_id", 401, "PR comparison"),
            (self.data[RUN], "path", ".github/workflows/other.yml", "PR comparison"),
            (self.data[RUN]["repository"], "id", 7, "PR comparison"),
            (self.data[WORKFLOW], "state", "disabled_manually", "PR comparison"),
            (self.data[RUN], "head_branch", "other", "does not match"),
            (self.data[RUN], "head_repository", {"id": 2}, "does not match"),
            (self.data, PULLS, self.data[PULLS] * 2, "exactly one"),
            (self.pr, "mergeable", False, "No current"),
            (self.pr, "state", "closed", "PR changed"),
            (self.pr["base"], "ref", "main", "PR changed"),
            (self.pr["base"]["repo"], "id", 2, "PR changed"),
            (self.pr["head"], "sha", OTHER, "PR changed"),
            (self.data[REF]["object"], "sha", OTHER, "dev moved"),
            (self.data["git/commits/" + MERGE], "parents", [], "Outdated"),
        ):
            with self.subTest(key=key), patch.dict(obj, {key: value}):
                self.check(error=error)

    def test_stale_before_publication_leaves_no_final_status(self):
        self.data["git/commits/" + OTHER] = dict(self.data["git/commits/" + MERGE], sha=OTHER)
        for obj, key, value, error in (
            (self.data, PULLS, [[]], "exactly one"),
            (self.data, PULLS, self.data[PULLS] * 2, "exactly one"),
            (self.pr, "mergeable", None, "No current"),
            (self.pr, "state", "closed", "PR changed"),
            (self.pr["head"], "sha", OTHER, "PR changed"),
            (self.pr, "merge_commit_sha", OTHER, "test merge changed"),
            (self.data[REF]["object"], "sha", OTHER, "dev moved"),
            (self.data["git/commits/" + MERGE], "parents", [{"sha": BASE}, {"sha": OTHER}], "Outdated"),
            (self.data["git/commits/" + MERGE], "parents", [], "Outdated"),
        ):
            with self.subTest(key=key), patch.dict(obj, {}):
                self.check(("pending",), error, late=lambda: obj.update({key: value}))

    def test_ambiguous_or_incomplete_trees_fail_closed(self):
        for change in (dict(truncated=True), dict(sha=OTHER),
                       dict(tree=self.after + [entry("tools")]), dict(tree=[entry("x", "invalid")])):
            with self.subTest(keys=change.keys()), patch.dict(self.data[TREE], change):
                self.check(("pending", "failure"), "Git")
