"""Professional dashboard tests: payload, sections, endpoints.

Synthetic data only, labelled as such.
"""

import json
import threading
import unittest
import urllib.request
from datetime import datetime, timedelta, timezone

from trading_desk.dashboard import (AGENT_NAMES, make_server,
                                    render_dashboard, state_payload)
from trading_desk.models import Candle, Signal
from trading_desk.runtime import DeskRuntime, synthetic_gold_candles
from trading_desk.storage import Storage
from trading_desk.telegram import TelegramSender


def _candles(symbol="BTCUSDT", n=60, base=100.0):
    end = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    out, price = [], base
    for i in range(n):
        ts = end - timedelta(minutes=5 * (n - i))
        close = price + (0.4 if i % 3 else -0.25)
        out.append(Candle(symbol=symbol, ts=ts, open=price,
                          high=max(price, close) + 0.3,
                          low=min(price, close) - 0.3, close=close,
                          volume=10.0, timeframe_minutes=5))
        price = close
    return out


def _signal(level=3):
    return Signal(
        instrument="BTCUSDT", strategy="Liquidity Sweep + MSS + FVG Retest",
        level=level, direction="BUY",
        ts=datetime.now(timezone.utc), setup_id="test-setup-1",
        entry=104.6, stop_loss=98.24, tp1=110.96, tp2=117.33,
        tp3=123.69, invalidation=98.5,
        reasons=["sweep + reclaim (synthetic test)"],
        remaining_conditions=[], data_quality="ESTIMATED")


class TestDashboardPayload(unittest.TestCase):
    def test_state_payload_serializes_signals(self):
        payload = state_payload({"active_signals": [_signal()],
                                 "bots": {"BTCUSDT": {"candles": []}}})
        sig = payload["active_signals"][0]
        self.assertEqual(sig["entry"], 104.6)
        self.assertEqual(sig["level"], 3)
        self.assertEqual(payload["agent_names"], AGENT_NAMES)
        self.assertEqual(len(payload["agent_names"]), 7)
        json.dumps(payload)  # must be JSON-safe

    def test_render_has_professional_sections(self):
        html = render_dashboard({
            "active_signals": [_signal()],
            "bots": {"BTCUSDT": {"source": "SYNTHETIC TEST",
                                 "health": {"status": "OK"},
                                 "candles": [], "last_price": 104.6},
                     "XAUUSD": {"source": "SYNTHETIC GOLD FEED",
                                "health": {"status": "OK"},
                                "candles": [], "last_price": 2650.0}},
            "paper": {"open_trades": 0, "closed_trades": 0, "net_r": 0,
                      "win_rate_label": "INSUFFICIENT SAMPLE (n=0, "
                                        "need 100)",
                      "by_strategy": {}},
        })
        for needle in ("ALERT-ONLY", "AI Research Team", "Active Signals",
                       "Paper Trading", "Signal History",
                       "Feed Health Log", "chart-BTCUSDT",
                       "/api/state", "15000", "Asia/Kolkata",
                       "test-setup-1", "SYNTHETIC GOLD"):
            self.assertIn(needle, html)
        self.assertNotIn("http://cdn", html)
        self.assertNotIn("https://cdn", html)

    def test_snapshot_mode_labelled_no_refresh(self):
        html = render_dashboard({}, snapshot=True)
        self.assertIn("SNAPSHOT", html)
        self.assertIn("window.__SNAPSHOT__ = true", html)


class TestStorageDashboardQueries(unittest.TestCase):
    def test_feed_log_agents_equity(self):
        storage = Storage(":memory:")
        storage.record_feed_health("BTCUSDT", "SYNTHETIC", "OK",
                                   "candles=60")
        log = storage.feed_health_log()
        self.assertEqual(log[0]["symbol"], "BTCUSDT")
        self.assertEqual(storage.latest_agent_by_name(), {})
        self.assertEqual(storage.equity_curve(), [])
        sig = _signal()
        self.assertTrue(storage.open_paper_trade(sig))
        storage.close_paper_trade(
            sig.setup_id, 117.33, "TP2", 2.0,
            datetime.now(timezone.utc))
        curve = storage.equity_curve()
        self.assertEqual(len(curve), 1)
        self.assertEqual(curve[0]["cum_r"], 2.0)
        storage.close()


class TestDashboardEndpoints(unittest.TestCase):
    def test_runtime_state_and_http(self):
        runtime = DeskRuntime(
            db_path=":memory:", sender=TelegramSender(dry_run=True),
            btc_fetch=lambda: (_candles(), "SYNTHETIC TEST BTC"),
            gold_fetch=lambda: (synthetic_gold_candles(60),
                                "SYNTHETIC GOLD FEED — test"))
        try:
            runtime.poll_all()
            state = runtime.get_state()
            for key in ("bots", "agents_by_name", "feed_health_log",
                        "equity_curve", "generated_at", "paper",
                        "signal_history"):
                self.assertIn(key, state)
            btc = state["bots"]["BTCUSDT"]
            self.assertIsNotNone(btc["last_price"])
            self.assertEqual(len(btc["candles"]), 60)
            self.assertIsNotNone(btc["change_pct"])
            self.assertTrue(state["feed_health_log"])

            server = make_server(runtime.get_state, port=0)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever,
                                      daemon=True)
            thread.start()
            try:
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/", timeout=5) as r:
                    html = r.read().decode()
                self.assertIn("Pixel Office Dashboard", html)
                self.assertIn("SYNTHETIC GOLD", html)
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/api/health",
                        timeout=5) as r:
                    health = json.loads(r.read().decode())
                self.assertEqual(health["status"], "OK")
                self.assertTrue(health["alert_only"])
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/api/state",
                        timeout=5) as r:
                    payload = json.loads(r.read().decode())
                self.assertEqual(payload["version"], "V3")
                self.assertEqual(len(payload["agent_names"]), 7)
                self.assertIn("candles",
                              payload["bots"]["BTCUSDT"])
                json.dumps(payload)
            finally:
                server.shutdown()
                server.server_close()
        finally:
            runtime.stop()


if __name__ == "__main__":
    unittest.main()
