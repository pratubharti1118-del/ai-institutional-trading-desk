"""Core data models shared by every module in the trading desk.

Conventions (followed everywhere in this project):

* All timestamps are timezone-aware UTC datetimes. A candle's ``ts`` is
  its OPEN time. Naive datetimes passed in are assumed to be UTC and are
  tagged as such; aware datetimes in other zones are converted to UTC.
* ``Candle.volume`` is traded base-asset volume where the venue reports
  it (crypto exchanges). For broker gold (MT5) it may be 0 and
  ``tick_volume`` carries the broker's tick count instead — tick count
  is NOT exchange order flow and must never be presented as such.
* ``buy_volume`` / ``sell_volume`` are aggressor-side volumes. They are
  ``None`` when the source cannot provide them (honest "unavailable"),
  never silently estimated here.
* A ``Signal`` is a description of a setup for alerting only. Nothing in
  this project places orders.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def _as_utc(ts: datetime) -> datetime:
    """Return ``ts`` as a timezone-aware UTC datetime.

    Naive input is assumed to already be UTC (documented project-wide
    convention); aware input is converted.
    """
    if ts.tzinfo is None:
        return ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc)


@dataclass
class Candle:
    """One OHLCV candle. ``ts`` is the candle OPEN time (UTC)."""

    symbol: str
    ts: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0
    tick_volume: float | None = None
    buy_volume: float | None = None
    sell_volume: float | None = None
    timeframe_minutes: int = 5

    def __post_init__(self) -> None:
        self.ts = _as_utc(self.ts)

    @property
    def body(self) -> float:
        """Absolute open-to-close distance."""
        return abs(self.close - self.open)

    @property
    def range(self) -> float:
        """High-to-low distance (named ``range`` per the project contract)."""
        return self.high - self.low

    @property
    def is_bullish(self) -> bool:
        """True when the candle closed above its open."""
        return self.close > self.open

    @property
    def delta(self) -> float | None:
        """Aggressor buy minus sell volume, or None if unavailable."""
        if self.buy_volume is None or self.sell_volume is None:
            return None
        return self.buy_volume - self.sell_volume

    @property
    def typical_price(self) -> float:
        """(high + low + close) / 3 — used for volume-profile binning."""
        return (self.high + self.low + self.close) / 3.0


@dataclass
class Tick:
    """A single bid/ask quote (e.g. latest MT5 tick for gold)."""

    symbol: str
    ts: datetime
    bid: float
    ask: float

    def __post_init__(self) -> None:
        self.ts = _as_utc(self.ts)

    @property
    def mid(self) -> float:
        return (self.bid + self.ask) / 2.0

    @property
    def spread(self) -> float:
        return self.ask - self.bid


@dataclass
class AggTrade:
    """One aggregated trade print (Binance ``aggTrades`` semantics).

    ``is_buyer_maker`` follows Binance: when True the buyer was the
    maker (resting limit order), so the aggressor was the SELLER.
    """

    symbol: str
    ts: datetime
    price: float
    qty: float
    is_buyer_maker: bool

    def __post_init__(self) -> None:
        self.ts = _as_utc(self.ts)

    @property
    def aggressor_side(self) -> str:
        """'SELL' if the buyer was maker (aggressor sold), else 'BUY'."""
        return "SELL" if self.is_buyer_maker else "BUY"


@dataclass
class Signal:
    """A strategy setup description for 3-level alerting (alert-only).

    Levels: 1 = context/watch, 2 = setup forming (conditions remain),
    3 = setup complete per the strategy's rules. ``data_quality`` must
    honestly state whether order-flow inputs were 'REAL' (exchange
    aggressor data), 'ESTIMATED', or 'UNAVAILABLE' (e.g. broker gold
    tick volume is not real order flow).
    """

    instrument: str
    strategy: str
    level: int  # 1, 2 or 3
    direction: str  # 'BUY' or 'SELL'
    ts: datetime
    setup_id: str
    entry: float | None = None
    stop_loss: float | None = None
    tp1: float | None = None
    tp2: float | None = None
    tp3: float | None = None
    invalidation: float | None = None
    reasons: list[str] = field(default_factory=list)
    remaining_conditions: list[str] = field(default_factory=list)
    entry_zone: tuple[float, float] | None = None
    quality_score: float | None = None
    data_quality: str = "REAL"  # 'REAL' | 'ESTIMATED' | 'UNAVAILABLE'

    def __post_init__(self) -> None:
        self.ts = _as_utc(self.ts)

    @property
    def risk_reward(self) -> float | None:
        """Reward-to-risk measured to tp2, or None if not computable."""
        if self.entry is None or self.stop_loss is None or self.tp2 is None:
            return None
        risk = abs(self.entry - self.stop_loss)
        if risk == 0:
            return None
        return abs(self.tp2 - self.entry) / risk

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable dict (ts as ISO string, zone as list)."""
        return {
            "instrument": self.instrument,
            "strategy": self.strategy,
            "level": self.level,
            "direction": self.direction,
            "ts": self.ts.isoformat(),
            "setup_id": self.setup_id,
            "entry": self.entry,
            "stop_loss": self.stop_loss,
            "tp1": self.tp1,
            "tp2": self.tp2,
            "tp3": self.tp3,
            "invalidation": self.invalidation,
            "reasons": list(self.reasons),
            "remaining_conditions": list(self.remaining_conditions),
            "entry_zone": list(self.entry_zone) if self.entry_zone else None,
            "quality_score": self.quality_score,
            "data_quality": self.data_quality,
            "risk_reward": self.risk_reward,
        }
