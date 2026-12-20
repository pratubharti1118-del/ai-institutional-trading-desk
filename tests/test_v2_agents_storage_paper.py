"""V2 tests: 7 agents, SQLite storage, paper trading, runtime,
dashboard API, failure recovery. Synthetic data labelled as such."""

import json
import threading
import time
import unittest
import urllib.request
from datetime import datetime, timedelta, timezone

from trading_desk.agents import AGENT_NAMES, ResearchTeam, format_agent_summary
from trading_desk.dashboard import make_server
from trading_desk.demo import synthetic_candles
from trading_desk.models import Candle, Signal
from trading_desk.paper import PaperTradingEngine
from trading_desk.runtime import DeskRuntime, synthetic_gold_candles
from trading_desk.storage import Storage
from trading_desk.telegram import TelegramSender


def make_signal(level=3, direction="BUY", setup_id="test-1",
                instrument="BTCUSDT"):
    return Signal(
        instrument=instrument, strategy="Liquidity Sweep + MSS + FVG Retest",
        level=level, direction=direction,
        ts=datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc),
        setup_id=setup_id, entry=100.0, stop_loss=95.0,
        tp1=105.0, tp2=110.0, tp3=115.0, invalidation=94.0,
        reasons=["test"], data_quality="REAL")


class TestAgents(unittest.TestCase):
    def test_seven_agents_named(self):
        self.assertEqual(len(AGENT_NAMES), 7)
        self.assertIn("Strategy Supervisor", AGENT_NAMES)
        self.assertIn("Macro Research Analyst", AGENT_NAMES)

    def test_all_agents_report_on_signal(self):
        candles = synthetic_candles(n=80)
        team = ResearchTeam()
        reports = team.analyze_sync(make_signal(), candles,
                                    {"risk": {"daily_r": 0.0}})
        team.shutdown()
        self.assertEqual(len(reports), 7)
        for r in reports:
            self.assertIn(r.stance,
                          ("SUPPORTS", "NEUTRAL", "CAUTION", "UNAVAILABLE"))
            self.assertTrue(r.summary)
        self.assertIn("Supervisor", format_agent_summary(make_signal(),
                                                         reports))

    def test_gold_orderflow_unavailable_honest(self):
        candles = synthetic_gold_candles(80)
        team = ResearchTeam()
        reports = team.analyze_sync(
            make_signal(instrument="XAUUSD"), candles, {})
        team.shutdown()
        of = [r for r in reports if r.agent == "Order Flow Analyst"][0]
        self.assertEqual(of.stance, "UNAVAILABLE")
        self.assertIn("tick", of.summary.lower())

    def test_async_does_not_block_and_persists(self):
        storage = Storage(":memory:")
        team = ResearchTeam(storage=storage, sender=None)
        done = threading.Event()
        start = time.time()
        team.analyze_async(make_signal(), synthetic_candles(n=80), {},
                           on_done=lambda s, r: done.set())
        self.assertLess(time.time() - start, 1.0)  # returns immediately
        self.assertTrue(done.wait(10))
        team.shutdown()
        self.assertEqual(len(storage.agent_reports("test-1")), 7)
        storage.close()


class TestStoragePaper(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")

    def tearDown(self):
        self.storage.close()

    def test_signal_history_dedupe(self):
        self.assertTrue(self.storage.record_signal(make_signal(),
                                                   alert_sent=True))
        self.assertFalse(self.storage.record_signal(make_signal()))
        self.assertEqual(self.storage.signal_counts(), {"L3": 1})

    def test_paper_trade_target_and_stop(self):
        paper = PaperTradingEngine(self.storage)
        self.assertTrue(paper.on_signal(make_signal()))
        self.assertFalse(paper.on_signal(make_signal(level=2,
                                                     setup_id="x")))
        base = datetime(2026, 12, 20, 12, 5, tzinfo=timezone.utc)
        win = Candle("BTCUSDT", base, 100, 111, 99, 110)
        closed = paper.on_candle(win)
        self.assertEqual(len(closed), 1)
        self.assertAlmostEqual(closed[0]["r_multiple"], 2.0)
        # Stop-loss path (conservative same-candle rule)
        paper.on_signal(make_signal(setup_id="test-2"))
        both = Candle("BTCUSDT", base + timedelta(minutes=5),
                      100, 112, 94, 100)
        closed = paper.on_candle(both)
        self.assertEqual(closed[0]["exit_reason"], "STOP_LOSS")
        self.assertEqual(closed[0]["r_multiple"], -1.0)
        perf = self.storage.performance()
        self.assertEqual(perf["closed_trades"], 2)
        self.assertIsNone(perf["win_rate"])  # insufficient sample honesty
        self.assertIn("INSUFFICIENT", perf["win_rate_label"])


class TestRuntimeDashboard(unittest.TestCase):
    def _runtime(self, btc_fetch=None, gold_fetch=None):
        return DeskRuntime(
            db_path=":memory:",
            sender=TelegramSender(dry_run=True),
            btc_fetch=btc_fetch or (lambda: (synthetic_candles(n=80),
                                             "SYNTHETIC TEST")),
            gold_fetch=gold_fetch or (lambda: (synthetic_gold_candles(80),
                                               "SYNTHETIC GOLD TEST")))

    def test_poll_all_bots_independent(self):
        runtime = self._runtime()
        health = runtime.poll_all()
        self.assertEqual(health["BTCUSDT"]["status"], "OK")
        self.assertEqual(health["XAUUSD"]["status"], "OK")
        state = runtime.get_state()
        self.assertEqual(len(state["agent_names"]), 7)
        self.assertTrue(state["alert_only"])
        runtime.stop()

    def test_failure_recovery_bad_feed_then_good(self):
        calls = {"n": 0}

        def flaky():
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("network down (simulated)")
            return synthetic_candles(n=80), "SYNTHETIC TEST"

        runtime = self._runtime(btc_fetch=flaky)
        first = runtime.poll_bot("BTCUSDT")
        self.assertEqual(first["status"], "ERROR")
        second = runtime.poll_bot("BTCUSDT")  # recovery without restart
        self.assertEqual(second["status"], "OK")
        runtime.stop()

    def test_dashboard_http_and_api(self):
        runtime = self._runtime()
        runtime.poll_all()
        server = make_server(runtime.get_state, port=0)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/", timeout=5) as resp:
                html = resp.read().decode()
            self.assertIn("ALERT-ONLY", html)
            self.assertIn("AI Research Team", html)
            with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/api/health",
                    timeout=5) as resp:
                health = json.loads(resp.read().decode())
            self.assertEqual(health["status"], "OK")
            with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/api/state", timeout=5) as resp:
                state = json.loads(resp.read().decode())
            self.assertEqual(state["version"], "V2")
        finally:
            server.shutdown()
            server.server_close()
            runtime.stop()

    def test_telegram_from_env_dry_run_without_token(self):
        import os
        old = {k: os.environ.pop(k, None) for k in
               ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")}
        try:
            self.assertTrue(TelegramSender.from_env().dry_run)
        finally:
            for k, v in old.items():
                if v is not None:
                    os.environ[k] = v


if __name__ == "__main__":
    unittest.main()
