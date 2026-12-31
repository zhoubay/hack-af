"""Project-wide DeepSeek spend, persisted before each call on a separate Git ref."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import secrets
from tempfile import TemporaryDirectory

from tools import attribution_model as model, experiment_archive, paired
from tools.attempts import require
from tools.improve_contract import _oid
from tools.improve_review import _git

REF = "refs/heads/automation/attribution-budget"
LIMIT = 20_000_000  # integer micro-CNY, across both models
ZONE = timezone(timedelta(hours=8))


class Unavailable(ValueError):
    """Only fixed, non-sensitive diagnostic strings may be displayed."""


def _now():
    return datetime.now(ZONE)


def _period(now):
    # Avoid issuing a request across the billing boundary, even if a job stalls.
    month = now.strftime("%Y-%m")
    if (now + timedelta(minutes=15)).strftime("%Y-%m") != month:
        raise Unavailable("Month boundary. Retry after midnight in Beijing.")
    return month


def _tip(work, remote):
    refs = experiment_archive._remote(work, remote, "ls-remote", REF)
    if not refs:
        return None
    oid, ref = refs.decode().split()
    require(ref == REF and _oid(oid), "Unexpected budget ref")
    return oid


def _load(work, remote, month):
    tip = _tip(work, remote)
    if not tip:
        return None, {}
    experiment_archive._remote(work, remote, "fetch", "--depth=1", REF)
    require(_git(work, "rev-parse", "FETCH_HEAD").decode().strip() == tip, "Budget moved")
    path = tip + ":budget.json"
    require(int(_git(work, "cat-file", "-s", path)) <= 16 << 20, "Budget too large")
    data = paired._json(_git(work, "cat-file", "blob", path).decode())
    require(set(data) == {"month", "entries"} and re.fullmatch(r"[0-9]{4}-(0[1-9]|1[012])", data["month"])
            and data["month"] <= month and isinstance(data["entries"], dict), "Unexpected budget data")
    entries = data["entries"]
    for key, row in entries.items():
        require(re.fullmatch("[0-9a-f]{64}", key) and type(row) is list and len(row) in (1, 3)
                and type(row[0]) is int and 0 < row[0] <= LIMIT
                and (len(row) == 1 or row[1] in ("uses", "unrelated", "uncertain") and type(row[2]) is str),
                "Invalid reservation")
    require(sum(r[0] for r in entries.values()) <= LIMIT, "Invalid attribution spend")
    return tip, entries if data["month"] == month else {}


def _save(work, remote, tip, month, entries):
    data = json.dumps(dict(month=month, entries=entries), sort_keys=True, separators=(",", ":")).encode()
    require(len(data) <= 16 << 20, "Budget too large")
    blob = _git(work, "hash-object", "-w", "--stdin", data=data).strip()
    tree = _git(work, "mktree", data=b"100644 blob " + blob + b"\tbudget.json\n").decode().strip()
    # Distinct transaction IDs prevent two competing reservations from creating
    # the same commit and both seeing a successful (up-to-date) push.
    parent = ["-p", tip] if tip else []
    oid = _git(work, "commit-tree", tree, *parent, "-m", "Review budget " + month + " " + secrets.token_hex(12),
               timestamp=int(_now().timestamp())).decode().strip()
    require(_oid(oid) and _tip(work, remote) == tip, "Budget moved")
    # Git receives a normal fast-forward only. A competing sibling cannot win.
    experiment_archive._remote(work, remote, "push", oid + ":" + REF)
    require(_tip(work, remote) == oid, "Unconfirmed budget update")
    return oid


def review(binding, name, evidence, cited, key, *, retry=False, remote=None):
    """Cache validated results. Retain the maximum cost after any interrupted call."""
    if not key:
        raise Unavailable("DeepSeek key missing. Configure the Actions secret and refresh.")
    require(remote is None or isinstance(remote, Path), "Only the upstream ledger is supported")
    request = model.prepare(name, evidence, cited)
    maximum = model.reserve(name, request)
    month = _period(_now())
    digest = sha256(binding.encode("ascii") + b"\0" + request).hexdigest()
    with TemporaryDirectory() as folder:
        work = Path(folder)
        _git(work, "init", "--quiet", "--bare", "--template=")
        tip, entries = _load(work, remote, month)
        # One explicit owner-dispatched retry is permitted for an interrupted
        # request. Both reservations count, even if the first answer was lost.
        for attempt in (digest, sha256((digest + "/retry").encode()).hexdigest()):
            row = entries.get(attempt)
            if row and len(row) == 3:
                require(model.validate(*row[1:], evidence, cited), "Invalid cached attribution")
                return tuple(row[1:])
            if row is None:
                if attempt != digest and not retry:
                    break
                if sum(r[0] for r in entries.values()) + maximum > LIMIT:
                    raise Unavailable("Monthly DeepSeek budget exhausted. No request sent.")
                entries[attempt] = [maximum]
                tip = _save(work, remote, tip, month, entries)
                require(_period(_now()) == month, "Budget month changed")
                kind, reason, cost = model.call(name, request, key)
                require(type(cost) is int and 0 < cost <= maximum
                        and model.validate(kind, reason, evidence, cited), "Unverified response")
                entries[attempt] = [cost, kind, reason]
                _save(work, remote, tip, month, entries)
                return kind, reason
        raise Unavailable("An earlier call has no verified result. Reservation retained.")
