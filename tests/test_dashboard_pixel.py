"""Pixel-office dashboard (V2.2) tests. Synthetic data only."""

import json
import threading
import unittest
import urllib.request
from datetime import datetime, timezone

from trading_desk.dashboard import AGENT_NAMES, make_server, render_dashboard
from trading_desk.models import Signal


def _state():
    sig = Signal(
        instrument="BTCUSDT", strategy="Failed Breakout / Liquidity Trap",
        level=2, direction="SELL", ts=datetime.now(timezone.utc),
        setup_id="pixel-test-1", entry=46500.0, stop_loss=46600.0,
        tp1=46400.0, tp2=46300.0, tp3=46200.0, invalidation=46610.0,
        reasons=["synthetic test"], remaining_conditions=[],
        data_quality="REAL")
    candles = [{"open": 46000 + i, "high": 46100 + i, "low": 45900 + i,
                "close": 46050 + i} for i in range(60)]
    return {
        "bots": {
            "BTCUSDT": {"source": "binance-SPOT mirror (labelled)",
                        "health": {"status": "OK"}, "candles": candles,
                        "last_price": 46568.9, "change_pct": -0.76,
                        "window_hours": 16.6},
            "XAUUSD": {"source": "SYNTHETIC GOLD FEED — MT5 not connected",
                       "health": {"status": "OK"}, "candles": candles,
                       "last_price": 2650.0, "change_pct": 0.2,
                       "window_hours": 16.6}},
        "active_signals": [sig],
        "agents_by_name": {
            "Technical Analyst": {"agent": "Technical Analyst",
                                  "stance": "SUPPORTS", "confidence": 0.7,
                                  "summary": "synthetic", "setup_id": "p1"},
            "Risk Management Analyst": {
                "agent": "Risk Management Analyst", "stance": "CAUTION",
                "confidence": 0.5, "summary": "synthetic",
                "setup_id": "p1"}},
        "paper": {"open_trades": 1, "closed_trades": 0, "net_r": 0,
                  "wins": 0, "losses": 0,
                  "win_rate_label": "INSUFFICIENT SAMPLE (n=0, need 100)",
                  "by_strategy": {}},
        "signal_counts": {"L1": 1, "L2": 1, "L3": 0},
    }


class TestPixelOfficeDashboard(unittest.TestCase):
    def test_pixel_sections_present(self):
        html = render_dashboard(_state())
        for needle in ("PIXEL TRADING OFFICE", 'id="office"', 'id="ticker"',
                       'id="paperhud"', "drawOffice", "drawAvatar",
                       "AGENT_META", "tickerHtml", "paperHudHtml",
                       "canvas class=\"avatar\"", "PAPER BALANCE",
                       "asli paisa nahi", "spot mirror", "SYNTHETIC",
                       "prefers-reduced-motion", "requestAnimationFrame",
                       "image-rendering:pixelated", "ALERT-ONLY",
                       "Active Signals", "AI Research Team",
                       "Paper Trading", "Signal History",
                       "Feed Health Log", "/api/state", "15000"):
            self.assertIn(needle, html, needle)

    def test_no_external_assets_or_real_money_prompts(self):
        html = render_dashboard(_state())
        for banned in ("http://cdn", "https://cdn", "<img", "url(http",
                       "deposit to start", "Deposit", "real cash"):
            self.assertNotIn(banned, html, banned)

    def test_seven_agent_meta_and_names(self):
        html = render_dashboard(_state())
        for short in ("TECH", "LIQ", "FLOW", "QUANT", "RISK", "MACRO",
                      "CHIEF"):
            self.assertIn(short, html)
        for name in AGENT_NAMES:
            self.assertIn(name, html)

    def test_snapshot_office_labelled(self):
        html = render_dashboard(_state(), snapshot=True)
        self.assertIn("SNAPSHOT", html)
        self.assertIn('id="office"', html)
        self.assertIn("window.__SNAPSHOT__ = true", html)

    def test_http_endpoints_still_work(self):
        server = make_server(lambda: _state(), port=0)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/",
                                        timeout=5) as r:
                html = r.read().decode()
            self.assertIn("Pixel Office Dashboard", html)
            self.assertIn('id="office"', html)
            with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/api/health", timeout=5) as r:
                self.assertEqual(json.loads(r.read())["status"], "OK")
            with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/api/state", timeout=5) as r:
                payload = json.loads(r.read())
            self.assertEqual(len(payload["agent_names"]), 7)
            self.assertIn("candles", payload["bots"]["BTCUSDT"])
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
