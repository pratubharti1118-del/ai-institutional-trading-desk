# Troubleshooting — AI Trading Desk V2

## START.bat par "Python nahi mila"
Python install karte waqt "Add python.exe to PATH" tick miss hua hai.
Python dobara install karke tick karo, phir START.bat chalao.

## Dashboard nahi khula
Browser me khud http://127.0.0.1:8765 kholo. Agar phir bhi nahi khule,
`logs\trading_desk.log` file kholkar aakhri lines padho. Port 8765 kisi
aur program ke paas ho to STOP.bat chalakar dobara START karo.

## BTC source par "SPOT mirror" likha hai
Kuch regions me Binance futures API geo-block (HTTP 451) hota hai.
Tab bot public spot mirror se data leta hai aur saaf label karta hai.
Spot aur futures price me thoda farq ho sakta hai — alert par hamesha
source line check karo.

## Gold par "SYNTHETIC GOLD FEED" likha hai
MT5 connected nahi hai. Check karo: (1) Exness MT5 terminal khula aur
login hai? (2) `pip install MetaTrader5` kiya hai? (3) Symbol ka naam
broker par XAUUSD hi hai? (kuch brokers par XAUUSDm jaisa hota hai —
aisa ho to hume batao, config badal denge.)

## Telegram alert nahi aa raha
1. Environment variables TELEGRAM_BOT_TOKEN aur TELEGRAM_CHAT_ID set
   hain? Set karne ke baad START.bat dobara chalana zaroori hai.
2. Apne bot ko Telegram me pehle ek message bheja tha? Bina iske bot
   tumhe message nahi bhej sakta.
3. Log me "dry-run" likha hai to token system ko mila hi nahi.

## Koi signal nahi aa raha
Normal hai — strategies sakht hain, har ghante signal nahi banta.
Dashboard par bot status OK aur polls badh rahe hain to system sahi hai.
Signal ki jaldi me rules mat badlo.

## Laptop slow lag raha hai
System lagbhag 30-50 MB RAM leta hai. Poll interval badhana ho to
START.bat me `--poll-seconds 60` ko 120 kar do.

## Database / history
Sab data `data\trading_desk.db` (SQLite) me hai. Backup ke liye is
file ko copy kar lo. Delete karne se history chali jayegi, system
nayi file bana lega.
