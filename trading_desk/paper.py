"""Paper trading engine (simulated fills only — NO real orders).

Opens a paper position when an L3 signal passes the risk gate, then
tracks it candle by candle: stop-loss first (conservative same-candle
rule), then TP2 as the default exit target (TP1 recorded as a
milestone). Results are stored in SQLite via Storage and reported in
R multiples. Paper results are NOT live performance.
"""

from __future__ import annotations

from .storage import Storage


class PaperTradingEngine:
    def __init__(self, storage: Storage, exit_target: str = "tp2"):
        self.storage = storage
        self.exit_target = exit_target  # 'tp1' | 'tp2' | 'tp3'
        self._tp1_hit: set[str] = set()

    def on_signal(self, signal) -> bool:
        """Open a paper trade for an approved L3 signal."""
        if signal.level != 3:
            return False
        return self.storage.open_paper_trade(signal)

    def on_candle(self, candle) -> list[dict]:
        """Advance open paper trades for candle.instrument; return closes."""
        closed = []
        for trade in self.storage.open_paper_trades(candle.symbol):
            result = self._check(trade, candle)
            if result:
                exit_price, reason, r_mult = result
                self.storage.close_paper_trade(
                    trade["setup_id"], exit_price, reason, r_mult, candle.ts)
                closed.append({**trade, "exit_price": exit_price,
                               "exit_reason": reason, "r_multiple": r_mult,
                               "status": "CLOSED"})
        return closed

    def _check(self, trade: dict, candle):
        entry, sl = trade["entry"], trade["stop_loss"]
        risk = abs(entry - sl)
        if risk <= 0:
            return None
        target = trade.get(self.exit_target) or trade.get("tp2") \
            or trade.get("tp1")
        buy = trade["direction"] == "BUY"
        # Conservative: if both SL and target are inside one candle,
        # assume the stop was hit first.
        sl_hit = candle.low <= sl if buy else candle.high >= sl
        if sl_hit:
            return sl, "STOP_LOSS", -1.0
        tp1 = trade.get("tp1")
        if tp1 is not None and trade["setup_id"] not in self._tp1_hit:
            if (buy and candle.high >= tp1) or \
                    (not buy and candle.low <= tp1):
                self._tp1_hit.add(trade["setup_id"])
        if target is not None:
            tp_hit = candle.high >= target if buy else candle.low <= target
            if tp_hit:
                r_mult = abs(target - entry) / risk
                return target, f"TARGET_{self.exit_target.upper()}", r_mult
        return None

    def performance(self) -> dict:
        return self.storage.performance()
