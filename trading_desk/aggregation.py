"""UTC-aligned candle aggregation (e.g. 1m -> 5m/15m/1H).

Buckets are aligned to UTC clock boundaries: a 15m bucket always starts
at :00/:15/:30/:45 UTC, a 60m bucket at the top of the hour, etc.
Alignment uses epoch-minute flooring, which also handles bucket sizes
that do not divide an hour (e.g. 45m) consistently.

No look-ahead: a bucket is only reported once it is known to be
finished — either it contains the expected number of source candles,
or a candle from a later bucket has arrived (proving the earlier
bucket closed, possibly with gaps in the source feed).
"""

from __future__ import annotations

from datetime import datetime, timezone

from .models import Candle


def _bucket_start(ts: datetime, minutes: int) -> datetime:
    """Floor ``ts`` to its UTC-aligned ``minutes`` bucket start."""
    epoch_minutes = int(ts.timestamp()) // 60
    bucket_epoch_minutes = (epoch_minutes // minutes) * minutes
    return datetime.fromtimestamp(bucket_epoch_minutes * 60, tz=timezone.utc)


def _sum_optional(values: list[float | None]) -> float | None:
    """Sum ignoring Nones; None only when every value is None."""
    present = [v for v in values if v is not None]
    if not present:
        return None
    return sum(present)


def _combine(bucket: list[Candle], minutes: int) -> Candle:
    """Combine one bucket of source candles (sorted) into one candle."""
    first, last = bucket[0], bucket[-1]
    return Candle(
        symbol=first.symbol,
        ts=_bucket_start(first.ts, minutes),
        open=first.open,
        high=max(c.high for c in bucket),
        low=min(c.low for c in bucket),
        close=last.close,
        volume=sum(c.volume for c in bucket),
        tick_volume=_sum_optional([c.tick_volume for c in bucket]),
        buy_volume=_sum_optional([c.buy_volume for c in bucket]),
        sell_volume=_sum_optional([c.sell_volume for c in bucket]),
        timeframe_minutes=minutes,
    )


def aggregate_candles(
    candles: list[Candle],
    minutes: int,
    complete_only: bool = True,
) -> list[Candle]:
    """Aggregate smaller candles into ``minutes`` UTC-aligned buckets.

    With ``complete_only=True`` (default) a bucket is returned only if
    it contains the expected number of source candles
    (``minutes / source_timeframe``) OR a later bucket exists in the
    input (which proves the bucket has closed, gaps and all). The
    still-forming final bucket is therefore withheld — no look-ahead,
    no repainting. With ``complete_only=False`` every bucket present
    in the input is returned, including a partial final one.

    Input may be unsorted; it is sorted by ``ts``. All candles must
    share one symbol. Source timeframe is taken from the candles'
    ``timeframe_minutes`` (expected count is only enforced when it
    divides ``minutes`` evenly; otherwise the later-bucket rule alone
    decides completeness).
    """
    if minutes <= 0:
        raise ValueError("minutes must be positive")
    if not candles:
        return []
    symbols = {c.symbol for c in candles}
    if len(symbols) != 1:
        raise ValueError(f"mixed symbols in aggregation input: {sorted(symbols)}")

    ordered = sorted(candles, key=lambda c: c.ts)
    buckets: dict[datetime, list[Candle]] = {}
    for candle in ordered:
        buckets.setdefault(_bucket_start(candle.ts, minutes), []).append(candle)

    starts = sorted(buckets)
    source_tf = ordered[0].timeframe_minutes
    expected: int | None = None
    if source_tf > 0 and minutes % source_tf == 0:
        expected = minutes // source_tf

    result: list[Candle] = []
    for i, start in enumerate(starts):
        bucket = buckets[start]
        if complete_only:
            has_later_bucket = i < len(starts) - 1
            is_full = expected is not None and len(bucket) >= expected
            if not (is_full or has_later_bucket):
                continue
        result.append(_combine(bucket, minutes))
    return result


class CandleAggregator:
    """Streaming aggregator: feed source candles, get finished HTF ones.

    ``add()`` returns a completed higher-timeframe candle only when a
    candle from a LATER bucket arrives, so a signal built on the
    emitted candle can never peek at a still-forming bar. ``flush()``
    emits whatever partial bucket is buffered (end of data / shutdown);
    callers should treat a flushed candle as incomplete.
    """

    def __init__(self, symbol: str, minutes: int) -> None:
        if minutes <= 0:
            raise ValueError("minutes must be positive")
        self.symbol = symbol
        self.minutes = minutes
        self._bucket_start: datetime | None = None
        self._bucket: list[Candle] = []

    def add(self, candle: Candle) -> Candle | None:
        """Add one source candle; return a finished HTF candle or None.

        Raises ValueError on a symbol mismatch or an out-of-order
        candle (from an earlier bucket than the one being built).
        """
        if candle.symbol != self.symbol:
            raise ValueError(
                f"aggregator for {self.symbol} got candle for {candle.symbol}"
            )
        start = _bucket_start(candle.ts, self.minutes)
        if self._bucket_start is None:
            self._bucket_start = start
            self._bucket = [candle]
            return None
        if start == self._bucket_start:
            self._bucket.append(candle)
            self._bucket.sort(key=lambda c: c.ts)
            return None
        if start < self._bucket_start:
            raise ValueError(
                f"out-of-order candle {candle.ts.isoformat()} for bucket "
                f"{self._bucket_start.isoformat()}"
            )
        finished = _combine(
            sorted(self._bucket, key=lambda c: c.ts), self.minutes
        )
        self._bucket_start = start
        self._bucket = [candle]
        return finished

    def flush(self) -> Candle | None:
        """Emit the buffered (possibly partial) bucket and clear state."""
        if not self._bucket:
            return None
        finished = _combine(
            sorted(self._bucket, key=lambda c: c.ts), self.minutes
        )
        self._bucket = []
        self._bucket_start = None
        return finished

    @property
    def pending_bucket_start(self) -> datetime | None:
        """Start of the bucket currently being built, if any."""
        return self._bucket_start

    @property
    def pending_count(self) -> int:
        """How many source candles are buffered in the current bucket."""
        return len(self._bucket)


# Re-exported for callers that need bucket math without private names.
def bucket_start(ts: datetime, minutes: int) -> datetime:
    """Public wrapper around the UTC bucket-flooring helper."""
    return _bucket_start(ts, minutes)


__all__ = ["aggregate_candles", "CandleAggregator", "bucket_start"]

