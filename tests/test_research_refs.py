"""Offline host confirmation, supervised handoff and PR attribution."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import test_improve_publish as publishing
from tools import attempts, contribute, improve, improve_publish, research_refs as refs
from tools import session_supervisor as supervisor


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.folder = Path(root.name).resolve()
        self.file = self.folder / "refs.json"
        self.base = "a" * 40
        self.key = "A" + "1" * 20
        self.citations = [dict(attempt_id=self.key, kind="explains", reason="Isolated the panel difference.")]
        self.file.write_text(json.dumps(self.citations))
        self.task = "T001"
        self.prior = dict(attempt_id=self.key, task=self.task, base_commit=self.base, parent_attempts=[],
                          contributor="Alice", issue=22, comment=345)
        self.enterContext(patch.object(attempts, "reviewed", return_value=[self.prior]))

    def test_round_trip_and_tampering(self):
        data = dict(task=self.task, base_commit=self.base, candidate_commit="b" * 40,
                    patch_sha256="c" * 64, references=self.citations)
        body = "Earlier content\n\n" + refs.markdown(data)
        self.assertEqual(refs.parse(body.replace("\n", "\r\n")), data)
        for changed in ("", body * 2, body.replace("Isolated", "Removed", 1),
                        body.replace("explains", "uses"), body.replace('"task":', '"task":"T001","task":'),
                        body.replace(' -->', ''), body.replace("b" * 40, "c" * 41)):
            with self.subTest(body=changed), self.assertRaises(ValueError):
                refs.parse(changed)

    def test_invalid_prose_paths_fields_and_duplicate_citations(self):
        ref, = self.citations
        invalid = [None, {}, [ref, ref], [{}], [dict(ref, user="spoof")], [dict(ref, kind="mentioned")],
                   [dict(ref, attempt_id="A")], [dict(ref, attempt_id="A" + str(i)*20) for i in range(9)]]
        invalid += [[dict(ref, reason=s)] for s in ("@user", "\n-", "https://site", "token=hidden",
                                                   "surprise -->", "`", "x" * 401)]
        for case in invalid:
            with self.subTest(case=case), self.assertRaises(ValueError):
                refs.validate(case)
        link = self.folder / "link"
        link.symlink_to(self.file)
        with self.assertRaises(ValueError):
            refs.preview(self.folder, self.task, self.base, link, None)

    def test_task_and_ancestry_must_be_visible(self):
        with patch.object(refs.revisions, "_git", return_value=self.base.encode()):
            for change in (dict(base_commit="f" * 40), dict(task="T002"),
                           dict(parent_attempts=["A" + "3" * 20])):
                with patch.object(attempts, "reviewed", return_value=[dict(self.prior, **change)]), \
                        self.assertRaisesRegex(ValueError, "earlier reviewed"):
                    refs.check(self.folder, self.task, self.base, self.citations)

    def test_direct_improve_previews_before_trial_and_freezes_file(self):
        self.enterContext(patch.object(improve.rounds, "current"))
        options = ["improve", "--research-task", self.task, "--references", str(self.file),
                   "--out", str(self.folder / "out"), "--auto-pr", "--agent", "oracle"]
        self.enterContext(patch.object(refs.revisions, "_git", return_value=self.base.encode()))
        self.enterContext(patch.object(improve, "pin", return_value=self.base))
        github = self.enterContext(patch.object(improve_publish, "GitHub"))
        self.enterContext(patch.object(improve.improve_task, "build"))
        self.enterContext(patch.object(improve, "_assign"))
        launch = self.enterContext(patch.object(improve, "launch", return_value=(self.folder, None)))
        report = dict(candidate_commit="b" * 40, status="improved", eligible=True, delta=.01,
                      patch_sha256="c" * 64)
        self.enterContext(patch.object(improve.improve_review, "review", return_value=report))
        send = self.enterContext(patch.object(improve_publish, "publish", return_value={"created": True}))
        preview = improve.run(improve.options().parse_args(options))
        self.assertFalse(preview["written"])
        self.assertEqual(preview["references"], self.citations)
        launch.assert_not_called()
        github.assert_not_called()
        with self.assertRaisesRegex(ValueError, "Preview again"):
            improve.run(improve.options().parse_args([*options, "--confirm-references", "0" * 64]))
        send.assert_not_called()
        launch.side_effect = lambda *a: (self.file.unlink() or self.folder, None)
        improve.run(improve.options().parse_args([*options, "--confirm-references", preview["confirm"]]))
        self.assertEqual(send.call_args.kwargs["references"], self.citations)

    def test_finish_preview_is_host_only_and_retry_cannot_swap_references(self):
        self.enterContext(patch.object(refs.revisions, "_git", return_value=self.base.encode()))
        self.enterContext(patch.object(contribute, "ROOT", self.folder))
        self.enterContext(patch.object(supervisor, "status", return_value={"status": "ready"}))
        run = "1" * 12
        root = contribute.workspace() / run
        root.mkdir(mode=0o700)
        plan = dict(run=run, task=self.task, base_commit=self.base, started_at=1, issue=22,
                    auto_pr=False, budget_sec=600, tier="extended", supports_references=True)
        args = ["finish", run, "--references", str(self.file)]
        def finish(*extra):
            return contribute.dispatch(contribute.options().parse_args([*args, *extra]))
        path = root / "plan.json"
        path.write_text(json.dumps(plan))
        with self.assertRaisesRegex(ValueError, "auto-pr"):
            finish()
        path.write_text(json.dumps(dict(plan, auto_pr=True)))
        send = self.enterContext(patch.object(supervisor, "_send"))
        preview = finish()
        fields = ("--confirm-references", preview["confirm"])
        self.file.write_text(json.dumps([dict(self.citations[0], kind="uses")]))
        with self.assertRaisesRegex(ValueError, "Preview again"):
            finish(*fields)
        self.file.write_text(json.dumps(self.citations))
        send.assert_not_called()
        self.assertFalse((root / refs.SLOT).exists())
        send.side_effect = [{"code": 1}, {"code": 0}, TimeoutError(), {"code": 0}]
        self.assertEqual(finish(*fields)["code"], 1)
        self.assertFalse((root / refs.SLOT).exists())
        with self.assertRaises(TimeoutError):
            finish(*fields)
        with self.assertRaisesRegex(ValueError, "same confirmed"):
            supervisor.finish(root)
        finish(*fields)
        self.assertEqual([call.args[1:] for call in send.call_args_list],
                         [("pack",), ("pack",), ("finish",), ("finish",)])
        self.assertEqual(refs.session(self.folder, root, self.task, self.base), self.citations)
        (root / refs.SLOT).write_bytes(attempts.encode(dict(preview, run="2" * 12)))
        with self.assertRaises(ValueError):
            refs.session(self.folder, root, self.task, self.base)

    def test_offline_publication_with_same_candidate_is_idempotent(self):
        case = publishing.PublishTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.prior.update(base_commit=case.base, contributor="Alice", issue=22, comment=345)
        review = dict(case.review, research_task=self.task)
        def submit(references):
            return improve_publish.publish(case.source, review, bundle=case.bundle, agent="session",
                                           upstream=publishing.UPSTREAM, client=case.client,
                                           references=references)
        self.assertTrue(submit(self.citations)["created"])
        self.assertFalse(submit(self.citations)["created"])
        body = case.client.prs[0]["body"]
        self.assertEqual(refs.parse(body), refs.record(review, self.citations))
        preview = refs.preview(case.source, self.task, case.base, self.file, None)
        self.assertIn(preview["sources"], body)
        self.assertIn(f"[{self.key}](https://github.com/zhoubay/hack-af/issues/22#issuecomment-345)"
                      " by `Alice`", body)
        self.assertNotIn("@Alice", body)
        with self.assertRaises(improve_publish.PublishError):
            submit([dict(self.citations[0], kind="uses")])
        self.assertEqual([name for name, _ in case.client.writes], ["push", "pr"])
