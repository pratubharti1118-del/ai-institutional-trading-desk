"""Risk gates for alert-only signals.

The risk manager only decides whether a level-3 alert may be sent.  It
never places orders and it never increases risk after losses.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timezone
from typing import Optional


@dataclass
class RiskConfig:
    max_risk_pct_per_trade: float = 0.5
    max_daily_loss_r: float = 3.0
    max_open_positions: int = 2
    max_consecutive_losses: int = 3
    max_spread: Optional[float] = None
    emergency_stop: bool = False


class RiskManager:
    def __init__(self, config: Optional[RiskConfig] = None):
        self.config = config or RiskConfig()
        self.daily_r = 0.0
        self.consecutive_losses = 0
        self._current_date = None

    # -- state -------------------------------------------------------------
    def set_emergency_stop(self, active: bool) -> None:
        self.config.emergency_stop = bool(active)

    def _roll_day(self, ts) -> None:
        if ts is None:
            return
        day = (ts.astimezone(timezone.utc).date() if ts.tzinfo
               else ts.date())
        if self._current_date is None:
            self._current_date = day
        elif day != self._current_date:
            self._current_date = day
            self.daily_r = 0.0  # daily loss budget resets on a new UTC day

    def record_result(self, r_multiple: float, ts=None) -> None:
        self._roll_day(ts)
        self.daily_r += r_multiple
        if r_multiple < 0:
            self.consecutive_losses += 1
        elif r_multiple > 0:
            self.consecutive_losses = 0

    def position_size_risk_pct(self) -> float:
        # Constant by design: risk per trade is NEVER increased after
        # losses (no martingale / revenge sizing).  Losing streaks are
        # handled by blocking new alerts, not by betting bigger.
        return self.config.max_risk_pct_per_trade

    # -- gate --------------------------------------------------------------
    def check(self, signal, open_positions=None,
              current_spread: Optional[float] = None):
        """Return (allowed, reason).  Only level-3 signals count as
        positions; level 1/2 are watch alerts and pass unless the
        emergency stop is on."""
        if self.config.emergency_stop:
            return False, "emergency stop is active"
        if signal.level != 3:
            return True, "watch alert (not a position)"
        self._roll_day(getattr(signal, "ts", None))
        if signal.entry is None or signal.stop_loss is None:
            return False, "missing entry or stop loss"
        if signal.entry == signal.stop_loss:
            return False, "stop loss equals entry (zero risk distance)"
        open_l3 = [p for p in (open_positions or []) if p.level == 3]
        for position in open_l3:
            if position.instrument == signal.instrument and \
                    position.direction == signal.direction:
                return False, (f"duplicate exposure: {signal.instrument} "
                               f"{signal.direction} already open")
        if len(open_l3) >= self.config.max_open_positions:
            return False, (f"max open positions reached "
                           f"({self.config.max_open_positions})")
        if self.daily_r <= -abs(self.config.max_daily_loss_r):
            return False, (f"daily loss limit reached "
                           f"({self.daily_r:.2f}R today)")
        if self.consecutive_losses >= self.config.max_consecutive_losses:
            return False, (f"max consecutive losses reached "
                           f"({self.consecutive_losses})")
        if (self.config.max_spread is not None
                and current_spread is not None
                and current_spread > self.config.max_spread):
            return False, (f"spread {current_spread} above max "
                           f"{self.config.max_spread}")
        return True, "ok"
