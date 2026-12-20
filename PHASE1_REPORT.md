# AI Institutional Trading Desk — Phase 1 Report

Date: 20 December 2026 · Status: **alert-only, no order execution anywhere**
Project: `ai-trading-desk/` (Python 3 standard library only — runs on a
Windows laptop with just Python installed, no pip packages needed)

## Kya banaya gaya (what was built)

- **docs/ARCHITECTURE.md** — BTC bot, Gold bot, Master Controller (sirf
  dedupe/risk/health/priority, kabhi cross-strategy confirmation nahi),
  data-flow, Windows deployment + auto-start options, credentials kahan
  lagenge, stdlib-only deviation + Next.js/Node/Postgres migration path,
  honest limitations.
- **docs/STRATEGY_SPECS.md** — 4 independent strategies ke exact,
  mathematical, testable v1 rules: (1) Liquidity Sweep + MSS + FVG Retest,
  (2) Breakout + Retest, (3) Order Flow Absorption Reversal,
  (4) Failed Breakout / Liquidity Trap. L1/L2/L3 transitions, entry/SL/
  TP1-3/invalidation, parameters, assumptions. Absorption me saaf likha
  hai: BTC par real aggressor volume (exchange trades), Gold par sirf
  broker tick volume (estimated) — data na ho to strategy signal nahi
  deti, guess nahi karti.
- **Code (`trading_desk/`, ~4,300 lines):** candle/tick/trade models,
  1m→5m/15m/1H aggregation (no look-ahead), Binance public REST
  (klines + aggTrades, no key) + Bybit public klines + MT5 Gold adapter
  (Windows-only, Linux par safely import hota hai) + CSV replay,
  feed-health tracking, market-structure primitives (swings HH/HL/LH/LL,
  BOS/CHoCH/MSS, equal highs/lows, PDH/PDL, Asia/London/NY session
  highs/lows, FVG, displacement, sweep, delta/CVD, per-session volume
  profile POC/VAH/VAL), 4 strategy state machines (L1/L2/L3, dedupe),
  backtest/replay engine (next-open fill, SL-first, spread/commission/
  slippage/funding costs, full metrics, in-sample/out-of-sample +
  walk-forward, `INSUFFICIENT HISTORICAL DATA` below 100 trades), risk
  manager (daily loss, max open, consecutive losses, duplicate exposure,
  spread filter, emergency stop — loss ke baad risk kabhi nahi badhta),
  Master Controller + Telegram formatter/sender (env vars
  `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID`, dry-run default), read-only
  local dashboard (stdlib http.server), CLI: `demo`, `backtest --csv`,
  `live-btc`, `dashboard`.
- **README.md** — Hinglish me Windows laptop setup steps.

## Kya verify kiya gaya (what was verified)

- **Tests: 80 tests, sab pass** (`python -m unittest discover -s tests`
  → `Ran 80 tests ... OK`). Coverage: structure primitives, aggregation
  no-look-ahead, har strategy ka L1→L2→L3 synthetic labelled candles par,
  backtest metrics math, risk blocks, dedupe, Telegram formatting, CSV
  replay, MT5 guarded import.
- **Demo chala:** synthetic labelled data par 16 signals, 5 L3, chaaron
  strategies L1/L2/L3 tak gayi, dry-run alerts print hue, backtest
  mechanics dikhe — har jagah `SYNTHETIC DEMO DATA` aur
  `INSUFFICIENT HISTORICAL DATA` label ke saath. Ye performance nahi hai.
- **Live Binance fetch — asli result:** `fapi.binance.com` aur
  `api.binance.com` ne **HTTP 451 (geo-restricted)** diya, Bybit ne 403.
  Lekin Binance ka public spot mirror `data-api.binance.vision` kaam
  kiya — real BTCUSDT klines + aggTrades mile. Adapter ab 403/451 par
  khud spot mirror par fallback karta hai aur screen par saaf likhta hai
  `Data source: binance-SPOT mirror...` (spot ≠ futures, ye hamesha
  dikhna chahiye). `live-btc --once` end-to-end chala: 200 real candles,
  ek asli L1 Setup Forming alert (dry-run) bana. **Dhyaan dein: yehi
  geo-block laptop par bhi aa sakta hai** — isliye source line check
  karna zaroori hai, aur futures-specific data (funding, liquidation)
  mirror par nahi milta.
- **Dashboard smoke test pass** (page serve + render), **backtest CLI**
  synthetic CSV par costs + IS/OOS ke saath chala.
- Code me koi secret, koi order-place karne wala path nahi hai (grep se
  verify kiya). Telegram token sirf environment variable se padha jata
  hai, kabhi log nahi hota.

## Kya abhi NAHI hua (not yet done)

- **Gold live feed test nahi hua** — MT5 adapter code ready hai lekin
  Exness terminal sirf Pratiksha ke laptop par chalega; yahan test
  possible nahi tha.
- **Telegram real send test nahi hua** — bot token abhi hai hi nahi;
  formatter + dry-run verified hai.
- **Koi strategy profitable sabit nahi hui.** Abhi tak koi real
  historical backtest nahi chala (data hi nahi mila). Win rate kahin
  invent nahi kiya gaya; sample < 100 par system
  `INSUFFICIENT HISTORICAL DATA` hi dikhayega.
- Phase 5 chart overlays (footprint, volume profile chart, entry/SL/TP
  drawing) nahi bane — dashboard v1 read-only status page hai.
- Phase 6 paper trading aur Phase 7 execution shuru nahi hue; execution
  ke liye alag se explicit authorization lagegi.
- WebSocket streaming nahi hai (stdlib me WS client nahi hota) — v1 REST
  polling hai, latency seconds me hai; scalping ke liye nahi hai.
- Liquidation/order-book data, BTC-Gold correlation sizing, trade
  management alerts (TP/SL hit, break-even) abhi core me nahi hain.

## Pratiksha se next kya chahiye (exactly)

1. **Telegram bot banana** (phone par @BotFather se, 2 minute) — token
   chat me **mat bhejna**; laptop par environment variable me dalega,
   steps README me hain. Chat ID nikalne me hum guide karenge.
2. **Laptop par:** Python install karke project copy karna, phir
   `python -m trading_desk demo` aur `live-btc` chalakar output batana
   (khaas karke `Data source:` wali line — futures mila ya spot mirror).
3. **Exness MT5:** laptop par MT5 terminal install + apne account se
   login (password chat me kabhi nahi), XAUUSD symbol chart me add
   karna; phir `MetaTrader5` package install karke Gold feed test hoga.
4. **Historical Gold data ka decision:** backtest ke liye XAUUSD ka purana
   data chahiye — options: MT5 terminal se history export (broker ka
   apna data, sabse sahi), ya koi CSV source. BTC ka historical data
   Binance public archive se mil sakta hai (geo-block ke bawjud mirror/
   archive check karna hoga).
5. Uske baad: real data par har strategy ka alag backtest +
   out-of-sample test, phir paper trading. Tab tak koi alert trade
   lene ke liye nahi hai — ye sirf monitoring system hai.
