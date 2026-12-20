# AI Institutional Trading Desk — BTC aur Gold Bots

> **Ye kya hai?** Do independent **alert-only** bots — ek **BTCUSDT** ke liye,
> ek **XAUUSD (Gold)** ke liye. Dono 4 fixed strategies ko alag-alag scan
> karte hain aur 3-level alerts dete hain:
> **L1** Setup Forming → **L2** Setup Confirmed → **L3** Trade Activated.
>
> ⚠️ **Alert-only hai.** Ye software khud koi trade **nahi** lagata, order
> place karne ka koi code hi nahi hai. Trade lena ya na lena hamesha aapka
> decision hai. **Profit ki koi guarantee nahi hai** — backtest result
> future profit ka promise kabhi nahi hota.

Detail ke liye do documents padho:

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — system kaise bana hai
- [`docs/STRATEGY_SPECS.md`](docs/STRATEGY_SPECS.md) — 4 strategies ke exact rules

---

## 1. Setup — Windows laptop par (step by step)

### Step 1: Python install karo (ek baar)

1. Browser me [python.org](https://www.python.org/downloads/) kholo aur
   **Python 3.11 ya usse naya** version download karo.
2. Installer chalao. **Sabse important:** pehli screen par
   **"Add python.exe to PATH"** wala checkbox **tick** karo, phir
   "Install Now" dabao.
3. Install ke baad check karo: Start menu se **PowerShell** kholo aur likho:

   ```powershell
   python --version
   ```

   `Python 3.11.x` (ya naya) dikhna chahiye. Agar error aaye, to PATH wala
   tick miss hua hai — Python dobara install karke tick zaroor karo.

> Koi extra library install karne ki zaroorat **nahi** hai. Ye project sirf
> Python ki standard library use karta hai. (Sirf Gold/MT5 ke liye baad me
> ek optional package lagega — neeche dekho.)

### Step 2: Project folder laptop par rakho

- Is `ai-trading-desk` folder ko unzip/copy karke laptop par kisi simple
  jagah rakho, jaise `C:\ai-trading-desk` ya Documents me.
- Folder ke andar `trading_desk`, `tests`, `docs` folders aur ye
  `README.md` dikhna chahiye.

### Step 3: Folder me PowerShell kholo

Sabse easy tareeka: File Explorer me `ai-trading-desk` folder kholo,
address bar me `powershell` type karke Enter dabao. PowerShell usi folder
me khul jayega. (Ya PowerShell kholkar `cd C:\ai-trading-desk` likho.)

Ab neeche wale commands ek-ek karke try karo.

---

## 2. Commands — kya chalana hai

### Pehle demo dekho (bina internet, bina kisi key ke)

```powershell
python -m trading_desk demo
```

Ye **synthetic (nakli, sirf demo ke liye banaya gaya) data** par pura system
chalakar dikhata hai — strategies, alerts, sab kuch. Output me data ko
`SYNTHETIC` label kiya jata hai. **Demo ke numbers real market performance
nahi hain** — ye sirf software check karne ke liye hai.

### Tests chalao (software sahi hai ya nahi, ye confirm karo)

```powershell
python -m unittest discover -s tests -v
```

Saare tests `ok` aane chahiye. Agar koi test fail ho, to output ka screenshot
ya text sambhal kar rakho aur aage badhne se pehle wo fix karwao.

### Dashboard kholo

```powershell
python -m trading_desk dashboard
```

Phir browser me ye address kholo:

```text
http://127.0.0.1:8765
```

Dashboard **read-only** hai (sirf status/signals/health dikhata hai, koi
button se trade nahi lagta) aur sirf aapke apne laptop par khulta hai —
internet par nahi. Band karne ke liye PowerShell me `Ctrl + C` dabao.

### BTC live alerts (public data — koi API key nahi chahiye)

```powershell
python -m trading_desk live-btc
```

- Ye Binance ke **public** data se BTCUSDT scan karta hai. **Binance/Bybit
  API key ki zaroorat nahi hai** — public market data bina key ke milta hai.
  Key mat banao, mat bhejo.
- Jab tak Telegram setup nahi hota (neeche dekho), alerts **dry-run** mode
  me PowerShell screen par hi print hote hain. Ye normal hai, error nahi.
- **Ek important baat:** kuch regions me Binance ka futures API
  `HTTP 451` (geo-block) deta hai — 20 Dec 2026 ko hamare test me aisa
  hua. Tab bot khud Binance ke public **spot** mirror
  (`data-api.binance.vision`) se data leta hai aur screen par saaf likhta
  hai `Data source: binance-SPOT mirror...`. Spot aur futures ka price
  thoda alag hota hai, isliye ye line hamesha check karna. Bybit bhi us
  test me 403 de raha tha.
- Band karne ke liye `Ctrl + C`.

### Apne CSV data par backtest

```powershell
python -m trading_desk backtest --csv file.csv --symbol BTCUSDT
```

`file.csv` ki jagah apni candle-data CSV file ka naam/path likho.
Backtest me spread, commission, slippage (aur BTC par funding) costs shamil
hote hain, fill next candle ke open par mana jata hai, aur agar ek hi candle
me SL aur TP dono aayein to pehle SL hit mana jata hai (conservative rule).
Kam trades par win-rate ki jagah **`INSUFFICIENT HISTORICAL DATA`** dikhega —
ye jaan-bujh kar hai, taaki chhote sample par jhootha confidence na bane.

---

## 3. Telegram aur MT5 — credentials kahan jayenge (baad me)

> 🔒 **Golden rule: koi bhi token, password ya key kabhi chat me mat bhejo,
> aur code me mat likho.** Neeche wale tareeke hi sahi hain.

### Telegram alerts (jab aap ready ho)

1. Telegram me **@BotFather** se apna bot banao — wahan se ek **bot token**
   milega. Apni **chat ID** bhi chahiye hogi.
2. Dono cheezein laptop par **environment variables** me rakho:
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
3. Set karne ka tareeka: Windows Settings → search "environment variables" →
   "Edit the system environment variables" → Environment Variables → User
   variables me dono naam aur value add karo. Phir naya PowerShell kholkar
   bot chalao.
4. Jab tak ye set nahi hain, bot dry-run mode me screen par alerts print
   karta rahega — koi error nahi, koi zabardasti nahi.

### Gold (XAUUSD) — Exness MT5

1. Laptop par **Exness ka MetaTrader 5 (MT5) terminal** install karo aur
   **usi terminal ke andar** apne account se login karo. Password sirf
   terminal me jata hai — bot ko password kabhi nahi milta, aur aapko wo
   kahin aur likhna/bhejna nahi hai.
2. Python ko MT5 se jodne ke liye ek optional package lagega:

   ```powershell
   pip install MetaTrader5
   ```

   Ye is project ka ekmatra non-stdlib package hai, aur sirf Gold ke liye.
3. Gold bot tabhi data payega jab laptop on ho, internet ho, aur MT5
   terminal khula + logged-in ho. Terminal band = Gold data unavailable —
   bot ye saaf-saaf batayega, nakli data nahi banayega.
4. **Ek important sach:** Gold ka MT5 volume **broker tick volume** hota hai
   (price kitni baar update hua), exchange ka real buy/sell order flow
   **nahi**. Isliye Gold par order-flow wali strategy (Strategy 3) ya to
   `ESTIMATED` label ke saath chalegi ya data-unavailable rahegi — BTC jaisa
   real aggressor volume Gold par exist hi nahi karta. Detail:
   `docs/STRATEGY_SPECS.md` Strategy 3.

### Auto-start (laptop on hote hi bot chale)

Options, easy se advanced tak:

1. **Startup folder** — `Win + R` dabakar `shell:startup` likho, us folder me
   bot chalane wale shortcut/`.bat` file rakho. Login par bot chalega.
2. **Task Scheduler** (recommended) — "At log on" trigger par task banao,
   failure par restart set karo, output log file me bhejo.
3. **NSSM / Windows Service** — baad ka option, jab hamesha-on machine ya
   cloud par jayein. Abhi zaroorat nahi.

Yaad rakho: laptop sleep = bot sleep. Wake hone par bot purani candles ko
fresh samajhkar alert nahi dega; feed stale hai to health warning dega.

---

## 4. Project map — kaunsi file kya karti hai

```text
ai-trading-desk/
├── README.md                  ← ye file (setup guide)
├── docs/
│   ├── ARCHITECTURE.md        ← system design, safety, limitations
│   └── STRATEGY_SPECS.md      ← 4 strategies ke exact mathematical rules
├── trading_desk/
│   ├── __main__.py            ← commands (demo/dashboard/live-btc/backtest)
│   ├── models.py              ← Candle, Signal jaise data types
│   ├── config.py              ← settings + environment variables padhna
│   ├── aggregation.py         ← 1H/15M/5M candle series banana/align karna
│   ├── adapters.py            ← Binance/Bybit/MT5/CSV/demo data lana
│   ├── structure.py           ← swings, MSS/BOS, liquidity, FVG, sessions
│   ├── orderflow.py           ← buy/sell aggressor volume, delta, absorption
│   ├── strategies.py          ← 4 independent strategy engines (L1→L2→L3)
│   ├── backtest.py            ← historical replay, costs, metrics
│   ├── risk.py                ← risk limits, emergency stop
│   ├── telegram.py            ← alert format + bhejna (dry-run default)
│   ├── controller.py          ← Master Controller: dedupe, health, priority
│   ├── dashboard.py           ← read-only local dashboard
│   └── demo.py                ← synthetic-data demo
└── tests/                     ← unit tests (python -m unittest ...)
```

**4 strategies** (har ek bilkul independent — ek dusri ki confirmation ka
wait **kabhi** nahi karti):

1. **Liquidity Sweep + MSS + FVG Retest**
2. **Breakout + Retest**
3. **Order Flow Absorption Reversal** (BTC par real exchange flow; Gold par
   estimated/unavailable — upar dekho)
4. **Failed Breakout / Liquidity Trap**

Master Controller sirf duplicate alerts rokta hai, risk conflicts aur health
dekhta hai, aur notification priority sambhalta hai. Wo strategies ko
confirm/cancel **nahi** karta.

---

## 5. Phase status — 7 phases me hum kahan hain

| Phase | Kaam | Status |
|---|---|---|
| 1 | Live data foundation (adapters, structure) | ✅ Core done |
| 2 | Strategy engines (4 independent) | ✅ v1 done |
| 3 | Backtesting (costs ke saath) | ✅ Core done — real historical data par in-sample / out-of-sample / walk-forward runs abhi baki |
| 4 | Telegram alerts | 🟡 Formatter + sender ready, dry-run default — live bhejne ke liye aapke laptop par environment variables chahiye |
| 5 | Chart overlays | ❌ Abhi nahi |
| 6 | Paper trading (forward test) | ❌ Abhi nahi |
| 7 | Automatic execution | ⛔ **Authorized nahi hai** — alag se explicit approval + forward testing ke baad hi socha jayega |

---

## 6. Honest next steps aur warnings

**Next steps (sahi order me):**

1. Laptop par Python install karke `demo` aur `tests` chalakar confirm karo
   ki sab chalta hai.
2. `live-btc` dry-run me kuch din alerts dekho — bina paisa lagaye, sirf
   observe karo ki L1/L2/L3 kab aur kyun aate hain.
3. Real historical data par har strategy ka alag backtest → out-of-sample →
   walk-forward karo. 100 trades se kam par win-rate mat dekho — system
   `INSUFFICIENT HISTORICAL DATA` hi dikhayega, aur wahi sach hai.
4. Jab ready ho, Telegram environment variables set karke alerts phone par
   lo; MT5 terminal + `MetaTrader5` package se Gold jodo.
5. Phir paper trading (Phase 6). Execution (Phase 7) uske baad bhi alag
   decision hai.

**Warnings — hamesha yaad rakho:**

- ⚠️ **Alert-only hai.** Koi auto-trade nahi hota. L3 alert ka matlab
  "setup trigger hua" hai, "profit pakka" bilkul nahi.
- ⚠️ **Profit guarantee nahi.** Backtest ≠ future. Spread badh sakta hai,
  slippage hota hai, market regime badalta hai.
- ⚠️ **Demo data synthetic hai** — uske results ko performance mat samjho.
- ⚠️ **Gold tick volume ≠ order flow.** Dono ko kabhi ek mat samjho.
- ⚠️ **Loss ke baad risk kabhi mat badhao.** System me aisa koi rule nahi
  hai, aur manually bhi mat karo.
- ⚠️ **Secrets chat/code me kabhi nahi.** Token sirf environment variable
  me, MT5 password sirf MT5 terminal me.
- ⚠️ REST polling ki wajah se alerts me kuch seconds ki deri ho sakti hai —
  ye scalping system nahi hai.
---

## V2 (2026-12-20) — 7 Agents + Paper Trading + SQLite

Windows par sabse asaan: **START.bat** double-click karo, dashboard
browser me khulega (http://127.0.0.1:8765). Band karne ke liye
**STOP.bat**. Detail: `docs/INSTALLATION_GUIDE.md`.

Naye commands:
- `python -m trading_desk run` — poora V2 system (BTC + Gold bots,
  7 agents async, paper trading, dashboard)
- `python -m trading_desk init-db` — SQLite database banao
- `python -m trading_desk agents-demo` — 7 agents synthetic signal par
- `python -m trading_desk paper-report` — paper performance (honest)

Reports: `FINAL_IMPLEMENTATION_REPORT.md`, `docs/TEST_REPORT.md`,
`docs/BACKTEST_REPORT.md`, `docs/TROUBLESHOOTING.md`, `NOTICE.md`.
