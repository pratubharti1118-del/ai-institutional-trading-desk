#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
mkdir -p data logs
python3 -m trading_desk init-db
echo "Dashboard: http://127.0.0.1:8765 (Ctrl+C to stop)"
python3 -m trading_desk run --port 8765 --poll-seconds 60
