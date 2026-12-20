"""Master controller: dedupe, risk-gate level-3 alerts, format, send.

Alert-only: the controller sends notifications; it has no order path.
"""

from __future__ import annotations

from typing import Optional

from .backtest import probability_label
from .risk import RiskManager
from .telegram import TelegramSender, format_signal


class MasterController:
    def __init__(self, risk_manager: Optional[RiskManager] = None,
                 sender=None, min_sample: int = 100):
        self.risk_manager = risk_manager or RiskManager()
        self.sender = sender or TelegramSender(dry_run=True)
        self.min_sample = min_sample
        self.states: dict = {}          # setup_id -> latest Signal
        self.blocked: list = []         # [{signal, reason}]
        self.performance_labels: dict = {}  # strategy -> label str
        self.feed_health: dict = {}
        self.sent_count = 0
        self._seen: set = set()         # (setup_id, level)

    # -- configuration -----------------------------------------------------
    def set_performance(self, strategy: str, metrics) -> None:
        if isinstance(metrics, str):
            self.performance_labels[strategy] = metrics
        else:
            self.performance_labels[strategy] = probability_label(
                metrics, min_sample=self.min_sample)

    def set_feed_health(self, health: dict) -> None:
        self.feed_health = dict(health or {})

    @property
    def health(self) -> dict:
        return self.feed_health

    # -- intake ------------------------------------------------------------
    @staticmethod
    def priority_key(signal):
        """Higher is more urgent: L3 > L2 > L1, then later timestamp."""
        ts = getattr(signal, "ts", None)
        stamp = ts.timestamp() if ts is not None else 0.0
        return (signal.level, stamp)

    def receive(self, signal, open_positions=None,
                current_spread: Optional[float] = None) -> bool:
        key = (signal.setup_id, signal.level)
        if key in self._seen:
            return False
        self._seen.add(key)
        self.states[signal.setup_id] = signal
        if signal.level == 3:
            allowed, reason = self.risk_manager.check(
                signal, open_positions or [],
                current_spread=current_spread)
            if not allowed:
                self.blocked.append({"signal": signal, "reason": reason})
                return False
        text = format_signal(
            signal,
            performance_label=self.performance_labels.get(signal.strategy))
        sent = self.sender.send(text)
        if sent:
            self.sent_count += 1
        return bool(sent)

    def receive_many(self, signals, open_positions=None,
                     current_spread: Optional[float] = None) -> int:
        ordered = sorted(signals, key=self.priority_key, reverse=True)
        sent = 0
        for signal in ordered:
            if self.receive(signal, open_positions=open_positions,
                            current_spread=current_spread):
                sent += 1
        return sent

    # -- dashboard state ---------------------------------------------------
    def get_state(self) -> dict:
        return {
            "signals": list(self.states.values()),
            "active_signals": list(self.states.values()),
            "feed_health": dict(self.feed_health),
            "blocked": list(self.blocked),
            "performance_labels": dict(self.performance_labels),
            "sent_count": self.sent_count,
        }
