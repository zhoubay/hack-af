"""Provider-independent subscription readings and voluntary contribution limits."""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
import re

MAX_INPUT = 1 << 20
MAX_AGE = 120
TRIAL_HEADROOM = 10  # Percentage points above the stop line for a new experiment.
FEEDS = ("acp", "claude", "copilot", "antigravity", "opencode", "manual")
SOURCES = ("codex", *FEEDS)


class QuotaError(ValueError):
    """Only constant, user-safe messages. Provider payloads can contain private data."""


def decode(raw: bytes) -> dict:
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError
            result[key] = value
        return result

    def invalid(_):
        raise ValueError

    try:
        if not isinstance(raw, bytes) or len(raw) > MAX_INPUT:
            raise ValueError
        result = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=invalid)
        if not isinstance(result, dict):
            raise ValueError
        return result
    except (ValueError, OverflowError, RecursionError):
        raise QuotaError("Expected one bounded JSON object without duplicate keys.") from None


def _number(x):
    return type(x) in (int, float) and -1e13 < x < 1e13 and math.isfinite(x)


@dataclass(frozen=True)
class Window:
    remaining: float
    reset_at: float | None
    period_seconds: int | None = None

    def __post_init__(self):
        if (not _number(self.remaining) or not 0 <= self.remaining <= 100
                or (self.reset_at is not None and
                    (not _number(self.reset_at) or not 0 < self.reset_at <= 253402300799))
                or (self.period_seconds is not None and
                    (type(self.period_seconds) is not int or not 0 < self.period_seconds < 10**10))):
            raise QuotaError("Invalid remaining percentage or quota window.")


@dataclass(frozen=True)
class Snapshot:
    windows: tuple[Window, ...]
    observed_at: float
    overage: bool | None = None
    scope: str | None = None

    def __post_init__(self):
        if (type(self.windows) is not tuple or not 1 <= len(self.windows) <= 256
                or not all(isinstance(w, Window) for w in self.windows)
                or not _number(self.observed_at) or self.observed_at <= 0
                or (self.overage is not None and type(self.overage) is not bool)
                or (self.scope is not None and (type(self.scope) is not str
                    or not re.fullmatch("[0-9a-f]{64}", self.scope)))):
            raise QuotaError("No usable quota snapshot.")

    def check_time(self, now):
        if not 0 <= now - self.observed_at < MAX_AGE:
            raise QuotaError("Missing or stale quota. Refresh the selected source.")
        if any(w.reset_at is not None and w.reset_at <= now for w in self.windows):
            raise QuotaError("A window reset. Refresh quota before continuing.")


@dataclass(frozen=True)
class Policy:
    source: str
    reserve: int = 20
    margin: int = 5
    channel: str = "default"
    confirm_no_overage: bool = False
    strict: bool = False

    def __post_init__(self):
        if (self.source not in SOURCES or type(self.channel) is not str
                or not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}", self.channel)
                or (self.source == "codex" and self.channel != "default")
                or type(self.confirm_no_overage) is not bool or type(self.strict) is not bool):
            raise QuotaError("Invalid quota source, channel or policy.")
        if (type(self.reserve) is not int or type(self.margin) is not int
                or not 0 <= self.reserve <= 100 or not 0 <= self.margin <= 100):
            raise QuotaError("Reserve and margin must be whole percentages from 0 through 100.")

    def decide(self, snapshot: Snapshot, now: float) -> dict:
        snapshot.check_time(now)
        remaining = min(w.remaining for w in snapshot.windows)
        room = remaining - self.reserve - self.margin
        if self.strict:
            return strict_block()
        if snapshot.overage is True:
            action, reason = "stop", "Paid overage is enabled. Disable it before using spare quota."
        elif snapshot.overage is None and not self.confirm_no_overage:
            action, reason = "stop", ("Paid fallback is unknown. Verify it is disabled before "
                                      "using --confirm-no-overage.")
        elif room <= 0:
            action, reason = "stop", "At or below the reserve plus margin."
        elif room < TRIAL_HEADROOM:
            action, reason = "review", "Limited headroom. Prefer a short review over a new trial."
        else:
            action, reason = "trial", "Quota permits a trial subject to time and environment checks."
        return dict(action=action, reason=reason, remaining_percent=remaining,
                    stop_percent=self.reserve + self.margin, observed_at=snapshot.observed_at,
                    windows=len(snapshot.windows), overage=snapshot.overage,
                    limiting_resets_at=[w.reset_at for w in snapshot.windows if w.remaining == remaining])


def strict_block():
    return dict(action="stop", reason="These sources cannot enforce a strict reserve. No work authorized.")
