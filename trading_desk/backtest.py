"""Honest, alert-only backtesting.

A level-3 signal at candle ``i`` is filled at candle ``i+1``'s open
(never at the signal candle's close — no look-ahead), adjusted adversely
for slippage and half the spread.  Exits check stop-loss before
take-profit when both are inside one candle (conservative).  Metrics
are reported in R multiples; nothing here invents performance: with too
few trades, ``probability_label`` says so explicitly.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timezone
from typing import Optional

try:  # pragma: no cover
    from . import config as _config
except Exception:  # pragma: no cover
    _config = None

MIN_SAMPLE_FOR_PROBABILITY = getattr(
    _config, "MIN_SAMPLE_FOR_PROBABILITY", 100) if _config else 100


@dataclass
class Costs:
    spread: float = 0.0
    commission_per_trade: float = 0.0
    slippage: float = 0.0
    funding_rate_per_day: float = 0.0


@dataclass
class TradeResult:
    strategy: str
    symbol: str
    direction: str
    entry_ts: object
    entry: float
    exit_ts: object
    exit_price: float
    stop_loss: float
    take_profit: float
    r_multiple: float
    mae_r: float  # <= 0: worst excursion in R
    mfe_r: float  # >= 0: best excursion in R
    session: str
    setup_id: str


def _session_for(ts) -> str:
    if _config is not None and hasattr(_config, "session_for"):
        try:
            value = _config.session_for(ts)
            if value:
                return str(value)
        except Exception:
            pass
    hour = ts.astimezone(timezone.utc).hour if ts.tzinfo else ts.hour
    if hour < 8:
        return "Asian"
    if hour < 13:
        return "London"
    if hour < 21:
        return "New York"
    return "Off-hours"


def run_backtest(strategy_factory, candles, costs: Costs = Costs(),
                 exit_at: str = "tp2") -> dict:
    """Feed candles one by one to a fresh strategy instance.

    One open trade per strategy instance at a time; level-3 signals
    arriving while a trade is open (or with no next candle to fill on)
    are counted in ``metrics['skipped_signals']``.
    """
    strategy = strategy_factory()
    candles = list(candles)
    signals: list = []
    trades: list = []
    skipped = 0
    open_trade = None  # dict describing the live simulated position

    def close_trade(exit_ts, exit_price_raw):
        nonlocal open_trade
        t = open_trade
        adverse = costs.slippage + costs.spread / 2.0
        exit_price = (exit_price_raw - adverse if t["direction"] == "BUY"
                      else exit_price_raw + adverse)
        sign = 1.0 if t["direction"] == "BUY" else -1.0
        r = sign * (exit_price - t["entry"]) / t["risk"]
        # Commission (per trade, one unit) converted to R via risk distance.
        r -= costs.commission_per_trade / t["risk"]
        # Funding: rate per day * holding days, subtracted in R.
        holding_days = max(
            0.0, (exit_ts - t["entry_ts"]).total_seconds() / 86400.0)
        r -= costs.funding_rate_per_day * holding_days
        trades.append(TradeResult(
            strategy=t["strategy"], symbol=t["symbol"],
            direction=t["direction"], entry_ts=t["entry_ts"],
            entry=t["entry"], exit_ts=exit_ts, exit_price=exit_price,
            stop_loss=t["stop_loss"], take_profit=t["take_profit"],
            r_multiple=r, mae_r=t["mae_r"], mfe_r=t["mfe_r"],
            session=_session_for(t["entry_ts"]), setup_id=t["setup_id"],
        ))
        open_trade = None

    for i, candle in enumerate(candles):
        # 1) Manage the open trade on this candle (entry candle included:
        #    the fill happened at its open, so its range can exit us).
        if open_trade is not None and i >= open_trade["entry_index"]:
            t = open_trade
            sign = 1.0 if t["direction"] == "BUY" else -1.0
            favourable = (candle.high if t["direction"] == "BUY"
                          else candle.low)
            adverse_px = (candle.low if t["direction"] == "BUY"
                          else candle.high)
            t["mfe_r"] = max(t["mfe_r"],
                             sign * (favourable - t["entry"]) / t["risk"])
            t["mae_r"] = min(t["mae_r"],
                             sign * (adverse_px - t["entry"]) / t["risk"])
            if t["direction"] == "BUY":
                sl_hit = candle.low <= t["stop_loss"]
                tp_hit = candle.high >= t["take_profit"]
            else:
                sl_hit = candle.high >= t["stop_loss"]
                tp_hit = candle.low <= t["take_profit"]
            if sl_hit:  # SL first when both are in the same candle
                close_trade(candle.ts, t["stop_loss"])
            elif tp_hit:
                close_trade(candle.ts, t["take_profit"])

        # 2) Feed the candle to the strategy.
        for signal in strategy.on_candle(candle) or []:
            signals.append(signal)
            if signal.level != 3:
                continue
            if open_trade is not None or i + 1 >= len(candles):
                skipped += 1
                continue
            if signal.stop_loss is None:
                skipped += 1
                continue
            tp = getattr(signal, exit_at, None)
            if tp is None:
                tp = signal.tp2
            nxt = candles[i + 1]
            adverse = costs.slippage + costs.spread / 2.0
            entry = (nxt.open + adverse if signal.direction == "BUY"
                     else nxt.open - adverse)
            risk = abs(entry - signal.stop_loss)
            if risk <= 0:
                skipped += 1
                continue
            if tp is None:
                sign = 1.0 if signal.direction == "BUY" else -1.0
                tp = entry + sign * 2 * risk
            open_trade = {
                "strategy": signal.strategy,
                "symbol": signal.instrument,
                "direction": signal.direction,
                "entry_ts": nxt.ts, "entry_index": i + 1,
                "entry": entry, "stop_loss": signal.stop_loss,
                "take_profit": tp, "risk": risk,
                "mae_r": 0.0, "mfe_r": 0.0, "setup_id": signal.setup_id,
            }

    if open_trade is not None and candles:
        close_trade(candles[-1].ts, candles[-1].close)

    metrics = compute_metrics(trades)
    metrics["skipped_signals"] = skipped
    metrics["signals"] = len(signals)
    return {"trades": trades, "metrics": metrics, "signals": signals}


def compute_metrics(trades) -> dict:
    trades = list(trades)
    total = len(trades)
    wins = [t for t in trades if t.r_multiple > 0]
    losses = [t for t in trades if t.r_multiple < 0]
    net_r = sum(t.r_multiple for t in trades)

    avg_win = sum(t.r_multiple for t in wins) / len(wins) if wins else None
    avg_loss = (sum(t.r_multiple for t in losses) / len(losses)
                if losses else None)
    avg_rr = (avg_win / abs(avg_loss)
              if avg_win is not None and avg_loss not in (None, 0) else None)
    gross_profit = sum(t.r_multiple for t in wins)
    gross_loss = abs(sum(t.r_multiple for t in losses))
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else None

    equity = peak = max_dd = 0.0
    for t in trades:
        equity += t.r_multiple
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)

    max_cons_wins = max_cons_losses = run_wins = run_losses = 0
    for t in trades:
        if t.r_multiple > 0:
            run_wins += 1
            run_losses = 0
        elif t.r_multiple < 0:
            run_losses += 1
            run_wins = 0
        else:
            run_wins = run_losses = 0
        max_cons_wins = max(max_cons_wins, run_wins)
        max_cons_losses = max(max_cons_losses, run_losses)

    by_session: dict = {}
    for t in trades:
        bucket = by_session.setdefault(
            t.session, {"total": 0, "wins": 0, "losses": 0,
                        "win_rate": 0.0, "net_r": 0.0})
        bucket["total"] += 1
        bucket["wins"] += 1 if t.r_multiple > 0 else 0
        bucket["losses"] += 1 if t.r_multiple < 0 else 0
        bucket["net_r"] += t.r_multiple
    for bucket in by_session.values():
        bucket["win_rate"] = (bucket["wins"] / bucket["total"]
                              if bucket["total"] else 0.0)

    return {
        "total": total,
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": len(wins) / total if total else 0.0,
        "avg_rr": avg_rr,
        "profit_factor": profit_factor,
        "net_r": net_r,
        "max_drawdown_r": max_dd,
        "expectancy_r": net_r / total if total else 0.0,
        "max_consecutive_wins": max_cons_wins,
        "max_consecutive_losses": max_cons_losses,
        "avg_mae_r": (sum(t.mae_r for t in trades) / total
                      if total else 0.0),
        "avg_mfe_r": (sum(t.mfe_r for t in trades) / total
                      if total else 0.0),
        "by_session": by_session,
    }


def split_in_out_sample(candles, ratio: float = 0.7):
    candles = list(candles)
    cut = int(len(candles) * ratio)
    return candles[:cut], candles[cut:]


def walk_forward(candles, folds: int = 4):
    """Expanding-window (train, test) folds: the series is split into
    folds+1 segments; fold k trains on segments [0..k] and tests on
    segment k+1."""
    candles = list(candles)
    if folds < 1 or len(candles) < folds + 1:
        return []
    segment = len(candles) // (folds + 1)
    result = []
    for k in range(folds):
        train_end = segment * (k + 1)
        test_end = len(candles) if k == folds - 1 else segment * (k + 2)
        result.append((candles[:train_end], candles[train_end:test_end]))
    return result


def probability_label(metrics: dict,
                      min_sample: int = MIN_SAMPLE_FOR_PROBABILITY) -> str:
    n = int(metrics.get("total", 0)) if metrics else 0
    if n < min_sample:
        return (f"INSUFFICIENT HISTORICAL DATA "
                f"(samples={n}, need>={min_sample})")
    wr = float(metrics.get("win_rate", 0.0))
    return (f"Historical win rate {wr:.1%} (n={n}) — past performance, "
            "not a guarantee")
