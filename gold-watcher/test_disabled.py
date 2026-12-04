#!/usr/bin/env python3
"""
Regression tests for the gold-watcher kill switch (2026-12-04).

gold-watcher was retired on 2026-09-25, but config.TELEGRAM_ENABLED was
still True — so a stray restart (or a re-enabled systemd unit) could fire
gold alerts again as soon as a token existed. Alerts are now off unless
GOLD_WATCHER_TELEGRAM_ENABLED explicitly opts in.

No network and no third-party deps needed: requests, yfinance and pytz are
stubbed before import, and the watcher's logs/ dir goes to a temp cwd.

    python3 -m unittest test_disabled.py -v     (from gold-watcher/)
"""

import importlib
import os
import sys
import tempfile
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


_stub("requests", post=mock.Mock())
_stub("yfinance", Ticker=mock.Mock())
_stub("pytz", timezone=mock.Mock())

# watcher.py creates logs/ relative to the cwd at import time.
_TMP = tempfile.TemporaryDirectory()
_OLD_CWD = os.getcwd()
os.chdir(_TMP.name)

import config  # noqa: E402
import watcher  # noqa: E402

os.chdir(_OLD_CWD)


def tearDownModule():
    _TMP.cleanup()


class DisabledByDefaultTests(unittest.TestCase):
    def setUp(self):
        self._saved = os.environ.get("GOLD_WATCHER_TELEGRAM_ENABLED")
        os.environ.pop("GOLD_WATCHER_TELEGRAM_ENABLED", None)
        importlib.reload(config)

    def tearDown(self):
        if self._saved is not None:
            os.environ["GOLD_WATCHER_TELEGRAM_ENABLED"] = self._saved
        else:
            os.environ.pop("GOLD_WATCHER_TELEGRAM_ENABLED", None)
        importlib.reload(config)

    def test_telegram_is_off_by_default(self):
        self.assertFalse(config.TELEGRAM_ENABLED)

    def test_send_telegram_makes_no_http_call(self):
        with mock.patch.object(watcher.requests, "post",
                               side_effect=AssertionError("HTTP call attempted")) as post:
            self.assertFalse(watcher.send_telegram("🥇 GOLD TARGET HIT!"))
            post.assert_not_called()

    def test_suppression_is_logged(self):
        with mock.patch.object(watcher.requests, "post"), \
                self.assertLogs(watcher.log, level="INFO") as logs:
            watcher.send_telegram("🥇 GOLD TARGET HIT!")
        self.assertIn("disabled", "\n".join(logs.output))

    def test_opt_in_flag_re_enables(self):
        for value in ("1", "true", "YES", "on"):
            with mock.patch.dict(os.environ, {"GOLD_WATCHER_TELEGRAM_ENABLED": value}):
                self.assertTrue(importlib.reload(config).TELEGRAM_ENABLED, value)

    def test_other_values_stay_off(self):
        for value in ("0", "false", "no", "", "maybe"):
            with mock.patch.dict(os.environ, {"GOLD_WATCHER_TELEGRAM_ENABLED": value}):
                self.assertFalse(importlib.reload(config).TELEGRAM_ENABLED, value)


if __name__ == "__main__":
    unittest.main(verbosity=2)
