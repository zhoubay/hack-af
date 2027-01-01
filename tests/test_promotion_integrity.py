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
SOURCE = (WORKFLOWS / "promotion-integrity.yml").read_text(encoding="utf-8")
SCRIPT = compile(dedent(SOURCE.split("python3 -IB - <<'PY'\n")[1].split("\n          PY")[0]),
                 "promotion-integrity.yml", "exec")
REPO = {"id": 1512530323, "full_name": "zhoubay/hack-af"}
BASE, HEAD, MERGE, OLD, NEW, OTHER = (c * 40 for c in "abcdef")
PULLS = "pulls?state=open&base=dev&per_page=100"
EVENTS = "issues/27/events?per_page=100"
RUN = "actions/runs/450"
WORKFLOW = "actions/workflows/compare.yml"
REF = "git/ref/heads/dev"
TREE = f"git/trees/{NEW}?recursive=1"
MERGE_COMMIT = "git/commits/" + MERGE


def http_error(code, *, plain=False):
    message = f"gh: HTTP {code}" if plain else f"gh: GitHub API error (HTTP {code})"
    return subprocess.CalledProcessError(1, ["gh", "api"], stderr=(message + "\n").encode())


def entry(path, oid="1", directory=False):
    return dict(path=path, type="tree" if directory else "blob",
                mode="040000" if directory else "100644", sha=oid * 40)


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        self.summary = Path(self.enterContext(TemporaryDirectory())) / "summary"
        self.notice = dict(id=450, head_sha=HEAD, pull_requests=[])
        self.event_file = self.summary.with_name("event.json")
        self.env = dict(GITHUB_EVENT_NAME="workflow_run", GITHUB_SHA=BASE, GITHUB_EVENT_PATH=str(self.event_file),
                        COMPARE_RUN_ID="450", GITHUB_RUN_ID="999", GITHUB_STEP_SUMMARY=str(self.summary))
        self.pr = dict(number=27, state="open", mergeable=True, merge_commit_sha=MERGE, created_at="2026-12-30T00:00:00Z",
                       head=dict(sha=HEAD, repo={"id": 81}, ref="topic"),
                       base=dict(sha=OTHER, ref="dev", repo=REPO.copy()))
        path = ".github/workflows/compare.yml"
        self.before = [entry(p, directory=True) for p in ("submission", ".github/workflows", "tools", "benchmark")]
        self.before.extend(entry(p) for p in ("Makefile", "benchmark.sha256", "tools/check.py"))
        self.after = deepcopy(self.before)
        self.data = {
            WORKFLOW: dict(id=400, path=path, state="active"),
            RUN: dict(id=450, event="pull_request", path=path, workflow_id=400, repository=REPO.copy(),
                      created_at="2026-12-31T00:00:00Z",
                      head_sha=HEAD, head_repository={"id": 81}, head_branch="topic", pull_requests=[]),
            PULLS: [[dict(number=12, head=dict(sha=OTHER))], [dict(number=27, head=dict(sha=HEAD))]],
            EVENTS: [[]],
            "pulls/27": self.pr,
            REF: dict(ref="refs/heads/dev", object=dict(type="commit", sha=BASE)),
            "git/commits/" + BASE: dict(sha=BASE, tree=dict(sha=OLD)),
            "git/commits/" + MERGE: dict(sha=MERGE, parents=[dict(sha=BASE), dict(sha=HEAD)], tree=dict(sha=NEW)),
            f"git/trees/{OLD}?recursive=1": dict(sha=OLD, truncated=False, tree=self.before),
            TREE: dict(sha=NEW, truncated=False, tree=self.after),
        }

    def check(self, states=(), error=None, *, late=None, initial=None, waits=(), head=HEAD, merge=MERGE):
        writes, reads, failed = [], [], []
        replies = {path: iter(rows) for path, rows in (initial or {}).items()}
        self.summary.write_text("")
        self.event_file.write_text(json.dumps({"workflow_run": self.notice}
                                  if self.env["GITHUB_EVENT_NAME"] == "workflow_run" else {}), encoding="utf-8")

        def fake(cmd, *, timeout, stdin, stderr=None):
            self.assertIs(stdin, subprocess.DEVNULL)
            self.assertEqual(timeout, 30)
            self.assertEqual(cmd[:2], ["gh", "api"])
            prefix = "repos/zhoubay/hack-af/"
            self.assertTrue(cmd[2].startswith(prefix))
            path = cmd[2][len(prefix):]
            if path == "statuses/" + head:
                self.assertEqual(cmd[3::2], ["-f"] * 4)
                fields = dict(item.split("=", 1) for item in cmd[4::2])
                self.assertEqual(fields["context"], "Trusted promotion workflow")
                self.assertEqual(fields["target_url"], "https://github.com/zhoubay/hack-af/actions/runs/999")
                self.assertLessEqual(len(fields["description"]), 140)
                self.assertEqual(reads[-1], REF)
                writes.append(fields["state"])
                return "{}"
            self.assertIn(path, self.data)
            self.assertEqual(cmd[3:], ["--paginate", "--slurp"] if path in (PULLS, EVENTS) else [])
            reads.append(path)
            row = next(replies[path], self.data[path]) if path in replies else self.data[path]
            if isinstance(row, Exception):
                self.assertIs(stderr, subprocess.PIPE)
                failed.append(path)
                raise row
            response = json.dumps(row)
            if path == TREE and late:
                late()
            return response

        with patch.dict(os.environ, self.env, clear=True), patch("subprocess.check_output", side_effect=fake), \
                patch("time.sleep") as sleep:
            if error:
                with self.assertRaisesRegex(ValueError, error):
                    exec(SCRIPT, {})
            else:
                exec(SCRIPT, {})
                self.assertEqual(reads.count(WORKFLOW), 2 + len(waits))
                self.assertEqual(reads.count(PULLS), 2 + len(waits) - failed.count(WORKFLOW) - failed.count(RUN))
                if not failed:
                    self.assertEqual(reads.count("git/commits/" + merge), 2)
        self.reads = reads
        self.assertEqual(sleep.call_args_list, [call(delay) for delay in waits])
        self.assertEqual(writes, list(states))
        return self.summary.read_text(encoding="utf-8")

    def change(self, name):
        next(row for row in self.after if row["path"] == name)["sha"] = "2" * 40

    def test_only_the_trusted_workflow_writes_the_required_status(self):
        self.assertFalse((WORKFLOWS / "promotion-integrity-probe.yml").exists())
        writers = [p.name for p in WORKFLOWS.glob("*.y*ml")
                   if "Trusted promotion workflow" in p.read_text(encoding="utf-8")]
        self.assertEqual(writers, ["promotion-integrity.yml"])
        self.assertEqual(SOURCE.count(": write"), 1)
        self.assertIn("statuses: write", SOURCE)
        self.assertNotIn("PUBLISH", SOURCE)

    def test_app_open_and_push_write_only_on_each_current_head(self):
        self.data[RUN].update(head_repository=REPO, pull_requests=[{"number": 27}])
        self.pr["head"]["repo"] = REPO
        self.notice["pull_requests"] = [{"number": 27}]
        self.assertIn("Maintenance", self.check(("pending", "success")))
        new_head, new_merge = "3" * 40, "4" * 40
        self.data[PULLS][-1][0]["head"]["sha"] = new_head
        self.pr["head"]["sha"] = new_head
        self.check(error="exactly one", waits=(2, 4, 8))
        self.pr["merge_commit_sha"] = new_merge
        self.data["git/commits/" + new_merge] = dict(self.data[MERGE_COMMIT], sha=new_merge,
                                                     parents=[dict(sha=BASE), dict(sha=new_head)])
        self.data["actions/runs/451"] = dict(self.data[RUN], id=451, head_sha=new_head)
        self.notice.update(id=451, head_sha=new_head)
        self.env["COMPARE_RUN_ID"] = "451"
        self.assertIn(new_head, self.check(("pending", "success"), head=new_head, merge=new_merge))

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
        self.env.update(GITHUB_EVENT_NAME="workflow_dispatch")
        self.data[RUN].update(head_repository=REPO, pull_requests=[{"number": 27}])
        self.pr["head"]["repo"] = REPO
        self.change(".github/workflows")
        self.change("tools")
        self.assertIn("Maintenance", self.check(("pending", "success")))
        self.data[RUN]["event"] = "workflow_dispatch"
        self.check(error="PR comparison")

    def test_run_must_belong_to_the_current_pr_even_if_branch_and_sha_are_reused(self):
        for event in ("workflow_run", "workflow_dispatch"):
            with self.subTest(event=event), patch.dict(self.env, GITHUB_EVENT_NAME=event):
                self.data[RUN]["pull_requests"] = [{"number": 123}]
                self.check(error="association")
                self.assertNotIn(MERGE_COMMIT, self.reads)
                self.data[RUN]["pull_requests"] = []
                with patch.dict(self.pr, created_at="2026-12-31T00:00:01Z"):
                    self.check(error="predates")
                with patch.dict(self.pr, created_at=self.data[RUN]["created_at"]):
                    self.assertIn("PR #27", self.check(("pending", "success")))

    def test_ambiguous_or_invalid_associations_never_fall_back_to_a_sha_match(self):
        for links in (None, {}, [{}], [{"number": True}], [{"number": "27"}],
                      [{"number": 27}, {"number": 123}]):
            with self.subTest(links=links), patch.dict(self.data[RUN], pull_requests=links):
                self.check(error="association")
        for links in ([{"number": 123}], [{}, {"number": 27}], [{"number": True}], None, [{}]):
            with self.subTest(notified=links), patch.dict(self.notice, pull_requests=links):
                self.check(error="association")

    def test_notification_and_rest_associations_are_both_checked(self):
        self.notice["pull_requests"] = [{"number": 27}]
        self.assertIn("PR #27", self.check(("pending", "success")))
        self.assertNotIn(EVENTS, self.reads)
        # Nested head metadata may move independently. Check the run's own head and live PR.
        self.data[RUN]["pull_requests"] = [{"number": 27, "head": {"sha": OTHER}}]
        self.assertIn("PR #27", self.check(("pending", "success")))
        self.notice["pull_requests"] = [{"number": 123}]
        self.check(error="association")

    def test_unlinked_fork_comparison_must_follow_the_latest_reopening(self):
        before = dict(event="closed", created_at="2026-12-30T12:00:00Z")
        after = dict(event="reopened", created_at="2026-12-31T00:00:01Z")
        for event in ("workflow_run", "workflow_dispatch"):
            with self.subTest(event=event), patch.dict(self.env, GITHUB_EVENT_NAME=event):
                self.data[EVENTS] = [[before], [after]]
                self.check(error="predates current PR state")
                self.assertNotIn(MERGE_COMMIT, self.reads)
                self.data[EVENTS] = [[before], [dict(after, created_at=self.data[RUN]["created_at"])]]
                result = self.check(("pending", "success"))
                self.assertIn("Original PR unconfirmed", result)
                self.assertEqual(self.reads.count(EVENTS), 2)
        for name in ("closed", "reopened", "base_ref_changed", "automatic_base_change_succeeded"):
            with self.subTest(late=name):
                self.check(("pending",), "predates current PR state",
                           initial={EVENTS: [[[]], [[dict(after, event=name)]]]})

    def test_late_run_association_conflict_cannot_publish_success(self):
        self.check(("pending",), "association",
                   late=lambda: self.data[RUN].update(pull_requests=[{"number": 123}]))

    def test_malformed_page_data_cannot_prove_a_unique_match(self):
        for path in (PULLS, EVENTS):
            for pages in (None, [], [[], {}]):
                with self.subTest(path=path, pages=pages), patch.dict(self.data, {path: pages}):
                    self.check(error="Invalid GitHub API pages")

    def test_discovery_refreshes_the_listing_and_test_merge(self):
        self.data["git/commits/" + OTHER] = dict(sha=OTHER, parents=[dict(sha=BASE), dict(sha=OLD)],
                                                  tree=dict(sha=OLD))
        # The listing lags one push, then GitHub computes the new merge, then
        # still serves the previous merge once. Only the last attempt is valid.
        initial = {PULLS: [self.data[PULLS][:1]],
                   "pulls/27": [dict(self.pr, mergeable=None, merge_commit_sha=None),
                                dict(self.pr, merge_commit_sha=OTHER)]}
        result = self.check(("pending", "success"), initial=initial, waits=(2, 4, 8))
        self.assertEqual(self.reads.count(PULLS), 5)
        self.assertEqual(self.reads.count(MERGE_COMMIT), 2)
        self.assertIn(MERGE, result)
        self.assertNotIn(OTHER, result)
        self.assertIn("Maintenance", self.check(("pending", "success"), initial={PULLS: [self.data[PULLS][:1]]}, waits=(2,)))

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

    def test_discovery_retries_transient_reads_in_one_shared_budget(self):
        initial = {RUN: [http_error(404)], PULLS: [http_error(502, plain=True)],
                   MERGE_COMMIT: [http_error(404)]}
        result = self.check(("pending", "success"), initial=initial, waits=(2, 4, 8))
        self.assertIn("Maintenance", result)
        self.assertEqual(self.reads.count(PULLS), 4)
        self.assertEqual(self.reads.count(MERGE_COMMIT), 3)
        self.assertEqual(self.reads.count("pulls/27"), 3)

    def test_timeouts_and_transient_server_errors_refresh_discovery(self):
        for path, error in ((WORKFLOW, http_error(500)), (RUN, http_error(503)),
                            (PULLS, http_error(504)), ("pulls/27", http_error(502)), (EVENTS, http_error(408)),
                            (REF, subprocess.TimeoutExpired(["gh", "api"], 30))):
            with self.subTest(path=path):
                self.check(("pending", "success"), initial={path: [error]}, waits=(2,))
                self.assertEqual(self.reads.count(path), 3)

    def test_cli_timeouts_and_failed_page_output_do_not_contaminate_a_retry(self):
        partial = json.dumps([[{"number": 123, "head": {"sha": HEAD}}]]).encode()
        for message in (b'Get "https://api.github.com/repos/zhoubay/hack-af/pulls": net/http: TLS handshake timeout',
                        b'gh: Get "https://api.github.com/repos/zhoubay/hack-af/pulls": dial tcp: i/o timeout',
                        b"gh: Bad gateway\nPlease retry (HTTP 502)\n"):
            with self.subTest(message=message):
                error = subprocess.CalledProcessError(1, ["gh", "api"], output=partial, stderr=message)
                result = self.check(("pending", "success"), initial={PULLS: [error]}, waits=(2,))
                self.assertIn("PR #27", result)
                self.assertNotIn("123", result)
                self.assertEqual(self.reads.count(PULLS), 3)

    def test_discovery_stops_after_http_and_metadata_failures_share_three_delays(self):
        initial = {RUN: [http_error(404)], PULLS: [[[]]],
                   "pulls/27": [dict(self.pr, mergeable=None)], MERGE_COMMIT: [http_error(404)]}
        result = self.check(error="HTTP 404", initial=initial, waits=(2, 4, 8))
        self.assertEqual(self.reads.count(MERGE_COMMIT), 1)
        self.assertIn("450", result)
        self.assertIn("dev", result)
        self.assertNotIn("Maintenance", result)
        self.check(error="HTTP 502", initial={PULLS: [http_error(502)] * 4}, waits=(2, 4, 8))
        self.assertEqual(self.reads.count(PULLS), 4)

    def test_discovery_fails_closed_on_non_transient_errors(self):
        for path, error in ((RUN, http_error(401)), (MERGE_COMMIT, http_error(403)),
                            (PULLS, http_error(404)), ("pulls/27", http_error(404)),
                            (REF, http_error(404)), (WORKFLOW, http_error(404)),
                            (RUN, http_error(422)), (PULLS, http_error(429)),
                            (RUN, subprocess.CalledProcessError(1, ["gh"], stderr=b"unknown problem"))):
            with self.subTest(path=path, stderr=error.stderr):
                self.check(error="GitHub API", initial={path: [error]})
                self.assertEqual(self.reads.count(path), 1)

    def test_known_invalid_evidence_stops_before_a_later_read_can_trigger_a_retry(self):
        for path, invalid, next_path, error in (
            (WORKFLOW, dict(state="disabled_manually"), RUN, "PR comparison"),
            ("pulls/27", dict(mergeable=False), EVENTS, "Resolve conflicts"),
            ("pulls/27", dict(merge_commit_sha="invalid"), EVENTS, "Git object"),
            (MERGE_COMMIT, dict(parents=[]), REF, "Outdated"),
            (MERGE_COMMIT, dict(tree={"sha": "invalid"}), REF, "Git object"),
        ):
            with self.subTest(path=path, invalid=invalid):
                initial = {path: [dict(self.data[path], **invalid)], next_path: [http_error(502)]}
                self.check(error=error, initial=initial)
                self.assertNotIn(next_path, self.reads)

    def test_late_association_is_checked_before_refreshing_the_listing(self):
        conflict = dict(self.data[RUN], pull_requests=[{"number": 123}])
        self.check(error="association", waits=(2,), initial={
            MERGE_COMMIT: [http_error(404)], RUN: [self.data[RUN], conflict],
            PULLS: [self.data[PULLS], http_error(502)]})
        self.assertEqual(self.reads.count(PULLS), 1)

    def test_transient_read_does_not_release_the_pinned_pr_or_source(self):
        replacement = [[dict(number=28, head=dict(sha=HEAD))]]
        self.check(error="PR changed", waits=(2,),
                   initial={MERGE_COMMIT: [http_error(404)], PULLS: [self.data[PULLS], replacement]})
        old = dict(self.data[RUN], pull_requests=[{"number": 123}])
        self.check(error="association", waits=(2,), initial={PULLS: [http_error(502)], RUN: [old]})
        self.env.update(GITHUB_EVENT_NAME="workflow_dispatch")
        changed = dict(self.data[RUN], head_branch="other")
        self.check(error="source", waits=(2,), initial={PULLS: [http_error(502)], RUN: [changed]})

    def test_final_verification_and_tree_reads_are_not_retried(self):
        for path in (RUN, PULLS, "pulls/27", EVENTS, MERGE_COMMIT, REF):
            with self.subTest(path=path):
                self.check(("pending",), "HTTP 502", initial={path: [self.data[path], http_error(502)]})
                self.assertEqual(self.reads.count(path), 2)
        self.check(("pending", "failure"), "HTTP 502", initial={TREE: [http_error(502)]})
        self.assertEqual(self.reads.count(TREE), 1)

    def test_tree_error_survives_a_second_failure_in_the_final_check(self):
        for failure, reason in ((dict(self.data[TREE], truncated=True), "Incomplete Git tree"),
                                (http_error(503), "HTTP 503")):
            with self.subTest(reason=reason):
                result = self.check(("pending",), "HTTP 502",
                                    initial={TREE: [failure], REF: [self.data[REF], http_error(502)]})
                self.assertIn(reason, result)
                self.assertIn("HTTP 502", result)
                self.assertNotIn("Maintenance", result)
                self.assertEqual(self.reads.count(TREE), 1)
                self.assertEqual(self.reads.count(REF), 2)

    def test_diagnostics_do_not_echo_raw_cli_output_or_retry_cancellation(self):
        for code, message in ((1, b"error connecting to api.github.com"),
                              (1, b"gh: private diagnostic (HTTP 403)"),
                              (2, b"gh: private diagnostic (HTTP 502)")):
            with self.subTest(code=code, message=message):
                failure = subprocess.CalledProcessError(code, ["gh", "api"], stderr=message)
                result = self.check(error="GitHub API", initial={RUN: [failure]})
                self.assertIn("GitHub API", result)
                self.assertNotIn("private diagnostic", result)
                self.assertNotIn("error connecting", result)
                self.assertEqual(self.reads.count(RUN), 1)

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
                    self.assertIn(name, self.check(("pending", "failure"), "Split"))

    def test_other_records_do_not_expand_the_protected_scope(self):
        self.after.extend(entry(p, directory=True) for p in ("records", "records/credits", "records/experiments-old"))
        self.change("tools")
        self.assertIn("Maintenance", self.check(("pending", "success")))

    def test_wrong_run_or_ambiguous_pr_never_writes(self):
        for obj, key, value, error in (
            (self.env, "COMPARE_RUN_ID", "450/../jobs", "run ID"),
            (self.notice, "head_sha", OTHER, "notification"),
            (self.notice, "id", 451, "notification"),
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
