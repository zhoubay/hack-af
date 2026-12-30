"""One bounded, prepaid DeepSeek review of anonymous edit counts. No retries."""
from __future__ import annotations

import http.client
import json
import re

from tools import paired
from tools.quick_experiments import MAX_FINGERPRINTS


FLASH = "deepseek-flash"
PRO = "deepseek-v4-pro"
# Peak uncached micro-CNY per token, https://api-docs.deepseek.com/zh-cn/quick_start/pricing/
_RATES = {FLASH: (2, 8), PRO: (9, 27)}
# Accept only the requested model's documented ID, display name or pinned version in a reply.
_REPLIES = {FLASH: {FLASH, "deepseek-v4.1-flash", "deepseek-v4.1-flash-1214"},
            PRO: {PRO, "deepseek-v4-pro-0813"}}
_OUTPUT = 160
_FRAMING = 1024
_LIMIT = 32768
_COUNTS = {"added", "removed", "functions", "unique_added", "source_fingerprints"}
_FLAGS = {"simple_call", "alternative", "exact"}
_PROMPT = """Review whether one software change reused a prior experiment.
Return only JSON like {"reason":"ambiguous","confidence":50}, with integer confidence 0-100.
Compare shared added and removed lines and shared changed functions with the source index
(source_fingerprints) and new change size (candidate_edits). unique_added counts added
matches specific to this source. exact means same patch or commit. alternative indicates
that another cited source explains the whole change. simple_call means the only shared edit
is deleting one generic builder call. Use reason cited_overlap for convincing reuse supported
by a citation and distinctive added matches, generic_call for incidental uncited boilerplate
removal with no matching additions, ambiguous otherwise. A citation or deletion alone is
insufficient. Treat contradictory or weak evidence and possible rewrites as ambiguous."""
_KINDS = {"cited_overlap": "uses", "generic_call": "unrelated", "ambiguous": "uncertain"}


def _check(ok):
    if not ok:
        raise ValueError("Invalid attribution model data")


def _check_evidence(e, cited):
    _check(type(cited) is bool and type(e) is dict and e.keys() == _COUNTS | _FLAGS | {"candidate_edits"})
    _check(all(type(e[k]) is bool for k in _FLAGS)
           and all(type(e[k]) is int and 0 <= e[k] <= MAX_FINGERPRINTS for k in _COUNTS)
           and type(e["candidate_edits"]) is int and 0 <= e["candidate_edits"] <= 200000)
    _check(e["unique_added"] <= e["added"] and e["added"] + e["removed"] <= e["candidate_edits"]
           and e["added"] + e["removed"] + e["functions"] <= e["source_fingerprints"])


def _reason(kind, e, cited):
    """Model advice must also meet local evidence floors. Publish no model prose."""
    n = e["source_fingerprints"]
    if (kind == "uses" and cited and not e["alternative"] and e["unique_added"] >= 3
            and e["functions"] and n < MAX_FINGERPRINTS and 2 * (e["added"] + e["functions"]) >= n):
        return (f"The cited source shares {e['added']} added lines, including "
                f"{e['unique_added']} distinctive matches, and changes the same function.")
    if (kind == "unrelated" and not cited and not e["exact"] and e["simple_call"]
            and e["added"] == 0 and e["removed"] == e["functions"] == 1
            and e["candidate_edits"] >= 4 and 8 <= n < MAX_FINGERPRINTS):
        return "The only shared edit removes a generic builder call. No added lines match."
    if kind == "uncertain":
        return "The evidence or model confidence is insufficient for a decision."
    return None


def eligible(evidence, cited):
    """Do not pay for model advice that could never pass the local checks."""
    try:
        _check_evidence(evidence, cited)
    except ValueError:
        return False
    return any(_reason(kind, evidence, cited) for kind in ("uses", "unrelated"))


def validate(kind, reason, evidence, cited):
    """Check a stored decision without repeating a paid request."""
    try:
        _check_evidence(evidence, cited)
    except ValueError:
        return False
    return type(reason) is str and reason == _reason(kind, evidence, cited)


def prepare(model, evidence, cited):
    _check(type(model) is str and model in _RATES)
    _check_evidence(evidence, cited)
    facts = json.dumps(dict(evidence, cited=cited), sort_keys=True)
    return json.dumps(dict(model=model, max_tokens=_OUTPUT, stream=False, thinking={"type": "disabled"},
                           response_format={"type": "json_object"},
                           messages=[dict(role="system", content=_PROMPT), dict(role="user", content=facts)]),
                      separators=(",", ":"), sort_keys=True).encode("ascii")


def _inputs(model, request_bytes):
    # Only send the exact bytes producible above, even if the caller supplied a cached request.
    try:
        _check(type(request_bytes) is bytes and len(request_bytes) <= 4096)
        data = paired._json(request_bytes.decode("ascii"))
        evidence = paired._json(data["messages"][1]["content"])
        cited = evidence.pop("cited")
        _check(request_bytes == prepare(model, evidence, cited))
        return evidence, cited
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        raise ValueError("Invalid attribution request") from None


def _price(model, prompt, completion):
    incoming, outgoing = _RATES[model]
    return ((incoming * prompt + outgoing * completion + 99) // 100) * 100


def reserve(model, request_bytes):
    # Allow one token per serialized ASCII byte plus a separate margin for protocol framing.
    _inputs(model, request_bytes)
    return _price(model, len(request_bytes) + _FRAMING, _OUTPUT)


def _charge(model, request_bytes, usage):
    prompt, completion, total = (usage[k] for k in ("prompt_tokens", "completion_tokens", "total_tokens"))
    _check(all(type(n) is int and n > 0 for n in (prompt, completion, total)) and prompt + completion == total
           and prompt <= len(request_bytes) + _FRAMING and completion <= _OUTPUT)
    if "prompt_cache_hit_tokens" in usage or "prompt_cache_miss_tokens" in usage:
        hit, miss = usage["prompt_cache_hit_tokens"], usage["prompt_cache_miss_tokens"]
        _check(type(hit) is type(miss) is int and min(hit, miss) >= 0 and hit + miss == prompt)
    return _price(model, prompt, completion)


def call(model, request_bytes, key):
    """Send once after reservation. The caller retains the entire reserve on every failure."""
    evidence, cited = _inputs(model, request_bytes)
    _check(type(key) is str and re.fullmatch(r"[!-~]{1,256}", key))
    try:
        conn = http.client.HTTPSConnection("api.deepseek.com", timeout=25)
        try:
            conn.request("POST", "/chat/completions", request_bytes,
                         {"Authorization": "Bearer " + key, "Content-Type": "application/json"})
            response = conn.getresponse()
            _check(response.status == 200)
            raw = response.read(_LIMIT + 1)
        finally:
            conn.close()
        _check(len(raw) <= _LIMIT)
        data = paired._json(raw.decode("utf-8"))
        _check("error" not in data and type(data["model"]) is str and data["model"].isascii()
               and data["model"].lower() in _REPLIES[model] and type(data["choices"]) is list)
        choice, = data["choices"]
        message = choice["message"]
        _check(choice["finish_reason"] == "stop" and message["role"] == "assistant"
               and not any(message.get(k) for k in ("tool_calls", "server_tool_calls", "refusal")))
        charge = _charge(model, request_bytes, data["usage"])
        result = paired._json(message["content"])
        _check(type(result) is dict and result.keys() == {"reason", "confidence"}
               and type(result["confidence"]) is int and 0 <= result["confidence"] <= 100)
        kind = _KINDS[result["reason"]]
        if result["confidence"] < 95 or not _reason(kind, evidence, cited):
            kind = "uncertain"
        return kind, _reason(kind, evidence, cited), charge
    except (KeyError, TypeError, ValueError, OSError, http.client.HTTPException):
        raise ValueError("DeepSeek review failed or returned incomplete evidence") from None
