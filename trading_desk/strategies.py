"""Four independent, alert-only strategy state machines.

Each strategy consumes candles one at a time and emits level 1/2/3
``Signal`` objects.  Strategies never confirm each other and this module
contains no order-execution code paths: a level-3 signal is an alert,
not an order.

Sibling modules (models/config/structure/orderflow) are imported when
present, exactly per the shared contract.  Small local fallbacks are
implemented for helpers that may be missing, so this module also works
standalone (e.g. for the synthetic demo before siblings land).
"""

from __future__ import annotations

from collections import namedtuple
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

# ---------------------------------------------------------------------------
# Sibling imports (contract) with local fallbacks
# ---------------------------------------------------------------------------

try:  # pragma: no cover - depends on sibling availability
    from .models import Candle, Signal
except Exception:  # pragma: no cover - fallback mirrors the contract
    @dataclass
    class Candle:  # type: ignore[no-redef]
        symbol: str
        ts: datetime
        open: float
        high: float
        low: float
        close: float
        volume: float = 0.0
        tick_volume: Optional[float] = None
        buy_volume: Optional[float] = None
        sell_volume: Optional[float] = None
        timeframe_minutes: int = 5

        @property
        def body(self) -> float:
            return abs(self.close - self.open)

        @property
        def range(self) -> float:
            return self.high - self.low

        @property
        def is_bullish(self) -> bool:
            return self.close > self.open

        @property
        def delta(self) -> Optional[float]:
            if self.buy_volume is None or self.sell_volume is None:
                return None
            return self.buy_volume - self.sell_volume

        @property
        def typical_price(self) -> float:
            return (self.high + self.low + self.close) / 3.0

    @dataclass
    class Signal:  # type: ignore[no-redef]
        instrument: str
        strategy: str
        level: int
        direction: str
        ts: datetime
        setup_id: str
        entry: Optional[float] = None
        stop_loss: Optional[float] = None
        tp1: Optional[float] = None
        tp2: Optional[float] = None
        tp3: Optional[float] = None
        invalidation: Optional[float] = None
        reasons: list = field(default_factory=list)
        remaining_conditions: list = field(default_factory=list)
        entry_zone: Optional[tuple] = None
        quality_score: Optional[float] = None
        data_quality: str = "REAL"

        @property
        def risk_reward(self) -> Optional[float]:
            if self.entry is None or self.stop_loss is None or self.tp2 is None:
                return None
            risk = abs(self.entry - self.stop_loss)
            if risk <= 0:
                return None
            return abs(self.tp2 - self.entry) / risk

        def to_dict(self) -> dict:
            return {
                "instrument": self.instrument,
                "strategy": self.strategy,
                "level": self.level,
                "direction": self.direction,
                "ts": self.ts.isoformat() if self.ts else None,
                "setup_id": self.setup_id,
                "entry": self.entry,
                "stop_loss": self.stop_loss,
                "tp1": self.tp1,
                "tp2": self.tp2,
                "tp3": self.tp3,
                "invalidation": self.invalidation,
                "reasons": list(self.reasons),
                "remaining_conditions": list(self.remaining_conditions),
                "entry_zone": self.entry_zone,
                "quality_score": self.quality_score,
                "data_quality": self.data_quality,
            }


try:  # pragma: no cover
    from . import config as _config
except Exception:  # pragma: no cover
    _config = None

try:  # pragma: no cover
    from . import structure as _structure
except Exception:  # pragma: no cover
    _structure = None

try:  # pragma: no cover
    from . import orderflow as _orderflow
except Exception:  # pragma: no cover
    _orderflow = None


DEFAULT_PARAMS = {
    "pivot_length": 2,
    "atr_period": 14,
    "displacement_mult": 1.5,
    "displacement_lookback": 10,
    "expiry_bars": 24,
    # Breakout + Retest
    "range_bars": 20,
    "max_range_atr": 3.0,
    "max_breakout_range_atr": 2.5,
    "retest_tolerance_atr": 0.25,
    # Absorption
    "min_sell_share": 0.65,
    "min_buy_share": 0.65,
    "absorption_score_min": 0.35,
    "allow_estimated": False,
    # Failed breakout
    "trap_bars": 5,
}

Swing = namedtuple("Swing", ["index", "ts", "price", "kind", "label"])


# config.DEFAULT_PARAMS is keyed by these snake-case strategy ids.
_CONFIG_KEYS = {
    "Liquidity Sweep + MSS + FVG Retest": "liquidity_sweep_mss_fvg",
    "Breakout + Retest": "breakout_retest",
    "Order Flow Absorption Reversal": "orderflow_absorption",
    "Failed Breakout / Liquidity Trap": "failed_breakout_trap",
}
# Only these config values are merged: they agree with the strategy
# specification.  Other config defaults (e.g. retest tolerance,
# absorption threshold, trap timeout) differ from the specified
# thresholds, and the specification wins.
_CONFIG_MERGE_KEYS = ("pivot_length", "displacement_mult",
                      "displacement_lookback", "atr_period")
# Aliases accepted in user-supplied params (config-style names).
_PARAM_ALIASES = {
    "breakout_displacement_mult": "displacement_mult",
    "reclaim_displacement_mult": "displacement_mult",
    "range_lookback_candles": "range_bars",
    "trap_timeout_candles": "trap_bars",
    "absorption_threshold": "absorption_score_min",
}


def _merged_params(params: Optional[dict], strategy_name: str = "") -> dict:
    merged = dict(DEFAULT_PARAMS)
    cfg = getattr(_config, "DEFAULT_PARAMS", None) if _config else None
    if isinstance(cfg, dict):
        nested = cfg.get(_CONFIG_KEYS.get(strategy_name, "")) \
            or cfg.get(strategy_name)
        if isinstance(nested, dict):
            for key in _CONFIG_MERGE_KEYS:
                if key in nested:
                    merged[key] = nested[key]
        else:
            for key, value in cfg.items():
                if not isinstance(value, dict):
                    merged[key] = value
    if params:
        nested = params.get(strategy_name) or params.get(
            _CONFIG_KEYS.get(strategy_name, ""))
        if isinstance(nested, dict):
            params = {**nested,
                      **{k: v for k, v in params.items()
                         if not isinstance(v, dict)}}
        for key, value in params.items():
            if isinstance(value, dict):
                continue
            canonical = _PARAM_ALIASES.get(key, key)
            # An explicit canonical key beats its alias.
            if canonical != key and canonical in params:
                continue
            merged[canonical] = value
    return merged


# ---------------------------------------------------------------------------
# Local helpers (fallbacks / cross-checks for sibling structure helpers)
# ---------------------------------------------------------------------------

def _local_atr(candles, period: int) -> float:
    if not candles:
        return 1.0
    if len(candles) == 1:
        return max(candles[0].high - candles[0].low, 1e-9)
    trs = []
    for i in range(1, len(candles)):
        c, prev = candles[i], candles[i - 1]
        trs.append(max(c.high - c.low, abs(c.high - prev.close),
                       abs(c.low - prev.close)))
    window = trs[-period:] if period > 0 else trs
    value = sum(window) / len(window)
    return max(value, 1e-9)


def _local_swings(candles, pivot_length: int):
    """Confirmed pivots: pivot_length candles on each side (ties allowed,
    so equal highs/lows on a plateau are still detected)."""
    swings = []
    n = len(candles)
    p = max(1, int(pivot_length))
    for i in range(p, n - p):
        c = candles[i]
        neighbours = candles[i - p:i] + candles[i + 1:i + p + 1]
        if all(c.low <= o.low for o in neighbours) and \
                any(c.low < o.low for o in neighbours):
            swings.append(Swing(i, c.ts, c.low, "low", "swing_low"))
        if all(c.high >= o.high for o in neighbours) and \
                any(c.high > o.high for o in neighbours):
            swings.append(Swing(i, c.ts, c.high, "high", "swing_high"))
    return swings


def _r_targets(direction: str, entry: float, stop_loss: float):
    risk = abs(entry - stop_loss)
    sign = 1.0 if direction == "BUY" else -1.0
    return (entry + sign * risk, entry + sign * 2 * risk,
            entry + sign * 3 * risk)


# ---------------------------------------------------------------------------
# Base strategy
# ---------------------------------------------------------------------------

class BaseStrategy:
    name = "Base"

    def __init__(self, symbol: str, params: Optional[dict] = None):
        self.symbol = symbol
        self.params = _merged_params(params, self.name)
        self.enabled = True
        self.data_unavailable = False
        self.history: list = []
        self._bar = -1  # absolute index of the latest candle
        self._emitted: set = set()  # (setup_id, level) duplicate suppression

    # -- lifecycle ---------------------------------------------------------
    def reset(self) -> None:
        self.history = []
        self._bar = -1
        self._emitted = set()
        self.data_unavailable = False
        self._reset_state()

    def _reset_state(self) -> None:  # overridden by subclasses
        pass

    def on_candle(self, candle) -> list:
        raise NotImplementedError

    # -- bookkeeping -------------------------------------------------------
    def _record(self, candle) -> None:
        self.history.append(candle)
        if len(self.history) > 500:
            self.history = self.history[-500:]
        self._bar += 1

    def _setup_id(self, direction: str, level_price: float, ts) -> str:
        return (f"{self.name}-{self.symbol}-{direction}-"
                f"{level_price:.2f}-{ts:%Y%m%d%H%M}")

    def _emit(self, *, setup_id, level, direction, ts, reasons,
              remaining_conditions=None, entry=None, stop_loss=None,
              tp1=None, tp2=None, tp3=None, invalidation=None,
              entry_zone=None, data_quality="REAL"):
        key = (setup_id, level)
        if key in self._emitted:
            return None
        self._emitted.add(key)
        return Signal(
            instrument=self.symbol,
            strategy=self.name,
            level=level,
            direction=direction,
            ts=ts,
            setup_id=setup_id,
            entry=entry,
            stop_loss=stop_loss,
            tp1=tp1, tp2=tp2, tp3=tp3,
            invalidation=invalidation,
            reasons=list(reasons),
            remaining_conditions=list(remaining_conditions or []),
            entry_zone=entry_zone,
            data_quality=data_quality,
        )

    # -- market helpers ----------------------------------------------------
    def _atr(self, candles=None) -> float:
        candles = self.history if candles is None else candles
        period = int(self.params.get("atr_period", 14))
        if _structure is not None and hasattr(_structure, "atr"):
            try:
                value = _structure.atr(candles, period)
                if isinstance(value, (list, tuple)):
                    value = value[-1] if value else None
                if value is not None and float(value) > 0:
                    return float(value)
            except Exception:
                pass
        return _local_atr(candles, period)

    def _swings(self, candles):
        """Confirmed swings from the sibling module unioned with the local
        implementation (deduplicated), so plateau equal highs/lows are
        not missed whichever definition the sibling uses."""
        pivot = int(self.params.get("pivot_length", 2))
        found = {}
        if _structure is not None and hasattr(_structure, "find_swings"):
            try:
                for s in _structure.find_swings(candles, pivot) or []:
                    kind = str(getattr(s, "kind", "")).lower()
                    kind = "high" if "high" in kind else "low"
                    key = (getattr(s, "index", None), kind,
                           round(float(s.price), 8))
                    found[key] = Swing(getattr(s, "index", 0),
                                       getattr(s, "ts", None),
                                       float(s.price), kind,
                                       getattr(s, "label", kind))
            except Exception:
                pass
        for s in _local_swings(candles, pivot):
            found.setdefault((s.index, s.kind, round(s.price, 8)), s)
        # Only confirmed swings: pivot_length candles must exist after it.
        limit = len(candles) - 1 - pivot
        return sorted((s for s in found.values() if s.index <= limit),
                      key=lambda s: (s.index, s.kind))

    def _is_displacement(self, candle, direction: str) -> bool:
        body = candle.close - candle.open
        if direction == "BUY" and body <= 0:
            return False
        if direction == "SELL" and body >= 0:
            return False
        body = abs(body)
        prior = self.history[:-1][-int(self.params["displacement_lookback"]):]
        if prior:
            avg_body = sum(abs(c.close - c.open) for c in prior) / len(prior)
            if avg_body > 0 and body >= self.params["displacement_mult"] * avg_body:
                return True
        # A candle whose body alone is at least one ATR is displacement
        # even when recent bodies were already large.
        return body >= self._atr()

    def _previous_day_extreme(self, candle, kind: str):
        prior = [c for c in self.history[:-1]
                 if c.ts.date() < candle.ts.date()]
        if not prior:
            return None
        last_day = max(c.ts.date() for c in prior)
        day = [c for c in prior if c.ts.date() == last_day]
        return min(c.low for c in day) if kind == "low" \
            else max(c.high for c in day)


# ---------------------------------------------------------------------------
# 1. Liquidity Sweep + MSS + FVG Retest
# ---------------------------------------------------------------------------

class LiquiditySweepMSSStrategy(BaseStrategy):
    name = "Liquidity Sweep + MSS + FVG Retest"

    def __init__(self, symbol, params=None):
        super().__init__(symbol, params)
        self._reset_state()

    def _reset_state(self):
        self._state = {"BUY": None, "SELL": None}

    def on_candle(self, candle) -> list:
        self._record(candle)
        if not self.enabled:
            return []
        signals = []
        for direction in ("BUY", "SELL"):
            if self._state[direction] is not None:
                signals.extend(self._advance(direction, candle))
        for direction in ("BUY", "SELL"):
            if self._state[direction] is None:
                sig = self._detect_sweep(direction, candle)
                if sig is not None:
                    signals.append(sig)
        return signals

    # -- L1: sweep ---------------------------------------------------------
    def _detect_sweep(self, direction, candle):
        prior = self.history[:-1]
        if len(prior) < 3:
            return None
        atr = self._atr()
        swings = self._swings(prior)
        kind = "low" if direction == "BUY" else "high"
        recent = [s for s in swings if s.kind == kind
                  and s.index >= len(prior) - 100]
        levels = [(s.price, "swing") for s in recent]
        pd = self._previous_day_extreme(candle, kind)
        if pd is not None:
            levels.append((pd, "pdl" if kind == "low" else "pdh"))
        prev_close = prior[-1].close
        candidates = []
        for price, source in levels:
            if direction == "BUY":
                swept = candle.low < price < candle.close
                approached = prev_close >= price - 0.25 * atr
            else:
                swept = candle.high > price > candle.close
                approached = prev_close <= price + 0.25 * atr
            if swept and approached:
                candidates.append((price, source))
        if not candidates:
            return None
        # The first liquidity level swept is the one nearest the close.
        if direction == "BUY":
            level, source = max(candidates)
        else:
            level, source = min(candidates)
        equal_count = sum(1 for s in recent
                          if abs(s.price - level) <= 0.25 * atr)
        if equal_count >= 2:
            source_text = f"equal {'lows' if kind == 'low' else 'highs'}"
        elif source in ("pdl", "pdh"):
            source_text = ("previous day low" if source == "pdl"
                           else "previous day high")
        else:
            source_text = f"confirmed swing {kind}"
        # MSS reference: last confirmed opposite swing before the sweep,
        # falling back to the prior range extreme on short histories.
        opp_kind = "high" if direction == "BUY" else "low"
        opp = [s for s in swings if s.kind == opp_kind]
        if opp:
            mss_level = opp[-1].price
        elif direction == "BUY":
            mss_level = max(c.high for c in prior)
        else:
            mss_level = min(c.low for c in prior)
        extreme = candle.low if direction == "BUY" else candle.high
        setup_id = self._setup_id(direction, level, candle.ts)
        self._state[direction] = {
            "stage": 1, "setup_id": setup_id, "level": level,
            "sweep_extreme": extreme, "mss_level": mss_level,
            "l1_bar": self._bar, "l2_bar": None, "mss_done": False,
            "fvg": None,
        }
        side = "sell-side" if direction == "BUY" else "buy-side"
        sig = self._emit(
            setup_id=setup_id, level=1, direction=direction, ts=candle.ts,
            invalidation=extreme,
            reasons=[
                f"{side} liquidity swept at {level:.2f} ({source_text})",
                f"wick beyond level, close back {'above' if direction == 'BUY' else 'below'} it",
            ],
            remaining_conditions=[
                "displacement + MSS (market structure shift)",
                "fair value gap (FVG) formed in the displacement leg",
                "retest into the FVG with a confirming close",
            ],
        )
        if sig is None:
            self._state[direction] = None
        return sig

    # -- L2 / L3 -----------------------------------------------------------
    def _find_fvg(self, direction, since_bar):
        start_bar = self._bar - len(self.history) + 1
        found = None
        for j in range(2, len(self.history)):
            if start_bar + j <= since_bar:
                continue
            a, c = self.history[j - 2], self.history[j]
            if direction == "BUY" and c.low > a.high:
                found = (a.high, c.low)  # (bottom, top)
            elif direction == "SELL" and c.high < a.low:
                found = (c.high, a.low)
        return found

    def _advance(self, direction, candle):
        st = self._state[direction]
        signals = []
        if self._bar - st["l1_bar"] > int(self.params["expiry_bars"]):
            self._state[direction] = None
            return signals
        # Invalidation: close beyond the sweep extreme before L3.
        if direction == "BUY" and candle.close < st["sweep_extreme"]:
            self._state[direction] = None
            return signals
        if direction == "SELL" and candle.close > st["sweep_extreme"]:
            self._state[direction] = None
            return signals

        if st["stage"] == 1:
            broke = (candle.close > st["mss_level"] if direction == "BUY"
                     else candle.close < st["mss_level"])
            if broke and self._is_displacement(candle, direction):
                st["mss_done"] = True
            fvg = self._find_fvg(direction, st["l1_bar"])
            if fvg is not None:
                st["fvg"] = fvg
            if st["mss_done"] and st["fvg"] is not None:
                st["stage"] = 2
                st["l2_bar"] = self._bar
                atr = self._atr()
                sl = (st["sweep_extreme"] - 0.1 * atr if direction == "BUY"
                      else st["sweep_extreme"] + 0.1 * atr)
                sig = self._emit(
                    setup_id=st["setup_id"], level=2, direction=direction,
                    ts=candle.ts, entry_zone=st["fvg"], stop_loss=sl,
                    invalidation=st["sweep_extreme"],
                    reasons=[
                        f"displacement close through MSS level {st['mss_level']:.2f}",
                        f"{'bullish' if direction == 'BUY' else 'bearish'} FVG "
                        f"{st['fvg'][0]:.2f}-{st['fvg'][1]:.2f} formed in the leg",
                    ],
                    remaining_conditions=[
                        "retest into the FVG with a confirming close",
                    ],
                )
                if sig is not None:
                    signals.append(sig)
            return signals

        # Stage 2: retest into the FVG.
        if self._bar <= st["l2_bar"]:
            return signals
        bottom, top = st["fvg"]
        midpoint = (bottom + top) / 2.0
        if direction == "BUY":
            retest = (candle.low <= top and candle.close > candle.open
                      and candle.close > midpoint)
        else:
            retest = (candle.high >= bottom and candle.close < candle.open
                      and candle.close < midpoint)
        if retest:
            atr = self._atr()
            entry = candle.close
            sl = (st["sweep_extreme"] - 0.1 * atr if direction == "BUY"
                  else st["sweep_extreme"] + 0.1 * atr)
            if abs(entry - sl) > 0:
                tp1, tp2, tp3 = _r_targets(direction, entry, sl)
                sig = self._emit(
                    setup_id=st["setup_id"], level=3, direction=direction,
                    ts=candle.ts, entry=entry, stop_loss=sl,
                    tp1=tp1, tp2=tp2, tp3=tp3,
                    invalidation=st["sweep_extreme"], entry_zone=st["fvg"],
                    reasons=[
                        "price retested the FVG and closed confirming "
                        f"{'bullish' if direction == 'BUY' else 'bearish'} "
                        "beyond its midpoint",
                        "stop beyond the sweep extreme (0.1 ATR buffer)",
                    ],
                )
                if sig is not None:
                    signals.append(sig)
            self._state[direction] = None
        return signals


# ---------------------------------------------------------------------------
# 2. Breakout + Retest
# ---------------------------------------------------------------------------

class BreakoutRetestStrategy(BaseStrategy):
    name = "Breakout + Retest"

    def __init__(self, symbol, params=None):
        super().__init__(symbol, params)
        self._reset_state()

    def _reset_state(self):
        self._state = {"BUY": None, "SELL": None}

    def on_candle(self, candle) -> list:
        self._record(candle)
        if not self.enabled:
            return []
        signals = []
        for direction in ("BUY", "SELL"):
            if self._state[direction] is not None:
                signals.extend(self._advance(direction, candle))
        if self._state["BUY"] is None and self._state["SELL"] is None:
            sig = self._detect_breakout(candle)
            if sig is not None:
                signals.append(sig)
        return signals

    def _detect_breakout(self, candle):
        prior = self.history[:-1]
        window = prior[-int(self.params["range_bars"]):]
        if len(window) < 8:
            return None
        atr = self._atr(prior)
        range_high = max(c.high for c in window)
        range_low = min(c.low for c in window)
        height = range_high - range_low
        if height <= 0 or height > self.params["max_range_atr"] * atr:
            return None
        if candle.high - candle.low > \
                self.params["max_breakout_range_atr"] * atr:
            return None  # extended breakout candle: do not chase
        direction = level = None
        if candle.close > range_high and self._is_displacement(candle, "BUY"):
            direction, level = "BUY", range_high
        elif candle.close < range_low and \
                self._is_displacement(candle, "SELL"):
            direction, level = "SELL", range_low
        if direction is None:
            return None
        setup_id = self._setup_id(direction, level, candle.ts)
        self._state[direction] = {
            "stage": 1, "setup_id": setup_id, "level": level,
            "height": height, "l1_bar": self._bar, "l2_bar": None,
            "retest_trigger": None, "retest_extreme": None,
        }
        return self._emit(
            setup_id=setup_id, level=1, direction=direction, ts=candle.ts,
            invalidation=(level - 0.5 * atr if direction == "BUY"
                          else level + 0.5 * atr),
            reasons=[
                f"consolidation {range_low:.2f}-{range_high:.2f} "
                f"({height:.2f} wide, within {self.params['max_range_atr']} ATR)",
                f"displacement close {'above' if direction == 'BUY' else 'below'} "
                f"range {'high' if direction == 'BUY' else 'low'} {level:.2f}",
            ],
            remaining_conditions=[
                "retest of the broken level that holds",
                "trigger close beyond the retest candle extreme",
            ],
        )

    def _advance(self, direction, candle):
        st = self._state[direction]
        signals = []
        if self._bar - st["l1_bar"] > int(self.params["expiry_bars"]):
            self._state[direction] = None
            return signals
        atr = self._atr()
        level = st["level"]
        tol = self.params["retest_tolerance_atr"] * atr
        invalidation = (level - 0.5 * atr if direction == "BUY"
                        else level + 0.5 * atr)
        failed = (candle.close < invalidation if direction == "BUY"
                  else candle.close > invalidation)
        if failed:
            self._state[direction] = None
            return signals

        if st["stage"] == 1:
            if direction == "BUY":
                retest = candle.low <= level + tol and candle.close > level
            else:
                retest = candle.high >= level - tol and candle.close < level
            if retest:
                st["stage"] = 2
                st["l2_bar"] = self._bar
                st["retest_trigger"] = (candle.high if direction == "BUY"
                                        else candle.low)
                st["retest_extreme"] = (candle.low if direction == "BUY"
                                        else candle.high)
                zone = ((level, level + tol) if direction == "BUY"
                        else (level - tol, level))
                sig = self._emit(
                    setup_id=st["setup_id"], level=2, direction=direction,
                    ts=candle.ts, entry_zone=zone,
                    stop_loss=(st["retest_extreme"] - 0.1 * atr
                               if direction == "BUY"
                               else st["retest_extreme"] + 0.1 * atr),
                    invalidation=invalidation,
                    reasons=[
                        f"retest of broken level {level:.2f} held "
                        f"(close stayed {'above' if direction == 'BUY' else 'below'} it)",
                    ],
                    remaining_conditions=[
                        "trigger close beyond the retest candle extreme",
                    ],
                )
                if sig is not None:
                    signals.append(sig)
            return signals

        # Stage 2: trigger, or a further retest updating the extremes.
        if self._bar <= st["l2_bar"]:
            return signals
        trigger = (candle.close > st["retest_trigger"] if direction == "BUY"
                   else candle.close < st["retest_trigger"])
        if trigger:
            entry = candle.close
            sl = (st["retest_extreme"] - 0.1 * atr if direction == "BUY"
                  else st["retest_extreme"] + 0.1 * atr)
            sign = 1.0 if direction == "BUY" else -1.0
            height = st["height"]
            tp1 = entry + sign * 0.5 * height
            tp2 = entry + sign * 1.0 * height
            tp3 = entry + sign * 1.5 * height
            reasons = [
                "trigger close beyond the retest candle extreme",
                "targets are measured moves of the consolidation height",
            ]
            risk = abs(entry - sl)
            if risk > 0 and height / risk < 1.0:
                reasons.append(
                    f"note: risk/reward to TP2 is {height / risk:.2f} (< 1)")
            sig = self._emit(
                setup_id=st["setup_id"], level=3, direction=direction,
                ts=candle.ts, entry=entry, stop_loss=sl,
                tp1=tp1, tp2=tp2, tp3=tp3, invalidation=invalidation,
                reasons=reasons,
            )
            if sig is not None:
                signals.append(sig)
            self._state[direction] = None
            return signals
        # Another hold at the level refreshes the trigger extreme.
        if direction == "BUY" and candle.low <= level + tol \
                and candle.close > level:
            st["retest_trigger"] = candle.high
            st["retest_extreme"] = min(st["retest_extreme"], candle.low)
        elif direction == "SELL" and candle.high >= level - tol \
                and candle.close < level:
            st["retest_trigger"] = candle.low
            st["retest_extreme"] = max(st["retest_extreme"], candle.high)
        return signals


# ---------------------------------------------------------------------------
# 3. Order Flow Absorption Reversal
# ---------------------------------------------------------------------------

class AbsorptionReversalStrategy(BaseStrategy):
    name = "Order Flow Absorption Reversal"

    def __init__(self, symbol, params=None):
        super().__init__(symbol, params)
        self._reset_state()

    def _reset_state(self):
        self._state = {"BUY": None, "SELL": None}

    def _volumes(self, candle):
        """(buy, sell, estimated) or None when order-flow data is absent.
        Tick volume alone is NOT order flow; it is only used to estimate
        delta when params explicitly allow it."""
        if candle.buy_volume is not None and candle.sell_volume is not None:
            return float(candle.buy_volume), float(candle.sell_volume), False
        if self.params.get("allow_estimated") and candle.tick_volume:
            rng = candle.high - candle.low
            if rng <= 0:
                return None
            # Estimated delta from close position in the range.  Note:
            # this alone can never evidence absorption (a close in the
            # upper range implies estimated buy dominance), so _detect
            # additionally uses the rejection-wick share as the
            # estimated attempted-flow proxy, labelled ESTIMATED.
            close_pos = (candle.close - candle.low) / rng
            tick = float(candle.tick_volume)
            return tick * close_pos, tick * (1.0 - close_pos), True
        return None

    def _absorption_score(self, candle, atr, buy, sell, direction):
        scores = []
        if _orderflow is not None and hasattr(_orderflow, "absorption_score"):
            try:
                value = _orderflow.absorption_score(candle, atr)
                if value is not None:
                    scores.append(abs(float(value)))
            except Exception:
                pass
        total = buy + sell
        rng = candle.high - candle.low
        if total > 0 and rng > 0:
            close_pos = (candle.close - candle.low) / rng
            if direction == "BUY":
                scores.append((sell / total) * close_pos)
            else:
                scores.append((buy / total) * (1.0 - close_pos))
        return max(scores) if scores else None

    def on_candle(self, candle) -> list:
        self._record(candle)
        if not self.enabled:
            return []
        volumes = self._volumes(candle)
        if volumes is None:
            # Honest degrade: no buy/sell volume -> no absorption signals.
            self.data_unavailable = True
            return []
        self.data_unavailable = False
        buy, sell, estimated = volumes
        signals = []
        for direction in ("BUY", "SELL"):
            if self._state[direction] is not None:
                signals.extend(self._advance(direction, candle))
        for direction in ("BUY", "SELL"):
            if self._state[direction] is None:
                sig = self._detect(direction, candle, buy, sell, estimated)
                if sig is not None:
                    signals.append(sig)
        return signals

    def _detect(self, direction, candle, buy, sell, estimated):
        prior = self.history[:-1][-5:]
        if not prior:
            return None
        total = buy + sell
        rng = candle.high - candle.low
        if total <= 0 or rng <= 0:
            return None
        close_pos = (candle.close - candle.low) / rng
        atr = self._atr()
        if estimated:
            # Attempted-flow proxy: rejection wick share of the range.
            if direction == "BUY":
                share = (min(candle.open, candle.close)
                         - candle.low) / rng
                score = share * close_pos
            else:
                share = (candle.high
                         - max(candle.open, candle.close)) / rng
                score = share * (1.0 - close_pos)
        else:
            score = self._absorption_score(candle, atr, buy, sell,
                                           direction)
            share = (sell / total if direction == "BUY"
                     else buy / total)
        if score is None or score < self.params["absorption_score_min"]:
            return None
        if direction == "BUY":
            ok = (share >= self.params["min_sell_share"]
                  and candle.low < min(c.low for c in prior)
                  and close_pos >= 0.6)
            level = candle.low
            share_text = f"sell share {share:.0%} of volume"
        else:
            ok = (share >= self.params["min_buy_share"]
                  and candle.high > max(c.high for c in prior)
                  and close_pos <= 0.4)
            level = candle.high
            share_text = f"buy share {share:.0%} of volume"
        if estimated:
            share_text += " (estimated from rejection wick)"
        if not ok:
            return None
        setup_id = self._setup_id(direction, level, candle.ts)
        self._state[direction] = {
            "stage": 1, "setup_id": setup_id,
            "abs_high": candle.high, "abs_low": candle.low,
            "l1_bar": self._bar, "l2_bar": None,
            "data_quality": "ESTIMATED" if estimated else "REAL",
        }
        reasons = [
            f"aggressive flow absorbed: {share_text} yet price closed "
            f"{'in the upper' if direction == 'BUY' else 'in the lower'} "
            "40% of the range",
            f"absorption score {score:.2f}",
            ("new low vs prior 5 candles" if direction == "BUY"
             else "new high vs prior 5 candles"),
        ]
        if estimated:
            reasons.append("delta ESTIMATED from tick volume, close position "
                           "and rejection wick (not real order flow)")
        sig = self._emit(
            setup_id=setup_id, level=1, direction=direction, ts=candle.ts,
            invalidation=level, reasons=reasons,
            remaining_conditions=[
                "next candle holds (no close beyond the absorption extreme)",
                f"trigger close {'above' if direction == 'BUY' else 'below'} "
                "the absorption candle extreme",
            ],
            data_quality=self._state[direction]["data_quality"],
        )
        if sig is None:
            self._state[direction] = None
        return sig

    def _advance(self, direction, candle):
        st = self._state[direction]
        signals = []
        if self._bar - st["l1_bar"] > int(self.params["expiry_bars"]):
            self._state[direction] = None
            return signals
        atr = self._atr()
        invalid = (candle.close < st["abs_low"] if direction == "BUY"
                   else candle.close > st["abs_high"])
        if invalid:
            self._state[direction] = None
            return signals
        if st["stage"] == 1:
            # The very next candle held: setup confirmed.
            st["stage"] = 2
            st["l2_bar"] = self._bar
            zone = ((st["abs_high"], st["abs_high"] + 0.25 * atr)
                    if direction == "BUY"
                    else (st["abs_low"] - 0.25 * atr, st["abs_low"]))
            sig = self._emit(
                setup_id=st["setup_id"], level=2, direction=direction,
                ts=candle.ts, entry_zone=zone,
                stop_loss=(st["abs_low"] - 0.1 * atr if direction == "BUY"
                           else st["abs_high"] + 0.1 * atr),
                invalidation=(st["abs_low"] if direction == "BUY"
                              else st["abs_high"]),
                reasons=["follow-through candle held the absorption extreme"],
                remaining_conditions=[
                    f"trigger close {'above' if direction == 'BUY' else 'below'} "
                    "the absorption candle extreme",
                ],
                data_quality=st["data_quality"],
            )
            if sig is not None:
                signals.append(sig)
            # Fall through: this same candle may already be the trigger.
        trigger = (candle.close > st["abs_high"] if direction == "BUY"
                   else candle.close < st["abs_low"])
        if trigger and st["stage"] == 2:
            entry = candle.close
            sl = (st["abs_low"] - 0.1 * atr if direction == "BUY"
                  else st["abs_high"] + 0.1 * atr)
            if abs(entry - sl) > 0:
                tp1, tp2, tp3 = _r_targets(direction, entry, sl)
                sig = self._emit(
                    setup_id=st["setup_id"], level=3, direction=direction,
                    ts=candle.ts, entry=entry, stop_loss=sl,
                    tp1=tp1, tp2=tp2, tp3=tp3,
                    invalidation=(st["abs_low"] if direction == "BUY"
                                  else st["abs_high"]),
                    reasons=[
                        f"trigger close {'above' if direction == 'BUY' else 'below'} "
                        "the absorption candle extreme",
                        "stop beyond the absorption extreme (0.1 ATR buffer)",
                    ],
                    data_quality=st["data_quality"],
                )
                if sig is not None:
                    signals.append(sig)
            self._state[direction] = None
        return signals


# ---------------------------------------------------------------------------
# 4. Failed Breakout / Liquidity Trap
# ---------------------------------------------------------------------------

class FailedBreakoutStrategy(BaseStrategy):
    name = "Failed Breakout / Liquidity Trap"

    def __init__(self, symbol, params=None):
        super().__init__(symbol, params)
        self._reset_state()

    def _reset_state(self):
        # Keyed by TRADE direction (opposite to the failed breakout).
        self._state = {"BUY": None, "SELL": None}

    def on_candle(self, candle) -> list:
        self._record(candle)
        if not self.enabled:
            return []
        signals = []
        for direction in ("BUY", "SELL"):
            if self._state[direction] is not None:
                signals.extend(self._advance(direction, candle))
        for direction in ("BUY", "SELL"):
            if self._state[direction] is None:
                signals.extend(self._detect(direction, candle))
        return signals

    def _detect(self, direction, candle):
        """direction is the trade direction; the breakout that may fail
        is in the opposite direction."""
        prior = self.history[:-1]
        if len(prior) < 3:
            return []
        atr = self._atr()
        swings = self._swings(prior)
        break_kind = "high" if direction == "SELL" else "low"
        candidates = []
        for s in swings:
            if s.kind != break_kind or s.index < len(prior) - 100:
                continue
            # Level must not have been broken already since it formed.
            since = prior[s.index + 1:]
            if direction == "SELL" and since and \
                    max(c.high for c in since) > s.price + 0.1 * atr:
                continue
            if direction == "BUY" and since and \
                    min(c.low for c in since) < s.price - 0.1 * atr:
                continue
            candidates.append(s.price)
        window = prior[-int(self.params["range_bars"]):]
        if len(window) >= 8:
            width = max(c.high for c in window) - min(c.low for c in window)
            if width <= self.params["max_range_atr"] * atr:
                candidates.append(max(c.high for c in window)
                                  if direction == "SELL"
                                  else min(c.low for c in window))
        prev_close = prior[-1].close
        valid = []
        for level in candidates:
            if direction == "SELL":
                broke = candle.high > level and (
                    candle.close > level
                    or candle.high >= level + 0.1 * atr)
                approached = prev_close <= level + 0.25 * atr
            else:
                broke = candle.low < level and (
                    candle.close < level
                    or candle.low <= level - 0.1 * atr)
                approached = prev_close >= level - 0.25 * atr
            if broke and approached:
                valid.append(level)
        if not valid:
            return []
        # First level broken is the one nearest the previous close.
        level = min(valid) if direction == "SELL" else max(valid)
        trap_extreme = candle.high if direction == "SELL" else candle.low
        opp_swings = [s for s in swings if s.kind != break_kind]
        if opp_swings:
            opposite = opp_swings[-1].price
            mss_level = opposite
        else:
            opposite = (min(c.low for c in prior) if direction == "SELL"
                        else max(c.high for c in prior))
            mss_level = opposite
        setup_id = self._setup_id(direction, level, candle.ts)
        self._state[direction] = {
            "stage": 1, "setup_id": setup_id, "level": level,
            "trap_extreme": trap_extreme, "opposite": opposite,
            "mss_level": mss_level, "l1_bar": self._bar, "l2_bar": None,
            "conf_high": None, "conf_low": None,
        }
        broke_side = "above" if direction == "SELL" else "below"
        sig = self._emit(
            setup_id=setup_id, level=1, direction=direction, ts=candle.ts,
            invalidation=trap_extreme,
            reasons=[
                f"price broke {broke_side} level {level:.2f} — trap watch: "
                "breakout may fail",
            ],
            remaining_conditions=[
                f"close back inside {level:.2f} within "
                f"{self.params['trap_bars']} bars (failed acceptance)",
                "opposite displacement trigger",
            ],
        )
        if sig is None:
            self._state[direction] = None
            return []
        signals = [sig]
        # A wick beyond the level that already closes back inside is
        # failed acceptance on this very candle.
        inside = (candle.close < level if direction == "SELL"
                  else candle.close > level)
        if inside:
            signals.extend(self._confirm(direction, candle))
        return signals

    def _confirm(self, direction, candle):
        st = self._state[direction]
        st["stage"] = 2
        st["l2_bar"] = self._bar
        st["conf_high"], st["conf_low"] = candle.high, candle.low
        atr = self._atr()
        zone = ((st["level"] - 0.25 * atr, st["level"])
                if direction == "SELL"
                else (st["level"], st["level"] + 0.25 * atr))
        sig = self._emit(
            setup_id=st["setup_id"], level=2, direction=direction,
            ts=candle.ts, entry_zone=zone,
            stop_loss=(st["trap_extreme"] + 0.1 * atr
                       if direction == "SELL"
                       else st["trap_extreme"] - 0.1 * atr),
            invalidation=st["trap_extreme"],
            reasons=[
                f"failed acceptance: close back inside {st['level']:.2f}",
                f"trap extreme {st['trap_extreme']:.2f} is the invalidation",
            ],
            remaining_conditions=[
                "opposite displacement close beyond the confirmation "
                "candle extreme (or opposite MSS)",
            ],
        )
        return [sig] if sig is not None else []

    def _advance(self, direction, candle):
        st = self._state[direction]
        signals = []
        if st["stage"] == 1:
            if direction == "SELL":
                st["trap_extreme"] = max(st["trap_extreme"], candle.high)
                inside = candle.close < st["level"]
            else:
                st["trap_extreme"] = min(st["trap_extreme"], candle.low)
                inside = candle.close > st["level"]
            if inside and self._bar - st["l1_bar"] <= \
                    int(self.params["trap_bars"]):
                signals.extend(self._confirm(direction, candle))
            elif self._bar - st["l1_bar"] > int(self.params["trap_bars"]):
                self._state[direction] = None  # breakout accepted; no trap
            return signals

        # Stage 2.
        if self._bar - st["l1_bar"] > int(self.params["expiry_bars"]):
            self._state[direction] = None
            return signals
        invalid = (candle.close > st["trap_extreme"] if direction == "SELL"
                   else candle.close < st["trap_extreme"])
        if invalid:
            self._state[direction] = None
            return signals
        if direction == "SELL":
            st["trap_extreme"] = max(st["trap_extreme"], candle.high)
        else:
            st["trap_extreme"] = min(st["trap_extreme"], candle.low)
        if self._bar <= st["l2_bar"]:
            return signals
        if direction == "SELL":
            trigger = (self._is_displacement(candle, "SELL")
                       and candle.close < st["conf_low"]) or \
                      (candle.close < candle.open
                       and candle.close < st["mss_level"])
        else:
            trigger = (self._is_displacement(candle, "BUY")
                       and candle.close > st["conf_high"]) or \
                      (candle.close > candle.open
                       and candle.close > st["mss_level"])
        if trigger:
            atr = self._atr()
            entry = candle.close
            sl = (st["trap_extreme"] + 0.1 * atr if direction == "SELL"
                  else st["trap_extreme"] - 0.1 * atr)
            risk = abs(entry - sl)
            if risk > 0:
                sign = 1.0 if direction == "BUY" else -1.0
                midpoint = (st["level"] + st["opposite"]) / 2.0
                if abs(midpoint - entry) > risk and \
                        (midpoint - entry) * sign > 0:
                    tp1 = midpoint
                    tp1_reason = "TP1 at the opposite-side range midpoint"
                else:
                    tp1 = entry + sign * risk
                    tp1_reason = "TP1 at 1R (range midpoint inside 1R)"
                sig = self._emit(
                    setup_id=st["setup_id"], level=3, direction=direction,
                    ts=candle.ts, entry=entry, stop_loss=sl,
                    tp1=tp1, tp2=entry + sign * 2 * risk,
                    tp3=entry + sign * 3 * risk,
                    invalidation=st["trap_extreme"],
                    reasons=[
                        "opposite displacement trigger after the trap",
                        tp1_reason,
                        "stop beyond the trap extreme (0.1 ATR buffer)",
                    ],
                )
                if sig is not None:
                    signals.append(sig)
            self._state[direction] = None
        return signals


ALL_STRATEGIES = [
    LiquiditySweepMSSStrategy,
    BreakoutRetestStrategy,
    AbsorptionReversalStrategy,
    FailedBreakoutStrategy,
]
