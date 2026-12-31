"""Independent checkouts share one temporary bare remote. No online calls."""
from datetime import datetime, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import attribution_budget as budget, attribution_model as model, experiment_archive
from tools.improve_publish import PublishError
from tools.improve_review import _git


FACTS = dict(added=4, removed=1, functions=1, source_fingerprints=8, unique_added=3,
             candidate_edits=11, simple_call=False, alternative=False, exact=False)
DECISION = ("uses", model._reason("uses", FACTS, True))
JAN = datetime(2027, 1, 15, tzinfo=budget.ZONE)


def reserve(name):
    return model.reserve(name, model.prepare(name, FACTS, True))


class Budget(unittest.TestCase):
    def setUp(self):
        self.remote = Path(self.enterContext(TemporaryDirectory())).resolve()
        _git(self.remote, "init", "--bare", "--quiet", "--template=")
        self.clock = self.enterContext(patch.object(budget, "_now", return_value=JAN))
        self.call = self.enterContext(patch.object(model, "call", return_value=(*DECISION, 100)))

    def review(self, name=model.FLASH, binding="a", **options):
        return budget.review(binding * 64, name, FACTS, True, "dummy", remote=self.remote, **options)

    def seed(self, entries):
        with TemporaryDirectory() as work:
            _git(work, "init", "--bare", "--quiet", "--template=")
            budget._save(Path(work), self.remote, None, "2027-01", entries)

    def entries(self):
        return json.loads(_git(self.remote, "show", budget.REF + ":budget.json"))["entries"]

    def test_equal_to_project_cap_cache_hits_and_month_rollover(self):
        self.assertEqual(budget.LIMIT, 20_000_000)
        pro = reserve(model.PRO)
        self.seed({"0" * 64: [budget.LIMIT - pro - 100]})
        self.assertEqual(self.review(), DECISION)
        self.call.return_value = (*DECISION, pro)
        self.assertEqual(self.review(model.PRO), DECISION)
        self.assertEqual(sum(v[0] for v in self.entries().values()), budget.LIMIT)
        self.assertEqual(self.review(retry=True), DECISION)
        with self.assertRaises(budget.Unavailable):
            self.review(binding="b")
        self.assertEqual(self.call.call_count, 2)
        feb = JAN.replace(month=2, day=1)
        self.clock.return_value = feb - timedelta(minutes=5)
        with self.assertRaisesRegex(budget.Unavailable, "boundary"):
            self.review(binding="b")
        self.clock.return_value = feb
        self.assertEqual(self.review(model.PRO), DECISION)
        self.assertEqual(list(self.entries().values()), [[pro, *DECISION]])
        self.assertEqual(self.call.call_count, 3)

    def test_failure_is_prepaid_and_explicit_retry_is_charged_once(self):
        maximum = reserve(model.FLASH)

        def timeout(*_):
            self.assertEqual(list(self.entries().values()), [[maximum]])
            raise TimeoutError

        self.call.side_effect = timeout
        with self.assertRaises(TimeoutError):
            self.review()
        self.call.side_effect = None
        with self.assertRaises(budget.Unavailable):
            self.review()
        self.assertEqual(self.review(retry=True), DECISION)
        self.assertEqual(self.review(), DECISION)
        self.assertCountEqual(self.entries().values(), [[maximum], [100, *DECISION]])
        self.assertEqual(self.call.call_count, 2)

    def test_repeated_interruption_cannot_open_a_third_reservation(self):
        self.call.return_value = (*DECISION, reserve(model.FLASH) + 1)
        for retry in (False, True, True):
            with self.assertRaises(ValueError):
                self.review(retry=retry)
        self.assertEqual(self.call.call_count, 2)
        self.assertEqual(list(self.entries().values()), [[reserve(model.FLASH)]] * 2)

    def test_concurrent_identical_reservation_only_winner_can_call(self):
        send = experiment_archive._remote
        first = True

        def race(work, remote, action, *args):
            nonlocal first
            if first and action == "push":
                first = False
                # A second process wins after the first process checks the tip.
                # It loses its response, leaving just the reservation on the ref.
                with self.assertRaises(TimeoutError):
                    self.review()
            return send(work, remote, action, *args)

        self.call.side_effect = TimeoutError
        with patch.object(experiment_archive, "_remote", race), self.assertRaises(PublishError):
            self.review()
        self.call.assert_called_once()
        self.assertEqual(list(self.entries().values()), [[reserve(model.FLASH)]])

    def test_bad_state_and_missing_secret_cannot_grant_budget(self):
        with self.assertRaises(budget.Unavailable):
            budget.review("a" * 64, model.PRO, FACTS, True, "", remote=self.remote)
        self.seed({"0" * 64: [budget.LIMIT], "1" * 64: [1]})
        with self.assertRaisesRegex(ValueError, "spend"):
            self.review()
        self.call.assert_not_called()
