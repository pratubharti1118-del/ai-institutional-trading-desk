"""V3 backend event-system tests.

Storage desk_events, EventBus ring+persist, runtime scan/signal/
paper/feed emission from real code paths, agent started/finished/
handoff events, and the get_state contract (events / task_queue /
telegram_alerts / config_summary, no secrets).  All candles/signals
are SYNTHETIC fixtures; nothing here is market data or performance.
"""

import json
import threading
import time
import unittest
from datetime import datetime, timezone

from trading_desk.agents import AGENT_NAMES, ResearchTeam
from trading_desk.demo import synthetic_candles
from trading_desk.events import EVENT_TYPES, EventBus
from trading_desk.models import Candle, Signal
from trading_desk.runtime import DeskRuntime, synthetic_gold_candles
from trading_desk.storage import Storage
from trading_desk.telegram import TelegramSender


def make_signal(level=3, direction="BUY", setup_id="evt-1",
                instrument="BTCUSDT"):
    return Signal(
        instrument=instrument,
        strategy="Liquidity Sweep + MSS + FVG Retest",
        level=level, direction=direction,
        ts=datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc),
        setup_id=setup_id, entry=100.0, stop_loss=95.0,
        tp1=105.0, tp2=110.0, tp3=115.0, invalidation=94.0,
        reasons=["test"], data_quality="REAL")


def types(events):
    return [e["type"] for e in events]


class TestStorageEvents(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")

    def tearDown(self):
        self.storage.close()

    def test_record_and_recent_roundtrip(self):
        first = self.storage.record_event(
            "scan_started", instrument="BTCUSDT", message="go")
        second = self.storage.record_event(
            "setup_detected", instrument="BTCUSDT", message="L3",
            setup_id="evt-1", level=3,
            meta={"strategy": "S1", "direction": "BUY"})
        self.assertLess(first, second)
        events = self.storage.recent_events()
        self.assertEqual([e["id"] for e in events], [first, second])
        self.assertEqual(events[0]["type"], "scan_started")
        self.assertIsNone(events[0]["agent"])
        self.assertEqual(events[0]["meta"], {})
        self.assertTrue(events[0]["ts"])
        self.assertEqual(events[1]["setup_id"], "evt-1")
        self.assertEqual(events[1]["level"], 3)
        self.assertEqual(events[1]["meta"]["strategy"], "S1")

    def test_recent_limit_is_most_recent_chronological(self):
        ids = [self.storage.record_event("scan_started",
                                         message=str(i))
               for i in range(5)]
        events = self.storage.recent_events(limit=3)
        self.assertEqual([e["id"] for e in events], ids[-3:])

    def test_since_id_returns_next_batch(self):
        ids = [self.storage.record_event("scan_started",
                                         message=str(i))
               for i in range(5)]
        events = self.storage.recent_events(limit=2, since_id=ids[0])
        self.assertEqual([e["id"] for e in events], ids[1:3])
        self.assertEqual(
            self.storage.recent_events(since_id=ids[-1]), [])


class TestEventBus(unittest.TestCase):
    def test_event_types_cover_contract(self):
        for expected in (
                "scan_started", "scan_completed", "feed_error",
                "feed_recovered", "setup_detected", "risk_check",
                "signal_alert", "paper_opened", "paper_closed",
                "agent_started", "agent_finished", "handoff"):
            self.assertIn(expected, EVENT_TYPES)

    def test_ring_only_assigns_ids_and_bounds(self):
        bus = EventBus(maxlen=3)
        for i in range(5):
            event = bus.emit("scan_started", message=str(i))
        self.assertEqual(event["id"], 5)
        self.assertEqual(len(bus), 3)
        recent = bus.recent(limit=100)
        self.assertEqual([e["message"] for e in recent],
                         ["2", "3", "4"])
        self.assertEqual(
            [e["id"] for e in bus.recent(since_id=3)], [4, 5])

    def test_default_ring_max_is_500(self):
        self.assertEqual(EventBus().maxlen, 500)

    def test_persists_and_reads_through_storage(self):
        storage = Storage(":memory:")
        bus = EventBus(storage)
        emitted = bus.emit("signal_alert", instrument="XAUUSD",
                           message="L3", setup_id="s1", level=3,
                           meta={"dry_run": True, "sent": True})
        stored = storage.recent_events()
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0]["id"], emitted["id"])
        self.assertEqual(stored[0]["ts"], emitted["ts"])
        self.assertEqual(stored[0]["meta"],
                         {"dry_run": True, "sent": True})
        self.assertEqual(bus.recent(), stored)
        # A fresh bus over the same DB sees the persisted event.
        self.assertEqual(len(EventBus(storage).recent()), 1)
        storage.close()

    def test_concurrent_emits_unique_ids(self):
        storage = Storage(":memory:")
        bus = EventBus(storage)
        threads = [threading.Thread(
            target=lambda: [bus.emit("scan_started")
                            for _ in range(10)])
            for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        events = bus.recent(limit=100)
        self.assertEqual(len(events), 50)
        self.assertEqual(len({e["id"] for e in events}), 50)
        storage.close()


class RuntimeCase(unittest.TestCase):
    def _runtime(self, btc_fetch=None, gold_fetch=None,
                 enable_agents=False):
        runtime = DeskRuntime(
            db_path=":memory:",
            sender=TelegramSender(dry_run=True),
            poll_seconds=42,
            btc_fetch=btc_fetch or (
                lambda: (synthetic_candles(n=80), "SYNTHETIC BTC TEST")),
            gold_fetch=gold_fetch or (
                lambda: (synthetic_gold_candles(80),
                         "SYNTHETIC GOLD TEST")),
            enable_agents=enable_agents)
        self.addCleanup(runtime.stop)
        return runtime


class TestRuntimeScanEvents(RuntimeCase):
    def test_poll_emits_scan_events_both_bots(self):
        runtime = self._runtime()
        health = runtime.poll_all()
        self.assertEqual(health["BTCUSDT"]["status"], "OK")
        self.assertEqual(health["XAUUSD"]["status"], "OK")
        events = runtime.events.recent(limit=500)
        for symbol, source in (("BTCUSDT", "SYNTHETIC BTC TEST"),
                               ("XAUUSD", "SYNTHETIC GOLD TEST")):
            started = [e for e in events
                       if e["type"] == "scan_started"
                       and e["instrument"] == symbol]
            completed = [e for e in events
                         if e["type"] == "scan_completed"
                         and e["instrument"] == symbol]
            self.assertEqual(len(started), 1, symbol)
            self.assertEqual(len(completed), 1, symbol)
            self.assertLess(started[0]["id"], completed[0]["id"])
            self.assertEqual(completed[0]["meta"]["source"], source)
            self.assertGreater(completed[0]["meta"]["candles"], 0)
            self.assertIn("signals", completed[0]["meta"])
        # Persisted, not just in the ring.
        self.assertEqual(
            types(runtime.storage.recent_events(limit=500)),
            types(events))

    def test_feed_error_then_recovered(self):
        calls = {"n": 0}

        def flaky():
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("network down (simulated)")
            return synthetic_candles(n=80), "SYNTHETIC BTC TEST"

        runtime = self._runtime(btc_fetch=flaky)
        self.assertEqual(runtime.poll_bot("BTCUSDT")["status"],
                         "ERROR")
        self.assertEqual(runtime.poll_bot("BTCUSDT")["status"], "OK")
        events = [e for e in runtime.events.recent(limit=500)
                  if e["instrument"] == "BTCUSDT"]
        seq = types(events)
        self.assertIn("feed_error", seq)
        self.assertIn("feed_recovered", seq)
        self.assertLess(seq.index("feed_error"),
                        seq.index("feed_recovered"))
        error = events[seq.index("feed_error")]
        self.assertIn("network down", error["message"])
        self.assertIn("network down", error["meta"]["error"])
        # A later healthy poll is not another "recovery".
        runtime.poll_bot("BTCUSDT")
        recovered = [e for e in runtime.events.recent(limit=500)
                     if e["type"] == "feed_recovered"]
        self.assertEqual(len(recovered), 1)


class TestRuntimeSignalEvents(RuntimeCase):
    def test_l3_signal_path_events_and_paper_close(self):
        runtime = self._runtime()
        runtime._on_signal(make_signal(), synthetic_candles(n=80))
        events = runtime.events.recent(limit=500)
        seq = types(events)
        for expected in ("setup_detected", "risk_check",
                         "signal_alert", "paper_opened"):
            self.assertIn(expected, seq)
        self.assertLess(seq.index("setup_detected"),
                        seq.index("risk_check"))
        self.assertLess(seq.index("risk_check"),
                        seq.index("signal_alert"))
        self.assertLess(seq.index("signal_alert"),
                        seq.index("paper_opened"))

        setup = events[seq.index("setup_detected")]
        self.assertEqual(setup["level"], 3)
        self.assertEqual(setup["setup_id"], "evt-1")
        self.assertIn("Liquidity Sweep", setup["message"])
        risk = events[seq.index("risk_check")]
        self.assertEqual(risk["meta"]["result"], "passed")
        alert = events[seq.index("signal_alert")]
        self.assertIs(alert["meta"]["dry_run"], True)
        self.assertIs(alert["meta"]["sent"], True)

        close_candle = Candle(
            "BTCUSDT",
            datetime(2026, 12, 20, 12, 5, tzinfo=timezone.utc),
            100, 111, 99, 110)
        runtime._on_candle(close_candle)
        closed = [e for e in runtime.events.recent(limit=500)
                  if e["type"] == "paper_closed"]
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["setup_id"], "evt-1")
        self.assertAlmostEqual(closed[0]["meta"]["r_multiple"], 2.0)
        self.assertEqual(closed[0]["meta"]["exit_reason"],
                         "TARGET_TP2")

    def test_l1_has_no_risk_check_or_paper(self):
        runtime = self._runtime()
        runtime._on_signal(make_signal(level=1, setup_id="evt-l1"),
                           synthetic_candles(n=80))
        seq = types(runtime.events.recent(limit=500))
        self.assertIn("setup_detected", seq)
        self.assertIn("signal_alert", seq)
        self.assertNotIn("risk_check", seq)
        self.assertNotIn("paper_opened", seq)

    def test_blocked_l3_risk_event_no_alert_no_paper(self):
        runtime = self._runtime()
        runtime.risk.config.emergency_stop = True
        runtime._on_signal(make_signal(setup_id="evt-blocked"),
                           synthetic_candles(n=80))
        events = runtime.events.recent(limit=500)
        seq = types(events)
        self.assertIn("setup_detected", seq)
        risk = events[seq.index("risk_check")]
        self.assertEqual(risk["meta"]["result"], "blocked")
        self.assertIn("emergency stop", risk["meta"]["reason"])
        self.assertNotIn("signal_alert", seq)
        self.assertNotIn("paper_opened", seq)


class TestAgentEvents(unittest.TestCase):
    def test_started_finished_handoff_chain(self):
        bus = EventBus()
        team = ResearchTeam(event_sink=bus.emit)
        try:
            reports = team.analyze_sync(
                make_signal(), synthetic_candles(n=80),
                {"risk": {"daily_r": 0.0}})
        finally:
            team.shutdown()
        self.assertEqual(len(reports), 7)
        events = bus.recent(limit=500)

        started = [e for e in events if e["type"] == "agent_started"]
        finished = [e for e in events
                    if e["type"] == "agent_finished"]
        handoffs = [e for e in events if e["type"] == "handoff"]
        self.assertEqual([e["agent"] for e in started], AGENT_NAMES)
        self.assertEqual([e["agent"] for e in finished], AGENT_NAMES)
        for event in started:
            self.assertTrue(event["message"])  # task label
            self.assertEqual(event["meta"]["task"], event["message"])
            self.assertEqual(event["setup_id"], "evt-1")
            self.assertEqual(event["instrument"], "BTCUSDT")
        tasks = {e["agent"]: e["message"] for e in started}
        self.assertEqual(tasks["Technical Analyst"], "trend/EMA check")
        self.assertEqual(tasks["Liquidity Analyst"], "liquidity map")
        self.assertEqual(tasks["Order Flow Analyst"], "delta/CVD check")
        self.assertEqual(tasks["Quantitative Analyst"], "stats/RR")
        self.assertEqual(tasks["Risk Management Analyst"],
                         "risk budget check")
        self.assertEqual(tasks["Macro Research Analyst"],
                         "session/news check")
        self.assertEqual(tasks["Strategy Supervisor"],
                         "final synthesis")
        for event, report in zip(finished, reports):
            self.assertEqual(event["meta"]["stance"], report.stance)
            self.assertEqual(event["meta"]["confidence"],
                             report.confidence)
        # Consecutive handoffs, ending ... Risk -> Macro -> Supervisor.
        self.assertEqual(len(handoffs), 6)
        self.assertEqual(
            [(e["agent"], e["meta"]["to"]) for e in handoffs],
            list(zip(AGENT_NAMES, AGENT_NAMES[1:])))
        self.assertEqual(handoffs[-2]["agent"],
                         "Risk Management Analyst")
        self.assertEqual(handoffs[-1]["meta"]["to"],
                         "Strategy Supervisor")
        # Chronology: started < finished < handoff < next started.
        seq = types(events)
        self.assertEqual(seq[:3], ["agent_started", "agent_finished",
                                   "handoff"])
        self.assertEqual(seq[-1], "agent_finished")

    def test_no_sink_backward_compatible(self):
        team = ResearchTeam()
        try:
            reports = team.analyze_sync(make_signal(),
                                        synthetic_candles(n=80))
        finally:
            team.shutdown()
        self.assertEqual(len(reports), 7)

    def test_runtime_wires_agents_to_event_bus(self):
        runtime = DeskRuntime(
            db_path=":memory:", sender=TelegramSender(dry_run=True),
            btc_fetch=lambda: (synthetic_candles(n=80), "SYNTHETIC"),
            gold_fetch=lambda: (synthetic_gold_candles(80),
                                "SYNTHETIC GOLD"),
            enable_agents=True)
        try:
            runtime._on_signal(make_signal(setup_id="evt-wired"),
                               synthetic_candles(n=80))
            deadline = time.time() + 10
            supervisor_done = False
            while time.time() < deadline and not supervisor_done:
                supervisor_done = any(
                    e["type"] == "agent_finished"
                    and e["agent"] == "Strategy Supervisor"
                    for e in runtime.events.recent(limit=500))
                if not supervisor_done:
                    time.sleep(0.05)
            self.assertTrue(supervisor_done)
        finally:
            runtime.stop()


class TestGetStateContract(RuntimeCase):
    def test_state_events_queue_alerts_config_no_secrets(self):
        runtime = self._runtime()
        runtime.poll_all()
        runtime._on_signal(make_signal(setup_id="evt-state"),
                           synthetic_candles(n=80))
        state = runtime.get_state()

        self.assertEqual(state["version"], "V3")
        events = state["events"]
        self.assertTrue(events)
        self.assertLessEqual(len(events), 100)
        ids = [e["id"] for e in events]
        self.assertEqual(ids, sorted(ids))  # chronological ascending
        for event in events:
            self.assertEqual(
                set(event), {"id", "ts", "type", "agent", "instrument",
                             "message", "setup_id", "level", "meta"})
            self.assertIsInstance(event["meta"], dict)

        queue = state["task_queue"]
        self.assertEqual([q["stage"] for q in queue],
                         ["scan", "analyze", "risk", "signal"])
        for item in queue:
            self.assertEqual(set(item), {"stage", "label", "status"})
            self.assertTrue(item["label"])
            self.assertIn(item["status"],
                          ("done", "active", "waiting"))
        by_stage = {q["stage"]: q["status"] for q in queue}
        self.assertEqual(by_stage["scan"], "done")
        self.assertEqual(by_stage["risk"], "done")
        self.assertEqual(by_stage["signal"], "done")
        # Agents disabled in this runtime: no agent events, so the
        # analyze stage honestly waits instead of faking progress.
        self.assertEqual(by_stage["analyze"], "waiting")

        alerts = state["telegram_alerts"]
        self.assertTrue(alerts)
        self.assertLessEqual(len(alerts), 10)
        alert_ids = [a["id"] for a in alerts]
        self.assertEqual(alert_ids, sorted(alert_ids, reverse=True))
        for alert in alerts:
            self.assertEqual(alert["type"], "signal_alert")
            self.assertIn("dry_run", alert["meta"])
        self.assertIs(alerts[0]["meta"]["dry_run"], True)

        config = state["config_summary"]
        self.assertEqual(config, {
            "alert_only": True,
            "paper": True,
            "poll_seconds": 42,
            "telegram_configured": False,
            "gold_source": "SYNTHETIC GOLD TEST",
            "btc_source": "SYNTHETIC BTC TEST",
        })
        # No secret material anywhere in the new state sections.
        blob = json.dumps({k: state[k] for k in
                           ("events", "task_queue", "telegram_alerts",
                            "config_summary")}).lower()
        for forbidden in ("token", "chat_id", "api_key", "secret"):
            self.assertNotIn(forbidden, blob)

    def test_fresh_runtime_queue_waits(self):
        runtime = self._runtime()
        state = runtime.get_state()
        self.assertEqual(state["events"], [])
        self.assertEqual(state["telegram_alerts"], [])
        self.assertTrue(all(q["status"] == "waiting"
                            for q in state["task_queue"]))
        self.assertEqual(state["config_summary"]["btc_source"],
                         "not started")


if __name__ == "__main__":
    unittest.main()
