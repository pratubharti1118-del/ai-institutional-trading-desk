# Strategy Specifications — Exact v1 Rules

> **Purpose:** mathematical, testable definitions for the four independent
> strategy engines. If code and this document disagree, that is a bug in one
> of them — fix it, do not silently pick a side.
> **Companion:** [`ARCHITECTURE.md`](ARCHITECTURE.md) (system design,
> controller, safety). This document defines *what counts as a signal*.

---

## 0. Global rules (apply to all four strategies)

### 0.1 Independence

- The four strategies are **fully independent**. No strategy reads another
  strategy's state, waits for its confirmation, or changes its own levels
  because of it. The Master Controller handles dedupe, risk conflicts,
  health, and notification priority **only** — never cross-strategy or
  cross-instrument confirmation.
- BTCUSDT and XAUUSD run the same strategy definitions with **independent
  configuration** (parameters, sessions, costs, risk). A BTC signal never
  confirms or cancels a Gold signal.

### 0.2 Timeframes

| Timeframe | Role |
|---|---|
| **1H** | Context: directional bias, major liquidity, PDH/PDL relationship |
| **15M** | Structure: swings, MSS/BOS, liquidity pools |
| **5M** | Setup / trigger timeframe |
| **1M** | Optional refinement only, where a strategy explicitly allows it; never required |

Each strategy in §3–§6 states exactly which timeframes it needs. All
decisions use **closed candles only**. The currently forming candle may be
displayed but must never trigger a state transition.

### 0.3 Notation

For candle `t`: `O[t], H[t], L[t], C[t], V[t]` = open, high, low, close,
volume. `body[t] = |C[t] − O[t]|`. `range[t] = H[t] − L[t]`.
Direction `dir = +1` (long) or `−1` (short). All price comparisons below are
on closed candles unless stated otherwise.

### 0.4 Signal levels

- **L1 — Setup Forming:** context/structure preconditions met; waiting for
  the confirming event.
- **L2 — Setup Confirmed / Pre-Entry:** confirming event occurred; waiting
  for the final entry trigger. Entry/SL/TP are computed at L2 (and may be
  finalised at L3 where stated).
- **L3 — Trade Activated:** the exact trigger condition fired on a closed
  candle. **Only L3 may be labelled "activated".** An untriggered setup is
  never presented as a trade.
- A setup may also end by **expiry** (too many bars without the next event)
  or **invalidation** (price action breaks the premise). Both are recorded
  and notified as state changes; neither is a trade.

### 0.5 Common trade geometry

Unless a strategy states a measured-move exception:

- `R = |entry − SL|` (one unit of risk, in price terms).
- `TP1 = entry + dir × 1R`, `TP2 = entry + dir × 2R`,
  `TP3 = entry + dir × 3R`.
- Reported `RR` values are therefore `1.0 / 2.0 / 3.0` by construction;
  where a measured move replaces a TP, the actual RR is computed and
  reported as-is, even if it is worse.
- **Minimum-R check:** if `R < min_r_atr × ATR` (default `min_r_atr = 0.10`)
  the setup is rejected as untradeable noise (spread would dominate). This
  is a geometry sanity check, not a confirmation filter.
- **SL buffer:** where a strategy places SL beyond a structural extreme,
  `SL = extreme − dir × sl_buffer_atr × ATR` with default
  `sl_buffer_atr = 0.05`, so the stop is not exactly on the obvious level.

### 0.6 Sessions (UTC, configurable)

| Session | Default window (UTC) |
|---|---|
| Asia | 00:00–08:00 |
| London | 08:00–13:00 |
| New York | 13:00–21:00 |
| (Outside sessions) | 21:00–00:00 — low-liquidity window |

Session boundaries are configuration, not constants baked into strategy
logic. Session highs/lows and session volume profiles are tracked **per
session separately** and never merged. A strategy that restricts itself to
sessions says so explicitly; otherwise session is recorded as context in
the signal `reasons`, not used as a hidden filter.

---

## 1. Shared definitions

These definitions are used identically by every strategy and by the
backtester. Changing one changes all strategies — such a change requires a
strategy version bump.

### 1.1 Swing pivot (fractal, length 2) — no look-ahead

- Candle `t` is a **swing high** iff
  `H[t] > H[t−2], H[t] > H[t−1], H[t] > H[t+1], H[t] > H[t+2]`
  (strictly greater on both sides; ties are not pivots).
- Candle `t` is a **swing low** iff
  `L[t] < L[t−2], L[t] < L[t−1], L[t] < L[t+1], L[t] < L[t+2]`.
- Pivot length is **2** on each side. A pivot at `t` is therefore only
  **confirmed at the close of candle `t+2`**, and may only be used by
  decisions made at or after that close. Using it earlier is look-ahead and
  is prohibited in live code and backtests alike.
- "Last confirmed swing high/low" means the most recent pivot whose
  confirmation time is ≤ current decision time.

### 1.2 ATR (14)

- `TR[t] = max(H[t]−L[t], |H[t]−C[t−1]|, |L[t]−C[t−1]|)`.
- `ATR[t] = mean(TR[t−13 … t])` — a simple 14-period mean of true range
  (not Wilder smoothing), so it is trivially reproducible in tests.
- ATR is always quoted with its timeframe (e.g. `ATR_15M`). Tolerances
  below use the ATR of the timeframe the level lives on.

### 1.3 Displacement candle

Candle `t` is a **displacement candle** in direction `dir` iff both:

1. `body[t] ≥ 1.5 × mean(body[t−10 … t−1])` — body at least 1.5× the mean
   body of the prior 10 candles (same timeframe), **and**
2. the candle closes in direction `dir`: `dir×(C[t]−O[t]) > 0`, and closes
   in the outer third of its range in that direction:
   long: `C[t] ≥ L[t] + (2/3)×range[t]`;
   short: `C[t] ≤ H[t] − (2/3)×range[t]`.

The multiplier `1.5` and lookback `10` are parameters
(`displacement_mult`, `displacement_lookback`).

### 1.4 Fair Value Gap (FVG) — 3-candle gap

For three consecutive closed candles `t−2, t−1, t`:

- **Bullish FVG** iff `L[t] > H[t−2]`. The gap zone is
  `[H[t−2], L[t]]` (lower edge `= H[t−2]`, upper edge `= L[t]`),
  midpoint `= (H[t−2] + L[t]) / 2`.
- **Bearish FVG** iff `H[t] < L[t−2]`. The gap zone is
  `[H[t], L[t−2]]`, midpoint `= (H[t] + L[t−2]) / 2`.
- Minimum size: gap height `≥ fvg_min_atr × ATR` (default `0.05 × ATR`) or
  the gap is ignored as noise.
- An FVG is **filled/invalidated** when a later closed candle trades through
  the far edge (bullish FVG: `L ≤ H[t−2]`; bearish FVG: `H ≥ L[t−2]`).
  Partial entry into the zone is a *retest*, not a fill (see Strategy 1).

### 1.5 Equal highs / equal lows (liquidity pools)

- Two or more confirmed swing highs form an **equal-highs pool** iff
  `max(highs) − min(highs) ≤ 0.1 × ATR` (tolerance parameter
  `equal_tolerance_atr = 0.10`), using the ATR of that timeframe.
- Equal lows are defined symmetrically on confirmed swing lows.
- The pool level is the extreme of the cluster (highest high / lowest low),
  because that is the price that must trade to sweep the pool.
- A single swing high/low is still a liquidity level; equality only marks
  it as a *pool* (stronger magnet), recorded in `reasons`.

### 1.6 PDH / PDL (previous day high/low)

- `PDH` = highest `H` of the previous UTC calendar day; `PDL` = lowest `L`
  of the previous UTC calendar day. (Day boundary is configurable but
  defaults to UTC midnight for both instruments in v1.)
- PDH/PDL are liquidity levels like swing pools. Today's developing
  high/low are **not** PDH/PDL and must not be labelled as such.

### 1.7 BOS and MSS (structure breaks)

Using confirmed swings on the structure timeframe (15M unless stated):

- **BOS (Break of Structure), bullish:** a closed candle with
  `C[t] > last confirmed swing high` where that swing high was itself
  higher than the swing high before it (continuation of an uptrend).
  Bearish BOS is symmetric (`C[t] < last confirmed swing low`, lower than
  the prior swing low).
- **MSS (Market Structure Shift), bullish:** a closed candle with
  `C[t] > last confirmed swing high` where the prevailing structure was
  bearish (lower highs / lower lows) — i.e. the break is *against* the
  prior sequence. Bearish MSS is symmetric.
- Breaks are judged on **close**, not wick. A wick through a swing that
  closes back inside is a sweep/trap event (Strategies 1 and 4), not a
  BOS/MSS.
- After a break, the broken swing is consumed; the next break must reference
  a newly confirmed swing. The same swing cannot generate two breaks.

### 1.8 Liquidity sweep

A **sweep** of a level `X` (swing pool, PDH/PDL, session high/low) occurs
when price trades beyond `X` by at least `sweep_min_atr × ATR`
(default `0.02 × ATR`, to exclude one-tick grazes) — judged on candle
`H`/`L` — **and** the candle closes back on the original side of `X`
(bullish sweep of lows: `L[t] < X − 0.02×ATR` and `C[t] > X`).
A close beyond `X` is a break (BOS/MSS or breakout), not a sweep.

---

## 2. Signal record (all strategies)

Every L1/L2/L3/invalidation/expiry event produces a signal record with at
least these fields:

| Field | Meaning |
|---|---|
| `setup_id` | Unique ID for the setup instance; identical across its L1→L2→L3 transitions |
| `instrument` | `BTCUSDT` or `XAUUSD` |
| `strategy` | Strategy name + version (e.g. `S1_SWEEP_MSS_FVG v1`) |
| `level` | `L1` / `L2` / `L3` / `INVALIDATED` / `EXPIRED` |
| `direction` | `LONG` / `SHORT` (for L1, the anticipated direction) |
| `entry` | Planned entry price (L2/L3; may be `null` at L1) |
| `sl` | Stop-loss price |
| `tp1`, `tp2`, `tp3` | Target prices (1R / 2R / 3R or measured move where stated) |
| `rr` | Reward:risk per target, computed from actual prices |
| `invalidation` | Human-readable invalidation condition + the price that triggers it |
| `reasons` | List of concrete, checkable facts (levels, times, measurements) — never vague claims like "institutions are buying" |
| `timestamp` | UTC time of the closed candle that caused the transition |
| `params` | Full parameter set in force (for audit/replay) |
| `data_quality` | `REAL` / `ESTIMATED` / `SYNTHETIC` / `UNAVAILABLE` labelling of the inputs used |

`reasons` must state observed events ("15M swing low 2,431.20 swept by
0.35×ATR, closed back above") and must not assert unobservable intent
("smart money accumulated"). Inferred interpretation, if included at all,
is labelled as interpretation.

---

## 3. Strategy 1 — Liquidity Sweep + MSS + FVG Retest

**Idea:** price sweeps a liquidity pool, reverses with a market structure
shift powered by displacement, leaves an FVG, and entry is on the retest of
that FVG in the new direction.

**Timeframes needed:** 1H context, 15M structure (pool + sweep + MSS),
5M setup (FVG + retest trigger). 1M optional refinement of the retest only;
the signal must exist without 1M.

**Inputs:** 1H/15M/5M closed candles; confirmed 15M swings; liquidity levels
(equal highs/lows pools, PDH/PDL, session highs/lows); ATR_15M, ATR_5M.

### State machine (long example; short is exact mirror)

**→ L1 Setup Forming** when *all* hold on closed 15M candles:

1. A defined liquidity level exists below price: equal-lows pool, PDH/PDL
   (PDL), session low, or a confirmed 15M swing low — call it `X`.
2. Price is approaching `X`: `C ≤ X + approach_atr × ATR_15M`
   (default `approach_atr = 1.0`) and `C > X` (not yet swept/broken).
3. 1H context is recorded (above/below PDH/PDL, last 1H swing sequence) in
   `reasons`. Context informs the alert text; it does **not** veto the
   setup (independence/context-not-confirmation rule). *Exception:* none in
   v1 — if a context veto is ever wanted, it must be added here explicitly
   as a parameter, not smuggled into code.

**L1 → L2 Setup Confirmed** when, within `l1_expiry_bars_15m` (default
**16** 15M bars = 4 hours) of L1, *all* occur in order:

1. **Sweep:** a 15M (or 5M, recorded as such) candle sweeps `X` per §1.8
   (trades ≥ `0.02×ATR` beyond `X`, closes back above `X`).
2. **MSS:** within `mss_window_bars_15m` (default **8**) 15M bars after the
   sweep candle, a 15M candle closes above the last confirmed 15M swing
   high that preceded the sweep (bullish MSS per §1.7), **and** that
   closing candle, or the candle that created the FVG below, is a
   displacement candle (§1.3) on 15M or 5M.
3. **FVG:** the displacement leg leaves a bullish FVG (§1.4) on 5M (preferred)
   or 15M, located between the sweep low and the MSS close. If no qualifying
   FVG exists, the setup stays at L1-with-sweep-noted until expiry — it does
   **not** become L2 without the FVG, because the retest *is* the entry
   mechanism of this strategy.

At L2, compute and publish:

- `entry` = FVG upper edge (first touch) — the planned limit-style entry;
  the midpoint is recorded as `entry_alt` in `reasons`.
- `sl` = sweep extreme low `− sl_buffer_atr × ATR_15M` (default buffer
  `0.05×ATR`).
- `R = entry − sl`; `TP1/2/3 = entry + 1R/2R/3R`.
- `invalidation` = "5M close below FVG lower edge before retest trigger, or
  15M close below sweep low".

**L2 → L3 Trade Activated** when, within `l2_expiry_bars_5m` (default
**36** 5M bars = 3 hours) of L2:

1. Price retests the FVG: a 5M candle's range intersects the FVG zone
   (`L ≤ FVG upper edge`) **without** a 5M close below the FVG lower edge,
   **and**
2. a subsequent (or same, if it closes back above the FVG upper edge) 5M
   candle closes **above the FVG upper edge** in the trade direction —
   the retest-rejection trigger. (Optional 1M refinement: a 1M bullish
   MSS inside the zone may substitute for condition 2 if
   `use_1m_refinement = true`; default `false`.)

At L3, `entry` is finalised to the trigger candle's close for alert
purposes; backtest fill is the next candle open (§10). SL/TP are recomputed
from the finalised entry only if `recompute_on_trigger = true`
(default `false` — L2 geometry stands, so the alerted plan is the traded
plan; actual RR from finalised entry is still reported honestly).

**Invalidation (any level):**

- 15M close beyond the sweep extreme against the setup (long: close below
  sweep low) ⇒ `INVALIDATED`.
- Before L3: 5M close through the far edge of the FVG (FVG filled, §1.4)
  ⇒ `INVALIDATED` (the retest premise is gone).
- A new opposite sweep + MSS against the setup before L3 ⇒ `INVALIDATED`,
  recorded with the opposing event in `reasons`.

**Expiry:** L1 older than 16×15M bars without sweep+MSS+FVG ⇒ `EXPIRED`.
L2 older than 36×5M bars without retest trigger ⇒ `EXPIRED`. Expired setups
never activate later; a fresh setup needs a fresh L1.

**Exit rules (for paper/backtest accounting):** SL hit, TP1/TP2/TP3 hit
(partial accounting: ⅓ at each TP unless configured otherwise), or
time-stop after `max_hold_bars_15m` (default **96** = 24h) at market close.
No trailing stop in v1 (documented simplification).

### Parameters (S1)

| Parameter | Default | Meaning |
|---|---|---|
| `pivot_len` | 2 | Swing fractal length (§1.1) |
| `atr_period` | 14 | ATR lookback (§1.2) |
| `equal_tolerance_atr` | 0.10 | Equal highs/lows tolerance |
| `sweep_min_atr` | 0.02 | Minimum sweep penetration beyond level |
| `approach_atr` | 1.0 | L1 approach distance to liquidity level |
| `displacement_mult` / `displacement_lookback` | 1.5 / 10 | Displacement definition |
| `fvg_min_atr` | 0.05 | Minimum FVG height |
| `l1_expiry_bars_15m` | 16 | L1 lifetime |
| `mss_window_bars_15m` | 8 | Sweep→MSS maximum gap |
| `l2_expiry_bars_5m` | 36 | L2 lifetime |
| `sl_buffer_atr` | 0.05 | SL beyond sweep extreme |
| `min_r_atr` | 0.10 | Minimum acceptable R |
| `use_1m_refinement` | false | Allow 1M trigger substitution |
| `recompute_on_trigger` | false | Recompute geometry at L3 |
| `max_hold_bars_15m` | 96 | Time-stop |

---

## 4. Strategy 2 — Breakout + Retest

**Idea:** a well-defined range/level breaks with displacement and a close
beyond the level, then price retests the broken level from the other side
and holds — entry on the hold, in the breakout direction. This is a
*continuation* strategy; it does not require a prior sweep or MSS.

**Timeframes needed:** 1H context, 15M structure (level definition +
breakout), 5M setup (retest trigger). 1M not used.

**Inputs:** 1H/15M/5M closed candles; confirmed 15M swings; equal
highs/lows; PDH/PDL; ATR_15M/5M. A "level" here is a horizontal price with
at least `min_touches` (default **2**) confirmed swing touches within
`equal_tolerance_atr` (0.10×ATR), or PDH/PDL.

### State machine (long/bullish breakout example; short is mirror)

**→ L1 Setup Forming** when:

1. A resistance level `X` exists (≥2 touches or PDH) above price, and
2. price is within `approach_atr × ATR_15M` (default 1.0) below `X`, and
3. the level has not already been broken by a 15M close (otherwise it is
   history, not a setup).

**L1 → L2 Setup Confirmed** when, within `l1_expiry_bars_15m` (default
**32** 15M bars = 8 hours):

1. **Breakout:** a 15M candle **closes** above `X + breakout_min_atr ×
   ATR_15M` (default `breakout_min_atr = 0.05`), **and**
2. that candle is a displacement candle (§1.3) **or** its body is
   `≥ 1.0 × ATR_15M` (either qualifies as impulsive; which one fired is
   recorded), **and**
3. no 15M close back below `X` has occurred since (a close back below
   before retest = failed breakout → this setup is `INVALIDATED`; note
   Strategy 4 may independently form its own setup from that event — that
   is independence working as intended, not confirmation).

At L2, compute and publish:

- `entry` = `X` (retest of the broken level); `entry_zone = [X, X +
  retest_tolerance_atr × ATR_15M]` (default tolerance `0.10×ATR`) recorded
  in `reasons`.
- `sl` = min(low of breakout candle, `X − sl_buffer_atr × ATR_15M`)
  (default buffer `0.10×ATR` for this strategy — retests often wick through
  the level slightly; the wider buffer is deliberate and documented).
- `R = entry − sl`; TP1/TP2 = 1R/2R; **TP3 = measured move**: height of
  the pre-breakout range (level `X` minus the range low that preceded it)
  projected from `X`, i.e. `TP3 = X + range_height`, **if** that is farther
  than 3R; otherwise TP3 = 3R. Actual RR reported either way.

**L2 → L3 Trade Activated** when, within `l2_expiry_bars_5m` (default
**48** 5M bars = 4 hours):

1. **Retest:** a 5M candle trades into the entry zone
   (`L ≤ X + 0.10×ATR_15M`) without a 5M close below
   `X − retest_fail_atr × ATR_15M` (default `retest_fail_atr = 0.10`), and
2. **Hold/trigger:** a 5M candle then closes back above the entry-zone top
   (`C > X + 0.10×ATR_15M`) with a bullish body (`C > O`).

If price runs away without retesting (moves `> runaway_atr × ATR_15M`,
default **2.0×ATR**, from `X` without entering the entry zone), the setup
is `EXPIRED` with reason `NO_RETEST` — this strategy never chases.

**Invalidation:**

- 15M close back below `X` after breakout, before L3 ⇒ `INVALIDATED`
  (failed breakout).
- 5M close below `X − retest_fail_atr × ATR_15M` during retest ⇒
  `INVALIDATED`.

**Exit rules:** SL / TP1 / TP2 / TP3 (⅓ each by default), time-stop
`max_hold_bars_15m` default **96**. No trailing stop in v1.

### Parameters (S2)

| Parameter | Default | Meaning |
|---|---|---|
| `min_touches` | 2 | Swing touches defining a level |
| `equal_tolerance_atr` | 0.10 | Touch clustering tolerance |
| `approach_atr` | 1.0 | L1 approach distance |
| `breakout_min_atr` | 0.05 | Close must exceed level by this |
| `displacement_mult` / `displacement_lookback` | 1.5 / 10 | Impulsive-breakout test (alternative: body ≥ 1.0×ATR) |
| `l1_expiry_bars_15m` | 32 | L1 lifetime |
| `l2_expiry_bars_5m` | 48 | L2 lifetime |
| `retest_tolerance_atr` | 0.10 | Entry-zone width above level |
| `retest_fail_atr` | 0.10 | Close this far back through level = failure |
| `sl_buffer_atr` | 0.10 | SL buffer beyond level |
| `runaway_atr` | 2.0 | No-retest expiry distance |
| `min_r_atr` | 0.10 | Minimum acceptable R |
| `max_hold_bars_15m` | 96 | Time-stop |

---

## 5. Strategy 3 — Order Flow Absorption Reversal

**Idea:** at a defined level, aggressive market orders push *into* the level
but price fails to progress — passive limit orders are absorbing the
aggression — followed by a reversal trigger away from the level.

### 5.1 Data reality — read this first

- **BTCUSDT (Binance): real aggressor volume exists.** Binance `aggTrades`
  records each aggregate trade with a buyer-maker flag. If
  `isBuyerMaker = true`, the buyer was passive (maker) and the **seller was
  the aggressor**; if `false`, the **buyer was the aggressor**. Summing
  quantities by this flag gives genuine aggressor buy volume vs aggressor
  sell volume, and hence true delta. `data_quality = REAL`.
- **XAUUSD (Exness MT5): no aggressor volume exists.** MT5 provides broker
  **tick volume** (count of price updates) and bid/ask ticks from one
  broker's feed. There is no exchange, no central order book, and no
  buyer/seller aggressor flag. Any buy/sell split derived from tick
  direction is an **estimate**, labelled `ESTIMATED` everywhere it appears,
  and must never be presented as exchange order flow.
- **Honest degradation (mandatory):** when buy/sell volume is absent for an
  instrument/feed (Gold without an enabled estimator, MT5 disconnected,
  aggTrades fetch failure), Strategy 3 enters a **data-unavailable state**
  for that instrument: it produces **no L1/L2/L3 signals**, reports
  `DATA_UNAVAILABLE` in health/status, and says why. It must never
  substitute candle colour, tick volume, or another instrument's flow and
  call it absorption. If the Gold tick-direction estimator is enabled by
  configuration (`gold_estimated_flow = true`, default **false**), Gold S3
  signals are permitted but every field derived from flow is labelled
  `ESTIMATED`, and backtest/paper statistics for Gold S3 are kept separate
  from BTC S3 statistics.

**Timeframes needed:** 15M structure (level), 5M setup (absorption window +
trigger). 1H context recorded. 1M optional for the trigger candle only.
AggTrades are aggregated into the 5M setup candles (and optionally 1M).

**Inputs:** 15M/5M closed candles; a defined level `X` (equal highs/lows
pool, PDH/PDL, session high/low, or confirmed 15M swing); per-candle
aggressor buy volume `buy_vol`, aggressor sell volume `sell_vol`,
`delta = buy_vol − sell_vol`, total volume; ATR_15M/5M.

### Definitions

For a 5M candle `t` at/near level `X` (long/absorption-of-selling example:
price at support `X`, aggressive sellers hitting bids):

- **Aggression ratio:** `sell_share = sell_vol / (buy_vol + sell_vol)`
  (defined only if total volume > 0).
- **Price progress:** `progress = (C[t] − O[t]) / ATR_5M` (signed, in ATR
  units). Absorption means heavy aggression with *little* progress in the
  aggression direction.
- **Absorption candle (bullish):** all of
  1. candle trades at the level: `L[t] ≤ X + level_zone_atr × ATR_15M`
     (default `level_zone_atr = 0.25`),
  2. `sell_share ≥ aggression_share_min` (default **0.65**),
  3. total volume `≥ volume_mult × mean(volume of prior 20 5M candles)`
     (default `volume_mult = 1.5`) — absorption must be *busy*, not quiet,
  4. price fails to progress down: `C[t] ≥ X − fail_tolerance_atr × ATR_15M`
     (default `0.10×ATR`; i.e. closes essentially at/above the level) and
     `progress ≥ −0.25` (close not more than 0.25×ATR_5M below open).
- Bearish absorption at resistance is the exact mirror
  (`buy_share ≥ 0.65`, closes at/below level, `progress ≤ +0.25`).

### State machine (long example; short is mirror)

**→ L1 Setup Forming** when price enters the level zone
(`C ≤ X + 0.25×ATR_15M`, `C ≥ X − 0.10×ATR_15M`) **and** flow data is
available (`REAL`, or `ESTIMATED` with estimator explicitly enabled).
If flow data is unavailable, no L1 — the strategy reports
`DATA_UNAVAILABLE` instead (see §5.1).

**L1 → L2 Setup Confirmed** when, within `l1_expiry_bars_5m` (default
**12** 5M bars = 1 hour), either:

- **two** absorption candles (§5 definitions) occur within any rolling
  3-candle window at the level, **or**
- **one** absorption candle with `sell_share ≥ 0.75` and
  `volume ≥ 2.0×` the 20-candle mean (exceptional absorption;
  thresholds are parameters `exceptional_share`, `exceptional_volume_mult`),

**and** cumulative delta over the absorption window is negative
(sellers were the aggressors) while price held the level — the
delta-vs-price divergence is recorded numerically in `reasons`
(e.g. "cum. delta −1,240 BTC over 3×5M, price +0.05×ATR").

At L2, compute and publish:

- `entry` = planned trigger reference: high of the absorption window
  (recorded; finalised at L3 trigger close).
- `sl` = absorption window low `− sl_buffer_atr × ATR_15M`
  (default `0.05×ATR`).
- TP1/TP2/TP3 = 1R/2R/3R from planned entry. (No measured move in S3 v1.)

**L2 → L3 Trade Activated** when, within `l2_expiry_bars_5m` (default
**12** 5M bars):

1. a 5M candle closes **above the absorption window high** with a bullish
   body, **and**
2. that candle's delta is positive (`buy_vol > sell_vol`) — aggressors have
   flipped to the reversal direction. (For `ESTIMATED` Gold flow this
   condition uses the estimate and is labelled as such.)

**Invalidation:**

- 5M close below `X − fail_tolerance_atr × ATR_15M` (level actually breaks)
  at any point before L3 ⇒ `INVALIDATED` — absorption failed; the level did
  not hold.
- Flow data becomes unavailable mid-setup ⇒ setup is suspended to
  `DATA_UNAVAILABLE` and cannot reach L3 until data returns; if the L2
  expiry passes meanwhile, it expires. It never activates on stale flow.

**Expiry:** L1 12×5M bars, L2 12×5M bars (above). Absorption is a
short-lived phenomenon; stale absorption is not a setup.

**Exit rules:** SL / TP1 / TP2 / TP3 (⅓ each), time-stop
`max_hold_bars_15m` default **48** (12h — reversal trades that do not move
are wrong). No trailing stop in v1.

### Parameters (S3)

| Parameter | Default | Meaning |
|---|---|---|
| `level_zone_atr` | 0.25 | Distance from level counting as "at the level" |
| `aggression_share_min` | 0.65 | Min aggressor share for absorption candle |
| `volume_mult` / `volume_lookback` | 1.5 / 20 | Busy-volume test vs prior mean |
| `fail_tolerance_atr` | 0.10 | Close beyond level by more than this = break, not absorption |
| `progress_max_atr` | 0.25 | Max price progress (ATR_5M) in aggression direction |
| `exceptional_share` / `exceptional_volume_mult` | 0.75 / 2.0 | Single-candle L2 path |
| `l1_expiry_bars_5m` / `l2_expiry_bars_5m` | 12 / 12 | State lifetimes |
| `sl_buffer_atr` | 0.05 | SL beyond absorption extreme |
| `min_r_atr` | 0.10 | Minimum acceptable R |
| `gold_estimated_flow` | false | Allow Gold S3 on estimated tick-direction flow (labelled) |
| `max_hold_bars_15m` | 48 | Time-stop |

**Explicit assumptions (S3):** (a) Binance aggTrades buyer-maker flag
correctly identifies the aggressor side — standard exchange semantics.
(b) Absorption at a level implies passive defence *at that moment*; it does
not prove any particular participant's intent, and `reasons` must not claim
otherwise. (c) Volume baselines (20-candle mean) are session-sensitive;
session is recorded, and per-session baselines are a documented future
refinement, not v1 behaviour.

---

## 6. Strategy 4 — Failed Breakout / Liquidity Trap

**Idea:** price breaks a well-watched level, breakout traders chase, then
price snaps back inside the range and traps them — entry is in the
*reversal* direction once the failure is confirmed. (Distinct from
Strategy 1: S1 requires sweep + MSS + FVG retest; S4 trades the failed
break itself with a reclaim trigger and needs no FVG.)

**Timeframes needed:** 1H context, 15M structure (level + breakout +
reclaim), 5M setup (trigger). 1M not used.

**Inputs:** 1H/15M/5M closed candles; level `X` as in Strategy 2
(≥2 touches within 0.10×ATR, or PDH/PDL, or session high/low);
ATR_15M/5M.

### State machine (failed bullish breakout → short example; mirror for long)

**→ L1 Setup Forming** when:

1. A resistance level `X` (≥2 touches or PDH/session high) exists, and
2. price is within `approach_atr × ATR_15M` (default 1.0) below `X`, and
3. the level is intact (no 15M close above `X` in the current approach).

Note: S2 and S4 may both be at L1 on the same level simultaneously. That
is correct and intended — they are independent hypotheses about the same
level, resolved by price, not by each other.

**L1 → L2 Setup Confirmed** when, within `l1_expiry_bars_15m` (default
**32** 15M bars), the breakout **fails**, defined as either path:

- **Path A — wick trap (sweep-and-reject):** a 15M candle trades
  `≥ trap_min_atr × ATR_15M` above `X` (default `trap_min_atr = 0.05`)
  and **closes back below `X`**, with the upper wick
  `≥ wick_ratio_min × range[t]` (default `0.50` — at least half the
  candle is rejection wick).
- **Path B — close-and-reclaim:** a 15M candle closes above `X`
  (a genuine breakout close), but within `reclaim_window_bars_15m`
  (default **4**) 15M bars, a 15M candle closes back **below `X`**, and
  price never extended beyond `X + max_extension_atr × ATR_15M`
  (default `1.0×ATR`) in between. (Extension beyond that means the
  breakout is working, not trapping — no S4 setup.)

At L2, compute and publish:

- `entry` = `X` (reclaim/retest reference; finalised at L3 trigger close).
- `sl` = trap extreme high `+ sl_buffer_atr × ATR_15M`
  (default `0.05×ATR`).
- `R = sl − entry`; TP1/TP2 = 1R/2R below entry; **TP3 = opposite side of
  the range** (the range low that preceded the level) **if** farther than
  3R, else 3R. Actual RR reported.

**L2 → L3 Trade Activated** when, within `l2_expiry_bars_5m` (default
**24** 5M bars = 2 hours):

1. a 5M candle closes below `X − trigger_min_atr × ATR_15M`
   (default `trigger_min_atr = 0.02`) with a bearish body — momentum has
   actually turned back inside, **or**
2. price retests `X` from below (5M high into
   `[X − 0.10×ATR, X + 0.02×ATR]`) and a 5M candle closes back below
   `X − 0.10×ATR_15M` (retest-rejection). Whichever fires first; which one
   fired is recorded.

**Invalidation:**

- 15M close above the trap extreme (new high beyond the trap) before L3
  ⇒ `INVALIDATED` — the "trap" was just a pause.
- Before L2 completes: extension beyond `X + max_extension_atr × ATR`
  ⇒ L1 `EXPIRED` with reason `BREAKOUT_EXTENDED` (S2's territory; S4 stands
  down on its own rules, not because S2 said so).

**Expiry:** L1 32×15M bars, L2 24×5M bars. Traps resolve quickly or not
at all.

**Exit rules:** SL / TP1 / TP2 / TP3 (⅓ each), time-stop
`max_hold_bars_15m` default **64** (16h). No trailing stop in v1.

### Parameters (S4)

| Parameter | Default | Meaning |
|---|---|---|
| `min_touches` | 2 | Swing touches defining a level |
| `equal_tolerance_atr` | 0.10 | Touch clustering tolerance |
| `approach_atr` | 1.0 | L1 approach distance |
| `trap_min_atr` | 0.05 | Min penetration beyond level for Path A |
| `wick_ratio_min` | 0.50 | Min rejection-wick fraction of range (Path A) |
| `reclaim_window_bars_15m` | 4 | Max bars to reclaim after breakout close (Path B) |
| `max_extension_atr` | 1.0 | Extension beyond which breakout is "working" |
| `trigger_min_atr` | 0.02 | L3 close beyond level requirement |
| `l1_expiry_bars_15m` / `l2_expiry_bars_5m` | 32 / 24 | State lifetimes |
| `sl_buffer_atr` | 0.05 | SL beyond trap extreme |
| `min_r_atr` | 0.10 | Minimum acceptable R |
| `max_hold_bars_15m` | 64 | Time-stop |

---

## 7. Risk interface (what strategies expose to `risk.py`)

Strategies compute geometry; they do not size positions. For each L3 the
controller/risk layer receives: instrument, direction, entry, SL, `R` in
price terms, and `R` as % of entry. Desk limits (max risk/trade, daily
loss, open positions, consecutive losses, duplicate exposure, BTC/Gold
correlation caution, spread/slippage/feed-failure protection, emergency
stop) may block presentation of an L3 as actionable; the signal record
itself is never edited. **Risk is never increased after losses** — no
parameter in any strategy or risk rule may do this.

## 8. Explicit global assumptions

1. Candles are exchange/broker-aggregated OHLCV on UTC-aligned boundaries;
   gaps (weekends for Gold, outages) are flagged, not silently filled.
2. ATR is a 14-period simple mean of true range (§1.2), not Wilder's —
   chosen for test reproducibility; results differ slightly from charting
   platforms that use Wilder smoothing.
3. Swing pivot length 2 with strict inequalities; equal extremes are not
   pivots (they are handled as equal-highs/lows pools instead).
4. Displacement/FVG/absorption thresholds are v1 starting parameters, not
   optimised values. Any tuning must happen via documented backtest →
   out-of-sample → walk-forward procedure, with parameter changes versioned.
5. Sessions default to Asia 00–08, London 08–13, NY 13–21 UTC and are
   configurable per instrument.
6. No trailing stops, no partial-TP re-entry, no pyramiding in v1 exit
   logic. Simplicity is deliberate so backtest accounting is auditable.
7. Gold prices/spreads are Exness-broker-specific; Gold backtests on other
   brokers' data are indicative only and must be labelled with their source.
8. BTC funding (perpetuals) is a backtest cost input where applicable
   (§10); spot-style analysis sets funding to zero explicitly, not by
   omission.

## 9. Probability and performance honesty

- **Never fabricate a win rate or probability.** The only permitted sources
  are stored backtest, paper, and live-alert outcome records for that exact
  strategy + instrument + parameter version.
- Below the configurable sample threshold (`min_sample_trades`, default
  **100** completed trades for that strategy/instrument/version), every
  surface (alert, dashboard, report) shows exactly:
  **`INSUFFICIENT HISTORICAL DATA`** — with the current sample count shown
  (e.g. "n=23/100"). No percentage is shown below threshold, not even with
  a disclaimer.
- At/above threshold, three figures are shown **separately**, never blended:
  (a) in-sample historical win rate, (b) out-of-sample performance,
  (c) live/paper quality score. Each is labelled with its period and n.
- Synthetic/demo data never contributes to any performance figure.
- `ESTIMATED`-flow Gold S3 results are never merged with `REAL`-flow BTC
  S3 results.

## 10. Backtest rules (binding on `backtest.py`)

1. **Independence:** each strategy backtests alone, per instrument. No
   portfolio-of-strategies result may be presented as a strategy result.
2. **No look-ahead:** decisions at candle `t` use only data confirmed by
   `t`'s close (pivots confirmed at `t+2` per §1.1, etc.). Replay tests
   must verify that truncating future data does not change past signals.
3. **Fill model:** L3 triggered on closed candle `t` ⇒ fill at **open of
   candle `t+1`** on the trigger timeframe, adjusted by slippage (below).
   Never fill at the trigger candle's close or inside its range.
4. **SL-first rule:** if one candle's range contains both SL and a TP, the
   **SL is assumed hit first** (conservative). Partial TP accounting
   follows the same rule per portion.
5. **Costs, always modelled and itemised:**
   - *Spread:* instrument-configured (BTC: configured bps; Gold: broker
     spread, time-varying if data allows, else configured constant labelled
     as such). Applied on entry and exit.
   - *Commission:* configured per-trade fee (maker/taker as applicable).
   - *Slippage:* configured adverse adjustment on fills (default non-zero;
     zero slippage must be an explicit, labelled choice).
   - *Funding (BTC perpetuals):* funding payments accrued while a position
     is open, at the configured/historical funding rate; zero only when
     spot analysis is explicitly selected.
   - *Delay:* the next-open fill rule (3) is the v1 latency model.
6. **Validation protocol:** in-sample → out-of-sample → walk-forward →
   forward paper, in that order. Parameters tuned in-sample are frozen
   before OOS; OOS data is never used for tuning and then re-labelled.
7. **Records:** every backtest trade stores `setup_id`, strategy version,
   full parameter set, entry/SL/TP, fill prices, costs itemised, exit
   reason (SL/TP1/TP2/TP3/time-stop), and R-multiple result.
8. **Reporting:** win rate, average R, expectancy, max drawdown, and n are
   reported together; §9 threshold applies to every win-rate display.
   **Backtest performance is not a promise of future profit** — this
   sentence, or its plain-language equivalent, appears in every report.

## 11. Worked micro-example (illustrative numbers only)

> ⚠️ The numbers below are invented *for arithmetic illustration* and are
> labelled as such. They are not market data and not a performance claim.

S1 long: equal-lows pool `X = 100.0`, `ATR_15M = 2.0`. Sweep candle low
`99.8` (penetration `0.2 = 0.10×ATR ≥ 0.02×ATR ✓`), closes `100.6 > X ✓`.
MSS: 15M close `104.0` above last confirmed swing high `103.5`, displacement
body `3.2 ≥ 1.5 × mean prior body 1.8 = 2.7 ✓`. 5M bullish FVG zone
`[102.0, 102.8]`. L2: `entry = 102.8`, `sl = 99.8 − 0.05×2.0 = 99.7`,
`R = 3.1`, `TP1 = 105.9`, `TP2 = 109.0`, `TP3 = 112.1`. Retest: 5M candle
low `102.5` (inside zone, no close below `102.0`), next 5M close `103.1 >
102.8` ⇒ **L3**. Backtest fill = next 5M open ± costs, not `103.1`.
