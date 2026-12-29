"""Offline checks for the private Hub workflow. No Harbor or YAML dependency."""
from pathlib import Path
import re
import os
import tempfile
import subprocess
from textwrap import dedent
import unittest


WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/sync-hub.yml"
DEV = "github.repository == 'zhoubay/hack-af' && github.ref == 'refs/heads/dev'"
PYTHON = '"$RUNNER_TEMP/venv/bin/python" -IB tools/hub_sync.py '


def steps(job):
    return re.split(r"(?m)^      - ", job)[1:]


class HubWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = WORKFLOW.read_text(encoding="utf-8")
        cls.header, jobs = cls.source.split("\njobs:\n")
        cls.validate, cls.publish = jobs.split("\n  publish:\n")

    def test_only_official_dev_runs_in_one_read_only_queue(self):
        self.assertEqual(self.header.split("\non:\n")[1].split("\n\n")[0],
                         "  push:\n    branches: [dev]\n  workflow_dispatch:")
        self.assertIn("\npermissions:\n  contents: read\n\n", self.header)
        self.assertEqual(self.source.count("permissions:"), 1)
        self.assertIn("group: hack-af-hub-improve-${{ github.ref }}\n  cancel-in-progress: false",
                      self.header)
        self.assertIn(f"    if: {DEV}\n", self.validate)
        self.assertIn(f"    if: {DEV} && github.ref_protected && needs.validate.outputs.digest != ''\n", self.publish)
        self.assertIn("    needs: validate\n", self.publish)
        self.assertIn("    environment: harbor-private\n", self.publish)
        self.assertNotIn("environment:", self.validate)
        self.assertNotRegex(self.source, r"pull_request|continue-on-error|always\(\)")

    def test_independent_rebuilds_at_the_same_commit(self):
        for job in (self.validate, self.publish):
            self.assertIn("runs-on: ubuntu-24.04", job)
            checkout = steps(job)[0]
            self.assertEqual(job.count("uses:"), 1)
            self.assertRegex(checkout, r"uses: actions/checkout@[0-9a-f]{40}\s")
            self.assertIn("ref: ${{ github.sha }}", checkout)
            self.assertIn("fetch-depth: 0", checkout)
            self.assertIn("persist-credentials: false", checkout)
            self.assertIn('test "$(git rev-parse HEAD)" = "$GITHUB_SHA"', job)
            self.assertIn("sys.version_info < (3, 12)", job)
            self.assertIn('python3 -IB -m venv "$RUNNER_TEMP/venv"', job)
            self.assertIn("pip install 'harbor==0.31.0' 'harbor-framework-client==0.11.0'", job)
            build, = (step for step in steps(job) if "id: build" in step)
            self.assertIn(PYTHON + 'build --base "$GITHUB_SHA" --out "$RUNNER_TEMP/hack-af-improve" '
                          '>> "$GITHUB_OUTPUT"', build)
            for step in steps(job):
                if "run: |" in step:
                    script = dedent(step.split("run: |\n")[1])
                    subprocess.run(["bash", "-n"], input=script, text=True, check=True)

    def test_queued_snapshots_skip_when_the_checkout_is_obsolete(self):
        for job in (self.validate, self.publish):
            _, snapshot, *rest = steps(job)
            self.assertIn("id: snapshot", snapshot)
            self.assertIn("git rev-parse --verify refs/remotes/origin/dev", snapshot)
            self.assertIn('if [[ "$tip" == "$GITHUB_SHA" ]]; then', snapshot)
            for step in rest:
                guard = "latest" if "secrets.HARBOR_API_KEY" in step else "snapshot"
                self.assertIn(f"if: steps.{guard}.outputs.current == 'true'", step)

    def test_manual_sync_without_a_key_cannot_report_success(self):
        script = dedent(steps(self.publish)[-1].split("run: |\n", 1)[1])
        with tempfile.TemporaryDirectory() as tmp:
            summary = Path(tmp) / "summary"
            for event, code in (("push", 0), ("workflow_dispatch", 1)):
                env = dict(PATH=os.defpath, GITHUB_EVENT_NAME=event, GITHUB_STEP_SUMMARY=str(summary))
                run = subprocess.run(["bash", "-eu"], input=script, env=env, capture_output=True, text=True)
                self.assertEqual(run.returncode, code)
                self.assertIn("::error::" if code else "::warning::", run.stdout)
                self.assertIn("not synced", summary.read_text())

    def test_real_local_oracle_checks_the_selected_snapshot(self):
        self.assertIn("digest: ${{ steps.build.outputs.digest }}", self.validate)
        self.assertNotRegex(self.validate, r"--dry-run|--model|--upload|--launch|--server")
        self.assertIn("make kit check test", self.validate)
        self.assertLess(self.validate.index("id: build"), self.validate.index("--agent oracle"))
        self.assertIn('"$RUNNER_TEMP/venv/bin/harbor" run --path "$RUNNER_TEMP/hack-af-improve"',
                      self.validate)
        self.assertIn('--agent oracle --env docker --force-build --n-concurrent 1 '
                      '--jobs-dir "$RUNNER_TEMP/oracle"', self.validate)
        self.assertIn(PYTHON + 'oracle --base "$GITHUB_SHA" --jobs "$RUNNER_TEMP/oracle"',
                      steps(self.validate)[-1])

    def test_only_final_step_can_publish_after_matching_digest_and_live_ref(self):
        compare, latest, publish = steps(self.publish)[-3:]
        self.assertIn("EXPECTED: ${{ needs.validate.outputs.digest }}", compare)
        self.assertIn("ACTUAL: ${{ steps.build.outputs.digest }}", compare)
        self.assertIn('[[ "$EXPECTED" =~ ^[0-9a-f]{64}$ ]]', compare)
        self.assertIn('test "$ACTUAL" = "$EXPECTED"', compare)
        self.assertIn("id: latest", latest)
        self.assertIn("GH_TOKEN: ${{ github.token }}", latest)
        self.assertEqual(self.source.count("github.token"), 1)
        self.assertIn('gh api "repos/$GITHUB_REPOSITORY/git/ref/heads/dev"', latest)
        self.assertIn('if [[ "$live" == "$GITHUB_SHA" ]]; then', latest)
        self.assertIn("echo 'current=true' >> \"$GITHUB_OUTPUT\"", latest)
        self.assertIn("if: steps.latest.outputs.current == 'true'", publish)
        self.assertNotRegex(self.source.removesuffix(publish), r"secrets\b|HARBOR_API_KEY")
        self.assertIn("HARBOR_API_KEY: ${{ secrets.HARBOR_API_KEY }}", publish)
        self.assertIn("EXPECTED: ${{ needs.validate.outputs.digest }}", publish)
        guard, command = publish.split(PYTHON)
        self.assertIn('if [[ -z "${HARBOR_API_KEY:-}" ]]; then', guard)
        self.assertIn("::warning::", guard)
        self.assertIn("GITHUB_STEP_SUMMARY", guard)
        self.assertIn("exit 0", guard)
        self.assertEqual(command.strip(), 'publish --base "$GITHUB_SHA" '
                         '--task "$RUNNER_TEMP/hack-af-improve" --digest "$EXPECTED"')
