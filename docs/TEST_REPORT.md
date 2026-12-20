# Test Report — AI Trading Desk V2 (2026-12-20, actually run)

## Automated tests: 90 passed, 0 failed
`python -m unittest discover -s tests` → Ran 90 tests, OK (~0.8s).
Phase 1 ke 80 tests + V2 ke 10 naye tests:
- 7 agents: naam, har agent report, gold order-flow UNAVAILABLE honesty,
  async non-blocking + SQLite persistence.
- Storage: signal history dedupe, counts.
- Paper trading: TP2 exit +2.0R, same-candle SL-first conservative rule
  -1.0R, insufficient-sample win-rate honesty.
- Runtime: dono bots independent poll, failure recovery (feed error →
  agla poll OK bina restart), dashboard HTTP + /api/health + /api/state,
  Telegram env na ho to dry-run.

## Live data test (real)
`python -m trading_desk run --once`:
- BTCUSDT: Binance public SPOT mirror (futures HTTP 451 geo-blocked
  is environment me, saaf labelled), 199 closed 5m candles, status OK.
- XAUUSD: SYNTHETIC feed (MT5 yahan available nahi, saaf labelled),
  200 candles, status OK.
- Dashboard smoke: server start, `/` HTML me ALERT-ONLY + AI Research
  Team section, `/api/health` status OK, `/api/state` version V2.
- Agents demo (synthetic signal): 7/7 reports, supervisor summary.
- Telegram: dry-run (token env me nahi tha) — asli send test laptop par
  token set hone ke baad hoga.

## Resource usage (is machine par measured)
- Running process RSS ≈ 30 MB, CPU ≈ 0% idle polling par.
- Poll + agents traced peak memory ≈ 7 MB.
- i3-1215U / 8GB RAM laptop ke liye aaram se halka hai.

## Kya test NAHI ho saka (credentials/laptop chahiye)
- Exness MT5 asli gold feed (Windows terminal + login chahiye).
- Asli Telegram send (bot token + chat ID chahiye).
- Windows par START.bat/STOP.bat double-click (yahan Linux hai;
  equivalent start.sh/stop.sh test hue, .bat files same commands
  chalati hain).
