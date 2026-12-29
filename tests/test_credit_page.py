"""Exercise the portable contributor view with synthetic reviewed works."""
from base64 import b64encode
from hashlib import sha256
import re
import unittest

from tools import credit_page


def person(uid, name, **changes):
    row = dict(author_id=uid, contributor=name, rule_proposals=0, independent_replications=0,
               valuable_negatives=0, audit_findings=0, external_citations=0, citing_authors=0,
               self_citations=0, linked_prs=[], descendant_prs=[])
    return {**row, **changes}


def example():
    earlier = person(2**63 - 2, "Alice", valuable_negatives=1, external_citations=1,
                     citing_authors=1, descendant_prs=[18])
    later = person(2**63 - 1, "Bob", rule_proposals=1, linked_prs=[18])
    work = dict(id="A" + "a" * 20, title="Test the control", task="T001", status="negative_result",
                author_id=earlier["author_id"], contributor="Alice", issue=10, comment=78,
                references=[], roles=[dict(role="valuable_negative", reason="Scoped to one panel")])
    followup = dict(id="P18", title="Change one rule", task="T001", status="proposal",
                    author_id=later["author_id"], contributor="Bob", pr=18,
                    references=[dict(attempt_id=work["id"], kind="uses", reason="Repeat the control")],
                    roles=[dict(role="rule_proposal", reason="One new proposal")])
    return dict(base_commit="b" * 40, contributors=[later, earlier], works=[work, followup])


class CreditPageTests(unittest.TestCase):
    def test_empty_archive_has_no_placeholder_credits(self):
        page = credit_page.render(dict(base_commit="a" * 40, works=[], contributors=[]))
        self.assertIn("No reviewed contributions yet", page)
        self.assertIn("bin/hack-af brief", page)
        self.assertNotIn("<table>", page)
        self.assertNotIn("<article ", page)

    def test_bidirectional_graph_and_profiles_preserve_exact_ids(self):
        data = example()
        page = credit_page.render(data)
        self.assertLess(page.index("@Alice"), page.index("@Bob"))
        for person_row in data["contributors"]:
            anchor = f'person-{person_row["author_id"]}'
            self.assertIn(f'id="{anchor}"', page)
            self.assertIn(f'href="#{anchor}"', page)
        for work in data["works"]:
            self.assertIn(f'id="work-{work["id"]}"', page)
            self.assertIn(f'class="node" href="#work-{work["id"]}"', page)
        self.assertEqual(page.count("Repeat the control"), 2)
        self.assertIn("Scoped to one panel", page)
        self.assertIn('href="https://github.com/zhoubay/hack-af/issues/10#issuecomment-78"', page)
        self.assertIn('href="https://github.com/zhoubay/hack-af/pull/18"', page)
        self.assertIn("Downstream PRs", page)
        self.assertIn("Own PRs", page)
        self.assertEqual(page, credit_page.render(data))

    def test_context_and_same_author_are_visible(self):
        data = example()
        first, second = data["works"]
        second.update(author_id=first["author_id"], contributor="Alice")
        second["references"][0]["kind"] = "context"
        data["contributors"] = [person(first["author_id"], "Alice", linked_prs=[18])]
        page = credit_page.render(data)
        self.assertIn("Context only · Same author", page)
        self.assertIn("0 citing works", page)

    def test_reviewed_identifiers_and_replication_direction(self):
        data = example()
        data["works"][0]["roles"] = [dict(role="audit_finding", finding="F012", reason="A gap")]
        data["works"][1]["roles"] = [
            dict(role="rule_proposal", proposal="Q012", reason="New idea"),
            dict(role="independent_replication", outcome="not_confirmed", reason="Effect absent"),
        ]
        page = credit_page.render(data)
        self.assertIn("Audit finding · F012", page)
        self.assertIn("Rule proposal · Q012", page)
        self.assertIn("Independent replication · not confirmed", page)

    def test_only_projected_text_and_fixed_inline_script(self):
        data = example()
        attack = '</script><img src="x" onerror="alert(1)">'
        data["works"][0].update(title=attack, private="private-fixture")
        data["works"][1]["references"][0]["reason"] = attack
        data["works"][0]["roles"][0]["reason"] = attack
        data["contributors"][0]["contributor"] = attack
        page = credit_page.render(data)
        self.assertNotIn("<img", page)
        self.assertIn("&lt;img", page)
        self.assertNotIn("private-fixture", page)
        self.assertNotIn("innerHTML", page)
        self.assertIn("default-src 'none'", page)
        script, = re.findall(r"<script>(.*?)</script>", page, re.S)
        pin = b64encode(sha256(script.encode()).digest()).decode()
        self.assertIn(f"script-src 'sha256-{pin}'", page)
