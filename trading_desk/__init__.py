"""AI Institutional Trading Desk — core data/structure package.

Alert-only research tooling for BTCUSDT (Binance/Bybit) and XAUUSD
(Exness MT5). This package contains NO order-execution code: it loads
market data, aggregates candles, detects market structure and order-flow
features, and describes signals as data. Deciding what to do with a
signal is entirely the human operator's job.

Submodules:
    models      -- Candle / Tick / AggTrade / Signal dataclasses
    config      -- sessions, instruments, per-strategy default parameters
    aggregation -- UTC-aligned higher-timeframe candle aggregation
    adapters    -- Binance / Bybit / CSV replay / MT5 (gold) data sources
    structure   -- swings, ATR, FVGs, displacement, sweeps, BOS/CHoCH/MSS
    orderflow   -- delta / CVD, absorption, session volume profile

Standard library only. No API keys or secrets are needed anywhere here:
the crypto adapters use public REST endpoints, and the MT5 adapter uses
the operator's already-logged-in local terminal.
"""

__version__ = "2.0.0"

__all__ = [
    "models",
    "config",
    "aggregation",
    "adapters",
    "structure",
    "orderflow",
    "agents",
    "storage",
    "paper",
    "runtime",
]
