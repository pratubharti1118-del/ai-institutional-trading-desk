"""Telegram formatting tests (SYNTHETIC signals, dry-run only, no network)."""
import unittest

try:
    from tests.helpers import make_signal
except ImportError:  # unittest discover -s tests
    from helpers import make_signal

from trading_desk.telegram import TelegramSender, format_signal

REQUIRED_FIELDS = [
    "Instrument", "Strategy", "Direction", "Entry", "Stop Loss",
    "TP1", "TP2", "Invalidation", "Historical Performance", "Timestamp",
]


class FormatSignalTests(unittest.TestCase):
    def _assert_common_fields(self, text):
        for field in REQUIRED_FIELDS:
            self.assertIn(field, text, f"missing field {field!r} in:\n{text}")
        self.assertIn("Risk", text)
        self.assertIn("Reward", text)
        self.assertIn("BTCUSDT", text)
        self.assertIn("Liquidity Sweep MSS", text)
        self.assertIn("100", text)          # entry value rendered
        self.assertIn("2026", text)         # timestamp rendered
        self.assertIn("98", text)           # invalidation text rendered

    def test_l1_setup_forming_buy_watch(self):
        text = format_signal(make_signal(level=1, direction="BUY"))
        self._assert_common_fields(text)
        self.assertIn("SETUP FORMING", text)
        self.assertIn("BUY WATCH", text)

    def test_l2_fields(self):
        text = format_signal(make_signal(level=2, direction="BUY"))
        self._assert_common_fields(text)

    def test_l3_trade_activated(self):
        text = format_signal(make_signal(level=3, direction="BUY"))
        self._assert_common_fields(text)
        self.assertIn("TRADE ACTIVATED", text)

    def test_default_performance_label_is_insufficient_data(self):
        for level in (1, 2, 3):
            text = format_signal(make_signal(level=level))
            self.assertIn("INSUFFICIENT HISTORICAL DATA", text,
                          f"L{level} must not imply a proven track record")

    def test_custom_performance_label_is_shown(self):
        label = "Historical: 150 trades, 55% win rate (backtest, not a promise)"
        text = format_signal(make_signal(level=3), performance_label=label)
        self.assertIn(label, text)

    def test_sell_signal_formats(self):
        text = format_signal(make_signal(
            level=3, direction="SELL", entry=100.0, stop_loss=101.0,
            tp1=99.0, tp2=98.0, tp3=97.0,
            invalidation=102.0))
        self._assert_common_fields(text)
        self.assertIn("SELL", text)


class TelegramSenderTests(unittest.TestCase):
    def test_dry_run_send_returns_true(self):
        sender = TelegramSender(dry_run=True)
        self.assertTrue(sender.send("SYNTHETIC test message"))
        self.assertTrue(sender.send(format_signal(make_signal(level=1))))


if __name__ == "__main__":
    unittest.main()
