# Installation Guide — AI Trading Desk V2 (Windows Laptop)

Laptop: Asus i3-1215U, 8GB RAM ke liye optimized. Sirf Python chahiye,
koi paid software/API nahi. System **alert-only + paper trading** hai —
khud koi trade nahi lagata.

## Step 1: Python install (ek baar)
1. https://www.python.org/downloads/ se Python 3.11 ya naya download karo.
2. Installer ki pehli screen par **"Add python.exe to PATH"** tick karo.
3. "Install Now" dabao.

## Step 2: Project folder
Zip ko unzip karke folder kisi simple jagah rakho, jaise `C:\ai-trading-desk`.
Folder me `START.bat`, `STOP.bat`, `trading_desk` folder dikhna chahiye.

## Step 3: Start karo
**START.bat** par double-click karo. Dashboard browser me apne aap khulega:
http://127.0.0.1:8765
Band karne ke liye **STOP.bat** chalao.

BTC bot turant Binance public data se chalega (koi API key nahi chahiye).
Gold bot: MT5 setup (Step 4) se pehle dashboard par "SYNTHETIC GOLD FEED"
likha aayega — ye asli gold data nahi hai, sirf test feed hai.

## Step 4: Gold ke liye Exness MT5 (Windows par)
1. Exness MetaTrader 5 terminal install karke apne account me login karo.
   Terminal khula rakho.
2. PowerShell me chalao: `pip install MetaTrader5`
3. START.bat dobara chalao. Dashboard par Gold source
   "Exness MT5 terminal" dikhna chahiye.
Note: MT5 ka tick_volume broker tick count hai, exchange order flow nahi.
Gold order-flow isliye hamesha UNAVAILABLE label hota hai.

## Step 5: Telegram alerts (optional, free)
1. Telegram me @BotFather se bot banao, token milega.
2. Apne bot ko message bhejo, phir chat ID pata karo
   (@userinfobot se).
3. Windows search me "Environment Variables" kholo aur do variables banao:
   - `TELEGRAM_BOT_TOKEN` = tumhara token
   - `TELEGRAM_CHAT_ID` = tumhari chat ID
4. START.bat dobara chalao. Token kabhi code ya GitHub me mat rakho.
Bina token ke alerts screen/log me dry-run print hote hain — system
phir bhi chalta hai.

## Roz ka istemal
- Subah START.bat, raat ko STOP.bat. Laptop chalu hai to BTC + Gold
  monitor hote rahenge, setup bane to Telegram alert aayega.
- Dashboard: bots ki health, active signals, 7 agents ki report,
  paper trades aur signal history.
- Paper trading results asli performance nahi hain. 100 trades se
  pehle win-rate par bharosa mat karo (system khud INSUFFICIENT
  SAMPLE likhta hai).
