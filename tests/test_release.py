"""Offline release checks for the trusted checkout. No Docker daemon or PR required."""
from hashlib import sha256
from pathlib import Path
import re
import shutil
import subprocess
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
    def check_workflow(self, name, permissions, artifacts, checkouts):
        source = workflow(name)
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
        self.assertEqual(set(actions), {"actions/checkout", "actions/upload-artifact"})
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
        source, _, checkouts = self.check_workflow(
            "history.yml", ["contents: read"], ["build/history/" + f for f in reports], 1)
        self.assertIn("bin/hack-af attempts check --branch origin/dev", source)
        self.assertRegex(block(source, "push:"), r"(?m)^branches: *\[dev\] *$")
        self.assertRegex(block(source, "history:"), r"(?m)^if: +github\.ref *== *'refs/heads/dev' *$")
        self.assertRegex(checkouts[0], r"(?m)^ *fetch-depth: +0 *$")
        self.assertNotRegex(checkouts[0], r"(?m)^ *ref:")

    def test_milestone_freezes_only_the_requested_main_without_hub_access(self):
        source, _, checkouts = self.check_workflow(
            "milestone.yml", ["contents: read"],
            ["build/milestone/submission.zip", "build/milestone/receipt.json"], 1)
        self.assertEqual(block(source, "on:").strip(), "workflow_dispatch:")
        self.assertIn("if: github.ref == 'refs/heads/main'", block(source, "freeze:"))
        self.assertIn("fetch-depth: 0", checkouts[0])
        self.assertIn('test "$(git rev-parse refs/remotes/origin/main)" = "$GITHUB_SHA"', source)
        self.assertIn('make milestone MAIN=origin/main REVISION="$GITHUB_SHA"', source)
        self.assertNotRegex(source, r"(?i)secrets\.|\bharbor\b|pull_request|git push")

    def test_comparison_keeps_pr_separate_from_trusted_tools(self):
        source, steps, checkouts = self.check_workflow(
            "compare.yml", ["contents: read", "pull-requests: read"],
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
