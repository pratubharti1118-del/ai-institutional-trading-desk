"""Strategy tests: SYNTHETIC sequences drive each strategy L1 -> L2 -> L3.

Sequences (see tests/helpers.py) use generous margins vs the contract
thresholds.  They are hand-designed fixtures, not market data.
"""
import unittest

try:
    from tests.helpers import (
        absorption_sequence, assert_buy_ordering, assert_direction_ordering,
        assert_levels_in_order, breakout_retest_sequence, collect,
        failed_breakout_sequence, first_level_indices, l3_signal, level_of,
        mirror, rr_to_tp2, sweep_mss_sequence,
    )
except ImportError:  # unittest discover -s tests
    from helpers import (
        absorption_sequence, assert_buy_ordering, assert_direction_ordering,
        assert_levels_in_order, breakout_retest_sequence, collect,
        failed_breakout_sequence, first_level_indices, l3_signal, level_of,
        mirror, rr_to_tp2, sweep_mss_sequence,
    )

from trading_desk.strategies import (
    AbsorptionReversalStrategy, BreakoutRetestStrategy,
    FailedBreakoutStrategy, LiquiditySweepMSSStrategy,
)

SYMBOL = "BTCUSDT"


def failed_breakout_case():
    """Return (candles, collected) for S4 in whichever direction it fires.

    The contract does not pin S4 to one direction, so the bullish
    failed-breakdown sequence is tried first and its exact mirror
    (failed breakout above resistance) second.
    """
    candles = failed_breakout_sequence()
    collected = collect(FailedBreakoutStrategy(SYMBOL), candles)
    if 3 in first_level_indices(collected):
        return candles, collected
    mirrored = mirror(candles)
    return mirrored, collect(FailedBreakoutStrategy(SYMBOL), mirrored)


class StrategyIdentityTests(unittest.TestCase):
    def test_each_strategy_has_distinct_name(self):
        classes = [LiquiditySweepMSSStrategy, BreakoutRetestStrategy,
                   AbsorptionReversalStrategy, FailedBreakoutStrategy]
        names = [str(cls(SYMBOL).name) for cls in classes]
        self.assertTrue(all(names), f"empty strategy name in {names}")
        self.assertEqual(len(set(names)), 4, f"names not distinct: {names}")

    def test_on_candle_returns_list(self):
        strategy = LiquiditySweepMSSStrategy(SYMBOL)
        result = strategy.on_candle(sweep_mss_sequence()[0])
        self.assertIsInstance(result, list)


class SweepMssStrategyTests(unittest.TestCase):
    def test_l1_l2_l3_in_order_with_buy_levels(self):
        collected = collect(LiquiditySweepMSSStrategy(SYMBOL),
                            sweep_mss_sequence())
        assert_levels_in_order(self, collected)
        sig = l3_signal(self, collected)
        assert_buy_ordering(self, sig)
        self.assertAlmostEqual(rr_to_tp2(sig), 2.0, delta=0.25,
                               msg="S1 TP2 must be ~2R")
        # Stop must sit at/below the swept liquidity (98.0), not above entry.
        self.assertLessEqual(sig.stop_loss, 98.5)

    def test_no_l3_before_trigger_candle(self):
        candles = sweep_mss_sequence()
        collected = collect(LiquiditySweepMSSStrategy(SYMBOL), candles)
        trigger_idx = first_level_indices(collected)[3]
        prefix = collect(LiquiditySweepMSSStrategy(SYMBOL),
                         candles[:trigger_idx])
        self.assertNotIn(3, first_level_indices(prefix),
                         "L3 emitted before its trigger candle (look-ahead)")

    def test_duplicate_candle_does_not_reemit_l1(self):
        strategy = LiquiditySweepMSSStrategy(SYMBOL)
        for candle in sweep_mss_sequence():
            emitted = strategy.on_candle(candle) or []
            if any(level_of(s) == 1 for s in emitted):
                again = strategy.on_candle(candle) or []
                self.assertFalse(
                    any(level_of(s) == 1 for s in again),
                    "feeding the same candle twice re-emitted L1")
                return
        self.fail("S1 never emitted L1 on the SYNTHETIC sweep sequence")


class BreakoutRetestStrategyTests(unittest.TestCase):
    def test_l1_l2_l3_in_order_with_buy_levels(self):
        collected = collect(BreakoutRetestStrategy(SYMBOL),
                            breakout_retest_sequence())
        assert_levels_in_order(self, collected)
        sig = l3_signal(self, collected)
        assert_buy_ordering(self, sig)
        # Measured-move TPs: range height is 1.8, so TP3-TP1 ~ 1.8 (0.5x steps)
        # if anchored at entry; allow anchoring at the breakout level too.
        self.assertGreater(sig.tp3 - sig.tp1, 0.5)
        self.assertLess(sig.stop_loss, 101.5,
                        "stop should be near/below the retested range high")

    def test_no_l3_before_trigger_candle(self):
        candles = breakout_retest_sequence()
        collected = collect(BreakoutRetestStrategy(SYMBOL), candles)
        trigger_idx = first_level_indices(collected)[3]
        prefix = collect(BreakoutRetestStrategy(SYMBOL),
                         candles[:trigger_idx])
        self.assertNotIn(3, first_level_indices(prefix))

    def test_duplicate_candle_does_not_reemit_l1(self):
        strategy = BreakoutRetestStrategy(SYMBOL)
        for candle in breakout_retest_sequence():
            emitted = strategy.on_candle(candle) or []
            if any(level_of(s) == 1 for s in emitted):
                again = strategy.on_candle(candle) or []
                self.assertFalse(any(level_of(s) == 1 for s in again))
                return
        self.fail("S2 never emitted L1 on the SYNTHETIC breakout sequence")


class AbsorptionReversalStrategyTests(unittest.TestCase):
    def test_l1_l2_l3_in_order_with_buy_levels(self):
        collected = collect(AbsorptionReversalStrategy(SYMBOL),
                            absorption_sequence(with_volume=True))
        assert_levels_in_order(self, collected)
        sig = l3_signal(self, collected)
        assert_buy_ordering(self, sig)
        self.assertAlmostEqual(rr_to_tp2(sig), 2.0, delta=0.25,
                               msg="S3 TP2 must be ~2R")
        self.assertLessEqual(sig.stop_loss, 98.5,
                             "stop should sit near/below absorption low 97.8")

    def test_no_signals_without_buy_sell_volume(self):
        strategy = AbsorptionReversalStrategy(SYMBOL)
        collected = collect(strategy, absorption_sequence(with_volume=False))
        self.assertEqual(collected, [],
                         "no buy/sell volume must mean no absorption signals")
        self.assertTrue(getattr(strategy, "data_unavailable", False),
                        "strategy must flag data_unavailable=True")

    def test_no_l3_before_trigger_candle(self):
        candles = absorption_sequence(with_volume=True)
        collected = collect(AbsorptionReversalStrategy(SYMBOL), candles)
        trigger_idx = first_level_indices(collected)[3]
        prefix = collect(AbsorptionReversalStrategy(SYMBOL),
                         candles[:trigger_idx])
        self.assertNotIn(3, first_level_indices(prefix))

    def test_duplicate_candle_does_not_reemit_l1(self):
        strategy = AbsorptionReversalStrategy(SYMBOL)
        for candle in absorption_sequence(with_volume=True):
            emitted = strategy.on_candle(candle) or []
            if any(level_of(s) == 1 for s in emitted):
                again = strategy.on_candle(candle) or []
                self.assertFalse(any(level_of(s) == 1 for s in again))
                return
        self.fail("S3 never emitted L1 on the SYNTHETIC absorption sequence")


class FailedBreakoutStrategyTests(unittest.TestCase):
    def test_l1_l2_l3_in_order(self):
        _candles, collected = failed_breakout_case()
        assert_levels_in_order(self, collected)
        sig = l3_signal(self, collected)
        assert_direction_ordering(self, sig)

    def test_no_l3_before_trigger_candle(self):
        candles, collected = failed_breakout_case()
        trigger_idx = first_level_indices(collected)[3]
        prefix = collect(FailedBreakoutStrategy(SYMBOL),
                         candles[:trigger_idx])
        self.assertNotIn(3, first_level_indices(prefix))

    def test_duplicate_candle_does_not_reemit_l1(self):
        candles, _collected = failed_breakout_case()
        strategy = FailedBreakoutStrategy(SYMBOL)
        for candle in candles:
            emitted = strategy.on_candle(candle) or []
            if any(level_of(s) == 1 for s in emitted):
                again = strategy.on_candle(candle) or []
                self.assertFalse(any(level_of(s) == 1 for s in again))
                return
        self.fail("S4 never emitted L1 on the SYNTHETIC failed-breakout sequence")


class CrossStrategyTests(unittest.TestCase):
    def test_flat_market_produces_no_l3_anywhere(self):
        # SYNTHETIC dead-flat series: no strategy may activate a trade.
        try:
            from tests.helpers import build
        except ImportError:
            from helpers import build
        candles = build([(100, 100.4, 99.6, 100.1, 50.0, 50.0)] * 40)
        for cls in (LiquiditySweepMSSStrategy, BreakoutRetestStrategy,
                    AbsorptionReversalStrategy, FailedBreakoutStrategy):
            collected = collect(cls(SYMBOL), candles)
            self.assertNotIn(3, first_level_indices(collected),
                             f"{cls.__name__} fired L3 in a flat market")


if __name__ == "__main__":
    unittest.main()
