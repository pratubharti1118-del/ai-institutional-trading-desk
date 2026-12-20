# Backtest Report — actual runs (2026-12-20)

⚠️ Koi bhi strategy profitable proven NAHI hai. Saare samples
100-trade minimum se bahut kam hain, isliye win-rate/probability ka
koi daava nahi kiya ja sakta. Ye numbers sirf engine mechanics aur
shuruaati observation ke liye hain.

## BTCUSDT — Binance public SPOT mirror (futures geo-blocked yahan)
1000 x 5m candles, 2026-12-17 01:05 UTC .. 2026-12-20 12:20 UTC.
Costs: spread 0.5 + slippage 0.5 per trade. 70/30 in/out split.

| Strategy | Trades | W/L | Net R | Expectancy | Max DD | In-sample | Out-of-sample |
|---|---|---|---|---|---|---|---|
| Liquidity Sweep + MSS + FVG | 6 | 4/2 | +5.95R | +0.992R | 2.01R | 4 trades +7.96R | 2 trades -2.01R |
| Breakout + Retest | 3 | 1/2 | -0.50R | -0.166R | 1.01R | 1 trade -1.01R | 2 trades +0.51R |
| Order Flow Absorption | 10 | 2/8 | -4.06R | -0.406R | 4.06R | 9 trades -3.05R | 1 trade -1.01R |
| Failed Breakout / Trap | 14 | 7/7 | +5.92R | +0.423R | 2.04R | 9 trades +7.80R | 6 trades -1.01R |

Har strategy: INSUFFICIENT HISTORICAL DATA (need >= 100 samples).
Dhyaan do: in-sample positive aur out-of-sample negative pattern
overfitting/short-sample ka sanket ho sakta hai — isiliye lamba
forward paper-trading zaroori hai.

## XAUUSD — SYNTHETIC data (asli gold data nahi)
500 synthetic 5m candles, sirf engine mechanics test:
Sweep 5 trades -4.56R; Breakout 3 trades +0.17R; Absorption 0 trades
(gold par real delta nahi hota — sahi degrade); Trap 9 trades +3.00R.
In numbers ka market se koi lena-dena nahi hai.

## Agla kadam
Laptop par MT5 se asli gold history CSV export karke:
`python -m trading_desk backtest --csv gold.csv --symbol XAUUSD`
aur paper trading me 100+ trades jama hone do.
