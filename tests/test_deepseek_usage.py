"""Direct balance queries use fictional credentials and mocked HTTP only."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aisland.services import ai_usage
from aisland.services import deepseek_usage as dsh

TOKEN = "FICTIONAL_ACCOUNT_CREDENTIAL"
ACCOUNT = {"code": 0, "data": {"biz_code": 0, "biz_data": {
    "normal_wallets": [{"currency": "CNY", "balance": "10.25"}],
    "bonus_wallets": [{"currency": "CNY", "balance": "0E-16"}]}}}


class DirectBalanceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.credential = dsh.Credential("account", TOKEN)
        for name, value in (("_cached_scope", ""), ("_cached_metrics", None), ("_next_check", 0.0)):
            context = patch.object(dsh, name, value)
            context.start()
            self.addCleanup(context.stop)

    def store(self, **payload):
        doc = {"version": 1, "records": {"deepseek-account-platform/default": {
            "kind": "grant", "payload": {"version": 1, "issuer": dsh.PLATFORM,
                                         "token": TOKEN, **payload}}}}
        (self.root / ".credentials.yaml").write_text(json.dumps(doc), encoding="utf-8")

    def test_reads_login_without_plugin_or_api_key(self):
        self.store()
        credential = dsh.load_credential(self.root, {})
        self.assertEqual(credential, self.credential)
        self.assertNotIn(TOKEN, repr(credential))

    def test_foreign_issuer_or_invalid_token_is_never_used(self):
        for payload in ({"issuer": "https://example.invalid"}, {"token": "bad\nheader"}, {"version": 2}):
            self.store(**payload)
            self.assertIsNone(dsh.load_credential(self.root, {}))

    def test_bad_store_fails_closed_instead_of_selecting_environment_account(self):
        (self.root / ".credentials.yaml").write_text("refs: [broken", encoding="utf-8")
        self.assertIsNone(dsh.load_credential(self.root, {"DEEPSEEK_API_KEY": "FICTIONAL_KEY"}))

    def test_api_key_and_login_use_separate_authentication(self):
        self.store()
        doc = json.loads((self.root / ".credentials.yaml").read_text())
        doc["refs"] = {"DEEPSEEK_API_KEY": "FICTIONAL_KEY"}
        (self.root / ".credentials.yaml").write_text(json.dumps(doc))
        self.assertEqual(dsh.load_credential(self.root, {}), dsh.Credential("api", "FICTIONAL_KEY"))
        self.assertIsNone(dsh.load_credential(self.root / "missing", {}))

    def test_bonus_only_zero_and_different_currencies_are_not_lost(self):
        payload = {"code": 0, "data": {"biz_code": 0, "biz_data": {
            "normal_wallets": [], "bonus_wallets": [
                {"currency": "CNY", "balance": "5.0000000000000000"},
                {"currency": "USD", "balance": "0E-16"}]}}}
        self.assertEqual(dsh.parse_balance(payload, "account"),
                         {"CNY": Decimal("5"), "USD": Decimal("0")})
        self.assertEqual(dsh.parse_balance(ACCOUNT, "account"), {"CNY": Decimal("10.25")})
        self.assertEqual(dsh.parse_balance({"balance_infos": [{"currency": "CNY",
                          "total_balance": "12.5"}]}, "api"), {"CNY": Decimal("12.5")})

    def test_failures_do_not_manufacture_zero_balances(self):
        for payload in ({"code": 40003}, {"code": 0, "data": {"biz_code": 5}}, {},
                        {"balance_infos": []}, {"balance_infos": [{"currency": "CNY", "total_balance": "NaN"}]}):
            with self.subTest(payload=payload), self.assertRaises((ValueError, ArithmeticError)):
                dsh.parse_balance(payload, "api" if "balance_infos" in payload else "account")

    def http(self, status=200, body=None):
        client = MagicMock()
        response = client.stream.return_value.__enter__.return_value
        response.status_code = status
        response.iter_bytes.return_value = [json.dumps(body or ACCOUNT).encode()]
        return client

    def test_fixed_account_endpoint_and_redirect_rejection(self):
        client = self.http()
        with patch.object(dsh.httpx, "Client") as factory:
            factory.return_value.__enter__.return_value = client
            self.assertEqual(dsh.fetch_balance(self.credential), {"CNY": Decimal("10.25")})
        self.assertFalse(factory.call_args.kwargs["follow_redirects"])
        request = client.stream.call_args
        self.assertEqual(request.args, ("GET", dsh.ACCOUNT_BALANCE))
        self.assertEqual(request.kwargs["headers"]["x-dsh-auth-token"], TOKEN)
        self.assertNotIn("Authorization", request.kwargs["headers"])
        client = self.http(status=302)
        with patch.object(dsh.httpx, "Client") as factory:
            factory.return_value.__enter__.return_value = client
            with self.assertRaisesRegex(ValueError, "unavailable"):
                dsh.fetch_balance(self.credential)
        client.stream.assert_called_once()

    def test_response_body_limit(self):
        client = self.http()
        client.stream.return_value.__enter__.return_value.iter_bytes.return_value = [b"x" * 65537]
        with patch.object(dsh.httpx, "Client") as factory:
            factory.return_value.__enter__.return_value = client
            with self.assertRaisesRegex(ValueError, "too large"):
                dsh.fetch_balance(self.credential)

    def test_observation_recharge_day_rollover_and_account_change(self):
        path = self.root / "observations.json"
        now = datetime.fromisoformat("2026-11-27T10:00:00+08:00").timestamp()
        read = lambda amount, stamp, scope="one": dsh.observe_balance(
            path, scope, {"CNY": Decimal(amount)}, stamp)
        self.assertEqual(read("10", now)[1].display, "¥0.000")
        self.assertEqual(read("9.5", now + 60)[1].display, "¥0.500")
        self.assertEqual(read("19.5", now + 120)[1].display, "¥0.500")
        self.assertEqual(read("19", now + 180)[1].display, "¥1.000")
        self.assertEqual(read("18", now + 86400)[1].display, "¥0.000")
        self.assertEqual(read("5", now + 86460, scope="other")[1].display, "¥0.000")
        self.assertIn("非完整账单", read("5", now + 86520, scope="other")[1].detail)

    def test_no_secret_in_persisted_observations_and_polling_is_throttled(self):
        with patch.object(dsh, "load_credential", return_value=self.credential), \
             patch.object(dsh, "fetch_balance", return_value={"CNY": Decimal("10")}) as fetch, \
             patch.object(dsh.time, "monotonic", return_value=100):
            first = dsh.read_deepseek_usage(self.root, self.root)
            second = dsh.read_deepseek_usage(self.root, self.root)
        self.assertEqual(first, second)
        fetch.assert_called_once()
        self.assertNotIn(TOKEN, (self.root / "deepseek_balance_observations.json").read_text())

    def test_network_failure_keeps_prior_timestamp_and_backoff(self):
        with patch.object(dsh, "load_credential", return_value=self.credential), \
             patch.object(dsh, "fetch_balance", side_effect=[{"CNY": Decimal(10)}, dsh.httpx.ReadTimeout(TOKEN)]) as fetch, \
             patch.object(dsh.time, "monotonic", side_effect=[100, 100, 100, 161, 161, 162]):
            first = dsh.read_deepseek_usage(self.root, self.root)
            self.assertIsNone(dsh.read_deepseek_usage(self.root, self.root))
            cached = dsh.read_deepseek_usage(self.root, self.root)
        self.assertEqual(cached, first)
        self.assertEqual(cached[0].observed_at, first[0].observed_at)
        self.assertEqual(fetch.call_count, 2)

    def test_opt_in_direct_path_precedes_old_plugin_ledger(self):
        readings = [ai_usage.Metric("可用余额", "¥5", None)]
        with patch.object(dsh, "read_deepseek_usage", return_value=readings) as direct, \
             patch.object(ai_usage, "read_deepseek_ledger", side_effect=AssertionError("stale plugin chosen")):
            self.assertEqual(ai_usage.read_ai_usage("deepseek_harness", direct_deepseek=True), readings)
        direct.assert_called_once()

    def test_disabled_direct_path_never_reads_credentials(self):
        with patch.object(dsh, "read_deepseek_usage", side_effect=AssertionError("credential access")), \
             patch.object(ai_usage, "read_deepseek_ledger", return_value=[]):
            self.assertEqual(ai_usage.read_ai_usage("deepseek_harness"), [])

    def test_plugin_file_age_is_preserved_instead_of_being_refreshed_by_polling(self):
        path = self.root / ".dshw-usage.json"
        path.write_text(json.dumps({"lastBalance": 5, "todayUsage": 1}))
        import os
        os.utime(path, (100, 100))
        metrics = ai_usage.read_deepseek_ledger(self.root)
        self.assertEqual(metrics[0].observed_at, 100)
        self.assertIn("上次更新", ai_usage.display_metrics("deepseek_harness", metrics, now=1000)[0].detail)


if __name__ == "__main__":
    unittest.main()
