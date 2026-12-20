"""V2 runtime: two independent bots + master controller wiring.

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
        self.sender = sender or TelegramSender.from_env()
        self.risk = RiskManager()
        self.controller = MasterController(
            risk_manager=self.risk, sender=self.sender)
        self.paper = PaperTradingEngine(self.storage)
        self.agents = ResearchTeam(storage=self.storage,
                                   sender=self.sender) \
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

    # -- signal path (fast; agents async) --------------------------------
    def _on_signal(self, signal, candles) -> None:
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
        if signal.level == 3 and not blocked:
            self.paper.on_signal(signal)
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

    # -- polling with failure recovery ------------------------------------
    def poll_bot(self, symbol: str) -> dict:
        bot = self.bots[symbol]
        try:
            result = bot.poll_once(self._on_signal, self._on_candle)
            self.health[symbol] = {**result, "status": "OK",
                                   "polled_at": _now_iso()}
            self.storage.record_feed_health(
                symbol, result["source"], "OK",
                f"candles={result['candles']} signals={result['signals']}")
            return self.health[symbol]
        except Exception as exc:
            bot.last_error = str(exc)
            self.health[symbol] = {"symbol": symbol, "status": "ERROR",
                                   "error": str(exc),
                                   "source": bot.source_label,
                                   "polled_at": _now_iso()}
            self.storage.record_feed_health(
                symbol, bot.source_label, "ERROR", str(exc)[:300])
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
        state.update({
            "version": "V2",
            "alert_only": True,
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
