"""Opt-in, read-only DeepSeek balance queries, independent of DSH plugins.

Credentials stay in DSH's store and are sent only to their fixed official
endpoint. The local observation file contains numbers and an opaque scope,
never a key/token. Balance decreases are observations, not a daily invoice.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

import httpx
import yaml

API_BALANCE = "https://api.deepseek.com/user/balance"
PLATFORM = "https://platform.deepseek.com"
ACCOUNT_BALANCE = PLATFORM + "/api/v0/users/get_user_summary"
POLL_SECONDS = 60.0
FAILURE_SECONDS = 15.0
_LOCK = threading.Lock()
_cached_scope = ""
_cached_metrics = None
_next_check = 0.0
_BEIJING = timezone(timedelta(hours=8))


@dataclass(frozen=True)
class Credential:
    kind: str
    secret: str = field(repr=False)

    @property
    def scope(self):
        return hashlib.sha256((self.kind + "\0" + self.secret).encode()).hexdigest()


def _secret(value):
    return value if isinstance(value, str) and value and all("!" <= c <= "~" for c in value) else None


def load_credential(home: Path, environ=None) -> Credential | None:
    """Called only after the user enabled direct balance reading."""
    env = os.environ if environ is None else environ
    path = home / ".credentials.yaml"
    raw = {}
    if path.exists():
        try:
            if path.stat().st_size > 1_048_576:
                return None
            raw = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError, yaml.YAMLError):
            # Parser errors may quote secrets. Never log them or use a different
            # account while the intended credential store is unreadable.
            return None
        if not isinstance(raw, dict):
            return None
    refs = raw.get("refs", raw if "version" not in raw else {})
    key = _secret(refs.get("DEEPSEEK_API_KEY")) if isinstance(refs, dict) else None
    key = key or _secret(env.get("DEEPSEEK_API_KEY"))
    if key:
        return Credential("api", key)
    records = raw.get("records", {})
    if not isinstance(records, dict):
        return None
    for name in ("deepseek-account/default", "deepseek-account-platform/default"):
        record = records.get(name, {})
        if not isinstance(record, dict) or record.get("kind") != "grant":
            continue
        payload = record.get("payload", {})
        if not isinstance(payload, dict) or payload.get("version") != 1:
            continue
        token = _secret(payload.get("token"))
        if token and payload.get("issuer") in (PLATFORM, PLATFORM + "/"):
            return Credential("account", token)
    return None


def _amount(value) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValueError("Invalid balance")
    amount = Decimal(str(value))
    if not amount.is_finite() or abs(amount) > Decimal("1e12"):
        raise ValueError("Invalid balance")
    return amount


def parse_balance(payload, kind: str) -> dict[str, Decimal]:
    """Keep CNY/USD wallets separate; missing or bad data never means zero."""
    if not isinstance(payload, dict):
        raise ValueError("Invalid balance response")
    if kind == "account":
        data = payload.get("data")
        if payload.get("code") != 0 or not isinstance(data, dict) or data.get("biz_code") != 0:
            raise ValueError("Account balance unavailable")
        data = data.get("biz_data")
        if not isinstance(data, dict):
            raise ValueError("Invalid wallets")
        normal, bonus = data.get("normal_wallets"), data.get("bonus_wallets")
        if not isinstance(normal, list) or not isinstance(bonus, list):
            raise ValueError("Invalid wallets")
        rows = normal + bonus
        field_name = "balance"
    else:
        rows = payload.get("balance_infos")
        field_name = "total_balance"
    if not isinstance(rows, list) or not rows or len(rows) > 100:
        raise ValueError("No balance wallets")
    balances = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("currency") not in ("CNY", "USD"):
            raise ValueError("Invalid currency")
        currency = row["currency"]
        balances[currency] = balances.get(currency, Decimal(0)) + _amount(row.get(field_name))
    return balances


def fetch_balance(credential: Credential) -> dict[str, Decimal]:
    if credential.kind == "api":
        url = API_BALANCE
        headers = {"Authorization": "Bearer " + credential.secret}
    else:
        url = ACCOUNT_BALANCE
        headers = {"x-dsh-auth-token": credential.secret, "x-client-bundle-id": "",
                   "x-client-platform": "desktop-win", "x-client-version": "unknown",
                   "x-client-locale": "zh_CN",
                   "x-client-timezone-offset": str(-time.timezone)}
    # Never follow redirects with either form of authentication. Error response
    # bodies and request objects are deliberately not returned to the caller.
    with httpx.Client(timeout=httpx.Timeout(8.0, connect=4.0), follow_redirects=False) as client:
        with client.stream("GET", url, headers=headers) as response:
            if response.status_code != 200:
                raise ValueError("Balance request unavailable")
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > 65_536:
                    raise ValueError("Balance response too large")
    return parse_balance(json.loads(body), credential.kind)


def _money(values, places):
    return " · ".join({"CNY": "¥", "USD": "$"}[currency] + f"{values[currency]:.{places}f}"
                      for currency in ("CNY", "USD") if currency in values)


def observe_balance(path: Path, scope: str, balances, now: float):
    """Only count observed decreases within one day and credential scope."""
    from .ai_usage import Metric

    local = datetime.fromtimestamp(now, _BEIJING)
    day = local.date().isoformat()
    try:
        previous = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        previous = {}
    if not isinstance(previous, dict):
        previous = {}
    same = (previous.get("version") == 1 and previous.get("scope") == scope
            and previous.get("day") == day)
    previous_rows = previous.get("currencies") if same else {}
    if not isinstance(previous_rows, dict):
        previous_rows = {}
    rows, used = {}, {}
    for currency, balance in balances.items():
        old = previous_rows.get(currency, {})
        try:
            last, total = _amount(old["balance"]), _amount(old["used"])
            if total < 0:
                raise ValueError("Invalid observation")
            used[currency] = total + max(Decimal(0), last - balance)
        except (KeyError, TypeError, ValueError, InvalidOperation):
            used[currency] = Decimal(0)
        rows[currency] = {"balance": str(balance), "used": str(used[currency])}
    started = previous.get("started") if same else now
    if type(started) not in (int, float) or not 0 < started <= now:
        started = now
    state = {"version": 1, "scope": scope, "day": day, "started": started,
             "observed_at": now, "currencies": rows}
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temp.write_text(json.dumps(state), encoding="utf-8")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    start = datetime.fromtimestamp(started, _BEIJING).strftime("%H:%M")
    detail = f"北京时间今日自 {start} 起的余额下降；充值、赠金变化可能影响，非完整账单"
    return [Metric("可用余额", _money(balances, 2), None, "DeepSeek 官方账户，含赠金", observed_at=now),
            Metric("已观测用量", _money(used, 3), None, detail, observed_at=now)]


def read_deepseek_usage(home: Path, data_dir: Path):
    global _cached_scope, _cached_metrics, _next_check
    try:
        credential = load_credential(home)
        if credential is None:
            return None
        # No credential object, key, or token is retained in the shared cache.
        scope = credential.scope
        with _LOCK:
            if scope != _cached_scope:
                _cached_scope, _cached_metrics, _next_check = scope, None, 0.0
            if time.monotonic() < _next_check:
                return _cached_metrics
            _next_check = time.monotonic() + FAILURE_SECONDS
            balances = fetch_balance(credential)
            metrics = observe_balance(data_dir / "deepseek_balance_observations.json", scope, balances, time.time())
            _cached_metrics = metrics
            _next_check = time.monotonic() + POLL_SECONDS
            return metrics
    except (OSError, ValueError, TypeError, KeyError, InvalidOperation, httpx.HTTPError):
        # Do not propagate YAML/HTTP diagnostics, which may contain credentials.
        return None
