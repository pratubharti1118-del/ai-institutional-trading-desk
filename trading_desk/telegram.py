"""Telegram alert formatting and sending (alert-only).

Credentials come only from the TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID
environment variables, are read only for a real (non-dry-run) send,
and are never logged.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from datetime import timezone
from typing import Optional

_HEADERS = {
    3: "🟢 {instrument} — TRADE ACTIVATED",
    2: "🟡 {instrument} — SETUP CONFIRMED / PRE-ENTRY",
    1: "🔵 {instrument} — SETUP FORMING",
}


def _fmt(value) -> str:
    return f"{float(value):.2f}"


def _risk_reward(signal) -> Optional[float]:
    value = getattr(signal, "risk_reward", None)
    if value is not None:
        try:
            return float(value)
        except (TypeError, ValueError):
            pass
    if signal.entry is None or signal.stop_loss is None \
            or signal.tp2 is None:
        return None
    risk = abs(signal.entry - signal.stop_loss)
    if risk <= 0:
        return None
    return abs(signal.tp2 - signal.entry) / risk


def format_signal(signal, performance_label: Optional[str] = None) -> str:
    instrument = str(signal.instrument)
    header = _HEADERS.get(signal.level, _HEADERS[1]).format(
        instrument=instrument.upper())
    direction = signal.direction
    if signal.level == 1:
        direction = f"{direction} WATCH"
    lines = [
        header,
        f"Instrument: {instrument}",
        f"Strategy: {signal.strategy}",
        f"Direction: {direction}",
    ]
    if signal.entry is not None:
        lines.append(f"Entry: {_fmt(signal.entry)}")
    elif signal.entry_zone is not None:
        low, high = signal.entry_zone
        lines.append(f"Entry Zone: {_fmt(low)} – {_fmt(high)}")
    if signal.stop_loss is not None:
        lines.append(f"Stop Loss: {_fmt(signal.stop_loss)}")
    for label, value in (("TP1", signal.tp1), ("TP2", signal.tp2),
                         ("TP3", signal.tp3)):
        if value is not None:
            lines.append(f"{label}: {_fmt(value)}")
    rr = _risk_reward(signal)
    if rr is not None:
        lines.append(f"Risk/Reward: 1:{rr:.2f}")
    if signal.invalidation is not None:
        lines.append(f"Invalidation: {_fmt(signal.invalidation)}")
    if signal.reasons:
        lines.append("Reasons:")
        lines.extend(f"• {reason}" for reason in signal.reasons)
    if signal.level in (1, 2) and signal.remaining_conditions:
        lines.append("Remaining conditions:")
        lines.extend(f"• {item}" for item in signal.remaining_conditions)
    lines.append("Historical Performance: "
                 + (performance_label or "INSUFFICIENT HISTORICAL DATA"))
    lines.append(f"Data Quality: {signal.data_quality}")
    ts = signal.ts
    if ts is not None:
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        lines.append(f"Timestamp: {ts.astimezone(timezone.utc).isoformat()}")
    lines.append(f"Setup ID: {signal.setup_id}")
    return "\n".join(lines)


class TelegramSender:
    """Dry-run by default: prints instead of sending."""

    def __init__(self, dry_run: bool = True):
        self.dry_run = dry_run

    @classmethod
    def from_env(cls) -> "TelegramSender":
        """Real sending only when BOTH env vars exist; else dry-run.

        Tokens are read from the environment at send time and are
        never stored in code, config files, or the database.
        """
        import os
        configured = bool(os.environ.get("TELEGRAM_BOT_TOKEN")
                          and os.environ.get("TELEGRAM_CHAT_ID"))
        return cls(dry_run=not configured)

    @property
    def configured(self) -> bool:
        return not self.dry_run

    def send(self, text: str) -> bool:
        if self.dry_run:
            print("[TELEGRAM DRY-RUN]\n" + text)
            return True
        token = os.environ.get("TELEGRAM_BOT_TOKEN")
        chat_id = os.environ.get("TELEGRAM_CHAT_ID")
        if not token or not chat_id:
            raise RuntimeError(
                "TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID environment "
                "variables must be set for a real Telegram send")
        payload = json.dumps({"chat_id": chat_id, "text": text}).encode()
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.URLError as exc:
            # Never include the URL (it embeds the token) in the error.
            raise RuntimeError(f"Telegram send failed: {exc.reason}") \
                from None
        if not body.get("ok"):
            raise RuntimeError("Telegram API rejected the message")
        return True
