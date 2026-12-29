"""Read the sponsor issue ledger. Only the serialized workflow may reserve a run."""
from __future__ import annotations

from datetime import datetime, timedelta
import re
from urllib.parse import urlencode

from tools import attempts, pr_credit

BOT_ID = 41898282
SLOT = re.compile(r"<!-- hack-af-slot:v1 ([1-9][0-9]{0,19}) ([1-9][0-9]{0,19}) ([a-f0-9]{40}) -->")


class Declined(ValueError):
    """Only fixed project messages may enter a comment."""


def parse_intro_limit(value):
    """Zero closes the introductory tier. Only the literal unlimited removes its cap."""
    if value == "unlimited":
        return None
    if re.fullmatch(r"0|[1-9][0-9]*", value):
        try:
            return int(value)
        except ValueError:  # Exceeds Python's integer conversion limit.
            pass
    raise ValueError("Expected 0, a positive integer without leading zeros, or unlimited.")


def allowance(uid, public, user_limit, intro_limit=1):
    """Return (introductory, limit). Only a public newcomer has a lifetime limit."""
    if not public:
        return False, user_limit
    # The workflow reads only digest-pinned records from its trusted dev checkout.
    rows = attempts.reviewed()
    count = sum(row["author_id"] == uid for row in rows + pr_credit.reviewed(rows))
    if not count:
        return True, intro_limit
    return False, min(1 + count, user_limit) if user_limit is not None else None


def reservations(api, path, midnight, *, lifetime=False):
    # An introductory run needs the whole ledger, including earlier UTC days.
    query = {"per_page": 100}
    if not lifetime:
        query["since"] = (midnight - timedelta(seconds=1)).isoformat()
    for page in range(1, 101 if lifetime else 11):
        rows = api.api(path + "?" + urlencode(dict(query, page=page)))
        if not isinstance(rows, list) or len(rows) > 100:
            raise ValueError("Incomplete quota ledger")
        for row in rows:
            author = row.get("user") or {}
            if (author.get("id") != BOT_ID or author.get("login") != "github-actions[bot]"
                    or author.get("type") != "Bot"):
                continue
            match = SLOT.fullmatch(row["body"].splitlines()[0]) if row.get("body") else None
            if match:
                today = datetime.fromisoformat(row["created_at"]) >= midnight
                if lifetime or today:
                    yield today, *match.groups()
        if len(rows) < 100:
            return
    raise Declined("Too many comments to check the sponsored limit safely.")


def availability(api, path, now, uid, *, public, cid=None, head=None,
                 user_limit=None, project_limit=None, intro_limit=1):
    if type(uid) is not int or not 0 < uid < 10**20:
        raise ValueError("Invalid GitHub user ID")
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    introductory, limit = allowance(uid, public, user_limit, intro_limit)
    lifetime = introductory and limit is not None and limit > 0
    project = personal_today = personal_total = 0
    # Always scan for duplicates, even if neither daily limit is enabled.
    for today, request, actor, candidate in reservations(api, path, midnight, lifetime=lifetime):
        if today:
            if request == str(cid) or candidate == head:
                raise Declined("This request or candidate already has a reservation today. Check the earlier result.")
            project += 1
        if actor == str(uid):
            personal_total += 1
            if today:
                personal_today += 1
    # A newcomer can have both a lifetime allowance and a daily cap.
    daily_limit = user_limit if introductory else limit
    daily_left = max(0, daily_limit - personal_today) if daily_limit is not None else None
    intro_left = max(0, limit - personal_total) if introductory and limit is not None else None
    pool = max(0, project_limit - project) if project_limit is not None else None
    remaining = min((n for n in (intro_left, daily_left, pool) if n is not None), default=None)
    reason = None
    if intro_left == 0:
        if limit == 0:
            reason = "Introductory runs are disabled."
        elif limit == 1:
            reason = "The one-time introductory run has been used."
        else:
            reason = "The introductory allowance has been used."
        reason += " Keep your candidate commit. A reviewed contribution unlocks further runs."
    elif remaining == 0:
        scope = "project" if pool == 0 else "user"
        reason = (f"The sponsored {scope} daily limit has been reached. Keep your candidate commit "
                  "and check again after midnight UTC.")
    period = "utc_day"
    if introductory:
        period = "once" if limit == 1 else "lifetime"
    return dict(period=period, limit=limit, user_daily_remaining=daily_left,
                personal_remaining=intro_left if introductory else daily_left,
                project_remaining=pool, available=remaining,
                unlimited=remaining is None, reason=reason)


def can_reserve(budget):
    """An unknown estimate must never be mistaken for unlimited capacity."""
    available = budget["available"]
    if available is None:
        return budget.get("unlimited") is True
    return type(available) is int and available > 0
