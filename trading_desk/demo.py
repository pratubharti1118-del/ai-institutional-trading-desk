"""Synthetic demo.

The candle series below is hand-constructed SYNTHETIC data engineered
to walk the strategies through L1 -> L2 -> L3 (range with equal lows,
liquidity sweep, displacement with an FVG, retest, trigger).  It is
not real market data and its backtest numbers are not performance.
"""

from __future__ import annotations

import random
from collections import Counter
from datetime import datetime, timedelta, timezone

from .backtest import probability_label, run_backtest
from .controller import MasterController
from .risk import RiskManager
from .strategies import ALL_STRATEGIES, Candle
from .telegram import TelegramSender

SYNTHETIC_LABEL = "SYNTHETIC DEMO DATA — not real market data, not performance"

# (open, high, low, close, buy_volume, sell_volume)
_RANGE_CYCLE = [
    (101.5, 103.0, 100.0, 102.5, 60.0, 40.0),
    (102.5, 104.0, 101.5, 103.5, 60.0, 40.0),
    (103.5, 104.5, 102.5, 102.8, 45.0, 55.0),
    (102.8, 103.5, 101.0, 101.8, 40.0, 60.0),
]
_PATTERN = [
    # Sweep of the equal lows at 100: wick to 98.5, close back above.
    # Heavy sell volume closing in the upper range = absorption too.
    (101.5, 102.0, 98.5, 100.8, 25.0, 75.0),
    # Hold candle.
    (100.8, 102.0, 100.3, 101.8, 55.0, 45.0),
    # Displacement through the swing high (MSS) leaving a bullish FVG
    # (102.0-102.8) behind.
    (103.0, 106.0, 102.8, 105.8, 85.0, 15.0),
    # Retest into the FVG, bullish close above its midpoint.
    (103.8, 105.0, 102.6, 104.6, 55.0, 45.0),
    # Continuation trigger beyond the retest high.
    (104.6, 107.0, 104.4, 106.8, 70.0, 30.0),
]


def synthetic_candles(symbol: str = "BTCUSDT", n: int = 48):
    """Deterministic SYNTHETIC candle series (seeded extension)."""
    rows = _RANGE_CYCLE * 6 + _PATTERN
    rng = random.Random(42)
    price = rows[-1][3]
    while len(rows) < n:
        open_ = price
        close = price + 0.8 + rng.uniform(-0.2, 0.3)
        high = max(open_, close) + 0.4
        low = min(open_, close) - 0.3
        rows.append((open_, high, low, close, 60.0, 40.0))
        price = close
    start = datetime(2025, 1, 6, 13, 0, tzinfo=timezone.utc)
    candles = []
    for i, (o, h, l, c, buy, sell) in enumerate(rows[:n]):
        candles.append(Candle(
            symbol=symbol,
            ts=start + timedelta(minutes=5 * i),
            open=o, high=h, low=l, close=c,
            volume=buy + sell, tick_volume=buy + sell,
            buy_volume=buy, sell_volume=sell,
            timeframe_minutes=5,
        ))
    return candles


def run_demo() -> dict:
    print("=" * 70)
    print(SYNTHETIC_LABEL)
    print("=" * 70)
    candles = synthetic_candles()
    strategies = [cls("BTCUSDT") for cls in ALL_STRATEGIES]
    controller = MasterController(
        risk_manager=RiskManager(),
        sender=TelegramSender(dry_run=True),
    )
    for cls in ALL_STRATEGIES:
        controller.set_performance(
            cls.name, "SYNTHETIC DEMO — INSUFFICIENT HISTORICAL DATA")
    controller.set_feed_health(
        {"source": "SYNTHETIC DEMO", "status": "synthetic",
         "candles": len(candles)})

    signals = []
    for candle in candles:
        for strategy in strategies:
            for signal in strategy.on_candle(candle):
                signals.append(signal)
                controller.receive(signal)

    counts = Counter((s.strategy, s.level) for s in signals)
    l3_count = sum(1 for s in signals if s.level == 3)
    print(f"\n{SYNTHETIC_LABEL}")
    print(f"Signals: {len(signals)} total, {l3_count} at level 3, "
          f"{controller.sent_count} alerts sent (dry-run), "
          f"{len(controller.blocked)} blocked by risk")
    for cls in ALL_STRATEGIES:
        per_level = {lvl: counts.get((cls.name, lvl), 0)
                     for lvl in (1, 2, 3)}
        print(f"  {cls.name}: L1={per_level[1]} L2={per_level[2]} "
              f"L3={per_level[3]}")
    if l3_count < 1:
        raise RuntimeError(
            "synthetic demo produced no level-3 signal; the engineered "
            "pattern no longer triggers a strategy")

    backtests = {}
    labels = {}
    print("\nBacktest on the same SYNTHETIC series "
          "(illustration of mechanics only):")
    for cls in ALL_STRATEGIES:
        result = run_backtest(lambda cls=cls: cls("BTCUSDT"), candles)
        metrics = result["metrics"]
        label = probability_label(metrics)
        backtests[cls.name] = metrics
        labels[cls.name] = label
        print(f"  {cls.name}: trades={metrics['total']} "
              f"net_r={metrics['net_r']:.2f} "
              f"win_rate={metrics['win_rate']:.1%} | {label}")
    print(f"\n{SYNTHETIC_LABEL}")
    return {
        "synthetic": True,
        "label": SYNTHETIC_LABEL,
        "candles": len(candles),
        "signals": signals,
        "signal_count": len(signals),
        "l3_count": l3_count,
        "sent_count": controller.sent_count,
        "blocked_count": len(controller.blocked),
        "backtests": backtests,
        "probability_labels": labels,
        "controller": controller,
    }
