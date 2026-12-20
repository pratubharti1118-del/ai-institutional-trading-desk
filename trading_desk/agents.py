"""Seven specialized research agents (AI Trading Desk V2).

Design rules (user-decided):
* Agents NEVER delay or block a valid entry signal. The deterministic
  strategy engine emits L1/L2/L3 alerts immediately; agents add
  research/risk context afterwards (async, on L2/L3 only).
* Only the deterministic Risk Engine's mandatory rules may block.
* Default analysis is local and rule-based (zero budget, no paid API,
  runs on an i3/8GB laptop). An optional local LLM hook (Ollama-style
  HTTP endpoint via OLLAMA_HOST / OLLAMA_MODEL env vars) may enrich the
  supervisor summary if present; it is never required and failures
  fall back silently to the rule-based summary.
* Honest data labels: BTC aggressor delta is REAL exchange data;
  gold broker tick volume is NOT order flow (UNAVAILABLE).

Inspired by the multi-agent research idea of TradingAgents
(Apache-2.0) — clean-room implementation, no vendored code.
"""

from __future__ import annotations

import json
import os
import threading
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable

from .config import session_for
from .orderflow import absorption_score, session_volume_profile
from .structure import atr, equal_levels, find_swings


@dataclass
class AgentReport:
    agent: str
    stance: str  # SUPPORTS | NEUTRAL | CAUTION | UNAVAILABLE
    confidence: float  # 0..1, strength of evidence, NOT win probability
    summary: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"agent": self.agent, "stance": self.stance,
                "confidence": round(self.confidence, 3),
                "summary": self.summary, "details": self.details}


def _ema(values: list[float], period: int) -> float | None:
    if len(values) < period:
        return None
    k = 2.0 / (period + 1)
    ema = sum(values[:period]) / period
    for v in values[period:]:
        ema = v * k + ema * (1 - k)
    return ema


def _rsi(closes: list[float], period: int = 14) -> float | None:
    if len(closes) <= period:
        return None
    gains = losses = 0.0
    for i in range(-period, 0):
        diff = closes[i] - closes[i - 1]
        gains += max(diff, 0.0)
        losses += max(-diff, 0.0)
    if losses == 0:
        return 100.0
    rs = (gains / period) / (losses / period)
    return 100.0 - 100.0 / (1.0 + rs)


class BaseAgent:
    name = "Base"

    def analyze(self, signal, candles, context: dict) -> AgentReport:
        raise NotImplementedError


class TechnicalAnalyst(BaseAgent):
    name = "Technical Analyst"

    def analyze(self, signal, candles, context):
        closes = [c.close for c in candles]
        ema_fast, ema_slow = _ema(closes, 20), _ema(closes, 50)
        rsi = _rsi(closes)
        a = atr(candles)
        if ema_fast is None or ema_slow is None:
            return AgentReport(self.name, "UNAVAILABLE", 0.0,
                               "EMA ke liye candles kam hain.")
        trend = "UP" if ema_fast > ema_slow else "DOWN"
        aligned = (trend == "UP") == (signal.direction == "BUY")
        stance = "SUPPORTS" if aligned else "CAUTION"
        conf = 0.65 if aligned else 0.4
        return AgentReport(
            self.name, stance, conf,
            f"EMA20/50 trend {trend}, signal {signal.direction} "
            f"{'trend ke saath' if aligned else 'trend ke against (counter-trend)'}; "
            f"RSI {rsi:.0f}" if rsi is not None else
            f"EMA20/50 trend {trend}, signal {signal.direction}.",
            {"trend": trend, "ema20": round(ema_fast, 4),
             "ema50": round(ema_slow, 4),
             "rsi": round(rsi, 1) if rsi is not None else None,
             "atr": round(a, 4) if a else None})


class LiquidityAnalyst(BaseAgent):
    name = "Liquidity Analyst"

    def analyze(self, signal, candles, context):
        swings = find_swings(candles, 2)
        a = atr(candles) or 0.0
        clusters = equal_levels(swings, 0.10 * a) if a else []
        price = candles[-1].close if candles else None
        details: dict[str, Any] = {
            "equal_level_clusters": len(clusters),
            "swings_found": len(swings)}
        if price is None or not swings:
            return AgentReport(self.name, "UNAVAILABLE", 0.0,
                               "Liquidity map ke liye data kam hai.",
                               details)
        above = [s.price for s in swings if s.kind == "HIGH" and s.price > price]
        below = [s.price for s in swings if s.kind == "LOW" and s.price < price]
        details["nearest_liquidity_above"] = min(above) if above else None
        details["nearest_liquidity_below"] = max(below) if below else None
        target = signal.tp2
        blocked = False
        if target is not None:
            if signal.direction == "BUY" and above and min(above) < target:
                blocked = True
            if signal.direction == "SELL" and below and max(below) > target:
                blocked = True
        stance = "CAUTION" if blocked else "SUPPORTS"
        summary = (
            f"{len(clusters)} equal-level cluster(s); "
            + ("TP2 se pehle opposite liquidity pool hai — wahan rukawat "
               "aa sakti hai." if blocked else
               "TP2 tak raaste mein bada liquidity pool nahi dikha."))
        return AgentReport(self.name, stance, 0.55, summary, details)


class OrderFlowAnalyst(BaseAgent):
    name = "Order Flow Analyst"

    def analyze(self, signal, candles, context):
        recent = candles[-12:]
        deltas = [c.delta for c in recent if c.delta is not None]
        if not deltas:
            return AgentReport(
                self.name, "UNAVAILABLE", 0.0,
                "Real aggressor delta available nahi hai (broker tick "
                "volume order flow nahi hota) — order-flow confirm "
                "nahi kiya ja sakta.",
                {"data_quality": "UNAVAILABLE"})
        cvd = sum(deltas)
        aligned = (cvd > 0) == (signal.direction == "BUY")
        a = atr(candles)
        absorb = absorption_score(candles[-1], a) if candles else None
        profile = session_volume_profile(recent)
        details: dict[str, Any] = {
            "cvd_12_candles": round(cvd, 4), "data_quality": "REAL",
            "absorption_last_candle": (round(absorb, 3)
                                       if absorb is not None else None)}
        if profile:
            details.update({"poc": round(profile.poc, 4),
                            "vah": round(profile.vah, 4),
                            "val": round(profile.val, 4)})
        stance = "SUPPORTS" if aligned else "CAUTION"
        return AgentReport(
            self.name, stance, 0.6 if aligned else 0.4,
            f"12-candle CVD {'positive' if cvd > 0 else 'negative'} "
            f"({cvd:+.2f}) — signal direction se "
            f"{'match' if aligned else 'mismatch'} (REAL exchange delta).",
            details)


class QuantitativeAnalyst(BaseAgent):
    name = "Quantitative Analyst"

    def analyze(self, signal, candles, context):
        closes = [c.close for c in candles]
        if len(closes) < 21:
            return AgentReport(self.name, "UNAVAILABLE", 0.0,
                               "Quant stats ke liye candles kam hain.")
        returns = [(closes[i] - closes[i - 1]) / closes[i - 1]
                   for i in range(1, len(closes)) if closes[i - 1]]
        mean = sum(returns) / len(returns)
        var = sum((r - mean) ** 2 for r in returns) / len(returns)
        vol = var ** 0.5
        rr = signal.risk_reward
        details = {"volatility_per_candle_pct": round(vol * 100, 4),
                   "mean_return_pct": round(mean * 100, 5),
                   "signal_rr_to_tp2": round(rr, 2) if rr else None,
                   "sample_candles": len(candles)}
        stance = "SUPPORTS" if (rr or 0) >= 1.5 else "CAUTION"
        return AgentReport(
            self.name, stance, 0.5,
            f"Volatility {vol * 100:.3f}%/candle; signal RR "
            f"{'1:' + format(rr, '.2f') if rr else 'n/a'} to TP2. "
            "Ye stats probability nahi hain — backtest sample alag se "
            "chahiye.", details)


class RiskManagementAnalyst(BaseAgent):
    name = "Risk Management Analyst"

    def analyze(self, signal, candles, context):
        risk = context.get("risk", {})
        daily_r = risk.get("daily_r", 0.0)
        consec = risk.get("consecutive_losses", 0)
        open_pos = risk.get("open_positions", 0)
        details = {"daily_r": daily_r, "consecutive_losses": consec,
                   "open_positions": open_pos,
                   "risk_pct_per_trade": risk.get("risk_pct", 0.5)}
        caution = daily_r <= -2.0 or consec >= 2 or open_pos >= 2
        return AgentReport(
            self.name, "CAUTION" if caution else "SUPPORTS",
            0.7,
            (f"Daily {daily_r:+.2f}R, consecutive losses {consec}, "
             f"open positions {open_pos}. "
             + ("Risk budget dabav mein hai — size badhana bilkul nahi."
                if caution else
                "Risk budget normal hai; fixed risk rule follow karo, "
                "loss ke baad risk kabhi double nahi.")), details)


class MacroResearchAnalyst(BaseAgent):
    name = "Macro Research Analyst"

    def analyze(self, signal, candles, context):
        session = session_for(signal.ts) or "Off-session"
        news = context.get("news_events", [])
        details = {"session_utc": session,
                   "instrument": signal.instrument,
                   "news_events_known": len(news)}
        if news:
            return AgentReport(
                self.name, "CAUTION", 0.6,
                f"Session {session}; known high-impact events: "
                f"{', '.join(str(n) for n in news[:3])} — news ke aas-"
                "paas spread/slippage badh sakta hai, size kam ya "
                "NO TRADE socho.", details)
        return AgentReport(
            self.name, "NEUTRAL", 0.4,
            f"Session {session} (UTC). Koi verified news calendar "
            "connected nahi hai — CPI/NFP/FOMC timing khud check karo; "
            "macro opinion bina data ke nahi diya jayega.", details)


class StrategySupervisor(BaseAgent):
    name = "Strategy Supervisor"

    def analyze(self, signal, candles, context):
        reports: list[AgentReport] = context.get("peer_reports", [])
        supports = sum(1 for r in reports if r.stance == "SUPPORTS")
        cautions = sum(1 for r in reports if r.stance == "CAUTION")
        unavailable = sum(1 for r in reports if r.stance == "UNAVAILABLE")
        if supports > cautions:
            stance, verdict = "SUPPORTS", "majority support"
        elif cautions > supports:
            stance, verdict = "CAUTION", "majority caution"
        else:
            stance, verdict = "NEUTRAL", "mixed/no clear majority"
        summary = (
            f"Supervisor: {supports} support, {cautions} caution, "
            f"{unavailable} unavailable — {verdict}. Ye sirf research "
            "context hai; entry decision strategy engine + risk rules "
            "ka hai, agents signal block nahi karte.")
        llm_text = _optional_local_llm_summary(signal, reports)
        details = {"supports": supports, "cautions": cautions,
                   "unavailable": unavailable,
                   "local_llm_used": bool(llm_text)}
        if llm_text:
            summary += f" Local LLM note: {llm_text}"
        return AgentReport(self.name, stance, 0.6, summary, details)


def _optional_local_llm_summary(signal, reports) -> str | None:
    """Optional Ollama-compatible local model; never required."""
    host = os.environ.get("OLLAMA_HOST")
    model = os.environ.get("OLLAMA_MODEL")
    if not host or not model:
        return None
    prompt = (
        "Ek trading setup par 2 line ka risk summary do (Hinglish). "
        f"Signal: {signal.instrument} {signal.direction} "
        f"{signal.strategy} L{signal.level}. Agent stances: "
        + ", ".join(f"{r.agent}={r.stance}" for r in reports)
        + ". Koi profit guarantee mat do.")
    try:
        req = urllib.request.Request(
            host.rstrip("/") + "/api/generate",
            data=json.dumps({"model": model, "prompt": prompt,
                             "stream": False}).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=5) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        text = str(body.get("response", "")).strip()
        return text[:400] or None
    except Exception:
        return None  # local LLM optional; rule-based summary stands


ALL_AGENTS: list[BaseAgent] = [
    TechnicalAnalyst(), LiquidityAnalyst(), OrderFlowAnalyst(),
    QuantitativeAnalyst(), RiskManagementAnalyst(),
    MacroResearchAnalyst(), StrategySupervisor(),
]
AGENT_NAMES = [a.name for a in ALL_AGENTS]

# Short task label per agent, used in V3 agent_started events (and by
# the dashboard to show what each desk is doing right now).
AGENT_TASKS = {
    "Technical Analyst": "trend/EMA check",
    "Liquidity Analyst": "liquidity map",
    "Order Flow Analyst": "delta/CVD check",
    "Quantitative Analyst": "stats/RR",
    "Risk Management Analyst": "risk budget check",
    "Macro Research Analyst": "session/news check",
    "Strategy Supervisor": "final synthesis",
}


class ResearchTeam:
    """Runs the 7 agents off the signal path (async, L2/L3 only).

    ``event_sink`` is an optional callable with the EventBus.emit
    signature ``sink(type, agent=..., instrument=..., message=...,
    setup_id=..., level=..., meta=...)``.  When given, analyze_sync
    emits agent_started / agent_finished around every agent and a
    handoff between consecutive agents (Technical -> Liquidity ->
    Order Flow -> Quantitative -> Risk -> Macro -> Supervisor).
    Event emission never blocks or breaks analysis.
    """

    def __init__(self, storage=None, sender=None, max_workers: int = 2,
                 event_sink=None):
        self.storage = storage
        self.sender = sender
        self.event_sink = event_sink
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="agents")
        self._lock = threading.Lock()
        self.latest: dict[str, list[AgentReport]] = {}
        self.completed = 0

    def _emit(self, type, signal, agent=None, message="", meta=None):
        if self.event_sink is None:
            return
        try:
            self.event_sink(
                type, agent=agent, instrument=signal.instrument,
                message=message, setup_id=signal.setup_id,
                level=signal.level, meta=meta or {})
        except Exception:
            pass  # observability must never break research

    def analyze_sync(self, signal, candles, context=None) -> list[AgentReport]:
        context = dict(context or {})
        reports: list[AgentReport] = []
        for index, agent in enumerate(ALL_AGENTS):
            if agent is ALL_AGENTS[-1]:
                context["peer_reports"] = list(reports)
            task = AGENT_TASKS.get(agent.name, "analysis")
            self._emit("agent_started", signal, agent=agent.name,
                       message=task, meta={"task": task})
            try:
                report = agent.analyze(signal, candles, context)
            except Exception as exc:  # one agent must not kill the team
                report = AgentReport(
                    agent.name, "UNAVAILABLE", 0.0,
                    f"Agent error (isolated): {exc}")
            reports.append(report)
            self._emit("agent_finished", signal, agent=agent.name,
                       message=f"{task}: {report.stance}",
                       meta={"task": task, "stance": report.stance,
                             "confidence": report.confidence})
            if index + 1 < len(ALL_AGENTS):
                nxt = ALL_AGENTS[index + 1]
                self._emit("handoff", signal, agent=agent.name,
                           message=f"{agent.name} -> {nxt.name}",
                           meta={"to": nxt.name})
        return reports

    def analyze_async(self, signal, candles, context=None,
                      on_done: Callable | None = None) -> None:
        """Queue research; returns immediately, never delays the alert."""
        snapshot = list(candles)

        def job():
            reports = self.analyze_sync(signal, snapshot, context)
            with self._lock:
                self.latest[signal.setup_id] = reports
                self.completed += 1
            if self.storage is not None:
                for report in reports:
                    self.storage.record_agent_report(signal.setup_id, report)
            if self.sender is not None and signal.level >= 2:
                try:
                    self.sender.send(format_agent_summary(signal, reports))
                except Exception:
                    pass  # follow-up alert failure must not crash runtime
            if on_done is not None:
                on_done(signal, reports)

        self._executor.submit(job)

    def shutdown(self, wait: bool = True) -> None:
        self._executor.shutdown(wait=wait)


def format_agent_summary(signal, reports: list[AgentReport]) -> str:
    lines = [f"🧠 AI Research Team — {signal.instrument} "
             f"{signal.direction} L{signal.level} ({signal.strategy})"]
    for r in reports:
        lines.append(f"• {r.agent}: {r.stance} — {r.summary}")
    lines.append("Note: research context only; agents entry block nahi "
                 "karte, profit guarantee nahi hai.")
    return "\n".join(lines)
