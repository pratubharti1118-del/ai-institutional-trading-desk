"""Read-only status dashboard (single HTML page, inline CSS).

Strategy toggles are displayed read-only in v1 — changing them here is
not supported and the page says so.  Alert-only: no order controls.
"""

from __future__ import annotations

import html
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_CSS = """
body{font-family:system-ui,sans-serif;margin:2rem;background:#111;color:#eee}
.banner{background:#7a1f1f;padding:.75rem 1rem;border-radius:.5rem;
 font-weight:700;letter-spacing:.05em}
.cards{display:flex;gap:1rem;flex-wrap:wrap;margin:1rem 0}
.card{background:#1d1d1d;border:1px solid #333;border-radius:.5rem;
 padding:1rem;min-width:220px}
table{border-collapse:collapse;width:100%;margin:1rem 0}
th,td{border:1px solid #333;padding:.4rem .6rem;text-align:left}
th{background:#222}.muted{color:#999}
"""


def _get(obj, key, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _esc(value) -> str:
    return html.escape("" if value is None else str(value))


def _fmt(value) -> str:
    return "—" if value is None else f"{float(value):.2f}"


def _status_card(title: str, info, signals) -> str:
    if isinstance(info, dict) and info:
        rows = "".join(
            f"<div>{_esc(k)}: {_esc(v)}</div>" for k, v in info.items())
    elif info:
        rows = f"<div>{_esc(info)}</div>"
    else:
        rows = '<div class="muted">No data yet</div>'
    active = [s for s in signals
              if str(_get(s, "instrument", "")).upper()
              in (title.upper(), "BTCUSDT" if title == "BTC" else "XAUUSD")]
    rows += f"<div>Active setups: {len(active)}</div>"
    return f'<div class="card"><h2>{_esc(title)}</h2>{rows}</div>'


def _v2_sections(state: dict) -> str:
    parts = []
    bots = state.get("bots") or {}
    if bots:
        rows = "".join(
            f"<tr><td>{_esc(sym)}</td><td>{_esc(info.get('source'))}</td>"
            f"<td>{_esc((info.get('health') or {}).get('status', '—'))}</td>"
            f"<td>{_esc(info.get('polls'))}</td>"
            f"<td>{_esc(info.get('signals_emitted'))}</td></tr>"
            for sym, info in bots.items())
        parts.append("<h2>Bots (independent)</h2><table>"
                     "<tr><th>Bot</th><th>Data source</th><th>Status</th>"
                     f"<th>Polls</th><th>Signals</th></tr>{rows}</table>")
    names = state.get("agent_names") or []
    if names:
        parts.append("<h2>AI Research Team (7 agents, async — signal "
                     "block nahi karte)</h2><p>" +
                     " • ".join(_esc(n) for n in names) + "</p>")
    agents = state.get("agents") or {}
    for setup_id, reports in agents.items():
        rows = "".join(
            f"<tr><td>{_esc(r.get('agent'))}</td>"
            f"<td>{_esc(r.get('stance'))}</td>"
            f"<td>{_esc(r.get('summary'))}</td></tr>" for r in reports)
        parts.append(f"<h3>Agent reports — {_esc(setup_id)}</h3><table>"
                     f"<tr><th>Agent</th><th>Stance</th><th>Summary</th>"
                     f"</tr>{rows}</table>")
    paper = state.get("paper") or {}
    if paper:
        parts.append(
            "<h2>Paper Trading (simulated, real paisa nahi)</h2>"
            f"<p>Open: {_esc(paper.get('open_trades'))} • Closed: "
            f"{_esc(paper.get('closed_trades'))} • Net: "
            f"{_esc(paper.get('net_r'))}R • Win rate: "
            f"{_esc(paper.get('win_rate_label'))}</p>")
    trades = state.get("paper_trades") or []
    if trades:
        rows = "".join(
            f"<tr><td>{_esc(t.get('instrument'))}</td>"
            f"<td>{_esc(t.get('direction'))}</td>"
            f"<td>{_fmt(t.get('entry'))}</td>"
            f"<td>{_esc(t.get('status'))}</td>"
            f"<td>{_esc(t.get('exit_reason') or '—')}</td>"
            f"<td>{_esc(t.get('r_multiple') if t.get('r_multiple') is not None else '—')}</td></tr>"
            for t in trades)
        parts.append("<table><tr><th>Instrument</th><th>Dir</th>"
                     "<th>Entry</th><th>Status</th><th>Exit</th><th>R</th>"
                     f"</tr>{rows}</table>")
    history = state.get("signal_history") or []
    if history:
        rows = "".join(
            f"<tr><td>{_esc(h.get('ts'))}</td>"
            f"<td>{_esc(h.get('instrument'))}</td>"
            f"<td>L{_esc(h.get('level'))}</td>"
            f"<td>{_esc(h.get('direction'))}</td>"
            f"<td>{_esc(h.get('strategy'))}</td>"
            f"<td>{'BLOCKED: ' + _esc(h.get('block_reason')) if h.get('risk_blocked') else 'sent' if h.get('alert_sent') else '—'}</td></tr>"
            for h in history)
        parts.append("<h2>Signal history (SQLite)</h2><table>"
                     "<tr><th>Time (UTC)</th><th>Instrument</th><th>Level</th>"
                     "<th>Dir</th><th>Strategy</th><th>Alert</th></tr>"
                     f"{rows}</table>")
    return "".join(parts)


def render_dashboard(state: dict) -> str:
    state = state or {}
    signals = state.get("active_signals") or state.get("signals") or []
    feed_health = state.get("feed_health") or state.get("health") or {}
    strategies = state.get("strategies") or state.get("strategy_toggles") \
        or {}

    signal_rows = "".join(
        "<tr>"
        f"<td>{_esc(_get(s, 'instrument'))}</td>"
        f"<td>{_esc(_get(s, 'strategy'))}</td>"
        f"<td>L{_esc(_get(s, 'level'))}</td>"
        f"<td>{_esc(_get(s, 'direction'))}</td>"
        f"<td>{_fmt(_get(s, 'entry'))}</td>"
        f"<td>{_fmt(_get(s, 'stop_loss'))}</td>"
        f"<td>{_fmt(_get(s, 'tp2'))}</td>"
        f"<td>{_esc(_get(s, 'setup_id'))}</td>"
        "</tr>"
        for s in signals
    ) or '<tr><td colspan="8" class="muted">No active signals</td></tr>'

    if isinstance(feed_health, dict) and feed_health:
        health_rows = "".join(
            f"<tr><td>{_esc(k)}</td><td>{_esc(v)}</td></tr>"
            for k, v in feed_health.items())
    else:
        health_rows = '<tr><td colspan="2" class="muted">No feed health data</td></tr>'

    if isinstance(strategies, dict) and strategies:
        toggle_rows = "".join(
            f"<tr><td>{_esc(name)}</td>"
            f"<td>{'enabled' if enabled else 'disabled'}</td></tr>"
            for name, enabled in strategies.items())
    else:
        toggle_rows = ('<tr><td colspan="2" class="muted">'
                       "No strategy state reported</td></tr>")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="refresh" content="15">
<title>AI Trading Desk — Alert Only</title>
<style>{_CSS}</style>
</head>
<body>
<h1>AI Institutional Trading Desk</h1>
<div class="banner">ALERT-ONLY — NO ORDER EXECUTION. Signals are
notifications for manual review; nothing is traded automatically.</div>
<div class="cards">
{_status_card("BTC", state.get("btc") or state.get("BTCUSDT"), signals)}
{_status_card("Gold", state.get("gold") or state.get("XAUUSD"), signals)}
</div>
<h2>Active signals</h2>
<table>
<tr><th>Instrument</th><th>Strategy</th><th>Level</th><th>Direction</th>
<th>Entry</th><th>Stop Loss</th><th>TP2</th><th>Setup ID</th></tr>
{signal_rows}
</table>
<h2>Feed health</h2>
<table><tr><th>Item</th><th>Value</th></tr>{health_rows}</table>
<h2>Strategies</h2>
<p class="muted">Strategy toggles are read-only in v1 — enable/disable
from configuration, not from this page.</p>
<table><tr><th>Strategy</th><th>State</th></tr>{toggle_rows}</table>
{_v2_sections(state)}
</body>
</html>"""


def make_server(state_provider, host: str = "127.0.0.1", port: int = 8765):
    """Return a ThreadingHTTPServer without blocking (for tests)."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - http.server API
            state = state_provider() if callable(state_provider) \
                else state_provider
            if self.path in ("/api/state", "/api/health"):
                payload = state if self.path == "/api/state" else {
                    "status": "OK", "alert_only": True,
                    "bots": state.get("bots", {}),
                    "feed_health": state.get("feed_health", {})}
                body = json.dumps(payload, default=str).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            body = render_dashboard(state).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):  # keep console clean
            pass

    return ThreadingHTTPServer((host, port), Handler)


def serve(state_provider, host: str = "127.0.0.1", port: int = 8765) -> None:
    server = make_server(state_provider, host=host, port=port)
    print(f"Dashboard on http://{host}:{port} (alert-only V2, /api/state)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nDashboard stopped.")
    finally:
        server.server_close()
