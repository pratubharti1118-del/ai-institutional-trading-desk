"""Order-flow features: delta/CVD, absorption, volume profile.

Honesty rules enforced here:
* Delta exists only where real aggressor data exists (exchange trade
  prints). Missing buy/sell volume yields None, never a fabricated 0
  dressed up as a reading. Broker gold tick counts are not delta.
* Volume profiles are built from ONE session's candles at a time.
  The caller passes a single session; mixing sessions into one
  profile is a caller error this module documents but cannot detect
  from candles alone, so strategies must slice per session first.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from .aggregation import bucket_start
from .models import AggTrade, Candle

_EPS = 1e-12


def delta_series(
    trades: list[AggTrade],
    bucket_minutes: int = 5,
) -> list[dict[str, Any]]:
    """Bucket trades into UTC-aligned delta bars with cumulative CVD.

    Returns one dict per bucket that contains trades (empty buckets
    are omitted, not zero-filled): {'ts', 'buy_volume', 'sell_volume',
    'delta', 'cvd'} where cvd is the running cumulative delta across
    the returned series. Aggressor side follows Binance semantics
    (see AggTrade.aggressor_side).
    """
    if bucket_minutes <= 0:
        raise ValueError("bucket_minutes must be positive")
    buckets: dict[datetime, dict[str, float]] = {}
    for trade in sorted(trades, key=lambda t: t.ts):
        start = bucket_start(trade.ts, bucket_minutes)
        bucket = buckets.setdefault(
            start, {"buy_volume": 0.0, "sell_volume": 0.0}
        )
        if trade.aggressor_side == "BUY":
            bucket["buy_volume"] += trade.qty
        else:
            bucket["sell_volume"] += trade.qty

    series: list[dict[str, Any]] = []
    cvd = 0.0
    for start in sorted(buckets):
        buy = buckets[start]["buy_volume"]
        sell = buckets[start]["sell_volume"]
        delta = buy - sell
        cvd += delta
        series.append(
            {
                "ts": start,
                "buy_volume": buy,
                "sell_volume": sell,
                "delta": delta,
                "cvd": cvd,
            }
        )
    return series


def candle_delta_from_trades(
    candle: Candle,
    trades: list[AggTrade],
) -> tuple[float, float]:
    """(buy_volume, sell_volume) of trades inside the candle window.

    Window is [candle.ts, candle.ts + timeframe). Only trades for the
    candle's symbol count. Returns (0.0, 0.0) when no supplied trade
    falls in the window — coverage of the trade list is the caller's
    responsibility.
    """
    window_end = candle.ts + timedelta(minutes=candle.timeframe_minutes)
    buy = 0.0
    sell = 0.0
    for trade in trades:
        if trade.symbol != candle.symbol:
            continue
        if candle.ts <= trade.ts < window_end:
            if trade.aggressor_side == "BUY":
                buy += trade.qty
            else:
                sell += trade.qty
    return (buy, sell)


def absorption_score(candle: Candle, atr_value: float | None) -> float | None:
    """Score 0..1 for absorption: heavy one-sided delta, little progress.

        score = (|delta| / max(volume, eps)) * (1 - min(range/atr, 1))

    High when aggressor flow is strongly one-sided yet the candle's
    range is small relative to ATR (flow being absorbed without price
    progress). Returns None — honest degrade — when buy/sell volume
    is missing (e.g. broker gold) or ATR is missing/non-positive.
    ``volume`` falls back to buy+sell when the candle's traded volume
    is 0 but aggressor volumes exist.
    """
    if candle.buy_volume is None or candle.sell_volume is None:
        return None
    if atr_value is None or atr_value <= 0:
        return None
    delta = candle.buy_volume - candle.sell_volume
    volume = candle.volume
    if volume <= 0:
        volume = candle.buy_volume + candle.sell_volume
    flow_ratio = abs(delta) / max(volume, _EPS)
    progress = min(candle.range / atr_value, 1.0)
    score = flow_ratio * (1.0 - progress)
    return max(0.0, min(1.0, score))


@dataclass
class VolumeProfile:
    """Session volume profile summary.

    ``poc`` is the price (bin centre) with the most volume;
    ``vah``/``val`` are the upper/lower edges of the value area;
    ``bins`` maps bin-centre price -> volume in that bin.
    """

    poc: float
    vah: float
    val: float
    bins: dict[float, float] = field(default_factory=dict)


def session_volume_profile(
    candles: list[Candle],
    bins: int = 24,
    value_area_pct: float = 0.70,
) -> VolumeProfile | None:
    """Build a volume profile from ONE session's candles.

    The caller must pass a single session's candles only — profiles
    are kept separate per session in this project and must never mix
    Asia/London/NewYork volume into one distribution.

    Each candle's weight is placed in the price bin containing its
    typical price. Weight is traded ``volume``; when that is 0 (broker
    gold), ``tick_volume`` is used as the weight instead — that makes
    the gold profile tick-count-weighted, which must be labelled as
    such and never presented as exchange volume. Returns None when
    there are no candles or total weight is 0.

    Value area: expand outward from the POC bin, always adding the
    heavier neighbouring bin, until at least ``value_area_pct`` of
    total volume is included.
    """
    if bins < 1:
        raise ValueError("bins must be >= 1")
    if not (0 < value_area_pct <= 1):
        raise ValueError("value_area_pct must be in (0, 1]")
    if not candles:
        return None

    def weight(candle: Candle) -> float:
        if candle.volume > 0:
            return candle.volume
        return candle.tick_volume or 0.0

    total = sum(weight(c) for c in candles)
    if total <= 0:
        return None

    low = min(c.low for c in candles)
    high = max(c.high for c in candles)
    if high == low:
        return VolumeProfile(poc=low, vah=high, val=low, bins={low: total})

    bin_width = (high - low) / bins
    volumes = [0.0] * bins
    for candle in candles:
        w = weight(candle)
        if w <= 0:
            continue
        idx = int((candle.typical_price - low) / bin_width)
        idx = max(0, min(bins - 1, idx))
        volumes[idx] += w

    poc_idx = max(range(bins), key=lambda i: volumes[i])
    target = value_area_pct * total
    included_low = included_high = poc_idx
    included_volume = volumes[poc_idx]
    while included_volume < target and (
        included_low > 0 or included_high < bins - 1
    ):
        below = volumes[included_low - 1] if included_low > 0 else -1.0
        above = (
            volumes[included_high + 1] if included_high < bins - 1 else -1.0
        )
        if above >= below:
            included_high += 1
            included_volume += volumes[included_high]
        else:
            included_low -= 1
            included_volume += volumes[included_low]

    bin_map = {
        low + (i + 0.5) * bin_width: volumes[i]
        for i in range(bins)
        if volumes[i] > 0
    }
    return VolumeProfile(
        poc=low + (poc_idx + 0.5) * bin_width,
        vah=low + (included_high + 1) * bin_width,
        val=low + included_low * bin_width,
        bins=bin_map,
    )


