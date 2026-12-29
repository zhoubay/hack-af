"""Exercise the GitHub promotion step and ruleset reconciliation without a network."""
import base64
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from tools import branch_policy as policy


class GitHub:
    def __init__(self):
        self.repo = {"full_name": policy.REPO, "owner": {"id": 42, "type": "User", "login": "zhoubay"},
                     "default_branch": "main", "permissions": {"admin": True}, "allow_merge_commit": True}
        self.rules = {}
        self.writes = []
        self.login = "zhoubay"

    def __call__(self, method, path, data=None):
        root = "repos/" + policy.REPO
        endpoint = root + "/rulesets"
        if method == "GET":
            if path == "user":
                return dict(id=42, login=self.login)
            if path == root:
                return deepcopy(self.repo)
            if path.startswith(root + "/contents/"):
                name = path.split("?")[0].split("/")[-1]
                path = policy.ROOT / ".github/workflows" / name
                return {"content": base64.b64encode(path.read_bytes())}
            if path.startswith(endpoint + "?"):
                return list(self.rules.values())
            if path.startswith(endpoint + "/"):
                return deepcopy(self.rules[int(path.split("/")[-1])])
        self.writes.append((method, path, data))
        if method == "POST" and path == endpoint:
            i = len(self.rules) + 1
            self.rules[i] = dict(id=i, **deepcopy(data))
            return self.rules[i]
        if method == "PATCH" and path == root and data == {"default_branch": "dev"}:
            self.repo.update(data)
            return self.repo
        raise AssertionError((method, path))


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(StringIO()))

    def test_separate_owner_and_non_bypassable_review_rules(self):
        owner, dev, main, integrity, immutable, publish = policy.rulesets(42)
        self.assertEqual(owner["bypass_actors"], [
            {"actor_id": 42, "actor_type": "User", "bypass_mode": "pull_request"}])
        self.assertEqual([r["type"] for r in owner["rules"]], ["update"])
        self.assertEqual(owner["conditions"]["ref_name"]["include"], ["refs/heads/dev", "refs/heads/main"])
        for spec, branch in [(dev, "dev"), (main, "main")]:
            self.assertEqual(spec["bypass_actors"], [])
            self.assertEqual(spec["conditions"]["ref_name"], {"include": ["refs/heads/" + branch], "exclude": []})
            by_type = {r["type"]: r.get("parameters") for r in spec["rules"]}
            self.assertEqual(set(by_type), {"non_fast_forward", "deletion", "pull_request", "required_status_checks"})
            self.assertEqual(by_type["pull_request"]["allowed_merge_methods"], ["merge"])
            status = by_type["required_status_checks"]
            self.assertIs(status["strict_required_status_checks_policy"], branch == "dev")
            self.assertEqual(status["required_status_checks"],
                             [{"context": policy.CHECKS[branch], "integration_id": policy.ACTIONS}])
        self.assertEqual(integrity["conditions"], dev["conditions"])
        self.assertEqual(integrity["bypass_actors"], [])
        self.assertEqual(integrity["rules"], [{"type": "required_status_checks", "parameters": {
            "strict_required_status_checks_policy": True,
            "required_status_checks": [{"context": "Trusted promotion workflow", "integration_id": policy.ACTIONS}],
        }}])
        for spec in (immutable, publish):
            self.assertEqual(spec["target"], "tag")
            self.assertEqual(spec["conditions"]["ref_name"],
                             {"include": ["refs/tags/exp/*", "refs/tags/exp/**/*"], "exclude": []})
        self.assertEqual(immutable["bypass_actors"], [])
        self.assertEqual([r["type"] for r in immutable["rules"]], ["update", "deletion"])
        self.assertEqual(publish["rules"], [{"type": "creation"}])
        self.assertEqual(publish["bypass_actors"], [{"actor_id": 42, "actor_type": "User", "bypass_mode": "always"}])

    def test_upgrade_preserves_live_checks_and_blocks_bypass_of_tag_immutability(self):
        api = GitHub()
        api.repo["default_branch"] = "dev"
        existing = policy.rulesets(42)
        api.rules = {i: dict(id=i, **spec) for i, spec in enumerate(existing[:3], 1)}
        policy.configure(api, True)
        self.assertEqual([body for _, _, body in api.writes], existing[3:])
        api.writes.clear()
        api.rules[5]["bypass_actors"] = deepcopy(api.rules[6]["bypass_actors"])
        with self.assertRaisesRegex(policy.Failure, "immutable experiments"):
            policy.configure(api)
        self.assertFalse(api.writes)

    def test_resume_after_github_omits_update_parameters(self):
        api = GitHub()
        existing, *remaining = policy.rulesets(42)
        existing["rules"] = [{"type": "update"}]
        api.rules[1] = dict(id=1, **existing)
        policy.configure(api, True)
        self.assertEqual([body for _, _, body in api.writes],
                         [*remaining, {"default_branch": "dev"}])
        api.writes.clear()
        policy.configure(api, True)
        policy.configure(api)
        self.assertFalse(api.writes)

    def test_only_empty_update_parameters_can_mean_disabled(self):
        owner, dev = policy.rulesets(42)[:2]
        update, = owner["rules"]
        self.assertTrue(policy.matches({"type": "update", "parameters": {}}, update))
        for value in (True, 0, "false", None):
            rule = {"type": "update", "parameters": {"update_allows_fetch_and_merge": value}}
            self.assertFalse(policy.matches(rule, update))
        for rule in ({"type": "deletion"}, {"type": "update", "parameters": None},
                     {"type": "update", "parameters": {"other": True}}):
            self.assertFalse(policy.matches(rule, update))
        for spec in (owner, dev):
            actual = deepcopy(spec)
            del actual["bypass_actors"]
            self.assertFalse(policy.matches(actual, spec))
        for rule in dev["rules"]:
            if "parameters" in rule:
                self.assertFalse(policy.matches({"type": rule["type"]}, rule))

    def test_no_changes_on_check_or_second_apply(self):
        api = GitHub()
        with self.assertRaises(policy.Failure):
            policy.configure(api)
        self.assertFalse(api.writes)
        policy.configure(api, True)
        self.assertEqual([m for m, _, _ in api.writes], ["POST"] * 6 + ["PATCH"])
        self.assertEqual(api.repo["default_branch"], "dev")
        api.writes.clear()
        policy.configure(api)
        policy.configure(api, True)
        self.assertFalse(api.writes)

    def test_wrong_owner_existing_bypass_and_unrelated_rules(self):
        api = GitHub()
        api.login = "collaborator"
        with self.assertRaises(policy.Failure):
            policy.configure(api, True)
        self.assertFalse(api.writes)
        api.login = "zhoubay"
        api.rules[1] = {"name": "Unrelated", "id": 1}
        policy.configure(api, True)
        self.assertEqual(api.rules[1], {"name": "Unrelated", "id": 1})
        api.writes.clear()
        api.rules[4]["bypass_actors"].append({"actor_type": "DeployKey"})
        del api.rules[2]
        with self.assertRaises(policy.Failure):
            policy.configure(api, True)
        self.assertFalse(api.writes)

    def test_live_promotion_step(self):
        text = (policy.ROOT / ".github/workflows/promote.yml").read_text()
        self.assertIn("branches: [main]", text)
        self.assertIn("name: Require dev promotion", text)
        self.assertNotIn("uses:", text)
        self.assertNotIn("if: ", text)
        step = text.split("        run: |\n", 1)[1]
        with TemporaryDirectory() as directory:
            gh = Path(directory) / "gh"
            gh.write_text("""#!/bin/bash
set -eu
case "$2" in
  repos/zhoubay/hack-af/git/ref/heads/dev) echo "$LIVE_DEV" ;;
  repos/zhoubay/hack-af/git/ref/heads/main) echo "$LIVE_MAIN" ;;
  *) exit 2 ;;
esac
""")
            gh.chmod(0o700)
            env = dict(PATH=directory + os.pathsep + os.defpath, GITHUB_REPOSITORY=policy.REPO,
                       SOURCE="dev", TARGET="main", BASE_REPO_ID="1", HEAD_REPO_ID="1",
                       HEAD_SHA="a"*40, BASE_SHA="b"*40, LIVE_DEV="a"*40, LIVE_MAIN="b"*40)
            for change in ({}, {"SOURCE": "topic"}, {"HEAD_REPO_ID": "2"}, {"HEAD_REPO_ID": ""},
                           {"SOURCE": "Dev"}, {"TARGET": "dev"}, {"LIVE_DEV": "c"*40}, {"LIVE_MAIN": "c"*40}):
                with self.subTest(change=change):
                    result = subprocess.run(["bash", "-c", step], env={**env, **change},
                                            capture_output=True, timeout=5)
                    self.assertEqual(result.returncode == 0, not change, result.stderr)
