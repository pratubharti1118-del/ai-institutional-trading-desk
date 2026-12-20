@echo off
title AI Trading Desk V2 (Alert-Only + Paper Trading)
cd /d "%~dp0"
echo ============================================================
echo  AI TRADING DESK V2 - Alert-Only + Paper Trading
echo  Ye software khud koi trade NAHI lagata.
echo ============================================================
where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python nahi mila. python.org se Python 3.11+ install karo,
  echo         pehli screen par "Add python.exe to PATH" tick zaroor karo.
  pause
  exit /b 1
)
if not exist data mkdir data
if not exist logs mkdir logs
echo Database check...
python -m trading_desk init-db
echo.
echo System start ho raha hai. Dashboard browser me khulega:
echo   http://127.0.0.1:8765
echo Band karne ke liye STOP.bat chalao ya is window me Ctrl+C dabao.
echo.
python -m trading_desk run --port 8765 --poll-seconds 60 >> logs\trading_desk.log 2>&1
echo.
echo System band ho gaya. Log: logs\trading_desk.log
pause
