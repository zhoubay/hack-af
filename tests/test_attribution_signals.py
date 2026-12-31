"""Replicate the two #65 matches from disposable commits, without running a predictor."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools import attribution_review as review, attribution_signals as signals, attempts
from tools.improve_review import _git


ORIGINAL = "Q8189145009"
OTHER = "Q8177636618"
BASE = """raise RuntimeError('untrusted candidate')
def predict(sequence, labels, rng):
    coords = build(sequence,labels,rng)
    return coords
"""
SELECTOR = BASE.replace("coords = build(sequence,labels,rng)", """draws = [build(sequence, labels, rng) for _ in range(5)]
    coords = choose(draws)""") + """
def choose(draws):
    best = draws[0]
    rank = score(best)
    for item in draws[1:]:
        if score(item) > rank:
            best, rank = item, score(item)
    return best
"""
VOTE = BASE.replace("coords = build(sequence,labels,rng)", "coords = vote(sequence, labels, rng)") + """
def vote(sequence, labels, rng):
    options = sample(sequence, labels, rng)
    maps = distance_maps(options)
    center = median(maps)
    index = closest(center, maps)
    return options[index]
"""


class Signals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.repo = Path(temp.name).resolve()
        _git(cls.repo, "init", "--quiet", "--template=")
        (cls.repo / "submission").mkdir()
        (cls.repo / "submission/RULES.md").write_text("Test\n")
        cls.base = cls.commit(BASE)
        cls.head = cls.commit(SELECTOR)
        cls.rows = [
            dict(id=ORIGINAL, fingerprints=review.fingerprints(cls.repo, cls.base, cls.head)),
            dict(id=OTHER, fingerprints=review.fingerprints(cls.repo, cls.base, cls.commit(VOTE))),
        ]

    @classmethod
    def commit(cls, code):
        (cls.repo / "submission/predict.py").write_bytes(code.encode())
        _git(cls.repo, "add", "--all")
        _git(cls.repo, "commit", "--quiet", "-m", "Fixture", timestamp=1735732800)
        return _git(cls.repo, "rev-parse", "HEAD").decode().strip()

    def test_cited_selector_and_incidental_deletion_are_resolved(self):
        data = signals.collect(self.repo, self.base, self.head, self.rows, cited={ORIGINAL})
        for qid, expected in ((ORIGINAL, "uses"), (OTHER, "unrelated")):
            e = data[qid]
            self.assertTrue(all(type(v) in (int, bool) for v in e.values()))
            kind, reason = signals.rule(e, qid == ORIGINAL)
            self.assertEqual(kind, expected)
            attempts._line(reason)
        self.assertTrue(data[OTHER]["simple_call"])
        self.assertEqual(data[OTHER]["added"], 0)
        self.assertEqual(data[OTHER]["removed"], 1)
        self.assertIsNone(signals.rule(data[OTHER], True))
        self.assertIsNone(signals.rule(dict(data[OTHER], exact=True), False))

    def test_incomplete_or_uncited_alternative_cannot_clear_another_source(self):
        for head, cited in ((self.head, set()), (self.commit(SELECTOR + "different_rule = 12\n"), {ORIGINAL})):
            data = signals.collect(self.repo, self.base, head, self.rows, cited)
            self.assertIsNone(signals.rule(data[OTHER], False))
            self.assertIsNone(signals.rule(data[ORIGINAL], False))

    def test_duplicate_sources_and_no_matches_require_more_evidence(self):
        rows = [*self.rows, dict(self.rows[0], id="Q3"), dict(id="Q4", fingerprints=[])]
        data = signals.collect(self.repo, self.base, self.head, rows, {ORIGINAL})
        self.assertEqual(data[ORIGINAL]["unique_added"], 0)
        self.assertIsNone(signals.rule(data[ORIGINAL], True))
        self.assertIsNone(signals.rule(data[OTHER], False))
        self.assertIsNone(signals.rule(data["Q4"], True))
        self.assertEqual(signals.rule(dict(data["Q4"], exact=True), True)[0], "uses")

    def test_deleted_constraint_is_evidence_even_if_another_source_is_cited(self):
        base = self.commit(BASE.replace("build(sequence,labels,rng)", "build(sequence,labels,rng,25)"))
        rows = [dict(id=r["id"], fingerprints=review.fingerprints(self.repo, base, revision))
                for r, revision in zip(self.rows, [self.head, self.commit(VOTE)])]
        weak = signals.collect(self.repo, base, self.head, rows, {ORIGINAL})[OTHER]
        self.assertTrue(weak["alternative"])
        self.assertFalse(weak["simple_call"])
        self.assertIsNone(signals.rule(weak, False))
