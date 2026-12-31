"""No network, credentials or paid tokens. Validate both the wire format and local safeguards."""
import json
import unittest
from unittest.mock import patch

from tools import attempts, attribution_model as model


REUSE = dict(added=4, removed=1, functions=1, source_fingerprints=8, unique_added=3,
             candidate_edits=11, simple_call=False, alternative=False, exact=False)
GENERIC = dict(REUSE, added=0, unique_added=0, simple_call=True)


def reply(name=model.FLASH, reason="cited_overlap", confidence=98, **usage):
    content = json.dumps(dict(reason=reason, confidence=confidence))
    message = dict(role="assistant", content=content)
    return dict(model=name, choices=[dict(finish_reason="stop", message=message)],
                usage=dict(dict(prompt_tokens=201, completion_tokens=31, total_tokens=232), **usage))


class DeepSeekReview(unittest.TestCase):
    def setUp(self):
        self.connect = self.enterContext(patch("http.client.HTTPSConnection"))
        self.conn = self.connect.return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 200
        self.request = model.prepare(model.FLASH, REUSE, True)

    def review(self, response, facts=REUSE, cited=True, name=model.FLASH):
        self.response.read.return_value = json.dumps(response).encode()
        return model.call(name, model.prepare(name, facts, cited), "test-key")

    def test_fixed_endpoint_prepaid_request_and_local_receipt(self):
        kind, reason, charge = self.review(reply(prompt_cache_hit_tokens=200, prompt_cache_miss_tokens=1))
        self.assertEqual((kind, charge), ("uses", 700))  # ceil((201 * 2 + 31 * 8) / 100) * 100
        self.connect.assert_called_once_with("api.deepseek.com", timeout=25)
        self.conn.request.assert_called_once_with("POST", "/chat/completions", self.request,
            {"Authorization": "Bearer test-key", "Content-Type": "application/json"})
        self.conn.close.assert_called_once()
        payload = json.loads(self.request)
        self.assertEqual(json.loads(payload["messages"][1]["content"]), dict(REUSE, cited=True))
        self.assertEqual(payload["thinking"]["type"], "disabled")
        self.assertEqual(payload["response_format"]["type"], "json_object")
        self.assertNotIn("tools", payload)
        self.assertNotIn(b"test-key", self.request)
        self.assertLessEqual(charge, model.reserve(model.FLASH, self.request))
        self.assertTrue(model.validate(kind, reason, REUSE, True))
        self.assertFalse(model.validate(kind, reason, REUSE, False))
        self.assertFalse(model.validate(kind, reason + " altered", REUSE, True))
        attempts._line(reason)

    def test_pro_prices_at_peak_and_honors_reservation(self):
        name = model.PRO
        body = model.prepare(name, GENERIC, False)
        prompt, output = len(body) + 1024, 160
        debit = model.reserve(name, body)
        self.assertEqual(debit, 100 * ((9 * prompt + 27 * output + 99) // 100))
        data = reply(name, "generic_call", 95, prompt_tokens=prompt, completion_tokens=output,
                     total_tokens=prompt + output)
        kind, reason, charge = self.review(data, GENERIC, False, name)
        self.assertEqual((kind, charge), ("unrelated", debit))
        self.assertTrue(model.validate(kind, reason, GENERIC, False))
        attempts._line(reason)

    def test_conflicts_low_confidence_and_weak_signals_are_uncertain(self):
        for data, evidence, cited in (
                (reply(), REUSE, False), (reply(reason="generic_call"), GENERIC, True),
                (reply(reason="generic_call"), dict(GENERIC, simple_call=False), False),
                (reply(reason="generic_call"), dict(GENERIC, exact=True), False),
                (reply(confidence=94), REUSE, True), (reply(reason="ambiguous"), REUSE, True),
                (reply(), dict(REUSE, unique_added=1), True),
                (reply(), dict(REUSE, alternative=True), True)):
            kind, reason, charge = self.review(data, evidence, cited)
            self.assertEqual(kind, "uncertain")
            self.assertTrue(model.validate(kind, reason, evidence, cited))
            self.assertEqual(charge, 700)

    def test_preflight_and_documented_version_names(self):
        for evidence, cited in ((REUSE, True), (GENERIC, False)):
            self.assertTrue(model.eligible(evidence, cited))
            self.assertFalse(model.eligible(evidence, not cited))
        self.assertFalse(model.eligible(dict(REUSE, source_fingerprints=8192), True))
        self.assertFalse(model.eligible(dict(GENERIC, simple_call=False), False))
        self.assertFalse(model.eligible(dict(REUSE, raw="unsafe data"), True))
        self.connect.assert_not_called()
        for name, version in ((model.PRO, "DeepSeek-V4-Pro-0813"), (model.FLASH, "DeepSeek-V4.1-Flash"),
                              (model.FLASH, "DeepSeek-V4.1-Flash-1214")):
            self.assertEqual(self.review(reply(version), name=name)[0], "uses")
        with self.assertRaises(ValueError):
            self.review(reply("deepseek-v4-pro-unknown"), name=model.PRO)

    def test_only_allowlisted_aggregate_evidence_can_leave_runner(self):
        for changes in (dict(raw="private source"), dict(added="@user"), dict(unique_added=5),
                        dict(candidate_edits=1), dict(functions=True), dict(exact=1),
                        dict(source_fingerprints=8193)):
            with self.assertRaises(ValueError):
                model.prepare(model.FLASH, dict(REUSE, **changes), True)
        altered = json.dumps(dict(json.loads(self.request), other="private")).encode()
        for name, payload in ((model.FLASH, altered), (model.PRO, self.request), ("other", self.request)):
            with self.assertRaises(ValueError):
                model.reserve(name, payload)
            with self.assertRaises(ValueError):
                model.call(name, payload, "test-key")
        for key in ("", "invalid\r\nvalue"):
            with self.assertRaises(ValueError):
                model.call(model.FLASH, self.request, key)
        self.connect.assert_not_called()

    def test_invalid_responses_cannot_decide_or_lower_reserve(self):
        cases = [reply(model.PRO), reply(reason="private"), reply(confidence=True), reply(confidence=101),
                 reply(prompt_tokens=True), reply(prompt_tokens=5000, total_tokens=5031),
                 reply(completion_tokens=161, total_tokens=362), reply(total_tokens=233),
                 reply(prompt_cache_hit_tokens=22, prompt_cache_miss_tokens=199),
                 dict(reply(), choices=[]), dict(reply(), usage={})]
        for body in ("   ", '{"reason":"ambiguous","reason":"cited_overlap","confidence":99}',
                     '{"reason":"cited_overlap","confidence":99,"text":"private"}', "x" * 34000):
            data = reply()
            data["choices"][0]["message"]["content"] = body
            cases.append(data)
        for stop in ("length", "tool_calls", None):
            data = reply()
            data["choices"][0]["finish_reason"] = stop
            cases.append(data)
        for bad in cases:
            with self.assertRaisesRegex(ValueError, "^DeepSeek review failed"):
                self.review(bad)

    def test_no_redirect_retries_or_error_details(self):
        for status in (302, 401, 429, 500, 200):
            self.conn.reset_mock()
            self.response.status = status
            self.response.read.side_effect = TimeoutError("test-key must not appear in logs")
            with self.assertRaisesRegex(ValueError, "^DeepSeek review failed or returned incomplete evidence$"):
                self.review(reply())
            self.conn.request.assert_called_once()
            self.conn.close.assert_called_once()
