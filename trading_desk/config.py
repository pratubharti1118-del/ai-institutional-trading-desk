"""Static configuration: sessions, instruments, strategy defaults.

Everything here is plain data. Parameter defaults are starting points
for backtesting, NOT claims about performance — each strategy must be
validated independently (in-sample, out-of-sample, walk-forward)
before any probability or quality statement is made about it. See
``MIN_SAMPLE_FOR_PROBABILITY``.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

# Trading sessions in UTC as (start_hour_inclusive, end_hour_exclusive).
# Each session is treated separately everywhere in this project (session
# highs/lows, volume profiles) — sessions are never mixed into one pool.
SESSIONS_UTC: dict[str, tuple[int, int]] = {
    "Asia": (0, 8),
    "London": (8, 13),
    "NewYork": (13, 21),
}

# Minimum number of closed, honestly-recorded samples before any
# probability / win-rate statement may be attached to a strategy.
# Below this, reports must say "insufficient sample" instead of a number.
MIN_SAMPLE_FOR_PROBABILITY = 100

# Instrument registry. ``orderflow_quality`` is the honest label for
# aggressor buy/sell data on that source: Binance/Bybit publish real
# trade prints; Exness MT5 gold provides broker tick counts only, which
# are NOT exchange order flow.
INSTRUMENTS: dict[str, dict[str, Any]] = {
    "BTCUSDT": {
        "symbol": "BTCUSDT",
        "asset_class": "crypto_perpetual",
        "primary_source": "binance_futures_public_rest",
        "secondary_source": "bybit_linear_public_rest",
        "orderflow_quality": "REAL",
        "volume_semantics": "exchange traded base-asset volume",
        "timeframes_minutes": [60, 15, 5, 1],
    },
    "XAUUSD": {
        "symbol": "XAUUSD",
        "asset_class": "spot_metal_cfd",
        "primary_source": "exness_mt5_terminal",
        "secondary_source": "csv_replay",
        "orderflow_quality": "UNAVAILABLE",
        "volume_semantics": (
            "broker tick count (tick_volume); not exchange volume "
            "and not aggressor order flow"
        ),
        "timeframes_minutes": [60, 15, 5, 1],
    },
}

# Default parameters per strategy. Keys are the canonical strategy names
# used in Signal.strategy. Timeframes follow the project plan:
# 1H context / 15M structure / 5M setup / 1M optional refinement.
# ``risk_reward_targets`` are multiples of initial risk for tp1/tp2/tp3.
DEFAULT_PARAMS: dict[str, dict[str, Any]] = {
    "liquidity_sweep_mss_fvg": {
        "context_timeframe_minutes": 60,
        "structure_timeframe_minutes": 15,
        "setup_timeframe_minutes": 5,
        "pivot_length": 2,
        "sweep_lookback_candles": 48,
        "equal_level_tolerance_atr": 0.10,
        "displacement_mult": 1.5,
        "displacement_lookback": 10,
        "mss_timeout_candles": 12,
        "fvg_retest_timeout_candles": 24,
        "stop_buffer_atr": 0.10,
        "risk_reward_targets": [1.0, 2.0, 3.0],
        "min_quality_score": 0.0,
    },
    "breakout_retest": {
        "context_timeframe_minutes": 60,
        "structure_timeframe_minutes": 15,
        "setup_timeframe_minutes": 5,
        "pivot_length": 2,
        "range_lookback_candles": 48,
        "breakout_displacement_mult": 1.5,
        "displacement_lookback": 10,
        "retest_timeout_candles": 24,
        "retest_tolerance_atr": 0.10,
        "stop_buffer_atr": 0.10,
        "risk_reward_targets": [1.0, 2.0, 3.0],
        "min_quality_score": 0.0,
    },
    "orderflow_absorption": {
        "context_timeframe_minutes": 60,
        "structure_timeframe_minutes": 15,
        "setup_timeframe_minutes": 5,
        "pivot_length": 2,
        "absorption_threshold": 0.60,
        "delta_lookback_candles": 12,
        "atr_period": 14,
        # Real aggressor delta is required for a full-quality signal;
        # sources without it (broker gold) must degrade the
        # data_quality label instead of faking delta from tick counts.
        "require_real_delta": True,
        "confirmation_timeout_candles": 6,
        "stop_buffer_atr": 0.10,
        "risk_reward_targets": [1.0, 2.0, 3.0],
        "min_quality_score": 0.0,
    },
    "failed_breakout_trap": {
        "context_timeframe_minutes": 60,
        "structure_timeframe_minutes": 15,
        "setup_timeframe_minutes": 5,
        "pivot_length": 2,
        "range_lookback_candles": 48,
        "trap_timeout_candles": 6,
        "reclaim_displacement_mult": 1.2,
        "displacement_lookback": 10,
        "stop_buffer_atr": 0.10,
        "risk_reward_targets": [1.0, 2.0, 3.0],
        "min_quality_score": 0.0,
    },
}


def session_for(ts: datetime) -> str | None:
    """Return the session name containing ``ts`` (UTC), or None.

    Hours 21:00-24:00 UTC belong to no named session here and return
    None. Naive datetimes are assumed to be UTC.
    """
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    hour = ts.astimezone(timezone.utc).hour
    for name, (start, end) in SESSIONS_UTC.items():
        if start <= hour < end:
            return name
    return None
