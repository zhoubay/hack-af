"""Ranking and export tests using synthetic, already classified history rows."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from tools import evidence, history, leaderboard, leaderboard_page, leaderboard_profiles, tiers, timeline


class LeaderboardTests(unittest.TestCase):
    def setUp(self):
        self.history = {"versions": [], "panels": {}, "format": 1}

    def revision(self, name="Author"):
        versions = self.history["versions"]
        row = {"commit": f"{len(versions) + 1:040x}", "contributors": [name], "prs": [42],
               "submission_sha256": "c" * 64, "date": "2026-01-01", "subject": "Fixture",
               "parents": [], "rules": {"added": [], "modified": [], "removed": []},
               "kind": "unscored", "number": None, "evaluations": []}
        versions.append(row)
        return row

    def measure(self, revision, score, *, tier="quick", failures=0, image="a"):
        size = tiers.SIZES[tier]
        settings = {"timeout_sec": 120, "seed": 42, "runner_image": "sha256:" + image * 64}
        key = f"dev{size}-" + evidence.fingerprint(settings)[:12]
        self.history["panels"].setdefault(key, {"settings": settings})
        result = {"panel": key, "tier": tier, "total_cases": size, "score": score,
                  "valid_rate": (size - failures) / size, "kind": "evaluated", "number": None,
                  "delta": None, "measured_commit": "b" * 40, "receipt_sha256": "f" * 64}
        if not revision["evaluations"]:
            revision.update(result)
        revision["evaluations"].append(result)

    def test_ranks_cover_ties_backslides_and_ineligible_scores(self):
        self.measure(self.revision(), .25)
        self.measure(self.revision(), .5)
        self.measure(self.revision(), .75, failures=1)
        self.measure(self.revision(), .5)
        self.measure(self.revision(), 0)
        original = deepcopy(self.history)
        panel, = leaderboard.build(self.history)["tiers"][0]["panels"]
        self.assertEqual(self.history, original)
        self.assertEqual(panel["best_score"], .5)
        self.assertEqual(panel["ranked_count"], 4)
        self.assertEqual([r["version_index"] for r in panel["rows"]], [1, 3, 0, 4, 2])
        self.assertEqual([r["rank"] for r in panel["rows"]], [1, 1, 3, 4, None])
        self.assertEqual(panel["rows"][-1]["valid_cases"], 11)

    def test_near_ties_do_not_chain(self):
        for score in [0, .75e-12, 1.5e-12]:
            self.measure(self.revision(), score)
        panel, = leaderboard.build(self.history)["tiers"][0]["panels"]
        self.assertEqual([row["rank"] for row in panel["rows"]], [1, 1, 3])

    def test_offline_board_links_to_credits_and_escapes_authors(self):
        self.measure(self.revision("</script><img>"), .5)
        self.measure(self.revision(), .75, failures=1)
        self.measure(self.revision(), .5)
        page = timeline.render(self.history, leaderboard.build(self.history))
        self.assertEqual(page.count('<th scope="row">#1</th>'), 2)
        self.assertIn('<th scope="row">Unranked</th>', page)
        self.assertEqual(page.count("No committed results yet."), 2)
        self.assertEqual(page.count("</script>"), 1)
        self.assertNotIn("<img>", page)
        self.assertIn("&lt;/script&gt;&lt;img&gt;", page)
        for i in range(3):
            for anchor in (f"v{i}", f"tier-{i}"):
                self.assertIn(f'href="#{anchor}"', page)
                self.assertEqual(page.count(f'id="{anchor}"'), 1)
        self.assertLess(page.index('href="#v2"'), page.index('href="#v1"'))

    def test_one_revision_on_three_tiers_and_independent_runner_settings(self):
        initial = self.revision()
        for name in tiers.SIZES:
            self.measure(initial, .25, tier=name)
        self.measure(self.revision(), .5, image="b")
        tip = self.revision()
        board = leaderboard.build(self.history)
        self.assertEqual(board["tip"], tip["commit"])
        self.assertEqual((board["measured_count"], board["revision_count"]), (2, 3))
        self.assertEqual([t["tier"] for t in board["tiers"]], list(tiers.SIZES))
        self.assertEqual([t["total_cases"] for t in board["tiers"]], [12, 100, 1000])
        self.assertEqual([len(t["panels"]) for t in board["tiers"]], [2, 1, 1])
        for tier in board["tiers"]:
            for panel in tier["panels"]:
                row, = panel["rows"]
                self.assertEqual(row["rank"], 1)
                self.assertEqual(row["valid_cases"], tier["total_cases"])
                self.assertEqual(row["receipt_sha256"], "f" * 64)
                self.assertEqual(row["measured_commit"], "b" * 40)
                self.assertNotEqual(row["commit"], tip["commit"])
                self.assertEqual(row["prs"], [42])

    def test_empty_tiers_and_no_eligible_score(self):
        empty = leaderboard.build(self.history)
        self.assertIsNone(empty["tip"])
        self.assertTrue(all(tier["panels"] == [] for tier in empty["tiers"]))
        self.measure(self.revision(), .5, failures=1)
        board = leaderboard.build(self.history)
        panel, = board["tiers"][0]["panels"]
        self.assertIsNone(panel["best_score"])
        self.assertEqual(panel["ranked_count"], 0)
        md = leaderboard.markdown(board, history._escape)
        self.assertEqual(md.count("No committed measurements"), 2)
        self.assertIn("Unranked", md)
        self.assertIn("11/12", md)
        self.assertIn("No eligible score", md)

    def test_tier_rankings_remain_offline_without_public_promotions(self):
        self.measure(self.revision("private-author"), .25)
        self.measure(self.revision(), .5)
        self.measure(self.revision(), .5)
        self.measure(self.revision(), .75, failures=1)
        self.measure(self.revision(), .9, image="b")
        board = leaderboard.build(self.history)
        md = leaderboard.markdown(board, history._escape)
        self.assertEqual(md.count("| 1 | ["), 3)
        self.assertIn("| 3 | [", md)
        self.assertIn("| Unranked | [", md)
        self.assertIn("11/12", md)
        self.assertEqual(md.count("| Rank | Revision |"), 2)
        self.assertIn("## Extended · 100 cases", md)
        self.assertIn("`#42`", md)
        page = leaderboard_page.render(board)
        self.assertIn("No Full promotions", page)
        self.assertIn("Awaiting a valid result", page)
        self.assertNotIn("<table", page)
        self.assertNotIn("/pull/42", page)
        for panel in board["tiers"][0]["panels"]:
            self.assertNotIn(panel["panel"], page)
        for private in ("private-author", "Fixture", "sha256:", "c" * 64, "f" * 64,
                        "b" * 40, board["tip"], "history.html", "contributors.html"):
            self.assertNotIn(private, page)

    def test_promotions_use_exact_revision_and_public_accounts_across_tiers(self):
        other = self.revision("unpublished")
        other["prs"] = [36]
        self.measure(other, .4, tier="full")
        row = self.revision("unpublished")
        row["prs"] = [42, 7, 42, 0, -1, True, '3" onclick="bad']
        self.measure(row, .5)
        self.measure(row, .75, tier="extended")
        self.measure(row, .6, tier="full")
        author = {"login": "ada-dev", "name": "Ada & <Team>"}
        nodes = [{"user": u} for u in (
            author, dict(author, login="ADA-dev"), None, {"login": "bob", "name": None},
            {"login": "cat", "name": "private@example.org"}, {"login": "../bad", "name": "bad"})]
        board = leaderboard.build(self.history)
        board["promotions"] = [
            dict(commit=rev["commit"], prs=rev["prs"], panel=rev["evaluations"][-1]["panel"],
                 score=rev["evaluations"][-1]["score"], base_score=base, delta=delta)
            for rev, base, delta in ((other, .3, .1), (row, .4, .2))
        ]
        with patch.object(leaderboard_profiles, "_sources", side_effect=lambda oid, archives: [oid]), \
                patch.object(leaderboard_profiles.improve_publish, "GitHub") as github:
            api = github.return_value.api
            api.return_value = {"data": {"repository": {
                "c0": {"oid": other["commit"], "authors": {"nodes": None}},
                "c1": {"oid": row["commit"], "authors": {"nodes": nodes}}}}}
            page = leaderboard_page.render(board, github=True)
        api.assert_called_once()
        path, payload = api.call_args.args
        self.assertEqual(path, "graphql")
        self.assertEqual(payload["query"].count(row["commit"]), 1)
        self.assertNotIn("email", payload["query"])
        self.assertEqual(page.count('href="https://github.com/ada-dev"'), 2)
        self.assertEqual(page.count('>Ada &amp; &lt;Team&gt;</a>'), 2)
        self.assertEqual(page.count('>@bob</a>'), 2)
        self.assertEqual(page.count('>@cat</a>'), 2)
        for number in (42, 7):
            self.assertEqual(page.count(f'href="https://github.com/zhoubay/hack-af/pull/{number}"'), 2)
        for text in ("unpublished", "ADA-dev", "private@example", "../bad", "onclick", "/pull/0", "/pull/-"):
            self.assertNotIn(text, page)
        self.assertEqual(page.count('href="https://github.com/zhoubay/hack-af/pull/36"'), 1)
        self.assertEqual(page.count('<td class="people">—</td>'), 1)

    def test_sources_exclude_merge_and_prior_history(self):
        self.enterContext(patch.object(leaderboard_profiles.lineage, "promotion_archive", return_value=None))
        oid, parent, side = "1" * 40, "2" * 40, "3" * 40
        with patch.object(leaderboard_profiles, "revisions") as git:
            git.parents.return_value = [parent, side]
            git._git.return_value = (side + "\n").encode()
            self.assertEqual(leaderboard_profiles._sources(oid), [side])
            git._git.assert_called_once_with(leaderboard_profiles.ROOT, "rev-list", "--no-merges",
                                             "--reverse", oid, "^" + parent)
            git.parents.return_value = [parent]
            self.assertEqual(leaderboard_profiles._sources(oid), [oid])
            with self.assertRaises(ValueError):
                leaderboard_profiles._sources("--all")

    def test_archive_author_requires_the_unique_merged_experiment_pr(self):
        source = "a"*40
        client = Mock()
        pull = dict(merged_at="2026-12-31", merge_commit_sha=source,
                    base=dict(ref="dev", repo=dict(full_name="zhoubay/hack-af")),
                    user=dict(type="User", login="Original", email="private"))
        client.api.return_value = [dict(pull, merged_at=None), pull]
        self.assertEqual(leaderboard_profiles._archive_author(client, source), [{"login": "Original"}])
        for bad in ([pull, pull], [dict(pull, merge_commit_sha="b"*40)], [dict(pull, user=None)],
                    [dict(pull, base=dict(ref="main"))]):
            client.api.return_value = bad
            self.assertEqual(leaderboard_profiles._archive_author(client, source), [])

    def test_partial_github_failure_keeps_known_profiles(self):
        commits = [f"{i:040x}" for i in range(26)]
        account = {"login": "one", "name": "One"}
        client = Mock()
        client.api.side_effect = [
            {"data": {"repository": {
                "c0": {"oid": commits[0], "authors": {"nodes": [{"user": account}]}},
                "c1": {"oid": commits[0], "authors": {"nodes": [{"user": account}]}}}}},
            leaderboard_profiles.improve_publish.PublishError("network failure")]
        with patch("sys.stderr"):
            self.assertEqual(leaderboard_profiles._accounts(client, commits), {commits[0]: [account]})

    def test_export_is_repeatable_and_protects_the_markdown_table(self):
        self.measure(self.revision("| @user <img> [link](a)"), .5)
        with TemporaryDirectory() as folder:
            out = Path(folder)
            history.export(self.history, out)
            report = out / "leaderboard.json"
            saved = report.read_bytes()
            self.assertEqual(json.loads(saved), leaderboard.build(self.history))
            history.export(self.history, out)
            self.assertEqual(report.read_bytes(), saved)
            md = (out / "leaderboard.md").read_text()
            self.assertIn("history.html#v0", md)
            self.assertIn('id="v0"', (out / "history.html").read_text())
            self.assertIn("&#124;", md)
            self.assertNotIn("@user", md)
            self.assertNotIn("<img>", md)
            self.assertNotIn("[link](a)", md)
            self.assertIn("120 s limit per prediction", md)
            self.assertIn("0.500000", md)
