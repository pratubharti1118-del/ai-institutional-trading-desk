"""Desk event system (AI Trading Desk V3, standard library only).

Every real runtime step — a bot scan, a detected setup, the L3 risk
gate, a Telegram alert attempt that was sent, a paper trade open/close,
and each research agent starting/finishing/handing off — emits one
event through :class:`EventBus`.  Events are persisted to SQLite via
``Storage`` (table ``desk_events``) when storage is attached and are
also kept in a bounded in-memory ring (max 500) so the dashboard can
read recent activity without touching disk.  No timers fabricate
events: an event exists only because the corresponding step ran.

Event dict shape (frontend contract)::

    {id, ts, type, agent, instrument, message, setup_id, level, meta}

``meta`` is always a dict (JSON round-tripped through storage).
"""

from __future__ import annotations

import threading
from collections import deque
from datetime import datetime, timezone
from typing import Any

EVENT_TYPES = frozenset({
    "scan_started",
    "scan_completed",
    "feed_error",
    "feed_recovered",
    "setup_detected",
    "risk_check",
    "signal_alert",
    "paper_opened",
    "paper_closed",
    "agent_started",
    "agent_finished",
    "handoff",
})

RING_MAX = 500


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class EventBus:
    """Thread-safe event sink: optional SQLite persistence + ring.

    ``storage`` may be ``None`` (ring only; ids are then assigned from
    a local counter).  When storage is attached its autoincrement id
    is authoritative and ``recent`` reads through storage so events
    from a previous run remain visible after a restart.
    """

    def __init__(self, storage=None, maxlen: int = RING_MAX):
        self.storage = storage
        self.maxlen = max(1, int(maxlen))
        self._ring: deque[dict[str, Any]] = deque(maxlen=self.maxlen)
        self._lock = threading.Lock()
        self._next_id = 1
        if storage is not None:
            try:
                for event in storage.recent_events(limit=self.maxlen):
                    self._ring.append(event)
            except Exception:
                pass  # ring starts empty; emit/recent still work

    def emit(self, type, agent=None, instrument=None, message="",
             setup_id=None, level=None, meta=None) -> dict[str, Any]:
        """Record one event and return its dict (with id and ts)."""
        meta = dict(meta) if meta else {}
        ts = _now_iso()
        with self._lock:
            if self.storage is not None:
                event_id = self.storage.record_event(
                    type, agent=agent, instrument=instrument,
                    message=message, setup_id=setup_id, level=level,
                    meta=meta, ts=ts)
            else:
                event_id = self._next_id
                self._next_id += 1
            event = {
                "id": event_id,
                "ts": ts,
                "type": type,
                "agent": agent,
                "instrument": instrument,
                "message": message,
                "setup_id": setup_id,
                "level": level,
                "meta": meta,
            }
            self._ring.append(event)
            return dict(event, meta=dict(meta))

    def recent(self, limit: int = 100,
               since_id: int = 0) -> list[dict[str, Any]]:
        """Events in chronological (ascending id) order.

        With ``since_id=0`` this is the most recent ``limit`` events.
        With ``since_id>0`` it is the next ``limit`` events after that
        id, so a polling frontend never skips events between polls.
        """
        limit = max(0, int(limit))
        if limit == 0:
            return []
        if self.storage is not None:
            return self.storage.recent_events(limit=limit,
                                              since_id=since_id)
        with self._lock:
            events = list(self._ring)
        if since_id:
            events = [e for e in events if e["id"] > since_id]
            return [dict(e, meta=dict(e["meta"]))
                    for e in events[:limit]]
        return [dict(e, meta=dict(e["meta"])) for e in events[-limit:]]

    def __len__(self) -> int:
        with self._lock:
            return len(self._ring)
