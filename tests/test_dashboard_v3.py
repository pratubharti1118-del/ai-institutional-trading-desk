"""V3 neon visual-office dashboard tests. Synthetic data only.

Covers: office/KPI/task-queue/telegram/activity/nav/settings/
backtest sections, no external assets, snapshot replay labelling,
config-secret filtering, and the pure deriveAgentStates() state
machine executed for real under node (skipped if node is missing).
"""

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from trading_desk import dashboard
from trading_desk.dashboard import render_dashboard, state_payload

NOW = datetime.now(timezone.utc)


def _ts(seconds_ago):
    return (NOW - timedelta(seconds=seconds_ago)).isoformat()


def _state():
    candles = [{"open": 46000 + i, "high": 46100 + i, "low": 45900 + i,
                "close": 46050 + i} for i in range(60)]
    return {
        "version": "V3",
        "bots": {
            "BTCUSDT": {"source": "binance-SPOT mirror (labelled)",
                        "health": {"status": "OK"}, "candles": candles,
                        "last_price": 46568.9, "change_pct": -0.76,
                        "window_hours": 16.6},
            "XAUUSD": {"source": "SYNTHETIC GOLD FEED — MT5 not connected",
                       "health": {"status": "OK"}, "candles": candles,
                       "last_price": 2650.0, "change_pct": 0.2,
                       "window_hours": 16.6}},
        "active_signals": [{
            "instrument": "BTCUSDT", "strategy": "Liquidity Sweep",
            "level": 2, "direction": "BUY", "ts": _ts(120),
            "setup_id": "v3-test-1", "entry": 46060.0,
            "stop_loss": 45980.0, "tp1": 46200.0, "tp2": 46300.0,
            "tp3": 46400.0, "invalidation": 45990.0,
            "reasons": ["synthetic test"], "remaining_conditions": [],
            "data_quality": "ESTIMATED"}],
        "agents_by_name": {
            "Technical Analyst": {"agent": "Technical Analyst",
                                  "stance": "SUPPORTS", "confidence": 0.7,
                                  "summary": "synthetic",
                                  "setup_id": "v3-test-1"}},
        "paper": {"open_trades": 1, "closed_trades": 3, "net_r": 1.5,
                  "wins": 2, "losses": 1,
                  "win_rate_label": "INSUFFICIENT SAMPLE (n=3, need 100)",
                  "by_strategy": {}},
        "signal_counts": {"L1": 4, "L2": 2, "L3": 1},
        "strategies": {"Liquidity Sweep + MSS + FVG Retest": True},
        "events": [
            {"id": 1, "ts": _ts(90), "type": "scan_started",
             "agent": "Technical Analyst", "instrument": "BTCUSDT",
             "message": "BTC scan shuru", "setup_id": None,
             "level": None, "meta": {}},
            {"id": 2, "ts": _ts(80), "type": "agent_started",
             "agent": "Liquidity Analyst", "instrument": "BTCUSDT",
             "message": "Liquidity analysis shuru",
             "setup_id": "v3-test-1", "level": 2, "meta": {}},
            {"id": 3, "ts": _ts(30), "type": "handoff",
             "agent": "Liquidity Analyst", "instrument": "BTCUSDT",
             "message": "Liquidity ne Risk ko handoff kiya",
             "setup_id": "v3-test-1", "level": 2,
             "meta": {"to": "Risk Management Analyst"}},
            {"id": 4, "ts": _ts(20), "type": "risk_check",
             "agent": "Risk Management Analyst", "instrument": "BTCUSDT",
             "message": "Risk check passed", "setup_id": "v3-test-1",
             "level": 2, "meta": {"result": "passed"}},
            {"id": 5, "ts": _ts(10), "type": "signal_alert",
             "agent": "Strategy Supervisor", "instrument": "BTCUSDT",
             "message": "L2 alert (dry-run)", "setup_id": "v3-test-1",
             "level": 2, "meta": {"dry_run": True, "sent": False}},
        ],
        "task_queue": [
            {"stage": "scan", "label": "Scan Setups", "status": "done"},
            {"stage": "analyze", "label": "Analyze Flow",
             "status": "done"},
            {"stage": "risk", "label": "Risk Check", "status": "done"},
            {"stage": "signal", "label": "Final Signal",
             "status": "active"}],
        "telegram_alerts": [
            {"id": 5, "ts": _ts(10), "type": "signal_alert",
             "agent": "Strategy Supervisor", "instrument": "BTCUSDT",
             "message": "L2 alert (dry-run)", "level": 2,
             "meta": {"dry_run": True, "sent": False}}],
        "config_summary": {
            "alert_only": True, "paper": True, "poll_seconds": 60,
            "telegram_configured": False,
            "btc_source": "binance-SPOT mirror (labelled)",
            "gold_source": "SYNTHETIC GOLD FEED",
            "telegram_token": "SECRET-SHOULD-NEVER-RENDER"},
    }


class TestV3Sections(unittest.TestCase):
    def test_office_kpi_and_panels_present(self):
        html = render_dashboard(_state())
        for needle in (
                'id="office"', 'width="960"', 'height="540"',
                "PIXEL TRADING OFFICE", "NEON AI OFFICE V3",
                'id="kpistrip"', "SYSTEM LIVE", "BTC/USDT", "XAU/USD",
                "SIGNALS", "spot mirror", "SYNTHETIC",
                'id="taskqueue"', "Task Queue", "Scan Setups",
                "Analyze Flow", "Risk Check", "Final Signal",
                'id="telegram"', "Telegram Alerts", "DRY-RUN",
                'id="activity"', "Live Activity", "EVENT_ICON",
                "deriveAgentStates", "window.__deriveAgentStates",
                "/*DERIVE-START*/", "/*DERIVE-END*/",
                "drawWallChart", "BSL", "SSL", "FVG/ENTRY ZONE",
                "drawRobot", "LOUNGE", "SERVER",
                "Strategy Supervisor", "Risk Manager",
                "Macro Research", "Order Flow", "Quantitative",
                "SCANNING", "COORDINATING", "HANDOFF",
                "ALERT-ONLY", "Active Signals", "AI Research Team",
                "Paper Trading", "Signal History", "Feed Health Log",
                "/api/state", "POLL_MS = 4000", "15000",
                "prefers-reduced-motion", "requestAnimationFrame"):
            self.assertIn(needle, html, needle)

    def test_bottom_nav_and_settings_backtest(self):
        html = render_dashboard(_state())
        for needle in ('class="bottomnav"', 'href="#office-sec"',
                       'href="#charts-sec"', 'href="#signals-sec"',
                       'href="#tasks-sec"', 'href="#data-sec"',
                       'href="#backtest-sec"', 'href="#settings-sec"',
                       ">🏢 Office<", "Charts", "Signals", "Tasks",
                       "Data", "Backtest", "Settings (read-only)",
                       "docs/BACKTEST_REPORT.md",
                       "koi backtest number invent nahi",
                       "Token/secret kabhi is page"):
            self.assertIn(needle, html, needle)

    def test_no_external_assets_or_real_money_ui(self):
        html = render_dashboard(_state())
        self.assertIsNone(re.search(r'(src|href)\s*=\s*"https?://', html))
        for banned in ("http://cdn", "https://cdn", "<img", "url(http",
                       "url(//", "@import", "Deposit", "deposit to",
                       "real cash", "guaranteed profit"):
            self.assertNotIn(banned, html, banned)

    def test_config_secret_filtered_from_payload_and_page(self):
        payload = state_payload(_state())
        self.assertNotIn("telegram_token", payload["config_summary"])
        self.assertEqual(payload["config_summary"]["poll_seconds"], 60)
        html = render_dashboard(_state())
        self.assertNotIn("SECRET-SHOULD-NEVER-RENDER", html)

    def test_payload_defaults_for_pre_backend_state(self):
        payload = state_payload({"bots": {}})
        self.assertEqual(payload["version"], "V3")
        self.assertEqual(payload["events"], [])
        self.assertEqual(payload["task_queue"], [])
        self.assertEqual(payload["telegram_alerts"], [])
        self.assertEqual(payload["config_summary"], {})
        json.dumps(payload)

    def test_snapshot_replay_labelled(self):
        html = render_dashboard(_state(), snapshot=True)
        for needle in ("SNAPSHOT", "SNAPSHOT REPLAY", "setupReplay",
                       "window.__SNAPSHOT__ = true", 'id="office"'):
            self.assertIn(needle, html, needle)

    def test_empty_state_renders_honest_panels(self):
        html = render_dashboard({})
        for needle in ("Abhi koi Telegram alert", "Abhi koi backend event",
                       "SYSTEM LIVE", 'id="office"'):
            self.assertIn(needle, html, needle)


@unittest.skipUnless(shutil.which("node"), "node not available")
class TestDeriveAgentStatesNode(unittest.TestCase):
    def _run(self, script):
        js = dashboard._JS
        block = js.split("/*DERIVE-START*/")[1].split("/*DERIVE-END*/")[0]
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "derive_test.js"
            path.write_text(block + "\n" + script, encoding="utf-8")
            proc = subprocess.run(["node", str(path)],
                                  capture_output=True, text=True,
                                  timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_state_machine_walk_work_handoff_return_idle(self):
        out = self._run(r"""
const T0 = 1700000000000;
const ev = (type, agent, dt, meta) => ({type, agent,
  ts: new Date(T0+dt).toISOString(), meta: meta||{}});
const events = [
  ev('agent_started','Technical Analyst',0),
  ev('handoff','Technical Analyst',10000,
     {to:'Risk Management Analyst'}),
  ev('agent_finished','Technical Analyst',20000,{stance:'SUPPORTS'}),
  ev('agent_finished','Risk Management Analyst',30000,
     {stance:'CAUTION'}),
];
const at = dt => deriveAgentStates(events, T0+dt);
console.log(JSON.stringify({
  walking: at(1000)['Technical Analyst'],
  working: at(5000)['Technical Analyst'],
  handoff: at(11000)['Technical Analyst'],
  receiver: at(11000)['Risk Management Analyst'],
  linger: at(21000)['Technical Analyst'],
  returning: at(20000+4500+1000)['Technical Analyst'],
  idleAfter: at(20000+4500+2600+1000)['Technical Analyst'],
  untouched: at(5000)['Macro Research Analyst'],
  supervisor: deriveAgentStates(
    [ev('signal_alert','Strategy Supervisor',0)], T0+5000)
    ['Strategy Supervisor'],
  scanFallback: deriveAgentStates([ev('scan_started',null,0)], T0+5000)
    ['Technical Analyst'],
  futureIgnored: deriveAgentStates(events, T0-1000)
    ['Technical Analyst'],
}));
""")
        self.assertEqual(out["walking"]["state"], "walking_to_desk")
        self.assertEqual(out["walking"]["statusLabel"], "SCANNING")
        self.assertGreater(out["walking"]["progress"], 0)
        self.assertLess(out["walking"]["progress"], 1)
        self.assertEqual(out["working"]["state"], "working")
        self.assertEqual(out["handoff"]["state"], "handoff")
        self.assertEqual(out["handoff"]["to"], "Risk Management Analyst")
        self.assertEqual(out["receiver"]["state"], "walking_to_desk")
        self.assertEqual(out["receiver"]["statusLabel"], "ANALYZING")
        self.assertEqual(out["linger"]["state"], "working")
        self.assertEqual(out["linger"]["statusLabel"], "SUPPORTS")
        self.assertEqual(out["linger"]["stance"], "SUPPORTS")
        self.assertEqual(out["returning"]["state"], "returning")
        self.assertEqual(out["idleAfter"]["state"], "idle")
        self.assertEqual(out["untouched"]["state"], "idle")
        self.assertEqual(out["supervisor"]["state"], "working")
        self.assertEqual(out["supervisor"]["statusLabel"], "COORDINATING")
        self.assertEqual(out["scanFallback"]["statusLabel"], "SCANNING")
        self.assertEqual(out["futureIgnored"]["state"], "idle")


if __name__ == "__main__":
    unittest.main()
