# AI Institutional Trading Desk — System Architecture

> **Status:** Phase 1–4 core (v1). Alert-only. No automatic order execution.
> **Instruments:** BTCUSDT and XAUUSD (Gold), configured independently.
> **Runtime (v1):** Python 3.11+, standard library only. See
> [Deviation: stdlib-only Python](#deviation-stdlib-only-python-v1) for why this
> differs from the preferred Next.js / Node / PostgreSQL stack and how we
> migrate later.
> **Companion document:** [`STRATEGY_SPECS.md`](STRATEGY_SPECS.md) defines the
> exact, testable rules every strategy engine must implement. This document
> defines how the pieces fit together; that document defines what counts as a
> signal.

---

## 1. Design principles (non-negotiable)

These come from the project standing rules and override convenience:

1. **Strategy-first, not indicator soup.** There are exactly four predefined,
   independent strategy engines. No extra indicator may silently become a
   fifth strategy or a hidden filter.
2. **Strategy independence.** One valid strategy **never** waits for another
   strategy's confirmation. If Strategy 1 reaches Level 3, it alerts even if
   Strategies 2–4 see nothing. Cross-strategy agreement may be *displayed*
   for information, but it must never gate, delay, upgrade, or downgrade a
   signal.
3. **Alert-only.** v1 has **no order-execution path at all** — no exchange
   order endpoint, no MT5 `order_send`, no code branch that could place a
   trade. Execution is Phase 7 and requires separate, explicit authorization
   after forward (paper) testing.
4. **No invented numbers.** Win rates, probabilities, and performance figures
   are only ever computed from stored backtest/paper/live records. Below the
   configured sample threshold the system prints
   `INSUFFICIENT HISTORICAL DATA` (see `STRATEGY_SPECS.md` §9).
5. **Data honesty.** BTC exchange order flow and Gold broker tick volume are
   different things and are labelled differently everywhere (alerts,
   dashboard, backtest reports). Estimated data is labelled `ESTIMATED`;
   absent data produces a data-unavailable state, never a fabricated signal.
6. **No look-ahead, no repainting.** A swing point is only usable after it is
   confirmed (pivot length 2 ⇒ confirmed 2 bars later). Backtest fills happen
   at the next candle open after a Level 3 trigger. See `STRATEGY_SPECS.md`.
7. **Secrets never live in chat or code.** Tokens and logins are supplied
   through environment variables or the MT5 terminal on the user's own laptop
   (see §8). Nothing secret is committed, printed in logs, or sent in chat.
8. **Never increase risk after losses.** Risk limits can only block or reduce
   alerts; no martingale, no recovery sizing, anywhere in the system.

---

## 2. System overview

The desk is **two independent bots** plus a thin **Master Controller** that
coordinates notifications and safety, plus a read-only dashboard.

| Component | Instrument | Data source (v1) | Needs credentials? |
|---|---|---|---|
| **BTC Bot** | BTCUSDT | Binance public REST (klines, aggTrades); Bybit public REST as alternative/fallback source | **No** — public market data needs no API key |
| **Gold Bot** | XAUUSD | Exness MetaTrader 5 terminal running on the user's Windows laptop (via the optional `MetaTrader5` Python package) | Yes — MT5 terminal must be installed and logged in **on the laptop** |
| **Master Controller** | Both | Receives signals from both bots | No (Telegram credentials only for sending) |
| **Telegram notifier** | Both | Telegram Bot API over HTTPS | Yes — bot token + chat ID via environment variables |
| **Dashboard** | Both | Local HTTP server, read-only v1 | No (localhost only) |

Each bot runs the **same four strategy engines** against its own instrument
configuration (timeframes, session windows, cost model, risk limits are
configured per instrument — BTC and Gold are never forced to share settings).

### 2.1 BTC Bot (BTCUSDT — Binance / Bybit public data)

- Fetches closed candles (klines) for 1H / 15M / 5M (and 1M if enabled) from
  Binance public REST endpoints. Bybit public REST is the documented
  alternative source; the adapter boundary (§5) keeps the rest of the system
  source-agnostic.
- Fetches aggregate trades (Binance `aggTrades`) for order-flow analysis. Each
  aggregate trade carries a **buyer-maker flag**: if the buyer was the maker,
  the aggressor was the seller, and vice versa. This is *real* aggressor
  buy/sell volume from an exchange — the only instrument in this system that
  has it.
- **No API key is required or used** for this public data. Optional exchange
  keys are explicitly *not* needed in v1 and must not be requested for it.
- Polling model: REST polling on candle close (see limitations, §10).

### 2.2 Gold Bot (XAUUSD — Exness MT5)

- Reads candles and ticks from the **Exness MT5 terminal installed and logged
  in on the user's Windows laptop**, through the optional `MetaTrader5` pip
  package. The terminal holds the login; the bot never sees or stores the
  account password.
- Gold volume from MT5 is **broker tick volume** (number of price updates),
  **not** exchange traded volume and **not** aggressor buy/sell volume. Every
  surface that shows it must label it as broker tick volume / `ESTIMATED`.
- If the terminal is closed, logged out, or the `MetaTrader5` package is not
  installed, the Gold Bot reports a **data-unavailable / unhealthy** state.
  It must not fall back to invented data or to another instrument's data.
- Spread comes from the broker feed and is part of the Gold cost model.

### 2.3 Master Controller — coordination only, never confirmation

The Master Controller sits between the two bots and the notifier/dashboard.
Its complete list of responsibilities is:

1. **Deduplication** — the same setup (same `setup_id`, or same instrument +
   strategy + level + direction within the dedupe window) is notified once.
   Repeated scans of unchanged state produce no repeated alerts.
2. **Risk conflicts** — enforce desk-level limits before an L3 alert is
   presented as actionable: max risk per trade, max daily loss, max open
   (alerted, unresolved) positions, max consecutive losses, duplicate
   exposure (e.g. two strategies alerting the same direction on the same
   instrument at effectively the same entry), BTC/Gold correlation caution,
   spread/slippage/feed-failure protection, and the emergency stop.
   A blocked alert is still recorded and shown as blocked with the reason —
   it is never silently deleted, and blocking never edits the strategy's own
   signal.
3. **Health monitoring** — per-bot/per-feed heartbeat: last successful data
   fetch, candle freshness, adapter errors, MT5 terminal state. Stale or
   failed feeds are surfaced on the dashboard and, for meaningful changes,
   via Telegram.
4. **Notification priority** — ordering/batching so that an L3
   (Trade Activated) alert is never buried under L1 noise; L1/L2/L3 are
   visually distinct, and only meaningful state changes notify.

**Explicitly out of scope for the Master Controller:**

- ❌ Cross-strategy confirmation (requiring Strategy A + B to agree).
- ❌ Cross-instrument confirmation (requiring BTC and Gold to agree).
- ❌ Modifying entries, stop losses, or targets computed by a strategy.
- ❌ Placing, modifying, or closing any order (no execution path exists).

If two strategies independently alert in opposite directions on the same
instrument, both alerts stand as independent strategy outputs; the controller
may flag the conflict under risk/duplicate-exposure rules, but it must not
pick a "winner" by confirmation logic.

---

## 3. Data-flow diagram

```text
  PUBLIC / LOCAL DATA SOURCES
  ┌────────────────────────────┐        ┌──────────────────────────────┐
  │ Binance public REST        │        │ Exness MT5 terminal          │
  │  - klines 1H/15M/5M(/1M)   │        │  (user's Windows laptop,     │
  │  - aggTrades (buyer-maker) │        │   logged in by the user)     │
  │ Bybit public REST (alt.)   │        │  - XAUUSD candles / ticks    │
  │  - klines                  │        │  - broker tick volume only   │
  └─────────────┬──────────────┘        └──────────────┬───────────────┘
                │  no API key needed                   │  optional
                │                                      │  MetaTrader5 pkg
                ▼                                      ▼
  ┌────────────────────────────┐        ┌──────────────────────────────┐
  │ adapters.py                │        │ adapters.py                  │
  │  Binance / Bybit / CSV /   │        │  MT5 adapter                 │
  │  synthetic-demo adapters   │        │  (data-unavailable state     │
  └─────────────┬──────────────┘        │   if terminal absent)        │
                │  normalised          └──────────────┬───────────────┘
                │  Candle / Trade                     │  normalised
                ▼                                     ▼
  ┌────────────────────────────────────────────────────────────────────┐
  │ aggregation.py — build/align 1H · 15M · 5M (/1M) candle series     │
  │ structure.py   — swings (confirmed, no look-ahead), BOS/MSS,       │
  │                  liquidity pools, PDH/PDL, sessions, FVG           │
  │ orderflow.py   — aggressor buy/sell volume, delta, absorption      │
  │                  inputs; ESTIMATED/absent labelling for Gold       │
  └──────────────────────────────┬─────────────────────────────────────┘
                                 │  per-instrument market state
              ┌──────────────────┴──────────────────┐
              ▼                                     ▼
  ┌────────────────────────┐            ┌────────────────────────┐
  │ BTC BOT  (BTCUSDT)     │            │ GOLD BOT (XAUUSD)      │
  │ strategies.py          │            │ strategies.py          │
  │  S1 Sweep+MSS+FVG      │            │  S1 Sweep+MSS+FVG      │
  │  S2 Breakout+Retest    │            │  S2 Breakout+Retest    │
  │  S3 Absorption         │            │  S3 Absorption         │
  │     (real aggTrades)   │            │     (tick vol = EST.;  │
  │  S4 Failed Breakout    │            │      may be no-signal) │
  │  each strategy fully   │            │  each strategy fully   │
  │  independent           │            │  independent           │
  └───────────┬────────────┘            └───────────┬────────────┘
              │  Signal L1/L2/L3                    │  Signal L1/L2/L3
              └──────────────────┬──────────────────┘
                                 ▼
  ┌────────────────────────────────────────────────────────────────────┐
  │ controller.py — MASTER CONTROLLER                                  │
  │  dedupe · risk conflicts (risk.py) · health · notification         │
  │  priority                                                          │
  │  NEVER cross-strategy / cross-instrument confirmation              │
  └───────────────┬───────────────────────────────┬────────────────────┘
                  │                               │
                  ▼                               ▼
  ┌──────────────────────────┐      ┌────────────────────────────────┐
  │ telegram.py              │      │ dashboard.py                   │
  │  formatter + sender      │      │  read-only local web page      │
  │  dry-run by default      │      │  http://127.0.0.1:8765         │
  │  (prints instead of      │      │  status, signals, health       │
  │   sending w/o creds)     │      └────────────────────────────────┘
  └──────────────────────────┘

  OFFLINE PATH (same strategy code, historical data):
  CSV candles ──► adapters.py ──► aggregation/structure/orderflow ──►
  strategies.py ──► backtest.py (next-open fills, SL-first, costs:
  spread/commission/slippage/funding for BTC) ──► metrics report
  (INSUFFICIENT HISTORICAL DATA below sample threshold)

  DEMO PATH: demo.py feeds clearly-labelled SYNTHETIC candles through the
  same pipeline so the whole system can be exercised with no network,
  no credentials, and no real market data.
```

Key property of this flow: **live, backtest, replay, and demo all run the
identical strategy code** (`strategies.py`) on normalised candles. Only the
adapter feeding them differs. This is what makes backtest results meaningful
for the live alert logic, and it is why adapters must never leak
source-specific quirks past their boundary.

---

## 4. Signal lifecycle (summary)

Full definitions are in `STRATEGY_SPECS.md`. Architecturally:

- **L1 — Setup Forming:** context/structure conditions are in place; no entry
  trigger yet. Informational.
- **L2 — Setup Confirmed / Pre-Entry:** the confirming event happened (e.g.
  MSS after a sweep, displacement through a level); the system is waiting for
  the final trigger (e.g. FVG retest). Entry/SL/TP are computed and shown.
- **L3 — Trade Activated:** the exact trigger condition fired on a closed
  candle. Only L3 is ever labelled "activated". An untriggered setup must
  never be labelled activated.
- Every state transition, expiry, and invalidation is recorded with the
  signal's `setup_id`, strategy name + version, and parameter set, so any
  alert can be audited and replayed later.
- Telegram notifies only on **meaningful state change** (new L1, L1→L2,
  L2→L3, invalidation, expiry, health change), never on every scan tick.

---

## 5. Component boundaries (package layout)

```text
ai-trading-desk/
├── README.md                  # setup guide (Hinglish-friendly)
├── docs/
│   ├── ARCHITECTURE.md        # this file
│   └── STRATEGY_SPECS.md      # exact strategy rules
├── trading_desk/
│   ├── __init__.py
│   ├── __main__.py            # CLI entry: demo / dashboard / live-btc /
│   │                          #   backtest subcommands
│   ├── models.py              # Candle, Trade, Signal, enums, result types
│   ├── config.py              # per-instrument + per-strategy config,
│   │                          #   env-var reading (secrets), defaults
│   ├── aggregation.py         # timeframe aggregation / alignment
│   ├── adapters.py            # Binance, Bybit, MT5, CSV, synthetic data
│   ├── structure.py           # swings, BOS/MSS, liquidity, FVG, sessions
│   ├── orderflow.py           # aggressor volume, delta, absorption inputs
│   ├── strategies.py          # the 4 independent strategy state machines
│   ├── backtest.py            # replay engine, fills, costs, metrics
│   ├── risk.py                # risk limits & conflict checks
│   ├── telegram.py            # alert formatting + sending (dry-run default)
│   ├── controller.py          # Master Controller: dedupe, health, priority
│   ├── dashboard.py           # read-only local dashboard (stdlib http)
│   └── demo.py                # synthetic-data end-to-end demonstration
└── tests/                     # unittest suite (stdlib unittest)
```

### Boundary rules

| Module | Owns | Must never |
|---|---|---|
| `models.py` | Plain data types (`Candle`, `Trade`, `Signal`, direction/level enums, backtest result types). No I/O, no logic beyond validation. | Fetch data, format messages, know about Telegram/MT5. |
| `config.py` | All defaults and per-instrument/per-strategy parameters; reading `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` from environment variables. | Hard-code any secret; contain strategy logic. |
| `aggregation.py` | Building higher-timeframe candles from lower ones, aligning series by timestamp, closed-candle-only guarantees. | Invent candles for gaps without flagging them; use a partial (unclosed) candle as if closed. |
| `adapters.py` | Talking to Binance/Bybit REST, MT5, CSV files, synthetic generator; normalising everything into `models` types; reporting data-unavailable honestly. | Contain strategy decisions; hide feed failures behind stale data presented as fresh. |
| `structure.py` | Pure functions over candle series: confirmed swing pivots, BOS/MSS detection, equal highs/lows, PDH/PDL, session windows, FVG detection, ATR/displacement helpers. | Look ahead (use unconfirmed pivots or future candles); keep hidden state between calls. |
| `orderflow.py` | Aggressor buy/sell volume and delta from BTC aggTrades; absorption measurements; explicit `ESTIMATED` / unavailable labelling for Gold tick volume. | Present Gold tick volume as exchange order flow; fabricate buy/sell split when absent. |
| `strategies.py` | The four independent L1→L2→L3 state machines exactly as specified in `STRATEGY_SPECS.md`; entry/SL/TP/invalidation computation. | Read another strategy's state; perform I/O; place orders. |
| `backtest.py` | Historical replay through the same strategy code; next-candle-open fills; SL-first same-candle rule; spread/commission/slippage/funding costs; metrics + sample-size honesty. | Use future data; report a win rate below the sample threshold; tune parameters silently. |
| `risk.py` | Desk-level limits: per-trade risk, daily loss, open positions, consecutive losses, duplicate exposure, correlation caution, spread/feed protection, emergency stop. | Increase risk after losses; modify a strategy's entry/SL/TP. |
| `telegram.py` | Formatting alerts (all required signal fields) and sending via Bot API; **dry-run (print) when credentials are absent**. | Send duplicates (controller dedupes first); include secrets in messages/logs. |
| `controller.py` | Master Controller: dedupe, risk-conflict gating via `risk.py`, health tracking, notification priority. | Cross-strategy/cross-instrument confirmation; order execution. |
| `dashboard.py` | Read-only local status page (stdlib `http.server`) on `127.0.0.1:8765`. | Accept control actions in v1 (no start/stop/trade buttons); bind to non-localhost interfaces by default. |
| `demo.py` | Deterministic synthetic candles, clearly labelled `SYNTHETIC`, exercising the full pipeline offline. | Present synthetic results as market performance. |
| `__main__.py` | CLI wiring only: parse subcommand, build config/adapters, run. | Contain business logic. |

**Dependency direction:** `models` ← `config`/`aggregation`/`structure`/
`orderflow` ← `strategies` ← `backtest`/`controller` ← `telegram`/
`dashboard`/`__main__`. Lower layers never import higher layers. This keeps
the strategy engines unit-testable with plain candle lists — no network, no
credentials, no clock dependence beyond candle timestamps.

---

## 6. Timeframes and sessions (architectural view)

- **1H** — context (bias, major liquidity, PDH/PDL relationship).
- **15M** — structure (swings, MSS/BOS, liquidity pools).
- **5M** — setup/trigger timeframe for most entries.
- **1M** — optional refinement only where a strategy spec explicitly allows
  it; never required for a signal to exist.
- Each strategy declares which timeframes it needs (`STRATEGY_SPECS.md`);
  the aggregation layer supplies exactly those.
- Sessions (UTC, configurable): **Asia 00:00–08:00, London 08:00–13:00,
  New York 13:00–21:00**. Session volume profiles, where shown, stay
  separate per session — never merged into one profile.
- BTC and Gold may use different session emphasis and parameters; config is
  per instrument.

---

## 7. Deployment: Windows laptop + auto-start

**Target:** the user's Windows laptop, running in the background, starting
automatically. Cloud deployment is a later option, not v1.

### 7.1 Baseline (manual start)

```powershell
python -m trading_desk live-btc      # BTC alerts (dry-run print w/o Telegram creds)
python -m trading_desk dashboard     # then open http://127.0.0.1:8765
```

The Gold bot additionally requires the Exness MT5 terminal to be open and
logged in on the same laptop (see §8).

### 7.2 Auto-start options (in order of simplicity)

1. **Startup folder** — a shortcut (or a small `.bat` file) in
   `shell:startup` that launches the bot when the user logs in. Simplest;
   runs only while logged in; console window visible unless minimised.
2. **Task Scheduler** — a task triggered "At log on" (or "At startup" with
   stored credentials), set to restart on failure, with output redirected to
   a log file. Recommended v1 choice: survives crashes via restart policy,
   no extra software, easy to disable.
3. **NSSM / Windows Service (later)** — wrap the Python process as a proper
   Windows service via NSSM (or equivalent) so it runs before login and
   restarts automatically. Deferred: more moving parts, admin rights, and
   the MT5 terminal still needs an interactive logged-in session for Gold —
   so a pre-login service helps BTC only. Revisit when/if the desk moves to
   an always-on machine or cloud.

### 7.3 Operational notes

- **Laptop sleep = bot asleep.** If the laptop sleeps/hibernates or loses
  network, polling stops; on wake, the controller must detect the gap via
  candle timestamps and report feed staleness rather than acting on old
  candles as if fresh.
- Logs go to local files; secrets are never written to logs.
- The dashboard binds to `127.0.0.1` only — it is not exposed to the home
  network or internet in v1.
- One process per bot (BTC, Gold) plus controller/dashboard may run in a
  single process in v1; the module boundaries above keep a later split into
  separate processes/services mechanical.

---

## 8. What needs the user's credentials / laptop

Nothing in this section is ever sent in chat, pasted into code, or committed
to a repository.

| Item | Needed for | How it is supplied | Needed in v1? |
|---|---|---|---|
| Telegram bot token | Sending alerts | Environment variable `TELEGRAM_BOT_TOKEN` on the laptop | Only to actually send; without it, alerts print in dry-run mode |
| Telegram chat ID | Addressing alerts | Environment variable `TELEGRAM_CHAT_ID` on the laptop | Same as above |
| Exness MT5 login | Gold (XAUUSD) data | User logs in **inside the MT5 terminal** on her laptop; the bot reads from the terminal and never sees the password | Only for the Gold bot |
| `MetaTrader5` pip package | Python ↔ MT5 bridge | `pip install MetaTrader5` on the laptop (optional dependency; the only non-stdlib package, Gold only) | Only for the Gold bot |
| Binance / Bybit API keys | — | — | **Not needed.** Public market data (klines, aggTrades) requires no key. Do not create keys for v1. |
| Python 3.11+ | Everything | Installed from python.org, "Add python.exe to PATH" ticked | Yes |

Environment variables are set on the laptop (e.g. via Windows Settings →
Environment Variables, or in the PowerShell session that launches the bot).
The code reads them via `config.py`; absent values mean dry-run, not a crash
and not a prompt to paste secrets anywhere.

---

## 9. Deviation: stdlib-only Python (v1)

**Preferred stack (project prompt):** Next.js/TypeScript frontend,
Node/TypeScript backend, Python analytics, PostgreSQL.

**v1 reality:** a single Python 3 codebase using **only the standard
library** (`urllib`, `http.server`, `json`, `csv`, `dataclasses`,
`unittest`, …), with the optional `MetaTrader5` package as the sole
exception for the Gold feed.

**Rationale:**

1. **Testability first.** The highest-risk part of this project is strategy
   correctness (no look-ahead, exact triggers, honest backtests). A stdlib
   core lets every rule in `STRATEGY_SPECS.md` be unit- and replay-tested
   immediately, with zero dependency installation on the user's laptop.
2. **Runs on her laptop today.** Python + this folder is the entire install.
   No Node toolchain, no database server, no build step, no `npm install`
   failure modes on a home Windows machine.
3. **Alert-only scope fits.** v1 needs polling, state machines, a formatter,
   and a read-only status page — none of which need a web framework or a
   database yet. Signal/history storage can start as local files.
4. **MT5 is Python-native.** The Gold bridge (`MetaTrader5`) is a Python
   package; a Node backend would need a Python sidecar for Gold anyway.

**Migration path (when the desk outgrows v1):**

1. Keep `strategies.py`, `structure.py`, `orderflow.py`, and `backtest.py`
   as the **Python analytics core** — they are pure functions over normalised
   candles and port/wrap cleanly behind an API.
2. Introduce **PostgreSQL** for signal history, backtest runs, and paper
   results once file storage becomes the bottleneck (schema mirrors
   `models.py`: signals with `setup_id`, strategy version, params, outcome).
3. Add a **Node/TypeScript service** for WebSocket market-data ingestion
   (replacing REST polling, §10) and notification fan-out, calling the
   Python core for strategy evaluation.
4. Build the **Next.js dashboard** (chart overlays = Phase 5) against that
   service; the stdlib dashboard is retired at that point.
5. Each step is independently shippable; strategy logic and its tests are
   never rewritten just to change the surrounding stack.

This deviation is deliberate and documented here per the standing rules; it
changes the *plumbing*, not the strategy rules, safety rules, or honesty
rules.

---

## 10. Honest limitations (v1)

Read this before trusting any alert:

1. **REST polling latency.** v1 polls public REST endpoints instead of
   streaming WebSockets. Data can lag the exchange by seconds, and alerts
   fire on candle close + poll interval — not tick-by-tick. For 5M/15M
   structure strategies this is acceptable; it is **not** a scalping or
   high-frequency system. WebSocket ingestion is part of the migration path.
2. **Gold tick volume ≠ exchange order flow.** MT5 tick volume counts price
   updates from one broker's feed. It is not traded volume, has no
   aggressor buy/sell split, and must never be read as institutional order
   flow. Gold absorption logic therefore degrades honestly (estimated or
   no-signal — see `STRATEGY_SPECS.md` Strategy 3).
3. **No footprint chart yet.** Order-flow display in v1 is numeric
   (delta/absorption inputs), not a bid/ask footprint or DOM ladder.
4. **Dashboard is read-only v1.** It shows status/signals/health. It cannot
   start/stop bots, edit parameters, or place trades. Chart overlays are
   Phase 5 and do not exist yet.
5. **Backtest ≠ future profit.** Backtests assume next-open fills, a
   conservative SL-first rule, and modelled costs; real spreads widen,
   slippage happens, feeds fail, and markets change regime. A good backtest
   is a reason to paper-trade (Phase 6), never a profit guarantee.
6. **Laptop-bound Gold feed.** Gold data exists only while the laptop is on,
   online, and the MT5 terminal is logged in. There is no cloud Gold feed
   in v1.
7. **Single-venue BTC data.** Binance (or Bybit) prices/volume represent one
   venue, not the whole BTC market.
8. **Geo-blocked exchange APIs (verified 2026-12-20).** From the build
   environment, `fapi.binance.com` and `api.binance.com` returned HTTP 451
   and `api.bybit.com` returned 403, while Binance's public spot mirror
   `data-api.binance.vision` served klines + aggTrades. The adapter
   therefore falls back to that mirror on 403/451 and labels it
   (`Data source: binance-SPOT mirror...`). Spot BTCUSDT ≠ futures
   BTCUSDT (price/volume differ slightly); funding/open-interest/liquidation
   data are unavailable on the mirror. The same block may apply on the
   user's laptop — the source line must always be checked.
9. **No execution safety net to test yet.** Because v1 cannot place orders,
   execution risks (partial fills, rejects, broker disconnects mid-trade)
   are untested by design; they belong to a separately authorised Phase 7.

---

## 11. Alert-only safety design

- **No execution code paths.** There is no function in the codebase that can
  submit, modify, or cancel an order on any venue. This is verified by
  design review of `adapters.py` (read-only endpoints only) and by the
  absence of any order model in `models.py`.
- **Dry-run by default.** Without `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID`,
  alerts are printed locally. Sending requires the user to deliberately set
  credentials on her own machine.
- **Emergency stop** in `risk.py`/`controller.py` halts new actionable
  alerts desk-wide; health/invalidation messages still flow so the user is
  never left uninformed.
- **Feed-failure protection:** stale candles (older than the configured
  freshness bound for their timeframe) block new L3 alerts and raise a
  health warning instead.
- **Spread protection:** if current spread exceeds the configured maximum
  for the instrument, L3 alerts are flagged/blocked rather than presented
  as clean entries.
- **Auditability:** every signal stores strategy name + version, parameters,
  inputs summary, and state-transition timestamps, so any alert can be
  explained after the fact.

---

## 12. Phase map (architecture view)

| Phase | Scope | Status |
|---|---|---|
| 1 | Live data foundation (adapters, aggregation, structure) | Core done (v1) |
| 2 | Strategy engines (4 independent state machines) | v1 implemented to `STRATEGY_SPECS.md` |
| 3 | Backtesting (in-sample / OOS / walk-forward, costs) | Core done; OOS/walk-forward runs need real historical data |
| 4 | Telegram alerts (formatter + sender, dry-run default) | Formatter/sender done; live sending needs her env vars |
| 5 | Chart overlays | **Not yet** |
| 6 | Paper trading (forward test) | **Not yet** |
| 7 | Automated execution | **Not authorised** — separate explicit approval + forward testing required |

Development follows THINK → PLAN → EXECUTE → VERIFY per phase, with unit and
replay tests and documented assumptions at each step.
