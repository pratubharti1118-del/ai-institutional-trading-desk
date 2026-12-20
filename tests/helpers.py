"""Shared SYNTHETIC test helpers.

All candles/signals built here are SYNTHETIC, hand-designed fixtures with
generous margins versus the contract thresholds (e.g. displacement bodies
3-4x the prior mean).  They are NOT market data and prove nothing about
real-world performance.  Base price 100, 5-minute candles starting
2026-01-05 00:00 UTC, fully deterministic, no network.
"""
from datetime import datetime, timedelta, timezone

from trading_desk.models import Candle, Signal

BASE = datetime(2026, 1, 5, 0, 0, tzinfo=timezone.utc)
SYMBOL = "BTCUSDT"


def mk(i, o, h, l, c, volume=100.0, buy_volume=None, sell_volume=None,
       symbol=SYMBOL, timeframe_minutes=5, tick_volume=None, base=BASE):
    """SYNTHETIC candle #i (5m bars from BASE unless base/timeframe given)."""
    return Candle(
        symbol=symbol,
        ts=base + timedelta(minutes=timeframe_minutes * i),
        open=float(o), high=float(h), low=float(l), close=float(c),
        volume=float(volume), tick_volume=tick_volume,
        buy_volume=buy_volume, sell_volume=sell_volume,
        timeframe_minutes=timeframe_minutes,
    )


def build(rows, **kw):
    """Build SYNTHETIC candles from (o,h,l,c) or (o,h,l,c,buy,sell) rows."""
    candles = []
    for i, row in enumerate(rows):
        o, h, l, c = row[:4]
        extra = {}
        if len(row) >= 6:
            extra["buy_volume"], extra["sell_volume"] = row[4], row[5]
            extra["volume"] = float(row[4]) + float(row[5])
        candles.append(mk(i, o, h, l, c, **{**kw, **extra}))
    return candles


def make_signal(level=3, direction="BUY", instrument=SYMBOL,
                strategy="Liquidity Sweep MSS", setup_id="setup-1",
                entry=100.0, stop_loss=99.0, tp1=101.0, tp2=102.0,
                tp3=103.0, ts=None, **overrides):
    """SYNTHETIC Signal with every contract field populated."""
    fields = dict(
        instrument=instrument, strategy=strategy, level=level,
        direction=direction, ts=ts or BASE, setup_id=setup_id,
        entry=entry, stop_loss=stop_loss, tp1=tp1, tp2=tp2, tp3=tp3,
        invalidation=98.0,  # invalidation price level
        reasons=["SYNTHETIC reason: liquidity swept", "SYNTHETIC reason: MSS"],
        remaining_conditions=["Retest of the FVG must hold"],
        entry_zone=(entry - 0.5, entry + 0.5),
        quality_score=75, data_quality="GOOD",
    )
    fields.update(overrides)
    return Signal(**fields)


def level_of(signal):
    """Normalise a signal level (1 / 'L1' / enum-like) to int."""
    raw = getattr(signal, "level", None)
    if isinstance(raw, int):
        return raw
    text = str(getattr(raw, "value", raw)).strip().upper()
    digits = "".join(ch for ch in text if ch.isdigit())
    return int(digits) if digits else -1


def direction_of(signal):
    return str(getattr(signal, "direction", "")).upper()


def collect(strategy, candles):
    """Feed candles one by one; return [(candle_index, signal), ...].

    Tolerates on_candle returning a list (contract), a single Signal,
    or None, so a return-type slip is reported by the level assertions
    rather than crashing the harness.
    """
    out = []
    for i, candle in enumerate(candles):
        result = strategy.on_candle(candle)
        if result is None:
            continue
        if isinstance(result, (list, tuple)):
            out.extend((i, s) for s in result if s is not None)
        else:
            out.append((i, result))
    return out


def first_level_indices(collected):
    """{level: first candle index at which it was emitted}."""
    first = {}
    for idx, sig in collected:
        first.setdefault(level_of(sig), idx)
    return first


def assert_levels_in_order(case, collected):
    """L1, L2, L3 must all appear, first occurrences strictly ordered."""
    first = first_level_indices(collected)
    case.assertTrue(
        {1, 2, 3}.issubset(first),
        f"expected L1/L2/L3 all emitted, got levels "
        f"{[(i, level_of(s)) for i, s in collected]}",
    )
    case.assertLess(first[1], first[2], "L1 must precede L2")
    case.assertLess(first[2], first[3], "L2 must precede L3")
    return first


def l3_signal(case, collected):
    for _idx, sig in collected:
        if level_of(sig) == 3:
            return sig
    case.fail(f"no L3 signal in {[(i, level_of(s)) for i, s in collected]}")


def assert_buy_ordering(case, sig):
    case.assertIn("BUY", direction_of(sig))
    case.assertLess(sig.stop_loss, sig.entry, "BUY: stop_loss < entry")
    case.assertLess(sig.entry, sig.tp1, "BUY: entry < tp1")
    case.assertLess(sig.tp1, sig.tp2, "BUY: tp1 < tp2")
    case.assertLess(sig.tp2, sig.tp3, "BUY: tp2 < tp3")


def assert_direction_ordering(case, sig):
    if "SELL" in direction_of(sig) or "SHORT" in direction_of(sig):
        case.assertGreater(sig.stop_loss, sig.entry)
        case.assertGreater(sig.entry, sig.tp1)
        case.assertGreater(sig.tp1, sig.tp2)
        case.assertGreater(sig.tp2, sig.tp3)
    else:
        assert_buy_ordering(case, sig)


def rr_to_tp2(sig):
    risk = abs(sig.entry - sig.stop_loss)
    return abs(sig.tp2 - sig.entry) / risk if risk else float("nan")


# ---------------------------------------------------------------------------
# SYNTHETIC strategy sequences.  Small bodies (~0.3-0.6) in the build-up so
# displacement bodies (~2-3) clear the 1.5x-mean-body rule by a wide margin.
# ---------------------------------------------------------------------------

def sweep_mss_sequence():
    """SYNTHETIC S1: equal lows 98.0 -> sweep -> MSS displacement -> FVG retest."""
    rows = [
        (100.0, 100.4, 99.6, 100.1),
        (100.1, 100.5, 99.7, 99.9),
        (99.9, 100.2, 99.0, 99.5),
        (99.5, 99.8, 98.4, 99.0),
        (99.0, 99.3, 98.0, 98.8),    # swing low 98.0
        (98.8, 99.6, 98.5, 99.4),
        (99.4, 100.2, 99.0, 99.9),
        (99.9, 100.6, 99.5, 100.2),  # swing high 100.6
        (100.2, 100.4, 99.6, 99.8),
        (99.8, 100.0, 99.2, 99.5),
        (99.5, 99.8, 98.6, 99.2),
        (99.2, 99.5, 98.0, 98.9),    # equal swing low 98.0
        (98.9, 99.7, 98.6, 99.5),
        (99.5, 100.0, 99.0, 99.7),
        (99.7, 100.1, 99.4, 99.8),
        (99.0, 99.9, 97.2, 99.7),    # SWEEP: wick below 98, close back above
        (99.7, 102.6, 99.6, 102.4),  # MSS displacement, body 2.7, breaks 100.6
        (102.4, 102.7, 101.2, 101.9),  # confirms bullish FVG 99.9..101.2
        (101.9, 102.1, 100.5, 101.3),  # retest into FVG, holds above 99.9
        (101.3, 102.5, 101.1, 102.3),  # trigger: close above retest high
        (102.3, 103.0, 102.0, 102.8),  # continuation
        (102.8, 103.4, 102.4, 103.2),
    ]
    return build(rows)


def breakout_retest_sequence():
    """SYNTHETIC S2: 24-bar range 99.1..100.9 -> breakout -> retest -> trigger."""
    rows = []
    closes = [99.5, 100.0, 100.5, 100.0]
    prev = 100.0
    for i in range(24):
        c = closes[i % 4]
        o = prev
        rows.append((o, max(o, c) + 0.4, min(o, c) - 0.4, c))
        prev = c
    rows += [
        (100.0, 101.8, 99.9, 101.6),   # breakout displacement, body 1.6
        # (3.2x prior mean body; close 0.7 beyond range high 100.9,
        #  not so extended that it reads as chasing)
        (101.4, 101.6, 100.95, 101.2),  # retest: low ~range high 100.9, holds
        (101.2, 102.4, 101.1, 102.2),   # trigger: close beyond retest high
        (102.2, 103.4, 102.0, 103.2),   # continuation
        (103.2, 104.2, 103.0, 104.0),
    ]
    return build(rows)


def absorption_sequence(with_volume=True):
    """SYNTHETIC S3: sell absorption at a lower low -> hold -> break high."""
    rows = []
    for i in range(10):  # gentle decline 101 -> 99.2, small bodies
        c = 101.0 - 0.2 * i
        o = c + 0.15
        rows.append((o, o + 0.2, c - 0.3, c, 40.0, 60.0))
    rows += [
        # Absorption: lower low 97.8, sell share 0.80, close in upper 10%.
        (99.3, 99.8, 97.8, 99.6, 200.0, 800.0),
        (99.6, 100.0, 99.0, 99.8, 70.0, 30.0),    # hold above the low
        (99.8, 101.0, 99.7, 100.8, 70.0, 30.0),   # close above absorption high
        (100.8, 101.6, 100.6, 101.4, 70.0, 30.0),  # continuation
    ]
    candles = build(rows)
    if not with_volume:
        # Same SYNTHETIC prices, but no buy/sell split at all.
        candles = [
            mk(i, c.open, c.high, c.low, c.close, volume=c.volume)
            for i, c in enumerate(candles)
        ]
    return candles


def failed_breakout_sequence():
    """SYNTHETIC S4 (bullish): equal lows 98 -> break below -> reclaim -> trigger."""
    pattern = [
        (99.5, 100.0, 98.8, 99.8),
        (99.8, 100.4, 99.2, 100.1),
        (100.1, 100.4, 99.0, 99.5),
        (99.5, 99.9, 98.0, 99.2),   # swing low 98.0 each cycle
    ]
    rows = pattern * 6              # 24 bars, support 98.0, resistance ~100.4
    rows += [
        (99.2, 99.4, 97.0, 97.3),   # break below 98, close below (L1)
        (97.3, 98.6, 97.1, 98.4),   # close back inside, above 98 (L2)
        (98.4, 100.8, 98.3, 100.6),  # opposite displacement trigger (L3)
        (100.6, 101.4, 100.4, 101.2),  # continuation
        (101.2, 102.0, 101.0, 101.8),
    ]
    return build(rows)


def mirror(candles):
    """Mirror SYNTHETIC candles around 100 (bullish sequence -> bearish)."""
    out = []
    for i, c in enumerate(candles):
        out.append(mk(
            i, 200 - c.open, 200 - c.low, 200 - c.high, 200 - c.close,
            volume=c.volume, buy_volume=c.buy_volume,
            sell_volume=c.sell_volume,
        ))
    return out
