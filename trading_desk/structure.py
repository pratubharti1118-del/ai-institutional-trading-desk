"""Market-structure primitives: swings, ATR, FVGs, sweeps, breaks.

No look-ahead rule (project-wide): a pivot at index ``i`` with pivot
length ``L`` is only CONFIRMED at index ``i + L``, when the ``L``
candles to its right exist. ``find_swings`` records that confirmation
index on each Swing, and ``structure_break`` only considers swings
already confirmed by the break candle. Backtests must respect the
same rule or their results are fiction.

Terminology is kept evidence-based: a "sweep" is the observed price
event (wick beyond a level, close back inside); it does not by itself
prove any institution's intention.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone

from .config import SESSIONS_UTC
from .models import Candle


@dataclass
class Swing:
    """A confirmed pivot high/low.

    ``label`` compares against the previous swing of the same kind:
    HH/LH for highs, HL/LL for lows, None for the first of its kind or
    an exactly equal repeat. ``confirmed_index`` is the first candle
    index at which this pivot was knowable (index + pivot_length).
    """

    index: int
    ts: datetime
    price: float
    kind: str  # 'HIGH' or 'LOW'
    label: str | None = None  # 'HH' | 'HL' | 'LH' | 'LL' | None
    confirmed_index: int | None = None


@dataclass
class FVG:
    """A fair value gap (3-candle imbalance).

    ``index``/``ts`` point at the third candle (the one that completes
    the pattern, so the FVG is knowable at that candle's close).
    Bullish: low[i] > high[i-2], zone = [high[i-2], low[i]].
    Bearish: high[i] < low[i-2], zone = [high[i], low[i-2]].
    ``top`` is always the upper edge, ``bottom`` the lower edge.
    """

    index: int
    ts: datetime
    direction: str  # 'BULLISH' or 'BEARISH'
    top: float
    bottom: float

    @property
    def midpoint(self) -> float:
        return (self.top + self.bottom) / 2.0


def find_swings(candles: list[Candle], pivot_length: int = 2) -> list[Swing]:
    """Find pivot highs/lows with ``pivot_length`` candles each side.

    A pivot high must be strictly higher than the ``pivot_length``
    highs on both sides (mirror for lows); exact ties do not form a
    pivot. Swings are returned in index order with HH/HL/LH/LL labels
    versus the previous swing of the same kind. A swing at index ``i``
    is only confirmed at ``i + pivot_length`` — see module docstring.
    """
    if pivot_length < 1:
        raise ValueError("pivot_length must be >= 1")
    swings: list[Swing] = []
    n = len(candles)
    for i in range(pivot_length, n - pivot_length):
        window = range(i - pivot_length, i + pivot_length + 1)
        high = candles[i].high
        low = candles[i].low
        if all(high > candles[j].high for j in window if j != i):
            swings.append(
                Swing(
                    index=i,
                    ts=candles[i].ts,
                    price=high,
                    kind="HIGH",
                    confirmed_index=i + pivot_length,
                )
            )
        if all(low < candles[j].low for j in window if j != i):
            swings.append(
                Swing(
                    index=i,
                    ts=candles[i].ts,
                    price=low,
                    kind="LOW",
                    confirmed_index=i + pivot_length,
                )
            )

    previous: dict[str, Swing] = {}
    for swing in swings:
        prev = previous.get(swing.kind)
        if prev is not None:
            if swing.kind == "HIGH":
                if swing.price > prev.price:
                    swing.label = "HH"
                elif swing.price < prev.price:
                    swing.label = "LH"
            else:
                if swing.price > prev.price:
                    swing.label = "HL"
                elif swing.price < prev.price:
                    swing.label = "LL"
        previous[swing.kind] = swing
    return swings


def atr(candles: list[Candle], period: int = 14) -> float | None:
    """Average true range over the last ``period`` candles.

    Simple mean of true ranges (not Wilder smoothing), so the value
    is exactly reproducible by hand. Returns None with fewer than
    ``period`` candles.
    """
    if period < 1:
        raise ValueError("period must be >= 1")
    if len(candles) < period:
        return None
    true_ranges: list[float] = []
    start = len(candles) - period
    for i in range(start, len(candles)):
        candle = candles[i]
        if i == 0:
            true_ranges.append(candle.range)
        else:
            prev_close = candles[i - 1].close
            true_ranges.append(
                max(
                    candle.high - candle.low,
                    abs(candle.high - prev_close),
                    abs(candle.low - prev_close),
                )
            )
    return sum(true_ranges) / period


def find_fvgs(candles: list[Candle]) -> list[FVG]:
    """Find all fair value gaps (see FVG docstring for the rules)."""
    fvgs: list[FVG] = []
    for i in range(2, len(candles)):
        first, third = candles[i - 2], candles[i]
        if third.low > first.high:
            fvgs.append(
                FVG(
                    index=i,
                    ts=third.ts,
                    direction="BULLISH",
                    top=third.low,
                    bottom=first.high,
                )
            )
        elif third.high < first.low:
            fvgs.append(
                FVG(
                    index=i,
                    ts=third.ts,
                    direction="BEARISH",
                    top=first.low,
                    bottom=third.high,
                )
            )
    return fvgs


def is_displacement(
    candles: list[Candle],
    index: int,
    mult: float = 1.5,
    lookback: int = 10,
) -> bool:
    """True if candle ``index`` is a displacement (impulse) candle.

    Rule: body >= ``mult`` x mean body of the prior ``lookback``
    candles, AND the close sits in the directional half of the range
    (upper half for a bullish candle, lower half for bearish).
    Requires the full lookback to exist; otherwise False (no guessing
    on partial history).
    """
    if index < lookback or index >= len(candles) or lookback < 1:
        return False
    candle = candles[index]
    if candle.body == 0 or candle.range == 0:
        return False
    prior_bodies = [c.body for c in candles[index - lookback : index]]
    mean_body = sum(prior_bodies) / lookback
    if mean_body > 0 and candle.body < mult * mean_body:
        return False
    midpoint = (candle.high + candle.low) / 2.0
    if candle.is_bullish:
        return candle.close >= midpoint
    return candle.close <= midpoint


def equal_levels(
    swings: list[Swing],
    tolerance: float,
) -> list[list[Swing]]:
    """Cluster equal highs / equal lows within ``tolerance`` (price units).

    Highs and lows are clustered separately. Clustering is anchored:
    a swing joins a cluster only if it is within ``tolerance`` of the
    cluster's first (lowest-priced) member, so clusters cannot chain
    across a wide price range. Only clusters of 2+ swings are
    returned, each sorted by index.
    """
    if tolerance < 0:
        raise ValueError("tolerance must be >= 0")
    clusters: list[list[Swing]] = []
    for kind in ("HIGH", "LOW"):
        same_kind = sorted(
            (s for s in swings if s.kind == kind), key=lambda s: s.price
        )
        current: list[Swing] = []
        for swing in same_kind:
            if current and swing.price - current[0].price <= tolerance:
                current.append(swing)
            else:
                if len(current) >= 2:
                    clusters.append(sorted(current, key=lambda s: s.index))
                current = [swing]
        if len(current) >= 2:
            clusters.append(sorted(current, key=lambda s: s.index))
    clusters.sort(key=lambda cluster: cluster[0].index)
    return clusters


def _as_date(day: date | datetime) -> date:
    if isinstance(day, datetime):
        if day.tzinfo is None:
            day = day.replace(tzinfo=timezone.utc)
        return day.astimezone(timezone.utc).date()
    return day


def previous_day_high_low(
    candles: list[Candle],
    day: date | datetime,
) -> tuple[float, float] | None:
    """(high, low) of the UTC calendar day before ``day``, or None."""
    target = _as_date(day).toordinal() - 1
    relevant = [
        c for c in candles if c.ts.astimezone(timezone.utc).date().toordinal() == target
    ]
    if not relevant:
        return None
    return (max(c.high for c in relevant), min(c.low for c in relevant))


def session_high_low(
    candles: list[Candle],
    session_name: str,
    day: date | datetime,
) -> tuple[float, float] | None:
    """(high, low) of one named session on one UTC day, or None.

    Uses ``config.SESSIONS_UTC``; each session is measured separately,
    never merged with neighbouring sessions.
    """
    if session_name not in SESSIONS_UTC:
        raise ValueError(
            f"unknown session {session_name!r}; known: {sorted(SESSIONS_UTC)}"
        )
    start_hour, end_hour = SESSIONS_UTC[session_name]
    target = _as_date(day)
    relevant = [
        c
        for c in candles
        if c.ts.astimezone(timezone.utc).date() == target
        and start_hour <= c.ts.astimezone(timezone.utc).hour < end_hour
    ]
    if not relevant:
        return None
    return (max(c.high for c in relevant), min(c.low for c in relevant))


def detect_sweep(
    candles: list[Candle],
    index: int,
    level: float,
    direction: str,
) -> bool:
    """True if candle ``index`` swept ``level`` and closed back inside.

    Bullish sweep of a sell-side level ('BUY'/'BULLISH'/'LONG'):
    low < level and close > level. Bearish mirror
    ('SELL'/'BEARISH'/'SHORT'): high > level and close < level.
    This is the observed price event only — it does not by itself
    prove intent or guarantee a reversal.
    """
    if index < 0 or index >= len(candles):
        return False
    candle = candles[index]
    side = direction.strip().upper()
    if side in ("BUY", "BULLISH", "LONG"):
        return candle.low < level and candle.close > level
    if side in ("SELL", "BEARISH", "SHORT"):
        return candle.high > level and candle.close < level
    raise ValueError(f"unknown direction: {direction!r}")


def _prior_trend(swings: list[Swing]) -> str | None:
    """'UP' / 'DOWN' / None from confirmed swing sequence (simple rule).

    Uptrend: last high above previous high AND last low above
    previous low. Downtrend: both lower. If the two disagree (or
    history is short), fall back to the most recent swing label
    (HH/HL -> UP, LH/LL -> DOWN); otherwise None.
    """
    highs = [s for s in swings if s.kind == "HIGH"]
    lows = [s for s in swings if s.kind == "LOW"]
    if len(highs) >= 2 and len(lows) >= 2:
        highs_up = highs[-1].price > highs[-2].price
        lows_up = lows[-1].price > lows[-2].price
        if highs_up and lows_up:
            return "UP"
        if not highs_up and not lows_up:
            return "DOWN"
    for swing in reversed(swings):
        if swing.label in ("HH", "HL"):
            return "UP"
        if swing.label in ("LH", "LL"):
            return "DOWN"
    return None


def structure_break(
    candles: list[Candle],
    swings: list[Swing],
    index: int,
    after_sweep: bool = False,
) -> dict | None:
    """Classify a structure break by candle ``index``'s close, or None.

    A break is a crossing event: the previous close was on the inside
    of the most recent confirmed swing level and this close is beyond
    it (so the same break is not re-reported on later candles).
    Only swings confirmed by ``index`` are considered
    (``confirmed_index <= index`` when known, and pivot before the
    break candle) — no look-ahead.

    Classification (documented, deliberately simple):
    * break in the direction of the prior trend (or no clear trend)
      -> 'BOS' (break of structure, continuation);
    * first break against the prior trend -> 'CHoCH'
      (change of character);
    * break against the prior trend when ``after_sweep=True`` (the
      caller has established a liquidity-sweep context) -> 'MSS'
      (market structure shift).

    Returns {'type', 'direction' ('BUY'/'SELL'), 'level',
    'swing_index', 'index', 'close', 'prior_trend'} or None.
    """
    if index <= 0 or index >= len(candles):
        return None
    confirmed = [
        s
        for s in swings
        if s.index < index
        and (s.confirmed_index is None or s.confirmed_index <= index)
    ]
    if not confirmed:
        return None
    confirmed.sort(key=lambda s: s.index)

    close = candles[index].close
    prev_close = candles[index - 1].close

    last_high = next(
        (s for s in reversed(confirmed) if s.kind == "HIGH"), None
    )
    last_low = next(
        (s for s in reversed(confirmed) if s.kind == "LOW"), None
    )

    candidates: list[tuple[str, Swing]] = []
    if (
        last_high is not None
        and prev_close <= last_high.price
        and close > last_high.price
    ):
        candidates.append(("BUY", last_high))
    if (
        last_low is not None
        and prev_close >= last_low.price
        and close < last_low.price
    ):
        candidates.append(("SELL", last_low))
    if not candidates:
        return None
    # If both somehow trigger (very narrow range), the most recently
    # formed swing is the operative level.
    direction, broken = max(candidates, key=lambda item: item[1].index)

    trend = _prior_trend(confirmed)
    with_trend = (
        trend is None
        or (trend == "UP" and direction == "BUY")
        or (trend == "DOWN" and direction == "SELL")
    )
    if with_trend:
        break_type = "BOS"
    elif after_sweep:
        break_type = "MSS"
    else:
        break_type = "CHoCH"

    return {
        "type": break_type,
        "direction": direction,
        "level": broken.price,
        "swing_index": broken.index,
        "index": index,
        "close": close,
        "prior_trend": trend,
    }
