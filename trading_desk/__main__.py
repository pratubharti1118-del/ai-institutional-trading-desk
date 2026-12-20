"""Command line interface: python -m trading_desk <command>.

Subcommands: demo, backtest, live-btc, dashboard, run (V2 full
system), snapshot (GitHub live workshop page), init-db,
agents-demo, paper-report.  Alert-only
throughout; live mode polls public Binance data and sends dry-run
alerts.  There is no order-execution path in this package.
"""

from __future__ import annotations

import argparse
import csv
import inspect
import json
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone

from .backtest import (Costs, probability_label, run_backtest,
                       split_in_out_sample)
from .controller import MasterController
from .risk import RiskManager
from .strategies import ALL_STRATEGIES, Candle
from .telegram import TelegramSender

_ALIASES = {
    "sweep": "Liquidity Sweep + MSS + FVG Retest",
    "liquidity": "Liquidity Sweep + MSS + FVG Retest",
    "breakout": "Breakout + Retest",
    "absorption": "Order Flow Absorption Reversal",
    "orderflow": "Order Flow Absorption Reversal",
    "failed": "Failed Breakout / Liquidity Trap",
    "trap": "Failed Breakout / Liquidity Trap",
}


def _select_strategies(name: str):
    if not name or name.lower() == "all":
        return list(ALL_STRATEGIES)
    wanted = _ALIASES.get(name.lower(), name)
    selected = [cls for cls in ALL_STRATEGIES
                if cls.name.lower() == wanted.lower()
                or cls.__name__.lower() == name.lower()]
    if not selected:
        raise SystemExit(
            f"unknown strategy {name!r}; choose 'all', an alias "
            f"{sorted(_ALIASES)}, or one of "
            f"{[cls.name for cls in ALL_STRATEGIES]}")
    return selected


# ---------------------------------------------------------------------------
# CSV loading (sibling adapter first, local fallback)
# ---------------------------------------------------------------------------

def _parse_ts(value: str) -> datetime:
    value = value.strip()
    try:
        number = float(value)
    except ValueError:
        number = None
    if number is not None:
        seconds = number / 1000.0 if number > 1e11 else number
        return datetime.fromtimestamp(seconds, tz=timezone.utc)
    text = value.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        parsed = datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _load_csv_local(path: str, symbol: str):
    candles = []
    with open(path, newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            data = {str(k).strip().lower(): v for k, v in row.items()}
            ts_raw = next((data[k] for k in
                           ("timestamp", "ts", "time", "date", "datetime")
                           if data.get(k)), None)
            if ts_raw is None:
                raise SystemExit("CSV needs a timestamp/ts/time column")

            def num(*keys, default=None):
                for key in keys:
                    if data.get(key) not in (None, ""):
                        return float(data[key])
                return default

            candles.append(Candle(
                symbol=symbol, ts=_parse_ts(str(ts_raw)),
                open=num("open"), high=num("high"), low=num("low"),
                close=num("close"), volume=num("volume", default=0.0),
                tick_volume=num("tick_volume", "tickvolume"),
                buy_volume=num("buy_volume", "buyvolume"),
                sell_volume=num("sell_volume", "sellvolume"),
            ))
    candles.sort(key=lambda c: c.ts)
    return candles


def _load_csv(path: str, symbol: str):
    try:
        from .adapters import CSVReplayAdapter
    except Exception:
        return _load_csv_local(path, symbol)
    try:
        return list(CSVReplayAdapter(path, symbol).load())
    except Exception as exc:
        print(f"CSVReplayAdapter failed ({exc}); using local CSV loader",
              file=sys.stderr)
        return _load_csv_local(path, symbol)


# ---------------------------------------------------------------------------
# Subcommands
# ---------------------------------------------------------------------------

def _cmd_demo(_args) -> int:
    from .demo import run_demo
    run_demo()
    return 0


def _print_metrics(name: str, metrics: dict) -> None:
    print(f"\n{name}")
    print(f"  trades={metrics['total']} wins={metrics['wins']} "
          f"losses={metrics['losses']} "
          f"win_rate={metrics['win_rate']:.1%}")
    avg_rr = metrics["avg_rr"]
    pf = metrics["profit_factor"]
    print(f"  net_r={metrics['net_r']:.2f} "
          f"expectancy_r={metrics['expectancy_r']:.3f} "
          f"max_drawdown_r={metrics['max_drawdown_r']:.2f}")
    print(f"  avg_rr={'n/a' if avg_rr is None else f'{avg_rr:.2f}'} "
          f"profit_factor={'n/a' if pf is None else f'{pf:.2f}'} "
          f"avg_mae_r={metrics['avg_mae_r']:.2f} "
          f"avg_mfe_r={metrics['avg_mfe_r']:.2f}")
    print(f"  max_consecutive_wins={metrics['max_consecutive_wins']} "
          f"max_consecutive_losses={metrics['max_consecutive_losses']} "
          f"skipped_signals={metrics.get('skipped_signals', 0)}")
    for session, bucket in sorted(metrics["by_session"].items()):
        print(f"    {session}: trades={bucket['total']} "
              f"win_rate={bucket['win_rate']:.1%} "
              f"net_r={bucket['net_r']:.2f}")
    print(f"  {probability_label(metrics)}")


def _cmd_backtest(args) -> int:
    candles = _load_csv(args.csv, args.symbol)
    if not candles:
        print("No candles loaded.", file=sys.stderr)
        return 1
    costs = Costs(spread=args.spread,
                  commission_per_trade=args.commission,
                  slippage=args.slippage,
                  funding_rate_per_day=args.funding)
    in_sample, out_sample = split_in_out_sample(candles, ratio=0.7)
    print(f"{args.symbol}: {len(candles)} candles "
          f"({candles[0].ts.isoformat()} .. {candles[-1].ts.isoformat()})")
    print(f"In-sample {len(in_sample)} / out-of-sample "
          f"{len(out_sample)} candles (70/30 split)")
    for cls in _select_strategies(args.strategy):
        result = run_backtest(lambda cls=cls: cls(args.symbol),
                              candles, costs=costs)
        _print_metrics(cls.name, result["metrics"])
        for label, subset in (("in-sample", in_sample),
                              ("out-of-sample", out_sample)):
            sub = run_backtest(lambda cls=cls: cls(args.symbol),
                               subset, costs=costs)["metrics"]
            print(f"  {label}: trades={sub['total']} "
                  f"win_rate={sub['win_rate']:.1%} "
                  f"net_r={sub['net_r']:.2f} | "
                  f"{probability_label(sub)}")
    return 0


def _interval_minutes(interval: str) -> int:
    units = {"m": 1, "h": 60, "d": 1440}
    return int(interval[:-1]) * units[interval[-1]]


def _fetch_btc_local(symbol: str, interval: str, limit: int):
    """Public Binance REST fallback (read-only) when the sibling
    adapters module is unavailable."""
    base = "https://api.binance.com/api/v3"
    url = f"{base}/klines?symbol={symbol}&interval={interval}&limit={limit}"
    with urllib.request.urlopen(url, timeout=15) as response:
        rows = json.loads(response.read().decode("utf-8"))
    candles = []
    for row in rows:
        candles.append(Candle(
            symbol=symbol,
            ts=datetime.fromtimestamp(row[0] / 1000.0, tz=timezone.utc),
            open=float(row[1]), high=float(row[2]), low=float(row[3]),
            close=float(row[4]), volume=float(row[5]),
            timeframe_minutes=_interval_minutes(interval),
        ))
    # Attach aggressor delta from recent aggTrades.
    try:
        url = f"{base}/aggTrades?symbol={symbol}&limit=1000"
        with urllib.request.urlopen(url, timeout=15) as response:
            trades = json.loads(response.read().decode("utf-8"))
        span = timedelta(minutes=_interval_minutes(interval))
        for candle in candles:
            buy = sell = 0.0
            start_ms = candle.ts.timestamp() * 1000
            end_ms = (candle.ts + span).timestamp() * 1000
            for trade in trades:
                if start_ms <= trade["T"] < end_ms:
                    if trade["m"]:  # buyer is maker -> seller aggressor
                        sell += float(trade["q"])
                    else:
                        buy += float(trade["q"])
            if buy or sell:
                candle.buy_volume, candle.sell_volume = buy, sell
    except Exception as exc:
        print(f"aggTrades delta unavailable ({exc}); absorption "
              "strategy will report data unavailable", file=sys.stderr)
    return candles


def _fetch_btc(symbol: str, interval: str, limit: int):
    try:
        from .adapters import BinanceAdapter
    except Exception:
        return _fetch_btc_local(symbol, interval, limit)
    adapter = BinanceAdapter()
    candles = list(adapter.fetch_klines(symbol, interval, limit))
    # Always show WHERE the data came from (futures vs spot mirror).
    print(f"Data source: {getattr(adapter, 'last_source', 'binance')}")
    try:
        fetch_trades = adapter.fetch_agg_trades
        params = inspect.signature(fetch_trades).parameters
        if "limit" in params:
            trades = fetch_trades(symbol, limit=1000)
        else:
            trades = fetch_trades(symbol)
        attached = adapter.attach_delta(candles, trades)
        if attached is not None:
            candles = list(attached)
    except Exception as exc:
        print(f"aggTrades delta unavailable ({exc}); absorption "
              "strategy will report data unavailable", file=sys.stderr)
    return candles


def _cmd_live_btc(args) -> int:
    symbol = "BTCUSDT"
    strategies = [cls(symbol) for cls in ALL_STRATEGIES]
    controller = MasterController(
        risk_manager=RiskManager(),
        sender=TelegramSender(dry_run=True))
    span = timedelta(minutes=_interval_minutes(args.interval))
    last_fed = None
    print(f"Live {symbol} {args.interval} polling (public data, "
          "dry-run alerts, alert-only). Ctrl-C to stop.")
    try:
        while True:
            candles = _fetch_btc(symbol, args.interval, limit=200)
            now = datetime.now(timezone.utc)
            closed = [c for c in candles if c.ts + span <= now]
            new = [c for c in closed
                   if last_fed is None or c.ts > last_fed]
            warmup = last_fed is None
            sent = 0
            for candle in new:
                for strategy in strategies:
                    for signal in strategy.on_candle(candle):
                        # On the first poll, history is warm-up only:
                        # alert solely on the latest closed candle.
                        if warmup and candle is not new[-1]:
                            continue
                        if controller.receive(signal):
                            sent += 1
                last_fed = candle.ts
            health = {
                "source": "Binance public",
                "symbol": symbol,
                "interval": args.interval,
                "candles_fetched": len(candles),
                "new_closed_candles": len(new),
                "last_candle_ts": (closed[-1].ts.isoformat()
                                   if closed else None),
                "polled_at": now.isoformat(),
                "absorption_data_unavailable":
                    strategies[2].data_unavailable,
            }
            controller.set_feed_health(health)
            print(f"Feed health: {health} alerts_sent={sent}")
            if args.once:
                return 0
            time.sleep(args.poll_seconds)
    except KeyboardInterrupt:
        print("\nStopped cleanly.")
        return 0


def _cmd_dashboard(args) -> int:
    from .dashboard import serve
    from .demo import SYNTHETIC_LABEL, synthetic_candles
    candles = synthetic_candles()
    strategies = [cls("BTCUSDT") for cls in ALL_STRATEGIES]
    signals = []
    for candle in candles:
        for strategy in strategies:
            signals.extend(strategy.on_candle(candle))
    latest: dict = {}
    for signal in signals:
        latest[signal.setup_id] = signal
    from .runtime import SYNTHETIC_GOLD_LABEL, _candle_dict, \
        _price_stats, synthetic_gold_candles
    gold_candles = synthetic_gold_candles()
    state = {
        "version": "V3", "alert_only": True,
        "btc": {"status": SYNTHETIC_LABEL, "symbol": "BTCUSDT"},
        "gold": {"status": SYNTHETIC_GOLD_LABEL, "symbol": "XAUUSD"},
        "bots": {
            "BTCUSDT": {"source": SYNTHETIC_LABEL, "polls": 1,
                        "signals_emitted": len(latest),
                        "health": {"status": SYNTHETIC_LABEL,
                                   "candles": len(candles)},
                        **_price_stats(candles),
                        "candles": [_candle_dict(c)
                                    for c in candles[-120:]]},
            "XAUUSD": {"source": SYNTHETIC_GOLD_LABEL, "polls": 1,
                       "signals_emitted": 0,
                       "health": {"status": SYNTHETIC_GOLD_LABEL,
                                  "candles": len(gold_candles)},
                       **_price_stats(gold_candles),
                       "candles": [_candle_dict(c)
                                   for c in gold_candles[-120:]]},
        },
        "active_signals": list(latest.values()),
        "feed_health": {"source": "SYNTHETIC DEMO",
                        "candles": len(candles)},
        "strategies": {s.name: s.enabled for s in strategies},
        "paper": {"open_trades": 0, "closed_trades": 0, "net_r": 0,
                  "win_rate_label": "INSUFFICIENT SAMPLE (n=0, need 100)",
                  "by_strategy": {}},
        "paper_trades": [], "signal_history": [],
        "signal_counts": {}, "agents": {}, "agents_by_name": {},
        "feed_health_log": [], "equity_curve": [],
        "risk": {"daily_r": 0.0, "consecutive_losses": 0,
                 "emergency_stop": False},
    }
    serve(lambda: state, port=args.port)
    return 0



def _cmd_run(args) -> int:
    """V2 full system: BTC + Gold bots, agents, paper, dashboard."""
    import os
    import webbrowser
    from .dashboard import make_server
    from .runtime import DeskRuntime
    runtime = DeskRuntime(db_path=args.db, poll_seconds=args.poll_seconds)
    sender = runtime.sender
    print("AI Trading Desk V2 — ALERT-ONLY + PAPER TRADING")
    print("Telegram:", "configured (env)" if sender.configured
          else "dry-run (TELEGRAM_BOT_TOKEN/CHAT_ID env nahi hai)")
    print("Gold: MT5 terminal mile to real broker data, warna "
          "labelled SYNTHETIC feed.")
    runtime.start()
    server = make_server(runtime.get_state, port=args.port)
    url = f"http://127.0.0.1:{args.port}"
    print(f"Dashboard: {url}  (band karne ke liye Ctrl+C / STOP.bat)")
    if not args.no_browser and not os.environ.get("TRADING_DESK_NO_BROWSER"):
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        if args.once:
            import time as _t
            _t.sleep(args.run_seconds)
            print(json.dumps(runtime.poll_all(), default=str, indent=1))
            print("Paper:", json.dumps(runtime.storage.performance(),
                                       default=str))
            print("Signals:", runtime.storage.signal_counts())
        else:
            server.serve_forever()
    except KeyboardInterrupt:
        print("\nBand ho raha hai (safe shutdown)...")
    finally:
        server.server_close()
        runtime.stop()
    return 0


def _cmd_init_db(args) -> int:
    from .storage import Storage
    storage = Storage(args.db)
    storage.set_state("initialized_by", "init-db")
    print(f"SQLite database taiyaar: {args.db} "
          "(signals, agent_reports, paper_trades, feed_health, bot_state)")
    storage.close()
    return 0


def _cmd_agents_demo(_args) -> int:
    from .agents import ResearchTeam, format_agent_summary
    from .demo import synthetic_candles
    candles = synthetic_candles(n=80)
    strategies = [cls("BTCUSDT") for cls in ALL_STRATEGIES]
    latest = None
    for candle in candles:
        for strategy in strategies:
            for signal in strategy.on_candle(candle):
                if signal.level >= 2:
                    latest = signal
    if latest is None:
        print("Synthetic demo mein L2/L3 signal nahi mila.")
        return 1
    team = ResearchTeam()
    reports = team.analyze_sync(latest, candles,
                                {"risk": {"daily_r": 0.0,
                                          "consecutive_losses": 0,
                                          "open_positions": 0}})
    print("SYNTHETIC DEMO DATA — not real market data")
    print(format_agent_summary(latest, reports))
    team.shutdown()
    return 0


def _cmd_paper_report(args) -> int:
    from .storage import Storage
    storage = Storage(args.db)
    print(json.dumps(storage.performance(), indent=1, default=str))
    print("Signal counts:", storage.signal_counts())
    storage.close()
    return 0

def _cmd_snapshot(args) -> int:
    """One live scan -> self-contained dashboard HTML (GitHub Pages)."""
    from .snapshot import generate_snapshot
    summary = generate_snapshot(out_path=args.out, db_path=args.db)
    print(json.dumps(summary, indent=1, default=str))
    print(f"Snapshot taiyaar: {args.out} "
          "(BTC source page par labelled hai; Gold MT5 na ho to "
          "SYNTHETIC labelled rahega)")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="trading_desk",
        description="AI institutional trading desk (alert-only)")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("demo", help="run the synthetic demo")

    backtest = sub.add_parser("backtest", help="backtest from a CSV file")
    backtest.add_argument("--csv", required=True)
    backtest.add_argument("--symbol", default="BTCUSDT")
    backtest.add_argument("--strategy", default="all")
    backtest.add_argument("--spread", type=float, default=0.0)
    backtest.add_argument("--slippage", type=float, default=0.0)
    backtest.add_argument("--commission", type=float, default=0.0)
    backtest.add_argument("--funding", type=float, default=0.0)

    live = sub.add_parser("live-btc", help="poll public Binance BTC data")
    live.add_argument("--interval", default="5m")
    live.add_argument("--poll-seconds", type=int, default=60)
    live.add_argument("--once", action="store_true")

    dashboard = sub.add_parser("dashboard", help="serve demo dashboard")
    dashboard.add_argument("--port", type=int, default=8765)

    run = sub.add_parser("run", help="V2 full system (bots+agents+dashboard)")
    run.add_argument("--port", type=int, default=8765)
    run.add_argument("--poll-seconds", type=int, default=60)
    run.add_argument("--db", default="data/trading_desk.db")
    run.add_argument("--once", action="store_true",
                     help="run briefly, print health, exit (testing)")
    run.add_argument("--run-seconds", type=int, default=5)
    run.add_argument("--no-browser", action="store_true")

    init_db = sub.add_parser("init-db", help="create SQLite database")
    init_db.add_argument("--db", default="data/trading_desk.db")

    sub.add_parser("agents-demo", help="7 agents on synthetic signal")

    paper = sub.add_parser("paper-report", help="paper trading performance")
    paper.add_argument("--db", default="data/trading_desk.db")

    snap = sub.add_parser(
        "snapshot", help="one live scan -> dashboard HTML file")
    snap.add_argument("--out", default="site/index.html")
    snap.add_argument("--db", default="data/trading_desk.db")

    args = parser.parse_args(argv)
    handlers = {"demo": _cmd_demo, "backtest": _cmd_backtest,
                "live-btc": _cmd_live_btc, "dashboard": _cmd_dashboard,
                "run": _cmd_run, "init-db": _cmd_init_db,
                "agents-demo": _cmd_agents_demo,
                "paper-report": _cmd_paper_report,
                "snapshot": _cmd_snapshot}
    if args.command not in handlers:
        parser.print_help()
        return 2
    return handlers[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
