"""A paused worker can finish authorized work without spending more quota."""
from dataclasses import asdict
from io import BytesIO, TextIOWrapper
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from tools import attempts, contribute, quota, quota_codex, quota_host, research_refs
from tools import session_supervisor as supervisor


class QuotaReferenceTests(unittest.TestCase):
    def test_paused_run_can_confirm_and_retry_only_the_same_references(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(contribute, "ROOT", root))
        ready = {"status": "ready", "code": 0}
        self.enterContext(patch.object(supervisor, "start", return_value=ready))
        self.enterContext(patch.object(supervisor, "status", return_value=ready))
        send = self.enterContext(patch.object(supervisor, "_send"))
        probe = self.enterContext(patch.object(quota_codex, "probe"))
        policy = quota.Policy("codex", confirm_no_overage=True)
        probe.return_value = quota.Snapshot((quota.Window(75, None),), time.time())
        _, scope = quota_host.inspect(root, policy)
        base = "a" * 40
        started = contribute.launch(dict(
            status="planned", task="T001", issue=15, branch="origin/dev", base_commit=base,
            budget_sec=90, tier="extended", auto_pr=True, quota_policy=asdict(policy), quota_scope=scope))
        run = started["run"]
        directory = contribute.workspace() / run

        def cli(action, *args, data=b""):
            with TextIOWrapper(BytesIO(data)) as stdin, patch.object(sys, "stdin", stdin):
                return contribute.dispatch(contribute.options().parse_args([action, run, *args]))

        probe.return_value = quota.Snapshot((quota.Window(25, None),), time.time())
        self.assertEqual(cli("task")["status"], "paused")
        probe.side_effect = AssertionError("Only an explicit resume may restart research")
        self.assertEqual(cli("exec", data=b"blocked")["status"], "paused")
        cli("checkpoint", "--save-note", data=b"Private progress")
        self.assertEqual(cli("status")["status"], "paused")

        key = "A" + "1" * 20
        prior = dict(attempt_id=key, task="T001", base_commit=base, parent_attempts=[],
                     issue=15, comment=17, contributor="Alice")
        self.enterContext(patch.object(attempts, "reviewed", return_value=[prior]))
        self.enterContext(patch.object(research_refs.revisions, "_git", return_value=base.encode()))
        references = [dict(attempt_id=key, kind="uses", reason="Reused the earlier control.")]
        path = root / "refs.json"
        path.write_text(json.dumps(references))
        preview = cli("finish", "--references", str(path))
        self.assertFalse(preview["written"])
        send.assert_not_called()
        slot = directory / research_refs.SLOT
        self.assertFalse(slot.exists())

        confirmed = ["--references", str(path), "--confirm-references", preview["confirm"]]
        send.side_effect = [{"code": 0}, TimeoutError(), {"code": 0}]
        with self.assertRaises(TimeoutError):
            cli("finish", *confirmed)
        self.assertEqual(json.loads(slot.read_bytes()), preview)
        for private in ("Private progress", scope, "quota_policy", "quota_scope"):
            self.assertNotIn(private, slot.read_text())
        path.write_text("[]")
        other = cli("finish", "--references", str(path))
        with self.assertRaisesRegex(ValueError, "same confirmed"):
            cli("finish", "--references", str(path), "--confirm-references", other["confirm"])
        path.write_text(json.dumps(references))
        self.assertEqual(cli("finish", *confirmed)["code"], 0)
        self.assertEqual([call.args[1:] for call in send.call_args_list],
                         [("pack",), ("finish",), ("finish",)])
        self.assertEqual(research_refs.session(root, directory, "T001", base), references)
        self.assertTrue(quota_host.paused(directory))
