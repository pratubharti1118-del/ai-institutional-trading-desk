"""V3 runtime: two independent bots + master controller wiring.

V3 adds the desk event system (``trading_desk/events.py``): scans,
setups, the L3 risk gate, sent alerts, paper opens/closes and agent
activity emit persisted events that the dashboard renders.  Events
come only from these real code paths — no fabricated timers.

BTC bot  : Binance public REST (futures; spot-mirror fallback labelled
           when futures is geo-blocked). Real aggressor delta.
Gold bot : Exness MT5 terminal on the user's Windows laptop when
           available; otherwise an explicitly-labelled SYNTHETIC feed
           (never presented as real gold data) so the pipeline can be
           tested anywhere. Gold order flow = UNAVAILABLE (broker tick
           volume is not exchange order flow).

Signal path: strategy engine -> risk gate (only blocker) -> alert
immediately -> paper trade + DB record -> 7-agent research async.
Alert-only + paper trading. No order-execution code exists here.
"""

from __future__ import annotations

import random
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from .adapters import BinanceAdapter, MT5GoldAdapter
from .agents import ResearchTeam
from .controller import MasterController
from .events import EventBus
from .models import Candle
from .paper import PaperTradingEngine
from .risk import RiskManager
from .storage import Storage
from .strategies import ALL_STRATEGIES
from .telegram import TelegramSender

SYNTHETIC_GOLD_LABEL = ("SYNTHETIC GOLD FEED — MT5 not connected; "
                        "not real XAUUSD data, not performance")


def synthetic_gold_candles(n: int = 200, seed: int = 7,
                           end: datetime | None = None) -> list[Candle]:
    """Deterministic synthetic XAUUSD-like candles (labelled)."""
    rng = random.Random(seed)
    end = end or datetime.now(timezone.utc).replace(
        minute=0, second=0, microsecond=0)
    price = 2650.0
    candles = []
    for i in range(n):
        ts = end - timedelta(minutes=5 * (n - i))
        drift = rng.uniform(-1.6, 1.7)
        open_ = price
        close = price + drift
        high = max(open_, close) + rng.uniform(0.1, 0.9)
        low = min(open_, close) - rng.uniform(0.1, 0.9)
        candles.append(Candle(
            symbol="XAUUSD", ts=ts, open=open_, high=high, low=low,
            close=close, volume=0.0,
            tick_volume=float(rng.randint(80, 400)),
            buy_volume=None, sell_volume=None, timeframe_minutes=5))
        price = close
    return candles


class InstrumentBot:
    """One independent bot: own strategies, own feed, own state."""

    def __init__(self, symbol: str, fetch: Callable[[], tuple[list, str]]):
        self.symbol = symbol
        self.fetch = fetch  # () -> (candles, source_label)
        self.strategies = [cls(symbol) for cls in ALL_STRATEGIES]
        self.last_fed: datetime | None = None
        self.candles: list[Candle] = []
        self.source_label = "not started"
        self.last_error: str | None = None
        self.polls = 0
        self.signals_emitted = 0

    def poll_once(self, on_signal: Callable, on_candle: Callable) -> dict:
        """Fetch, feed new closed candles, emit signals. Raises on
        feed failure so the runtime can apply backoff/recovery."""
        candles, label = self.fetch()
        self.source_label = label
        self.polls += 1
        now = datetime.now(timezone.utc)
        span = timedelta(minutes=5)
        closed = [c for c in candles if c.ts + span <= now] or list(candles)
        self.candles = closed[-300:]
        new = [c for c in closed
               if self.last_fed is None or c.ts > self.last_fed]
        warmup = self.last_fed is None
        emitted = 0
        for candle in new:
            on_candle(candle)
            for strategy in self.strategies:
                for signal in strategy.on_candle(candle):
                    if warmup and candle is not new[-1]:
                        continue  # history warm-up: alert on latest only
                    emitted += 1
                    on_signal(signal, self.candles)
            self.last_fed = candle.ts
        self.signals_emitted += emitted
        self.last_error = None
        return {"symbol": self.symbol, "source": label,
                "candles": len(closed), "new_candles": len(new),
                "signals": emitted,
                "last_candle_ts": (closed[-1].ts.isoformat()
                                   if closed else None)}


def make_btc_fetch(interval: str = "5m", limit: int = 200):
    adapter = BinanceAdapter()

    def fetch():
        candles = list(adapter.fetch_klines("BTCUSDT", interval, limit))
        label = getattr(adapter, "last_source", "binance public")
        try:
            trades = adapter.fetch_agg_trades("BTCUSDT", limit=1000)
            attached = adapter.attach_delta(candles, trades)
            if attached is not None:
                candles = list(attached)
        except Exception:
            pass  # klines already carry taker-buy volume delta
        return candles, label

    return fetch


def make_gold_fetch(limit: int = 200):
    mt5 = MT5GoldAdapter()

    def fetch():
        if mt5.available:
            candles = mt5.fetch_candles("XAUUSD", 5, limit)
            return candles, "Exness MT5 terminal (broker tick volume; " \
                            "order flow UNAVAILABLE)"
        return synthetic_gold_candles(limit), SYNTHETIC_GOLD_LABEL

    return fetch


class DeskRuntime:
    """Wires bots + controller + storage + paper + agents + dashboard."""

    def __init__(self, db_path: str = "data/trading_desk.db",
                 sender=None, poll_seconds: int = 60,
                 btc_fetch=None, gold_fetch=None,
                 enable_agents: bool = True):
        self.storage = Storage(db_path)
        self.events = EventBus(self.storage)
        self.sender = sender or TelegramSender.from_env()
        self.risk = RiskManager()
        self.controller = MasterController(
            risk_manager=self.risk, sender=self.sender)
        self.paper = PaperTradingEngine(self.storage)
        self.agents = ResearchTeam(storage=self.storage,
                                   sender=self.sender,
                                   event_sink=self.events.emit) \
            if enable_agents else None
        self.poll_seconds = poll_seconds
        self.bots = {
            "BTCUSDT": InstrumentBot("BTCUSDT", btc_fetch or make_btc_fetch()),
            "XAUUSD": InstrumentBot("XAUUSD", gold_fetch or make_gold_fetch()),
        }
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self.health: dict[str, Any] = {}
        self.started_at: datetime | None = None

    # -- events ------------------------------------------------------------
    def _emit(self, type, agent=None, instrument=None, message="",
              setup_id=None, level=None, meta=None) -> None:
        """Emit via the EventBus; event logging never blocks alerts."""
        try:
            self.events.emit(type, agent=agent, instrument=instrument,
                             message=message, setup_id=setup_id,
                             level=level, meta=meta or {})
        except Exception:
            pass

    # -- signal path (fast; agents async) --------------------------------
    def _on_signal(self, signal, candles) -> None:
        self._emit(
            "setup_detected", instrument=signal.instrument,
            message=(f"L{signal.level} {signal.direction} setup: "
                     f"{signal.strategy}"),
            setup_id=signal.setup_id, level=signal.level,
            meta={"strategy": signal.strategy,
                  "direction": signal.direction})
        open_positions = [
            _PaperPosition(t) for t in self.storage.open_paper_trades()]
        sent = self.controller.receive(signal, open_positions=open_positions)
        blocked = [b for b in self.controller.blocked
                   if b["signal"].setup_id == signal.setup_id
                   and b["signal"].level == signal.level]
        self.storage.record_signal(
            signal, risk_blocked=bool(blocked),
            block_reason=blocked[-1]["reason"] if blocked else None,
            alert_sent=bool(sent))
        if signal.level == 3:
            # The deterministic risk gate only blocks L3; L1/L2 watch
            # alerts do not get a risk_check event.
            reason = blocked[-1]["reason"] if blocked else ""
            self._emit(
                "risk_check", instrument=signal.instrument,
                message=("Risk gate blocked L3: " + reason if blocked
                         else "Risk gate passed L3"),
                setup_id=signal.setup_id, level=signal.level,
                meta={"result": "blocked" if blocked else "passed",
                      "reason": reason})
        if sent:
            dry_run = bool(getattr(self.sender, "dry_run", False))
            self._emit(
                "signal_alert", instrument=signal.instrument,
                message=(f"L{signal.level} {signal.instrument} "
                         f"{signal.direction} — {signal.strategy}"
                         + (" (Telegram dry-run)" if dry_run else "")),
                setup_id=signal.setup_id, level=signal.level,
                meta={"dry_run": dry_run, "sent": True,
                      "strategy": signal.strategy,
                      "direction": signal.direction})
        if signal.level == 3 and not blocked:
            if self.paper.on_signal(signal):
                self._emit(
                    "paper_opened", instrument=signal.instrument,
                    message=(f"Paper trade opened: {signal.direction} "
                             f"{signal.instrument} @ {signal.entry} "
                             f"(simulated, no real order)"),
                    setup_id=signal.setup_id, level=signal.level,
                    meta={"strategy": signal.strategy,
                          "direction": signal.direction,
                          "entry": signal.entry,
                          "stop_loss": signal.stop_loss,
                          "tp2": signal.tp2})
        if self.agents is not None and signal.level >= 2:
            context = {"risk": {
                "daily_r": self.risk.daily_r,
                "consecutive_losses": self.risk.consecutive_losses,
                "open_positions": len(open_positions),
                "risk_pct": self.risk.position_size_risk_pct()}}
            self.agents.analyze_async(signal, candles, context)

    def _on_candle(self, candle) -> None:
        for closed in self.paper.on_candle(candle):
            self.risk.record_result(closed["r_multiple"], ts=candle.ts)
            self._emit(
                "paper_closed", instrument=candle.symbol,
                message=(f"Paper trade closed: {closed['exit_reason']} "
                         f"{closed['r_multiple']:+.2f}R (simulated)"),
                setup_id=closed["setup_id"], level=3,
                meta={"r_multiple": closed["r_multiple"],
                      "exit_reason": closed["exit_reason"],
                      "exit_price": closed.get("exit_price"),
                      "strategy": closed.get("strategy"),
                      "direction": closed.get("direction")})

    # -- polling with failure recovery ------------------------------------
    def poll_bot(self, symbol: str) -> dict:
        bot = self.bots[symbol]
        previous_status = self.health.get(symbol, {}).get("status")
        self._emit("scan_started", instrument=symbol,
                   message=f"{symbol} scan started",
                   meta={"source": bot.source_label})
        try:
            result = bot.poll_once(self._on_signal, self._on_candle)
            self.health[symbol] = {**result, "status": "OK",
                                   "polled_at": _now_iso()}
            self.storage.record_feed_health(
                symbol, result["source"], "OK",
                f"candles={result['candles']} signals={result['signals']}")
            self._emit(
                "scan_completed", instrument=symbol,
                message=(f"{symbol} scan completed: "
                         f"{result['candles']} candles, "
                         f"{result['signals']} signal(s)"),
                meta={"candles": result["candles"],
                      "new_candles": result.get("new_candles"),
                      "signals": result["signals"],
                      "source": result["source"]})
            if previous_status == "ERROR":
                self._emit(
                    "feed_recovered", instrument=symbol,
                    message=f"{symbol} feed recovered",
                    meta={"source": result["source"],
                          "candles": result["candles"]})
            return self.health[symbol]
        except Exception as exc:
            bot.last_error = str(exc)
            self.health[symbol] = {"symbol": symbol, "status": "ERROR",
                                   "error": str(exc),
                                   "source": bot.source_label,
                                   "polled_at": _now_iso()}
            self.storage.record_feed_health(
                symbol, bot.source_label, "ERROR", str(exc)[:300])
            self._emit(
                "feed_error", instrument=symbol,
                message=f"{symbol} feed error: {exc}",
                meta={"error": str(exc)[:300],
                      "source": bot.source_label})
            return self.health[symbol]

    def poll_all(self) -> dict:
        return {s: self.poll_bot(s) for s in self.bots}

    def _bot_loop(self, symbol: str) -> None:
        backoff = 5
        while not self._stop.is_set():
            result = self.poll_bot(symbol)
            if result["status"] == "ERROR":
                wait = min(backoff, 300)
                backoff = min(backoff * 2, 300)
            else:
                backoff = 5
                wait = self.poll_seconds
            self._stop.wait(wait)

    def start(self) -> None:
        self.started_at = datetime.now(timezone.utc)
        for symbol in self.bots:
            thread = threading.Thread(
                target=self._bot_loop, args=(symbol,),
                name=f"bot-{symbol}", daemon=True)
            thread.start()
            self._threads.append(thread)

    def stop(self) -> None:
        self._stop.set()
        for thread in self._threads:
            thread.join(timeout=5)
        if self.agents is not None:
            self.agents.shutdown(wait=True)
        self.storage.set_state("last_stopped_at", _now_iso())

    # -- dashboard state ----------------------------------------------------
    def get_state(self) -> dict:
        state = self.controller.get_state()
        perf = self.storage.performance()
        agent_latest = {}
        if self.agents is not None:
            agent_latest = {
                sid: [r.to_dict() for r in reports]
                for sid, reports in list(self.agents.latest.items())[-5:]}
        events = self.events.recent(limit=100)
        # Search a wider window for alerts so a busy scan/agent log
        # cannot push the latest Telegram alerts out of the panel.
        telegram_alerts = []
        for event in reversed(self.events.recent(limit=500)):
            if event["type"] != "signal_alert":
                continue
            alert = dict(event)
            meta = dict(event.get("meta") or {})
            meta.setdefault(
                "dry_run", bool(getattr(self.sender, "dry_run", False)))
            alert["meta"] = meta
            telegram_alerts.append(alert)
            if len(telegram_alerts) >= 10:
                break
        telegram_configured = getattr(self.sender, "configured", None)
        if telegram_configured is None:
            telegram_configured = not getattr(self.sender, "dry_run", True)
        state.update({
            "version": "V3",
            "alert_only": True,
            "events": events,
            "task_queue": _task_queue(events),
            "telegram_alerts": telegram_alerts,
            "config_summary": {
                "alert_only": True,
                "paper": True,
                "poll_seconds": self.poll_seconds,
                # Boolean only — the token itself never leaves env.
                "telegram_configured": bool(telegram_configured),
                "gold_source": self.bots["XAUUSD"].source_label,
                "btc_source": self.bots["BTCUSDT"].source_label,
            },
            "started_at": (self.started_at.isoformat()
                           if self.started_at else None),
            "generated_at": _now_iso(),
            "bots": {s: {"source": b.source_label, "polls": b.polls,
                         "signals_emitted": b.signals_emitted,
                         "last_error": b.last_error,
                         "health": self.health.get(s, {}),
                         **_price_stats(b.candles),
                         "candles": [_candle_dict(c)
                                     for c in b.candles[-120:]]}
                     for s, b in self.bots.items()},
            "agents_by_name": self.storage.latest_agent_by_name(),
            "feed_health_log": self.storage.feed_health_log(limit=30),
            "equity_curve": self.storage.equity_curve(),
            "btc": self.health.get("BTCUSDT", {}),
            "gold": self.health.get("XAUUSD", {}),
            "feed_health": self.health,
            "strategies": {s.name: s.enabled
                           for s in self.bots["BTCUSDT"].strategies},
            "agents": agent_latest,
            "agent_names": ([a.name for a in
                             __import__("trading_desk.agents",
                                        fromlist=["ALL_AGENTS"]).ALL_AGENTS]),
            "paper": perf,
            "paper_trades": self.storage.paper_trades(limit=20),
            "signal_history": self.storage.recent_signals(limit=20),
            "signal_counts": self.storage.signal_counts(),
            "risk": {"daily_r": self.risk.daily_r,
                     "consecutive_losses": self.risk.consecutive_losses,
                     "emergency_stop": self.risk.config.emergency_stop},
        })
        return state


class _PaperPosition:
    """Adapter so RiskManager can read open paper trades as positions."""

    def __init__(self, trade: dict):
        self.level = 3
        self.instrument = trade["instrument"]
        self.direction = trade["direction"]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _task_queue(events: list[dict]) -> list[dict]:
    """Pipeline stages derived from the latest real events.

    Each stage is ``waiting`` (no relevant event yet), ``active``
    (started but not finished) or ``done`` (latest relevant event
    completed it).  Nothing here is timer-driven.
    """
    def last_index(types, predicate=None):
        found = None
        for i, event in enumerate(events):
            if event["type"] in types and \
                    (predicate is None or predicate(event)):
                found = i
        return found

    # scan: started without a completion/error after it -> active.
    scan_start = last_index({"scan_started"})
    scan_end = last_index(
        {"scan_completed", "feed_error", "feed_recovered"})
    if scan_start is None and scan_end is None:
        scan = "waiting"
    elif scan_start is not None and \
            (scan_end is None or scan_start > scan_end):
        scan = "active"
    else:
        scan = "done"

    # analyze: done only once the Supervisor has finished; any other
    # latest agent activity means research is still in progress.
    analyze_idx = last_index(
        {"agent_started", "agent_finished", "handoff"})
    if analyze_idx is None:
        analyze = "waiting"
    else:
        latest = events[analyze_idx]
        analyze = ("done" if latest["type"] == "agent_finished"
                   and latest.get("agent") == "Strategy Supervisor"
                   else "active")

    # risk: the gate runs only for L3, right after setup_detected.
    risk_idx = last_index({"risk_check"})
    l3_setup_idx = last_index(
        {"setup_detected"}, lambda e: e.get("level") == 3)
    if risk_idx is None and l3_setup_idx is None:
        risk = "waiting"
    elif l3_setup_idx is not None and \
            (risk_idx is None or l3_setup_idx > risk_idx):
        risk = "active"
    else:
        risk = "done"

    # signal: done when the latest setup produced a sent alert;
    # a setup whose L3 was risk-blocked returns to waiting (no alert
    # was sent); otherwise a fresh setup is in flight.
    setup_idx = last_index({"setup_detected"})
    alert_idx = last_index({"signal_alert"})
    blocked_idx = last_index(
        {"risk_check"},
        lambda e: (e.get("meta") or {}).get("result") == "blocked")
    if setup_idx is None and alert_idx is None:
        signal = "waiting"
    elif alert_idx is not None and \
            (setup_idx is None or alert_idx > setup_idx):
        signal = "done"
    elif blocked_idx is not None and setup_idx is not None \
            and blocked_idx > setup_idx:
        signal = "waiting"
    else:
        signal = "active"

    return [
        {"stage": "scan", "label": "Market scan", "status": scan},
        {"stage": "analyze", "label": "Agent analysis",
         "status": analyze},
        {"stage": "risk", "label": "Risk check", "status": risk},
        {"stage": "signal", "label": "Signal alert", "status": signal},
    ]


def _candle_dict(c) -> dict:
    return {"ts": c.ts.isoformat(), "open": c.open, "high": c.high,
            "low": c.low, "close": c.close, "volume": c.volume}


def _price_stats(candles) -> dict:
    """Last price + change over the fetched candle window (labelled
    by window length, not claimed as exact 24h)."""
    if not candles:
        return {"last_price": None, "change_pct": None,
                "window_hours": None, "candles_scanned": 0,
                "window_high": None, "window_low": None}
    first, last = candles[0], candles[-1]
    change = ((last.close - first.open) / first.open * 100.0
              if first.open else None)
    return {"last_price": last.close,
            "change_pct": round(change, 3) if change is not None else None,
            "window_hours": round(len(candles) * 5 / 60.0, 1),
            "candles_scanned": len(candles),
            "window_high": max(c.high for c in candles),
            "window_low": min(c.low for c in candles)}
