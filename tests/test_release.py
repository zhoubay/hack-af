"""Offline release checks for the trusted checkout. No Docker daemon or PR required."""
from hashlib import sha256
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from textwrap import dedent
import unittest


ROOT = Path(__file__).resolve().parents[1]


def workflow(name):
    source = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
    return "\n".join(line for line in source.splitlines()
                     if line.strip() and not line.lstrip().startswith("#"))


def block(source, key):
    """Read a unique indented block in these workflows, independent of step names."""
    lines = source.splitlines()
    index, = (i for i, line in enumerate(lines) if line.strip() == key)
    prefix = " " * (len(lines[index]) - len(lines[index].lstrip()) + 1)
    end = index + 1
    while end < len(lines) and lines[end].startswith(prefix):
        end += 1
    return dedent("\n".join(lines[index + 1:end]))


class ReleaseTests(unittest.TestCase):
    def check_workflow(self, source, permissions, artifacts, checkouts, extra_actions=()):
        self.assertEqual(len(re.findall(r"(?m)^ *permissions:", source)), 1)
        self.assertCountEqual(block(source, "permissions:").splitlines(), permissions)
        self.assertNotRegex(source, r"(?m)^ *pull_request_target:")
        steps = re.split(r"(?m)^- +", block(source, "steps:"))[1:]
        actions = {}
        for step in steps:
            match = re.search(r"(?m)^ *uses:\s*(\S+)", step)
            if match:
                action, _, pin = match[1].partition("@")
                self.assertRegex(pin, r"^[0-9a-f]{40}$")
                actions.setdefault(action, []).append(step)
        self.assertEqual(set(actions), {"actions/checkout", "actions/upload-artifact", *extra_actions})
        self.assertEqual(len(actions["actions/checkout"]), checkouts)
        for step in actions["actions/checkout"]:
            self.assertRegex(step, r"(?m)^ *persist-credentials: +false *$")
        upload, = actions["actions/upload-artifact"]
        self.assertCountEqual(block(upload, "path: |").splitlines(), artifacts)
        self.assertRegex(upload, r"(?m)^ *if-no-files-found: +error *$")
        return source, steps, actions["actions/checkout"]

    def test_make_defaults_to_dev_for_comparisons_and_main_for_milestones(self):
        source = (ROOT / "Makefile").read_text(encoding="utf-8")
        self.assertRegex(source, r"(?m)^BASE \?= origin/dev$")
        self.assertRegex(source, r"(?m)^MAIN \?= main$")

    def test_history_only_publishes_dev_reports(self):
        reports = ["history.html", "history.json", "history.md", "leaderboard.json", "leaderboard.md",
                   "contributors.html", "contributors.json"]
        source = workflow("history.yml")
        current = block(source, "current:")
        self.assertIn("github.ref == 'refs/heads/dev' && github.ref_protected", current)
        self.assertIn("github.repository == 'zhoubay/hack-af'", current)
        self.assertIn("git/ref/heads/dev", current)
        self.assertIn("queue: max", source.split("jobs:")[0])
        job = block(source, "history:")
        self.assertIn("needs.current.outputs.tip == github.sha", job)
        self.assertCountEqual(block(job, "permissions:").splitlines(),
                              ["contents: read", "actions: read", "pull-requests: read"])
        self.assertCountEqual(block(job, "path: |").splitlines(), ["build/history/" + f for f in reports])
        pins = re.findall(r"uses: (\S+)", job)
        self.assertCountEqual([pin.split("@")[0] for pin in pins],
                              ["actions/checkout", "actions/upload-artifact", "actions/upload-artifact",
                               "actions/upload-pages-artifact"])
        for pin in pins:
            self.assertRegex(pin, r"@[a-f0-9]{40}$")
        self.assertEqual(job.count("if-no-files-found: error"), 2)
        self.assertIn('tools/actions_history.py --bundle "$RUNNER_TEMP/pairs.json"', job)
        self.assertIn("path: ${{ runner.temp }}/pairs.json", job)
        self.assertIn("digest: ${{ steps.build.outputs.digest }}", job)
        name = "hack-af-pairs-${{ github.run_id }}-${{ github.run_attempt }}"
        self.assertIn("bundle: " + name, job)
        self.assertIn("name: " + name, job)
        self.assertIn("bin/hack-af attempts check --branch origin/dev", source)
        self.assertRegex(block(source, "push:"), r"(?m)^branches: *\[dev\] *$")
        self.assertIn("fetch-depth: 0", job)
        self.assertIn("persist-credentials: false", job)
        self.assertNotRegex(job, r"(?m)^ *ref:")
        self.assertIn('mkdir "$RUNNER_TEMP/standings"', source)
        self.assertIn('GH_TOKEN: ${{ github.token }}', source)
        self.assertIn('tools/leaderboard_page.py build/history/leaderboard.json --github > '
                      '"$RUNNER_TEMP/standings/index.html"', source)
        self.assertIn("path: ${{ runner.temp }}/standings", source)

    def test_only_the_conditional_archive_job_can_write_receipts(self):
        source = workflow("history.yml")
        archive = block(source, "archive:")
        self.assertEqual(source.count("contents: write"), 1)
        self.assertCountEqual(block(archive, "permissions:").splitlines(), ["contents: write", "actions: read"])
        self.assertIn("needs: history", archive)
        self.assertIn("github.repository == 'zhoubay/hack-af' && github.ref == 'refs/heads/dev'", archive)
        self.assertIn("github.ref_protected && needs.history.outputs.digest != ''", archive)
        self.assertIn("EXPECTED_DIGEST: ${{ needs.history.outputs.digest }}", archive)
        self.assertIn("persist-credentials: false", archive)
        self.assertIn("fetch-depth: 0", archive)
        self.assertNotRegex(archive, r"(?m)^ *ref:")
        checkout, = re.findall(r"uses: (\S+)", archive)
        self.assertRegex(checkout, r"^actions/checkout@[a-f0-9]{40}$")
        self.assertIn('gh run download "$GITHUB_RUN_ID"', archive)
        self.assertIn("BUNDLE: ${{ needs.history.outputs.bundle }}", archive)
        self.assertIn('-n "$BUNDLE"', archive)
        self.assertNotIn("GITHUB_RUN_ATTEMPT", archive)
        self.assertIn('tools/publish_promotions.py "$RUNNER_TEMP/archive/pairs.json"', archive)
        self.assertNotRegex(source, r"secrets\.|pull-requests: write|git push|gh pr create")

    def test_pages_deploys_only_the_current_protected_dev_without_checkout(self):
        source = workflow("history.yml")
        self.assertNotIn("pull_request", source)
        deploy = block(source, "deploy:")
        self.assertIn("needs: [history, archive]", deploy)
        self.assertIn("!cancelled() && github.repository == 'zhoubay/hack-af' && github.ref == 'refs/heads/dev'", deploy)
        self.assertIn("github.ref_protected && needs.history.result == 'success'", deploy)
        self.assertIn("needs.archive.result == 'success'", deploy)
        self.assertIn("needs.archive.result == 'skipped' && needs.history.outputs.digest == ''", deploy)
        self.assertCountEqual(block(deploy, "permissions:").splitlines(),
                              ["contents: read", "pages: write", "id-token: write"])
        self.assertIn("name: github-pages", block(deploy, "environment:"))
        self.assertIn("group: github-pages", block(deploy, "concurrency:"))
        action, = re.findall(r"uses: (\S+)", deploy)
        self.assertRegex(action, r"^actions/deploy-pages@[a-f0-9]{40}$")
        self.assertIn("if: steps.tip.outputs.current == 'true'", deploy)
        self.assertIn("repos/$GITHUB_REPOSITORY/git/ref/heads/dev", deploy)
        script = block(deploy, "run: |")
        for tip in ("current", "superseded"):
            with self.subTest(tip=tip), TemporaryDirectory() as tmp:
                out = Path(tmp) / "out"
                out.touch()
                subprocess.run(["bash", "-e"], check=True, text=True,
                               input='gh() { echo "$TIP"; }\n' + script,
                               env={"TIP": tip, "GITHUB_SHA": "current", "GITHUB_OUTPUT": str(out),
                                    "GITHUB_STEP_SUMMARY": str(Path(tmp) / "summary")})
                self.assertEqual(out.read_text().strip(), "current=true" if tip == "current" else "")

    def test_milestone_freezes_only_the_requested_main_without_hub_access(self):
        source, _, checkouts = self.check_workflow(
            workflow("milestone.yml"), ["contents: read"],
            ["build/milestone/submission.zip", "build/milestone/receipt.json"], 1)
        self.assertEqual(block(source, "on:").strip(), "workflow_dispatch:")
        self.assertIn("if: github.ref == 'refs/heads/main'", block(source, "freeze:"))
        self.assertIn("fetch-depth: 0", checkouts[0])
        self.assertIn('test "$(git rev-parse refs/remotes/origin/main)" = "$GITHUB_SHA"', source)
        self.assertIn('make milestone MAIN=origin/main REVISION="$GITHUB_SHA"', source)
        self.assertNotRegex(source, r"(?i)secrets\.|\bharbor\b|pull_request|git push")

    def test_comparison_keeps_pr_separate_from_trusted_tools(self):
        source, steps, checkouts = self.check_workflow(
            workflow("compare.yml").split("\n  gate:")[0], ["contents: read", "pull-requests: read", "actions: read"],
            ["trusted/build/pr/comparison.json", "trusted/build/pr/comparison.md"], 2)
        self.assertRegex(source, r"(?m)^ *BASE: +\$\{\{ *github\.event\.pull_request\.base\.sha"
                                 r" *\|\| *github\.sha *\}\} *$")
        trusted, proposed = checkouts
        self.assertRegex(trusted, r"(?m)^ *path: +trusted *$")
        self.assertRegex(trusted, r"(?m)^ *ref: +\$\{\{ *env\.BASE *\}\} *$")
        self.assertRegex(proposed, r"(?m)^ *path: +proposed *$")
        self.assertRegex(proposed, r"(?m)^ *fetch-depth: +0 *$")
        self.assertNotRegex(source, r"(?m)^ *defaults:")
        for step in steps:
            if re.search(r"(?m)^ *run:", step):
                if "GITHUB_STEP_SUMMARY" in step:
                    self.assertRegex(step, r"(?m)^ *run: +cat +trusted/build/pr/comparison\.md +>>")
                else:
                    self.assertRegex(step, r"(?m)^ *working-directory: +trusted *$")
                self.assertNotRegex(step, r"\b(?:cd|source|bash|sh|make +-C) +(?:\.\./)?proposed\b")
        self.assertIn("make images", source)
        self.assertIn("tools/compare.py --repo ../proposed", source)

    def test_pr_gate_uses_a_read_only_base_checkout_and_rechecks_live_revisions(self):
        source = workflow("compare.yml")
        compare = block(source, "compare:")
        self.assertIn("mode: ${{ steps.pin.outputs.mode }}", compare)
        self.assertIn("steps.initial.outcome == 'failure' || steps.current.outcome == 'failure'", compare)
        for key in ("score", "measurement"):
            self.assertIn(f"steps.current.outcome == 'success' && steps.evaluate.outputs.{key} || ''", compare)
        self.assertIn("!cancelled() && (success() || steps.evaluate.outputs.score != '')", compare)
        self.assertLess(compare.index("run: &verify_live"), compare.index("id: evaluate"))
        self.assertLess(compare.index("id: evaluate"), compare.index("id: current"))
        self.assertTrue(compare.endswith("run: *verify_live"))
        gate = block(source, "gate:")
        self.assertIn("needs: compare", gate)
        self.assertIn("if: ${{ always() && github.event_name == 'pull_request' }}", gate)
        self.assertIn("BASE: ${{ github.event.pull_request.base.sha }}", gate)
        self.assertIn("HEAD_SHA: ${{ github.event.pull_request.head.sha }}", gate)
        self.assertIn("MERGE_SHA: ${{ github.sha }}", gate)
        self.assertIn("PR_NUMBER: ${{ github.event.pull_request.number }}", gate)
        self.assertNotRegex(gate, r"permissions:|secrets\.|continue-on-error|working-directory:")
        action, = re.findall(r"uses: (\S+)", gate)
        self.assertRegex(action, r"^actions/checkout@[0-9a-f]{40}$")
        self.assertCountEqual(block(gate, "with:").splitlines(),
                              ["ref: ${{ env.BASE }}", "persist-credentials: false"])
        before, decision, after = gate.split("run: *verify_live")
        self.assertIn(action, before)
        self.assertIn("id: live", before)
        self.assertIn("if: env.MODE == 'promotion' || env.MODE == 'experiment'", decision)
        self.assertIn("MEASUREMENT: ${{ needs.compare.outputs.measurement }}", decision)
        self.assertIn("run: python3 -IB tools/pr_gate.py", decision)
        self.assertIn("id: current", decision)
        self.assertIn("!cancelled() && steps.live.outcome == 'success' && "
                      "(env.MODE == 'promotion' || env.MODE == 'experiment')", decision)
        self.assertIn("steps.current.outcome == 'failure'", after)
        self.assertIn("steps.current.outcome == 'success' && needs.compare.outputs.score || ''", gate)

    def test_gate_rejects_failed_stale_and_missing_measurements(self):
        gate = block(workflow("compare.yml"), "gate:")
        self.assertIn("MODE: ${{ needs.compare.outputs.mode }}", gate)
        guard = block(gate, "steps:").split("\n- ")[0]
        self.assertIn("RESULT: ${{ needs.compare.result }}", guard)
        for key in ("stale", "measurement", "score"):
            self.assertIn(key.upper() + ": ${{ needs.compare.outputs." + key + " }}", guard)
        script = block(guard, "run: |")
        self.assertNotIn("${{", script)
        for change, allowed, note in [
            ({}, True, ""),
            (dict(MODE="experiment"), True, ""),
            (dict(MODE="experiment", MEASUREMENT=""), False, "Missing"),
            (dict(MODE="experiment", SCORE=""), False, "Missing"),
            (dict(MODE="maintenance", MEASUREMENT="", SCORE=""), True, "Unchanged submission"),
            (dict(MODE="manual"), False, "Missing"),
            (dict(MODE=""), False, "Missing"),
            (dict(SCORE=""), False, "Missing"),
            (dict(MEASUREMENT=""), False, "Missing"),
            (dict(STALE="true"), False, "Stale"),
            (dict(RESULT="skipped"), False, "skipped"),
            (dict(RESULT="cancelled"), False, "cancelled"),
            (dict(RESULT="failure", MODE="maintenance"), False, "failure"),
        ]:
            with self.subTest(change=change), TemporaryDirectory() as tmp:
                path = Path(tmp) / "summary"
                path.touch()
                env = {"GITHUB_STEP_SUMMARY": str(path), "MODE": "promotion", "RESULT": "success",
                       "STALE": "false", "MEASUREMENT": "fixture", "SCORE": "Full 1000", **change}
                run = subprocess.run(["bash", "-e"], input=script, text=True, env=env)
                self.assertEqual(run.returncode == 0, allowed)
                self.assertIn(note, path.read_text())

    def test_score_check_only_mirrors_a_current_measured_pr(self):
        source = workflow("compare.yml")
        score = block(source, "score:")
        self.assertIn("needs: gate", score)
        self.assertIn("!cancelled() && github.event_name == 'pull_request' && "
                      "needs.gate.outputs.score != ''", score)
        self.assertIn("name: ${{ needs.gate.outputs.score || 'Full development score' }}", score)
        self.assertIn("permissions: {}", score)
        self.assertNotRegex(score, r"uses:|secrets\.|github\.token|continue-on-error")
        self.assertIn("RESULT: ${{ needs.gate.result }}", score)
        self.assertIn("SCORE: ${{ needs.gate.outputs.score }}", score)
        script = block(score, "run: |")
        self.assertNotIn("${{", script)
        with TemporaryDirectory() as tmp:
            for result in ("success", "failure", "cancelled", "skipped"):
                path = Path(tmp) / result
                env = {"SCORE": "Full 1000 · TM 0.1 → 0.2", "RESULT": result,
                       "GITHUB_STEP_SUMMARY": str(path)}
                run = subprocess.run(["bash", "-e"], input=script, text=True, env=env)
                self.assertEqual(run.returncode == 0, result == "success")
                self.assertEqual(path.read_text().strip(), env["SCORE"])

    def test_required_comparison_rejects_failed_or_skipped_merge_tests(self):
        source = workflow("compare.yml")
        self.assertEqual(block(source, "merge_tests:").splitlines(), [
            "if: github.event_name == 'pull_request'",
            "uses: ./.github/workflows/merge-tests.yml",
        ])
        job = block(source, "compare:")
        self.assertIn("needs: merge_tests", job)
        self.assertIn("!cancelled()", job)
        guard = "if: github.event_name == 'pull_request' && needs.merge_tests.result != 'success'"
        self.assertLess(job.index(guard), job.index("mode=maintenance"))
        self.assertIn("exit 1", job.split(guard)[1].split("- name:")[0])

    def test_isolated_merge_uses_base_runner_and_propagates_both_failures(self):
        source = workflow("merge-tests.yml")
        self.assertEqual(block(source, "permissions:"), "contents: read")
        self.assertIn("on: workflow_call", source)
        self.assertIn("ref: ${{ github.sha }}", source)
        self.assertIn("persist-credentials: false", source)
        self.assertIn('git -C proposed archive "$BASE:benchmark/runner"', source)
        self.assertNotRegex(source, r"secrets\.|github\.token|docker\.sock|continue-on-error")
        build, run = (dedent(part.split("\n      - name:")[0])
                      for part in source.split("        run: |\n")[1:])
        subprocess.run(["bash", "-n"], input=build, text=True, check=True)
        # Exercise the actual shell with a stand-in for the Docker CLI.
        for failure, count in (("none", 2), ("offline", 1), ("predictor", 2)):
            with self.subTest(failure=failure):
                fake = '''
docker() {
    echo "docker $*"
    if [[ "$*" == *"make kit check test"* ]]; then
        [[ $FAIL != offline ]]
    else
        [[ $FAIL != predictor ]]
    fi
}
'''
                result = subprocess.run(["bash"], input=fake + run, text=True, capture_output=True,
                                        env={"GITHUB_WORKSPACE": "/work", "FAIL": failure})
                self.assertEqual(result.returncode == 0, failure == "none", result.stderr)
                calls = [line for line in result.stdout.splitlines() if line.startswith("docker ")]
                self.assertEqual(len(calls), count)
                for call in calls:
                    for option in ("--network none", "--read-only", "--cap-drop ALL",
                                   "no-new-privileges", "--user 65534:65534",
                                   "src=/work/proposed,dst=/repo,readonly"):
                        self.assertIn(option, call)
                self.assertIn("make kit check test", calls[0])
                if count == 2:
                    self.assertIn("--entrypoint python hack-af-runner:merge-tests", calls[1])
                    self.assertIn("tools/predictor_tests.py", calls[1])

    def test_predictor_suite_rejects_empty_skipped_and_failing_runs(self):
        with TemporaryDirectory() as tmp:
            tests = Path(tmp) / "tests"
            tests.mkdir()
            (tests / "test_offline.py").write_text("raise RuntimeError('wrong suite')")
            for body in (None, "self.skipTest('missing')", "self.fail()", "pass"):
                with self.subTest(body=body):
                    if body:
                        (tests / "test_predictor_fixture.py").write_text(
                            "import unittest\nclass Check(unittest.TestCase):\n"
                            f"    def test_it(self): {body}\n")
                    result = subprocess.run([sys.executable, "-IB", ROOT / "tools/predictor_tests.py"],
                                            cwd=tmp, capture_output=True, text=True)
                    self.assertEqual(result.returncode == 0, body == "pass", result.stderr)

    def test_runner_context_excludes_unrelated_files(self):
        # Exercise the actual make recipe with inert file contents. Only the
        # tools below are on PATH, so the test never connects to a Docker host.
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copyfile(ROOT / "Makefile", root / "Makefile")
            runner = root / "benchmark" / "runner"
            runner.mkdir(parents=True)
            expected = {name: name.encode() for name in ("Dockerfile", "entrypoint.py", "requirements.txt")}
            checksums = []
            for name, data in expected.items():
                (runner / name).write_bytes(data)
                checksums.append(f"{sha256(data).hexdigest()}  benchmark/runner/{name}\n")
            (root / "benchmark.sha256").write_text("".join(checksums))
            (runner / ".env").write_text("fixture")
            (runner / "scratch.txt").write_text("fixture")
            tools = root / "bin"
            tools.mkdir()
            for name in ("cat", "sha256sum", "tar"):
                (tools / name).symlink_to(shutil.which(name))
            docker = tools / "docker"
            docker.write_text(
                '#!/bin/sh\nset -eu\n'
                'case "$*" in\n'
                '  "build "*" -") cat > runner.tar ;;\n'
                '  "build "*"--target scorer "*" benchmark") : ;;\n'
                '  *) exit 1 ;;\n'
                'esac\n')
            docker.chmod(0o700)
            subprocess.run([shutil.which("make"), "images"], cwd=root, check=True,
                           env={"PATH": str(tools)}, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, timeout=20)
            with tarfile.open(root / "runner.tar") as archive:
                self.assertCountEqual(archive.getnames(), expected.keys())
                for member in archive:
                    self.assertTrue(member.isfile())
                    self.assertEqual(archive.extractfile(member).read(), expected[member.name])
