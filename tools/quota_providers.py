"""Translate host-supplied quota JSON. Never retain raw payloads or account identifiers."""
from __future__ import annotations

from datetime import datetime
import re

from tools.quota import QuotaError, Snapshot, Window


def _require(ok):
    if not ok:
        raise ValueError


def _percent(value, maximum=100):
    _require(type(value) in (int, float) and 0 <= value <= maximum)
    return value


def _timestamp(value):
    _require(isinstance(value, str) and len(value) <= 64 and value[10:11] == "T")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    _require(parsed.tzinfo is not None)
    return parsed.timestamp()


def _period(duration):
    # Do not invent a fixed length for e.g. a calendar month, or infer from an ID.
    if duration is None:
        return None
    _require(isinstance(duration, str))
    match = re.fullmatch(r"P(T?)([0-9]{1,8})([WDHMS])", duration)
    if match:
        prefix, count, unit = match.groups()
        factor = {"W": 604800, "D": 86400, "TH": 3600, "TM": 60, "TS": 1}.get(prefix + unit)
        if factor:
            return int(count) * factor
    return None


def _overage(flags):
    if True in flags:
        return True
    return False if flags and None not in flags else None


def _acp(data):
    # Both results and status_update params replace the entire previous snapshot.
    if "jsonrpc" in data:
        _require(data["jsonrpc"] == "2.0" and "error" not in data)
        if "method" in data:
            _require(data["method"] == "quota/status_update")
            data = data["params"]
        else:
            data = data["result"]
    _require(isinstance(data["pools"], list))
    pools, windows, extras = set(), [], []
    for pool in data["pools"]:
        key, state = pool["poolId"], pool.get("state")
        _require(isinstance(key, str) and key and key not in pools)
        pools.add(key)
        meters = pool["meters"]
        _require(isinstance(meters, list))
        if key in ("extra_usage", "premium_overage"):
            extras.append({"available": True, "unavailable": False}.get(state))
            continue
        if key in ("credits", "ai_credits"):
            # A balance alone does not establish whether paid fallback is enabled.
            extras.append(None)
            continue
        _require(meters and state in (None, "available", "exhausted"))
        seen = set()
        for meter in meters:
            name, status = meter["meterId"], meter.get("status")
            _require(isinstance(name, str) and name and name not in seen)
            seen.add(name)
            _require(status in (None, "ok", "warning", "exceeded"))
            _require(meter.get("unit") in (None, "requests", "tokens"))
            used = meter["usedPercent"]
            # ACP permits over-100 readings for exhausted limits.
            _require(type(used) in (int, float) and 0 <= used < float("inf"))
            remaining = 0 if state == "exhausted" or status == "exceeded" else max(0, 100 - used)
            reset = _timestamp(meter["resetsAt"]) if "resetsAt" in meter else None
            windows.append(Window(remaining, reset, _period(meter.get("window"))))
    return windows, _overage(extras)


def _claude(data):
    limits = data["rate_limits"]
    # A gateway spend_limit or a partial first response is insufficient.
    _require(set(limits) == {"five_hour", "seven_day"})
    windows = []
    for name, period in (("five_hour", 18000), ("seven_day", 604800)):
        meter = limits[name]
        reset = meter["resets_at"]
        _require(type(reset) in (float, int) and 0 < reset < 253402300800)
        windows.append(Window(100 - _percent(meter["used_percentage"]), reset, period))
    return windows, None


def _opencode(data):
    usage = data["usage"]
    _require(set(usage) == {"rolling", "weekly", "monthly"})
    windows = []
    for key, period in (("rolling", 18000), ("weekly", 604800), ("monthly", None)):
        meter = usage[key]
        _require(meter["status"] in ("ok", "rate-limited") and type(meter["percent"]) is int)
        remaining = 100 - _percent(meter["percent"])
        if meter["status"] == "rate-limited":
            remaining = 0
        windows.append(Window(remaining, _timestamp(meter["resetsAt"]), period))
    return windows, None


def _antigravity(data):
    windows = []
    for bucket, meter in data["quota"].items():
        _require(bucket and meter.get("disabled", False) is False)
        _require("remaining_amount" not in meter)
        remaining = _percent(meter["remaining_fraction"], 1) * 100
        windows.append(Window(remaining, _timestamp(meter["reset_time"])))
    return windows, None


def _copilot(data):
    # account.getQuota() reports multiple categories. Keep every finite window
    # without adding unlike entitlements or equating requests with AI credits.
    windows, flags = [], []
    unconfirmed, shown = set(), set()
    if "meters" in data:
        _require(isinstance(data["meters"], list) and data["meters"])
        for meter in data["meters"]:
            _require(isinstance(meter["id"], str) and meter["id"])
            _require(type(meter["unlimited"]) is bool)
            if meter["unlimited"] and meter["percentRemaining"] is None:
                continue
            unconfirmed.add(meter["id"])
            reset = _timestamp(meter["resetsAt"]) if "resetsAt" in meter else None
            remaining = _percent(meter["percentRemaining"])
            windows.append(Window(remaining, reset, _period(meter.get("windowDuration"))))
            shown.add((meter["id"], remaining, reset))
        _require(windows)
    if "details" in data:
        _require(data["details"]["provider"] == "copilot")
        snapshots = data["details"]["snapshots"]
    else:
        snapshots = data.get("quotaSnapshots", {})
    # Modern meters and the account's monthly snapshots may overlap. Preserve
    # more restrictive observations, even in the legacy compatibility view.
    for key, meter in snapshots.items():
        _require(key and type(meter.get("isUnlimitedEntitlement", False)) is bool)
        if meter.get("isUnlimitedEntitlement"):
            continue
        flag = meter.get("overageAllowedWithExhaustedQuota")
        _require(flag is None or type(flag) is bool)
        unconfirmed.discard(key)
        flags.append(flag)
        remaining = _percent(meter["remainingPercentage"])
        _require(type(meter.get("hasQuota", True)) is bool)
        if meter.get("hasQuota") is False:
            remaining = 0
        reset = None
        if "resetDateEpochMs" in meter:
            ms = meter["resetDateEpochMs"]
            _require(type(ms) is int and 0 < ms < 253402300800000)
            reset = ms / 1000
        elif "resetDate" in meter:
            reset = _timestamp(meter["resetDate"])
        if (key, remaining, reset) not in shown:
            windows.append(Window(remaining, reset))
    if unconfirmed:
        flags.append(None)
    return windows, _overage(flags)


_PARSERS = {"acp": _acp, "claude": _claude, "opencode": _opencode,
            "antigravity": _antigravity, "copilot": _copilot}


def parse(source: str, data: dict, observed_at: float) -> Snapshot:
    """Parse one complete provider observation at its original collection time."""
    try:
        _require(isinstance(data, dict))
        windows, overage = _PARSERS[source](data)
        _require(windows)
        return Snapshot(tuple(windows), observed_at, overage)
    except (ValueError, TypeError, AttributeError, KeyError, OverflowError, OSError):
        raise QuotaError("Missing or invalid quota windows. Refresh the provider snapshot.") from None
