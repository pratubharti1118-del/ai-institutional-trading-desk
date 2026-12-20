"""Market-data adapters: Binance, Bybit, CSV replay, MT5 gold.

All crypto access uses PUBLIC REST endpoints — no API key, no secret,
nothing that can place an order. The MT5 adapter talks to the
operator's already-logged-in local MetaTrader 5 terminal (Windows);
importing this module never fails on Linux/macOS, the MT5 parts simply
report ``available=False`` and raise a clear error if used.

Data-honesty notes:
* Binance klines include taker-buy base volume, so aggressor
  buy/sell volume on BTC candles is REAL exchange data.
* Bybit klines do not split aggressor volume here, so buy/sell stay
  ``None`` (unavailable) rather than being guessed.
* MT5 ``tick_volume`` is the broker's tick count for the bar. It is
  NOT traded volume and NOT exchange order flow; gold buy/sell volume
  is therefore always ``None`` from this adapter.
"""

from __future__ import annotations

import csv
import json
import urllib.error
import urllib.parse
import urllib.request
from bisect import bisect_left
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .models import AggTrade, Candle, Tick

# MetaTrader5 is a Windows-only package. Guard the import so this
# module loads everywhere; only actual MT5 use requires it.
try:  # pragma: no cover - depends on host OS
    import MetaTrader5 as _mt5  # type: ignore[import-not-found]
except Exception:  # ImportError on Linux/macOS, anything else on Windows
    _mt5 = None


def _http_get_json(url: str, timeout: float) -> Any:
    """GET ``url`` and parse JSON, raising RuntimeError with context."""
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "ai-trading-desk/0.1 (alert-only research)"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(
            f"HTTP {exc.code} from {url}: {detail}"
        ) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"network error fetching {url}: {exc.reason}") from exc
    try:
        return json.loads(body)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"invalid JSON from {url}: {body[:200]!r}") from exc


def _interval_to_minutes(interval: str) -> int:
    """Map an exchange interval string ('5m', '1h', '5', 'D') to minutes."""
    text = str(interval).strip()
    if text.isdigit():  # Bybit style: plain minutes
        return int(text)
    unit = text[-1].lower()
    value = int(text[:-1])
    multipliers = {"m": 1, "h": 60, "d": 1440, "w": 10080}
    if unit not in multipliers:
        raise ValueError(f"unsupported interval: {interval!r}")
    return value * multipliers[unit]


class FeedHealth:
    """Tracks last-seen timestamps and gaps per symbol.

    A gap is an interval between consecutive records longer than
    ``2 * expected_interval_seconds``. The expected interval is
    settable globally (constructor), per symbol
    (:meth:`set_expected_interval`), or per check call.
    """

    def __init__(self, expected_interval_seconds: float = 60.0) -> None:
        self.expected_interval_seconds = float(expected_interval_seconds)
        self._expected_by_symbol: dict[str, float] = {}
        self._last_ts: dict[str, datetime] = {}
        self._intervals: dict[str, list[float]] = {}

    def set_expected_interval(self, symbol: str, seconds: float) -> None:
        """Override the expected record interval for one symbol."""
        self._expected_by_symbol[symbol] = float(seconds)

    def record(self, symbol: str, ts: datetime) -> None:
        """Record that data for ``symbol`` was seen at ``ts`` (UTC)."""
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        previous = self._last_ts.get(symbol)
        if previous is not None and ts > previous:
            self._intervals.setdefault(symbol, []).append(
                (ts - previous).total_seconds()
            )
        if previous is None or ts > previous:
            self._last_ts[symbol] = ts

    def check(
        self,
        symbol: str,
        now: datetime,
        max_staleness_seconds: float,
        expected_interval_seconds: float | None = None,
    ) -> dict[str, Any]:
        """Health snapshot: last_ts, staleness_seconds, gaps, status.

        Status is 'NO_DATA' (never recorded), 'STALE' (last record
        older than ``max_staleness_seconds``), otherwise 'OK'.
        """
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        expected = (
            expected_interval_seconds
            if expected_interval_seconds is not None
            else self._expected_by_symbol.get(
                symbol, self.expected_interval_seconds
            )
        )
        gaps = sum(
            1
            for interval in self._intervals.get(symbol, [])
            if interval > 2 * expected
        )
        last_ts = self._last_ts.get(symbol)
        if last_ts is None:
            return {
                "symbol": symbol,
                "last_ts": None,
                "staleness_seconds": None,
                "gaps": gaps,
                "status": "NO_DATA",
            }
        staleness = (now - last_ts).total_seconds()
        return {
            "symbol": symbol,
            "last_ts": last_ts,
            "staleness_seconds": staleness,
            "gaps": gaps,
            "status": "STALE" if staleness > max_staleness_seconds else "OK",
        }


class BinanceAdapter:
    """Binance USD-M futures public REST (no key required).

    v1 uses REST polling. WebSocket upgrade path (documented, not
    faked): the Python standard library has no WebSocket client, so a
    live stream would need either an approved third-party package
    (e.g. ``websockets``) connecting to
    ``wss://fstream.binance.com/ws/<symbol>@kline_1m`` and
    ``<symbol>@aggTrade``, or a hand-rolled RFC 6455 client. Until one
    of those is deliberately adopted, poll ``fetch_klines`` /
    ``fetch_agg_trades`` on an interval and rely on FeedHealth to
    surface staleness honestly.
    """

    BASE_URL = "https://fapi.binance.com"
    # Public spot-data mirror. Binance futures/spot APIs return HTTP 451
    # (geo-restricted) from some regions (verified 2026-12-20 from the
    # build environment; Bybit returned 403 there too), while this
    # mirror served klines + aggTrades. Spot BTCUSDT is NOT the futures
    # contract: prices/volume differ slightly, so fallback use is always
    # labelled via ``last_source`` and must be shown to the user.
    SPOT_MIRROR_URL = "https://data-api.binance.vision"

    def __init__(self, timeout: float = 10.0, base_url: str | None = None) -> None:
        self.timeout = timeout
        self.base_url = (base_url or self.BASE_URL).rstrip("/")
        self.last_source = "binance-futures (fapi.binance.com)"

    def _get(self, futures_path: str, spot_path: str, query: str):
        """GET futures endpoint; on HTTP 403/451 fall back to spot mirror."""
        try:
            rows = _http_get_json(
                f"{self.base_url}{futures_path}?{query}", self.timeout
            )
            self.last_source = "binance-futures (fapi.binance.com)"
            return rows
        except RuntimeError as exc:
            if "HTTP 451" not in str(exc) and "HTTP 403" not in str(exc):
                raise
            rows = _http_get_json(
                f"{self.SPOT_MIRROR_URL}{spot_path}?{query}", self.timeout
            )
            self.last_source = (
                "binance-SPOT mirror (data-api.binance.vision) — "
                "futures API geo-blocked (HTTP 451/403); spot data, "
                "not the futures contract"
            )
            return rows

    def fetch_klines(
        self,
        symbol: str = "BTCUSDT",
        interval: str = "5m",
        limit: int = 500,
    ) -> list[Candle]:
        """Fetch klines as Candles, oldest first.

        Binance kline rows: [openTime, open, high, low, close, volume,
        closeTime, quoteVolume, trades, takerBuyBaseVolume, ...].
        Aggressor buy volume is the taker-buy base volume; sell volume
        is total minus buy. Both are real exchange data.
        """
        query = urllib.parse.urlencode(
            {"symbol": symbol, "interval": interval, "limit": limit}
        )
        rows = self._get("/fapi/v1/klines", "/api/v3/klines", query)
        minutes = _interval_to_minutes(interval)
        candles: list[Candle] = []
        for row in rows:
            volume = float(row[5])
            buy_volume = float(row[9]) if len(row) > 9 else None
            candles.append(
                Candle(
                    symbol=symbol,
                    ts=datetime.fromtimestamp(row[0] / 1000, tz=timezone.utc),
                    open=float(row[1]),
                    high=float(row[2]),
                    low=float(row[3]),
                    close=float(row[4]),
                    volume=volume,
                    buy_volume=buy_volume,
                    sell_volume=(
                        volume - buy_volume if buy_volume is not None else None
                    ),
                    timeframe_minutes=minutes,
                )
            )
        candles.sort(key=lambda c: c.ts)
        return candles

    def fetch_agg_trades(
        self,
        symbol: str = "BTCUSDT",
        limit: int = 500,
    ) -> list[AggTrade]:
        """Fetch recent aggregate trades, oldest first.

        Binance fields: ``p`` price, ``q`` qty, ``T`` time (ms),
        ``m`` isBuyerMaker (True => aggressor was the seller).
        """
        query = urllib.parse.urlencode({"symbol": symbol, "limit": limit})
        rows = self._get("/fapi/v1/aggTrades", "/api/v3/aggTrades", query)
        trades = [
            AggTrade(
                symbol=symbol,
                ts=datetime.fromtimestamp(row["T"] / 1000, tz=timezone.utc),
                price=float(row["p"]),
                qty=float(row["q"]),
                is_buyer_maker=bool(row["m"]),
            )
            for row in rows
        ]
        trades.sort(key=lambda t: t.ts)
        return trades

    @staticmethod
    def attach_delta(
        candles: list[Candle],
        trades: list[AggTrade],
    ) -> list[Candle]:
        """Return copies of candles with buy/sell volume from trades.

        Each trade is bucketed into the candle whose
        [open, open + timeframe) window contains it. Candles with no
        trades in the supplied list keep their existing buy/sell
        values (coverage of the trade list is the caller's to ensure;
        an empty bucket is not proof of zero trading). Inputs are not
        mutated.
        """
        if not candles:
            return []
        ordered = sorted(candles, key=lambda c: c.ts)
        starts = [c.ts for c in ordered]
        buy = [0.0] * len(ordered)
        sell = [0.0] * len(ordered)
        seen = [False] * len(ordered)
        for trade in trades:
            idx = bisect_left(starts, trade.ts)
            # Candidate candle is the last one starting at/before trade.
            if idx == len(ordered) or starts[idx] != trade.ts:
                idx -= 1
            if idx < 0:
                continue
            candle = ordered[idx]
            window_end = candle.ts + timedelta(
                minutes=candle.timeframe_minutes
            )
            if not (candle.ts <= trade.ts < window_end):
                continue
            if trade.symbol != candle.symbol:
                continue
            seen[idx] = True
            if trade.aggressor_side == "BUY":
                buy[idx] += trade.qty
            else:
                sell[idx] += trade.qty
        result: list[Candle] = []
        for i, candle in enumerate(ordered):
            if seen[i]:
                result.append(
                    replace(candle, buy_volume=buy[i], sell_volume=sell[i])
                )
            else:
                result.append(candle)
        return result


class BybitAdapter:
    """Bybit v5 public REST (linear perpetuals, no key required)."""

    BASE_URL = "https://api.bybit.com"

    def __init__(self, timeout: float = 10.0, base_url: str | None = None) -> None:
        self.timeout = timeout
        self.base_url = (base_url or self.BASE_URL).rstrip("/")

    def fetch_klines(
        self,
        symbol: str = "BTCUSDT",
        interval: str = "5",
        limit: int = 200,
    ) -> list[Candle]:
        """Fetch klines as Candles, oldest first.

        Bybit returns ``result.list`` newest-first with rows
        [startTime, open, high, low, close, volume, turnover]; the
        list is reversed here. Aggressor buy/sell volume is not
        provided by this endpoint, so those fields stay None.
        """
        query = urllib.parse.urlencode(
            {
                "category": "linear",
                "symbol": symbol,
                "interval": interval,
                "limit": limit,
            }
        )
        url = f"{self.base_url}/v5/market/kline?{query}"
        payload = _http_get_json(url, self.timeout)
        if payload.get("retCode") != 0:
            raise RuntimeError(
                f"Bybit error {payload.get('retCode')}: "
                f"{payload.get('retMsg')}"
            )
        rows = payload.get("result", {}).get("list", [])
        minutes = _interval_to_minutes(interval)
        candles = [
            Candle(
                symbol=symbol,
                ts=datetime.fromtimestamp(int(row[0]) / 1000, tz=timezone.utc),
                open=float(row[1]),
                high=float(row[2]),
                low=float(row[3]),
                close=float(row[4]),
                volume=float(row[5]),
                timeframe_minutes=minutes,
            )
            for row in rows
        ]
        candles.sort(key=lambda c: c.ts)  # API is newest-first
        return candles


def _parse_timestamp(value: str) -> datetime:
    """Parse ISO-8601 or epoch seconds/milliseconds into UTC datetime."""
    text = value.strip()
    # Pure number => epoch. Heuristic: > 1e11 is milliseconds,
    # > 1e14 microseconds; otherwise seconds.
    try:
        number = float(text)
    except ValueError:
        number = None
    if number is not None:
        if abs(number) > 1e14:
            number /= 1_000_000
        elif abs(number) > 1e11:
            number /= 1_000
        return datetime.fromtimestamp(number, tz=timezone.utc)
    iso = text.replace("Z", "+00:00") if text.endswith("Z") else text
    parsed = datetime.fromisoformat(iso)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


class CSVReplayAdapter:
    """Replay candles from a CSV file (backtests, gold history, tests).

    Accepted headers (case-insensitive): a time column named
    ``timestamp``/``time``/``date``/``datetime``/``ts`` (ISO-8601 or
    epoch seconds/ms), ``open``/``high``/``low``/``close``, optional
    ``volume``, ``tick_volume``, ``buy_volume``, ``sell_volume``.
    Rows are returned sorted by timestamp. When
    ``timeframe_minutes`` is not given it is inferred from the
    smallest positive gap between consecutive rows (default 5).
    """

    _TIME_ALIASES = ("timestamp", "time", "date", "datetime", "ts")

    def __init__(
        self,
        path: str | Path,
        symbol: str,
        timeframe_minutes: int | None = None,
    ) -> None:
        self.path = Path(path)
        self.symbol = symbol
        self.timeframe_minutes = timeframe_minutes

    def load(self) -> list[Candle]:
        """Read the CSV file and return Candles sorted by ``ts``."""
        with self.path.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames is None:
                raise ValueError(f"CSV file has no header row: {self.path}")
            headers = {
                (name or "").strip().lower(): name for name in reader.fieldnames
            }
            time_key = next(
                (headers[a] for a in self._TIME_ALIASES if a in headers), None
            )
            if time_key is None:
                raise ValueError(
                    f"no timestamp/time/date column in {self.path}; "
                    f"found headers: {reader.fieldnames}"
                )
            for required in ("open", "high", "low", "close"):
                if required not in headers:
                    raise ValueError(
                        f"missing '{required}' column in {self.path}"
                    )

            def cell(row: dict, name: str) -> str | None:
                key = headers.get(name)
                if key is None:
                    return None
                value = row.get(key)
                if value is None or str(value).strip() == "":
                    return None
                return str(value).strip()

            raw_rows: list[dict[str, Any]] = []
            for line_no, row in enumerate(reader, start=2):
                stamp = row.get(time_key)
                if stamp is None or str(stamp).strip() == "":
                    continue  # skip blank lines
                try:
                    raw_rows.append(
                        {
                            "ts": _parse_timestamp(str(stamp)),
                            "open": float(cell(row, "open")),  # type: ignore[arg-type]
                            "high": float(cell(row, "high")),  # type: ignore[arg-type]
                            "low": float(cell(row, "low")),  # type: ignore[arg-type]
                            "close": float(cell(row, "close")),  # type: ignore[arg-type]
                            "volume": float(cell(row, "volume") or 0.0),
                            "tick_volume": (
                                float(cell(row, "tick_volume"))  # type: ignore[arg-type]
                                if cell(row, "tick_volume") is not None
                                else None
                            ),
                            "buy_volume": (
                                float(cell(row, "buy_volume"))  # type: ignore[arg-type]
                                if cell(row, "buy_volume") is not None
                                else None
                            ),
                            "sell_volume": (
                                float(cell(row, "sell_volume"))  # type: ignore[arg-type]
                                if cell(row, "sell_volume") is not None
                                else None
                            ),
                        }
                    )
                except (ValueError, TypeError) as exc:
                    raise ValueError(
                        f"bad CSV row at {self.path}:{line_no}: {exc}"
                    ) from exc

        raw_rows.sort(key=lambda r: r["ts"])
        minutes = self.timeframe_minutes
        if minutes is None:
            gaps = [
                (b["ts"] - a["ts"]).total_seconds() / 60
                for a, b in zip(raw_rows, raw_rows[1:])
                if b["ts"] > a["ts"]
            ]
            minutes = int(min(gaps)) if gaps else 5
        return [
            Candle(
                symbol=self.symbol,
                timeframe_minutes=minutes,
                **row,
            )
            for row in raw_rows
        ]


class MT5GoldAdapter:
    """Exness XAUUSD via a local MetaTrader 5 terminal (Windows only).

    The ``MetaTrader5`` package only exists on Windows with a terminal
    installed. On any other platform ``available`` is False and every
    method raises RuntimeError with an explanation — importing this
    module never fails.

    IMPORTANT volume semantics: MT5 ``tick_volume`` is the broker's
    count of quote ticks inside the bar. It is NOT traded volume and
    NOT exchange order flow. ``real_volume`` (exchange volume) is
    typically 0 for broker gold. Buy/sell aggressor volume does not
    exist on this feed and is always None here; strategies must label
    gold order-flow quality UNAVAILABLE/ESTIMATED, never REAL.
    """

    _TIMEFRAME_NAMES = {
        1: "TIMEFRAME_M1",
        5: "TIMEFRAME_M5",
        15: "TIMEFRAME_M15",
        30: "TIMEFRAME_M30",
        60: "TIMEFRAME_H1",
        240: "TIMEFRAME_H4",
        1440: "TIMEFRAME_D1",
    }

    def __init__(self, terminal_path: str | None = None) -> None:
        self.terminal_path = terminal_path
        self.available: bool = _mt5 is not None
        self._connected = False

    def _require(self) -> Any:
        if _mt5 is None:
            raise RuntimeError(
                "MetaTrader5 package is not available on this machine. "
                "MT5 gold data requires Windows with the Exness MT5 "
                "terminal installed and logged in, plus "
                "`pip install MetaTrader5` on that Windows machine. "
                "Use CSVReplayAdapter for gold history elsewhere."
            )
        return _mt5

    def connect(self) -> bool:
        """Initialise the MT5 terminal connection. Returns True on success."""
        mt5 = self._require()
        if self.terminal_path:
            ok = mt5.initialize(path=self.terminal_path)
        else:
            ok = mt5.initialize()
        if not ok:
            raise RuntimeError(
                f"MT5 initialize() failed: {mt5.last_error()}. "
                "Is the terminal running and logged in?"
            )
        self._connected = True
        return True

    def shutdown(self) -> None:
        """Shut down the MT5 connection if it was opened."""
        if _mt5 is not None and self._connected:
            _mt5.shutdown()
            self._connected = False

    def fetch_candles(
        self,
        symbol: str = "XAUUSD",
        timeframe_minutes: int = 5,
        count: int = 500,
    ) -> list[Candle]:
        """Fetch the most recent ``count`` candles, oldest first.

        Note: MT5 rate times are in the broker server's timezone
        convention (epoch seconds as the server reports them); they
        are tagged UTC here per project convention — verify the
        server offset against a known candle before trusting session
        boundaries for gold.
        """
        mt5 = self._require()
        if not self._connected:
            self.connect()
        tf_name = self._TIMEFRAME_NAMES.get(timeframe_minutes)
        if tf_name is None:
            raise ValueError(
                f"unsupported MT5 timeframe_minutes={timeframe_minutes}; "
                f"supported: {sorted(self._TIMEFRAME_NAMES)}"
            )
        rates = mt5.copy_rates_from_pos(
            symbol, getattr(mt5, tf_name), 0, count
        )
        if rates is None:
            raise RuntimeError(
                f"MT5 copy_rates_from_pos({symbol}) failed: "
                f"{mt5.last_error()}"
            )
        candles: list[Candle] = []
        for rate in rates:
            # Rates arrive as a numpy structured array on Windows;
            # support both mapping-style and attribute access.
            def field(name: str, _rate: Any = rate) -> Any:
                try:
                    return _rate[name]
                except Exception:
                    return getattr(_rate, name)

            candles.append(
                Candle(
                    symbol=symbol,
                    ts=datetime.fromtimestamp(
                        float(field("time")), tz=timezone.utc
                    ),
                    open=float(field("open")),
                    high=float(field("high")),
                    low=float(field("low")),
                    close=float(field("close")),
                    # real_volume is exchange volume; ~always 0 on
                    # broker gold. tick_volume is broker tick count,
                    # kept separate and never treated as order flow.
                    volume=float(field("real_volume") or 0.0),
                    tick_volume=float(field("tick_volume")),
                    buy_volume=None,
                    sell_volume=None,
                    timeframe_minutes=timeframe_minutes,
                )
            )
        candles.sort(key=lambda c: c.ts)
        return candles

    def latest_tick(self, symbol: str = "XAUUSD") -> Tick:
        """Return the latest bid/ask tick for ``symbol``."""
        mt5 = self._require()
        if not self._connected:
            self.connect()
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            raise RuntimeError(
                f"MT5 symbol_info_tick({symbol}) failed: {mt5.last_error()}"
            )
        return Tick(
            symbol=symbol,
            ts=datetime.fromtimestamp(float(tick.time), tz=timezone.utc),
            bid=float(tick.bid),
            ask=float(tick.ask),
        )
