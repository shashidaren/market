#!/usr/bin/env python3
"""
Regression tests for the gold Telegram mute (2026-12-04).

Gold alerts were turned off while the rest of the indices pipeline keeps
running:

    1. GOLD is muted by default, US30 / US100 are not
    2. telegram_bot.main() skips muted signals — no send, no signals_sent row
    3. send_telegram(..., ticker=...) is a hard boundary: a muted instrument
       never reaches the HTTP call, even from the preflight test path
    4. INDICES_NOTIFY_OFF overrides the default in both directions

No network and no third-party deps needed: requests and signal_engine
(which pulls numpy/pandas) are stubbed before import.

    python3 -m unittest test_telegram_mute.py -v     (from indices_signal/)
"""

import importlib
import os
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def _stub(name: str, **attrs) -> types.ModuleType:
    mod = types.ModuleType(name)
    for key, val in attrs.items():
        setattr(mod, key, val)
    sys.modules[name] = mod
    return mod


# telegram_bot only needs requests.post / RequestException at import time.
_stub("requests", post=mock.Mock(), RequestException=type("RequestException", (Exception,), {}))
# signal_engine imports numpy + pandas; main() is tested with run() patched.
_stub("signal_engine", run=mock.Mock(return_value=[]), log_signal=mock.Mock())

import indices_config as cfg  # noqa: E402
import telegram_bot as tb  # noqa: E402


def _signal(ticker="GOLD", kind="BUY"):
    return {
        "ticker": ticker,
        "type": kind,
        "price": 4500.0,
        "sl": 4470.0,
        "tp": 4560.0,
        "score": 88,
        "daily_trend": "UP",
        "rsi": 55.0,
        "adx": 30.0,
        "atr": 15.0,
        "bar_time": "2026-12-04 08:00 UTC",
        "reasons": ["test signal"],
    }


class MuteConfigTests(unittest.TestCase):
    def test_gold_is_muted_by_default(self):
        self.assertIn("GOLD", cfg.NOTIFY_OFF)
        self.assertFalse(cfg.notifications_enabled("GOLD"))

    def test_other_instruments_still_alert(self):
        for ticker in ("US30", "US100"):
            self.assertTrue(cfg.notifications_enabled(ticker), ticker)

    def test_ticker_lookup_is_case_and_space_insensitive(self):
        self.assertFalse(cfg.notifications_enabled(" gold "))

    def test_parse_notify_off(self):
        self.assertEqual(cfg.parse_notify_off("GOLD"), {"GOLD"})
        self.assertEqual(cfg.parse_notify_off(" gold , us30 ,"), {"GOLD", "US30"})
        self.assertEqual(cfg.parse_notify_off(""), set())
        self.assertEqual(cfg.parse_notify_off("  ,  "), set())

    def test_gold_still_configured_for_data_collection(self):
        # Muting delivery must not remove the instrument: prices.db keeps
        # its GOLD candles and old GOLD signals still resolve.
        self.assertIn("GOLD", cfg.TICKERS)
        self.assertEqual(cfg.TICKERS["GOLD"]["yahoo_symbol"], "GC=F")


class EnvOverrideTests(unittest.TestCase):
    """INDICES_NOTIFY_OFF is read at import, so reload to test it."""

    def setUp(self):
        self._saved = os.environ.get("INDICES_NOTIFY_OFF")

    def tearDown(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            if self._saved is None:
                os.environ.pop("INDICES_NOTIFY_OFF", None)
            else:
                os.environ["INDICES_NOTIFY_OFF"] = self._saved
            importlib.reload(cfg)

    def _reload_with(self, value):
        with mock.patch.dict(os.environ, {"INDICES_NOTIFY_OFF": value}):
            return importlib.reload(cfg)

    def test_empty_value_re_enables_gold(self):
        reloaded = self._reload_with("")
        self.assertEqual(reloaded.NOTIFY_OFF, set())
        self.assertTrue(reloaded.notifications_enabled("GOLD"))

    def test_can_mute_more_instruments(self):
        reloaded = self._reload_with("GOLD,US30")
        self.assertFalse(reloaded.notifications_enabled("GOLD"))
        self.assertFalse(reloaded.notifications_enabled("US30"))
        self.assertTrue(reloaded.notifications_enabled("US100"))

    def test_gold_can_be_moved_off_the_mute_list(self):
        reloaded = self._reload_with("US100")
        self.assertTrue(reloaded.notifications_enabled("GOLD"))
        self.assertFalse(reloaded.notifications_enabled("US100"))


class MainLoopTests(unittest.TestCase):
    def test_gold_signal_is_skipped_and_not_logged(self):
        gold, us30 = _signal("GOLD"), _signal("US30")
        with mock.patch.object(tb, "run", return_value=[gold, us30]), \
                mock.patch.object(tb, "track_record", return_value=None), \
                mock.patch.object(tb, "send_telegram", return_value=True) as send, \
                mock.patch.object(tb, "log_signal") as log_signal:
            tb.main()

        self.assertEqual(send.call_count, 1)
        self.assertEqual(send.call_args.kwargs["ticker"], "US30")
        log_signal.assert_called_once_with(us30)

    def test_gold_only_run_sends_nothing(self):
        with mock.patch.object(tb, "run", return_value=[_signal("GOLD")]), \
                mock.patch.object(tb, "send_telegram") as send, \
                mock.patch.object(tb, "log_signal") as log_signal:
            tb.main()

        send.assert_not_called()
        log_signal.assert_not_called()

    def test_muted_signal_is_not_a_delivery_failure(self):
        # A muted GOLD signal must not be reported as "NOT logged because
        # Telegram failed" — it is an intentional skip.
        with mock.patch.object(tb, "run", return_value=[_signal("GOLD")]), \
                mock.patch.object(tb, "send_telegram", return_value=True), \
                mock.patch.object(tb, "log_signal"), \
                self.assertLogs(tb.logger, level="INFO") as logs:
            tb.main()

        joined = "\n".join(logs.output)
        self.assertIn("muted", joined)
        self.assertNotIn("NOT logged", joined)


class SendBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.token = mock.patch.object(tb, "TELEGRAM_BOT_TOKEN", "test-token")
        self.chat = mock.patch.object(tb, "TELEGRAM_CHAT_ID", "12345")
        self.token.start()
        self.chat.start()
        self.addCleanup(self.token.stop)
        self.addCleanup(self.chat.stop)

    def test_muted_ticker_never_reaches_the_api(self):
        with mock.patch.object(tb.requests, "post",
                               side_effect=AssertionError("HTTP call attempted")) as post:
            self.assertFalse(tb.send_telegram("gold alert", ticker="GOLD"))
            post.assert_not_called()

    def test_unmuted_ticker_is_delivered(self):
        response = mock.Mock(status_code=200)
        with mock.patch.object(tb.requests, "post", return_value=response) as post:
            self.assertTrue(tb.send_telegram("us30 alert", ticker="US30"))
            post.assert_called_once()

    def test_call_without_ticker_still_works(self):
        response = mock.Mock(status_code=200)
        with mock.patch.object(tb.requests, "post", return_value=response) as post:
            self.assertTrue(tb.send_telegram("generic message"))
            post.assert_called_once()

    def test_api_failure_is_still_reported(self):
        response = mock.Mock(status_code=400, text="Bad Request")
        with mock.patch.object(tb.requests, "post", return_value=response):
            self.assertFalse(tb.send_telegram("us30 alert", ticker="US30"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
