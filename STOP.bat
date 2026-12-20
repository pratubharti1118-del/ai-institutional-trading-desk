@echo off
title AI Trading Desk V2 - Stop
cd /d "%~dp0"
echo AI Trading Desk band kiya ja raha hai...
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*trading_desk*run*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force; Write-Host ('Stopped PID ' + $_.ProcessId) }"
echo Ho gaya. Database aur signal history safe hai (data\trading_desk.db).
pause
