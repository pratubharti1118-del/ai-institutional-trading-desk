"""SQLite storage for AI Trading Desk V3 (standard library only).

Tables: signals (history), agent_reports, paper_trades, feed_health,
bot_state (key/value), desk_events (V3 event log; see
``trading_desk/events.py``). The database file lives next to the
project by default (``data/trading_desk.db``) and is never committed
to git. No credentials are stored here.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS signals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    setup_id TEXT NOT NULL,
    instrument TEXT NOT NULL,
    strategy TEXT NOT NULL,
    level INTEGER NOT NULL,
    direction TEXT NOT NULL,
    ts TEXT NOT NULL,
    entry REAL, stop_loss REAL, tp1 REAL, tp2 REAL, tp3 REAL,
    invalidation REAL,
    quality_score REAL,
    data_quality TEXT,
    reasons TEXT,
    remaining_conditions TEXT,
    risk_blocked INTEGER NOT NULL DEFAULT 0,
    block_reason TEXT,
    alert_sent INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    UNIQUE(setup_id, level)
);
CREATE TABLE IF NOT EXISTS agent_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    setup_id TEXT NOT NULL,
    agent TEXT NOT NULL,
    stance TEXT NOT NULL,
    confidence REAL,
    summary TEXT,
    details TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS paper_trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    setup_id TEXT NOT NULL UNIQUE,
    instrument TEXT NOT NULL,
    strategy TEXT NOT NULL,
    direction TEXT NOT NULL,
    entry REAL NOT NULL,
    stop_loss REAL NOT NULL,
    tp1 REAL, tp2 REAL, tp3 REAL,
    opened_at TEXT NOT NULL,
    closed_at TEXT,
    exit_price REAL,
    exit_reason TEXT,
    r_multiple REAL,
    status TEXT NOT NULL DEFAULT 'OPEN'
);
CREATE TABLE IF NOT EXISTS feed_health (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    source TEXT,
    status TEXT,
    detail TEXT,
    recorded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bot_state (
    key TEXT PRIMARY KEY,
    value TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS desk_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT,
    type TEXT,
    agent TEXT,
    instrument TEXT,
    message TEXT,
    setup_id TEXT,
    level INTEGER,
    meta TEXT
);
CREATE INDEX IF NOT EXISTS idx_signals_ts ON signals(ts);
CREATE INDEX IF NOT EXISTS idx_paper_status ON paper_trades(status);
CREATE INDEX IF NOT EXISTS idx_agent_setup ON agent_reports(setup_id);
CREATE INDEX IF NOT EXISTS idx_desk_events_type ON desk_events(type);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Storage:
    """Thread-safe SQLite wrapper (one connection, lock-guarded)."""

    def __init__(self, path: str | Path = "data/trading_desk.db"):
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # -- signals -------------------------------------------------------
    def record_signal(self, signal, *, risk_blocked: bool = False,
                      block_reason: str | None = None,
                      alert_sent: bool = False) -> bool:
        """Insert signal history; returns False if (setup, level) known."""
        with self._lock:
            cur = self._conn.execute(
                """INSERT OR IGNORE INTO signals
                   (setup_id, instrument, strategy, level, direction, ts,
                    entry, stop_loss, tp1, tp2, tp3, invalidation,
                    quality_score, data_quality, reasons,
                    remaining_conditions, risk_blocked, block_reason,
                    alert_sent, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (signal.setup_id, signal.instrument, signal.strategy,
                 signal.level, signal.direction,
                 signal.ts.astimezone(timezone.utc).isoformat(),
                 signal.entry, signal.stop_loss, signal.tp1, signal.tp2,
                 signal.tp3, signal.invalidation, signal.quality_score,
                 signal.data_quality, json.dumps(signal.reasons),
                 json.dumps(signal.remaining_conditions),
                 int(risk_blocked), block_reason, int(alert_sent), _now()))
            self._conn.commit()
            return cur.rowcount > 0

    def recent_signals(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM signals ORDER BY id DESC LIMIT ?",
                (limit,)).fetchall()
        return [dict(r) for r in rows]

    def signal_counts(self) -> dict[str, int]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT level, COUNT(*) c FROM signals GROUP BY level"
            ).fetchall()
        return {f"L{r['level']}": r["c"] for r in rows}

    # -- agent reports ---------------------------------------------------
    def record_agent_report(self, setup_id: str, report) -> None:
        with self._lock:
            self._conn.execute(
                """INSERT INTO agent_reports
                   (setup_id, agent, stance, confidence, summary, details,
                    created_at) VALUES (?,?,?,?,?,?,?)""",
                (setup_id, report.agent, report.stance, report.confidence,
                 report.summary, json.dumps(report.details), _now()))
            self._conn.commit()

    def agent_reports(self, setup_id: str | None = None,
                      limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            if setup_id:
                rows = self._conn.execute(
                    "SELECT * FROM agent_reports WHERE setup_id=? "
                    "ORDER BY id DESC LIMIT ?", (setup_id, limit)).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM agent_reports ORDER BY id DESC LIMIT ?",
                    (limit,)).fetchall()
        return [dict(r) for r in rows]

    # -- paper trades ----------------------------------------------------
    def open_paper_trade(self, signal) -> bool:
        if signal.entry is None or signal.stop_loss is None:
            return False
        with self._lock:
            cur = self._conn.execute(
                """INSERT OR IGNORE INTO paper_trades
                   (setup_id, instrument, strategy, direction, entry,
                    stop_loss, tp1, tp2, tp3, opened_at, status)
                   VALUES (?,?,?,?,?,?,?,?,?,?, 'OPEN')""",
                (signal.setup_id, signal.instrument, signal.strategy,
                 signal.direction, signal.entry, signal.stop_loss,
                 signal.tp1, signal.tp2, signal.tp3,
                 signal.ts.astimezone(timezone.utc).isoformat()))
            self._conn.commit()
            return cur.rowcount > 0

    def open_paper_trades(self, instrument: str | None = None):
        with self._lock:
            if instrument:
                rows = self._conn.execute(
                    "SELECT * FROM paper_trades WHERE status='OPEN' "
                    "AND instrument=?", (instrument,)).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM paper_trades WHERE status='OPEN'"
                ).fetchall()
        return [dict(r) for r in rows]

    def close_paper_trade(self, setup_id: str, exit_price: float,
                          exit_reason: str, r_multiple: float,
                          closed_at: datetime) -> None:
        with self._lock:
            self._conn.execute(
                """UPDATE paper_trades SET status='CLOSED', exit_price=?,
                   exit_reason=?, r_multiple=?, closed_at=?
                   WHERE setup_id=? AND status='OPEN'""",
                (exit_price, exit_reason, r_multiple,
                 closed_at.astimezone(timezone.utc).isoformat(), setup_id))
            self._conn.commit()

    def paper_trades(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM paper_trades ORDER BY id DESC LIMIT ?",
                (limit,)).fetchall()
        return [dict(r) for r in rows]

    def performance(self) -> dict[str, Any]:
        """Honest paper-trading performance; no win-rate claim below
        the minimum sample (see config.MIN_SAMPLE_FOR_PROBABILITY)."""
        from .config import MIN_SAMPLE_FOR_PROBABILITY
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM paper_trades WHERE status='CLOSED'"
            ).fetchall()
            open_count = self._conn.execute(
                "SELECT COUNT(*) c FROM paper_trades WHERE status='OPEN'"
            ).fetchone()["c"]
        closed = [dict(r) for r in rows]
        wins = sum(1 for t in closed if (t["r_multiple"] or 0) > 0)
        losses = sum(1 for t in closed if (t["r_multiple"] or 0) < 0)
        net_r = sum(t["r_multiple"] or 0.0 for t in closed)
        by_strategy: dict[str, dict[str, Any]] = {}
        for t in closed:
            b = by_strategy.setdefault(
                t["strategy"], {"trades": 0, "wins": 0, "net_r": 0.0})
            b["trades"] += 1
            b["wins"] += int((t["r_multiple"] or 0) > 0)
            b["net_r"] += t["r_multiple"] or 0.0
        enough = len(closed) >= MIN_SAMPLE_FOR_PROBABILITY
        return {
            "open_trades": open_count,
            "closed_trades": len(closed),
            "wins": wins, "losses": losses,
            "net_r": round(net_r, 3),
            "win_rate": (round(wins / len(closed), 4)
                         if enough and closed else None),
            "win_rate_label": (
                f"{wins / len(closed):.1%} (n={len(closed)})"
                if enough and closed else
                f"INSUFFICIENT SAMPLE (n={len(closed)}, "
                f"need {MIN_SAMPLE_FOR_PROBABILITY})"),
            "by_strategy": by_strategy,
        }

    # -- desk events (V3) --------------------------------------------------
    def record_event(self, type, agent=None, instrument=None, message="",
                     setup_id=None, level=None, meta=None,
                     ts: str | None = None) -> int:
        """Persist one desk event; returns its autoincrement id.

        ``meta`` is stored as JSON text.  ``ts`` is normally supplied
        by EventBus so the in-memory and persisted copies agree; when
        omitted the current UTC time is used.
        """
        with self._lock:
            cur = self._conn.execute(
                """INSERT INTO desk_events
                   (ts, type, agent, instrument, message, setup_id,
                    level, meta)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (ts or _now(), type, agent, instrument, message,
                 setup_id, level, json.dumps(meta or {})))
            self._conn.commit()
            return int(cur.lastrowid)

    def recent_events(self, limit: int = 100,
                      since_id: int = 0) -> list[dict[str, Any]]:
        """Desk events, chronological ascending, ``meta`` as dict.

        With ``since_id=0``: the most recent ``limit`` events.  With
        ``since_id>0``: the next ``limit`` events after that id (so
        incremental polling cannot skip events).
        """
        limit = max(0, int(limit))
        if limit == 0:
            return []
        with self._lock:
            if since_id:
                rows = self._conn.execute(
                    "SELECT * FROM desk_events WHERE id>? "
                    "ORDER BY id ASC LIMIT ?",
                    (int(since_id), limit)).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM desk_events "
                    "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
                rows = list(reversed(rows))
        events = []
        for row in rows:
            event = dict(row)
            try:
                meta = json.loads(event.get("meta") or "{}")
            except (TypeError, json.JSONDecodeError):
                meta = {}
            event["meta"] = meta if isinstance(meta, dict) else {}
            events.append(event)
        return events

    # -- feed health / state ---------------------------------------------
    def record_feed_health(self, symbol: str, source: str, status: str,
                           detail: str = "") -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO feed_health (symbol, source, status, detail,"
                " recorded_at) VALUES (?,?,?,?,?)",
                (symbol, source, status, detail, _now()))
            self._conn.commit()

    def feed_health_log(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM feed_health ORDER BY id DESC LIMIT ?",
                (limit,)).fetchall()
        return [dict(r) for r in rows]

    def latest_agent_by_name(self) -> dict[str, dict[str, Any]]:
        """Most recent report per agent (dashboard 7-agent panel)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM agent_reports WHERE id IN "
                "(SELECT MAX(id) FROM agent_reports GROUP BY agent)"
            ).fetchall()
        return {r["agent"]: dict(r) for r in rows}

    def equity_curve(self) -> list[dict[str, Any]]:
        """Cumulative paper R in close order (simulated, labelled)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT closed_at, r_multiple, strategy, instrument "
                "FROM paper_trades WHERE status='CLOSED' "
                "ORDER BY closed_at, id").fetchall()
        curve, total = [], 0.0
        for i, r in enumerate(rows, 1):
            total += r["r_multiple"] or 0.0
            curve.append({"n": i, "ts": r["closed_at"],
                          "r": r["r_multiple"],
                          "cum_r": round(total, 3),
                          "strategy": r["strategy"],
                          "instrument": r["instrument"]})
        return curve

    def set_state(self, key: str, value: Any) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO bot_state (key, value, updated_at) "
                "VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET "
                "value=excluded.value, updated_at=excluded.updated_at",
                (key, json.dumps(value), _now()))
            self._conn.commit()

    def get_state(self, key: str, default=None):
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM bot_state WHERE key=?", (key,)).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except (TypeError, json.JSONDecodeError):
            return row["value"]
