"""Backtest tests on SYNTHETIC candles/signals only.

Metrics math is checked against hand-computed values.  A stub strategy
(test double, not implementation code) emits one fixed L3 signal so fill
timing, SL-first handling and costs can be checked deterministically.
"""
import inspect
import unittest
from datetime import timedelta

try:
    from tests.helpers import BASE, build, make_signal, mk, sweep_mss_sequence
except ImportError:  # unittest discover -s tests
    from helpers import BASE, build, make_signal, mk, sweep_mss_sequence

from trading_desk import backtest
from trading_desk.backtest import Costs, compute_metrics, run_backtest
from trading_desk.strategies import LiquiditySweepMSSStrategy

METRIC_KEYS = {
    "total", "wins", "losses", "win_rate", "avg_rr", "profit_factor",
    "net_r", "max_drawdown_r", "expectancy_r", "max_consecutive_wins",
    "max_consecutive_losses", "avg_mae_r", "avg_mfe_r", "by_session",
}


def trade_r(trade):
    for name in ("net_r", "r_multiple", "r", "pnl_r", "result_r", "rr"):
        value = trade.get(name) if isinstance(trade, dict) else getattr(
            trade, name, None)
        if isinstance(value, (int, float)):
            return float(value)
    raise AssertionError(f"no R value found on trade {trade!r}")


def make_trade(r, mae=-0.5, mfe=2.5, session="LONDON", index=0):
    """Construct a TradeResult filling required fields by parameter name."""
    trade_cls = getattr(backtest, "TradeResult", None)
    if trade_cls is None:
        raise unittest.SkipTest("backtest.TradeResult not importable")
    values = {
        "r_multiple": r, "net_r": r, "r": r, "pnl_r": r, "result_r": r,
        "rr": r, "mae_r": mae, "mae": mae, "mfe_r": mfe, "mfe": mfe,
        "session": session, "instrument": "BTCUSDT", "symbol": "BTCUSDT",
        "strategy": "SYNTHETIC stub", "strategy_name": "SYNTHETIC stub",
        "direction": "BUY", "setup_id": f"synthetic-{index}",
        "entry": 100.0, "entry_price": 100.0, "fill_price": 100.0,
        "exit": 100.0 + r, "exit_price": 100.0 + r,
        "stop_loss": 99.0, "sl": 99.0, "tp1": 101.0, "tp2": 102.0,
        "tp3": 103.0, "take_profit": 102.0,
        "entry_ts": BASE + timedelta(hours=index),
        "exit_ts": BASE + timedelta(hours=index, minutes=30),
        "ts": BASE + timedelta(hours=index),
        "outcome": "WIN" if r > 0 else "LOSS",
        "exit_reason": "TP2" if r > 0 else "SL",
        "bars_held": 3, "duration_bars": 3,
        "quality_score": 75, "level": 3,
    }
    params = inspect.signature(trade_cls).parameters
    kwargs = {name: values[name] for name in params if name in values}
    missing = [name for name, p in params.items()
               if p.default is inspect.Parameter.empty
               and name not in kwargs and name != "self"]
    if missing:
        raise unittest.SkipTest(
            f"TradeResult requires unknown fields {missing}; "
            "cannot hand-construct it from the contract alone")
    return trade_cls(**kwargs)


class StubStrategy:
    """SYNTHETIC test double: emits one fixed L3 BUY on its Nth candle."""

    name = "SYNTHETIC Stub Strategy"

    def __init__(self, emit_on=2):
        self.emit_on = emit_on
        self.seen = 0

    def on_candle(self, candle):
        index = self.seen
        self.seen += 1
        if index == self.emit_on:
            return [make_signal(level=3, entry=100.0, stop_loss=99.0,
                                tp1=101.0, tp2=102.0, tp3=103.0,
                                ts=candle.ts)]
        return []


ZERO_COSTS = Costs(spread=0.0, commission_per_trade=0.0, slippage=0.0,
                   funding_rate_per_day=0.0)


class ComputeMetricsTests(unittest.TestCase):
    def test_metrics_math_hand_computed(self):
        # SYNTHETIC R sequence: +2 -1 +2 -1 -1 +3
        rs = [2.0, -1.0, 2.0, -1.0, -1.0, 3.0]
        sessions = ["LONDON", "LONDON", "NEW_YORK", "NEW_YORK", "ASIA", "ASIA"]
        trades = [make_trade(r, session=s, index=i)
                  for i, (r, s) in enumerate(zip(rs, sessions))]
        metrics = compute_metrics(trades)
        self.assertTrue(METRIC_KEYS.issubset(metrics),
                        f"missing keys {METRIC_KEYS - set(metrics)}")
        self.assertEqual(metrics["total"], 6)
        self.assertEqual(metrics["wins"], 3)
        self.assertEqual(metrics["losses"], 3)
        win_rate = metrics["win_rate"]
        if win_rate > 1:  # percentage convention
            win_rate /= 100.0
        self.assertAlmostEqual(win_rate, 0.5)
        self.assertAlmostEqual(metrics["net_r"], 4.0)
        self.assertAlmostEqual(metrics["expectancy_r"], 4.0 / 6.0, places=6)
        self.assertAlmostEqual(metrics["profit_factor"], 7.0 / 3.0, places=6)
        # Cumulative R: 2,1,3,2,1,4 -> worst peak-to-trough is 3 -> 1 = 2R.
        self.assertAlmostEqual(abs(metrics["max_drawdown_r"]), 2.0, places=6)
        self.assertEqual(metrics["max_consecutive_wins"], 1)
        self.assertEqual(metrics["max_consecutive_losses"], 2)
        self.assertAlmostEqual(abs(metrics["avg_mae_r"]), 0.5, places=6)
        self.assertAlmostEqual(metrics["avg_mfe_r"], 2.5, places=6)
        # avg_rr: mean R (0.667) or mean winning R (2.333); must be one of them.
        self.assertTrue(
            any(abs(metrics["avg_rr"] - v) < 1e-6 for v in (4.0 / 6.0, 7.0 / 3.0)),
            f"avg_rr={metrics['avg_rr']}")
        by_session = metrics["by_session"]
        self.assertIsInstance(by_session, dict)
        self.assertTrue(by_session, "by_session must not be empty")
        keys = {str(k).upper() for k in by_session}
        self.assertTrue(any("LONDON" in k for k in keys), f"keys={keys}")
        self.assertTrue(any("ASIA" in k for k in keys), f"keys={keys}")

    def test_metrics_empty_trades(self):
        metrics = compute_metrics([])
        self.assertTrue(METRIC_KEYS.issubset(metrics))
        self.assertEqual(metrics["total"], 0)
        self.assertEqual(metrics["net_r"], 0)


class RunBacktestTests(unittest.TestCase):
    def _rising_candles(self):
        # SYNTHETIC: flat, then next-open fill at 100.5, then up through TP2.
        return build([
            (100.0, 100.3, 99.8, 100.1),
            (100.1, 100.3, 99.9, 100.0),
            (100.0, 100.2, 99.8, 100.0),   # stub emits L3 here (index 2)
            (100.5, 101.2, 100.4, 101.0),  # fill must be this open: 100.5
            (101.0, 102.4, 100.9, 102.2),  # crosses TP2 102
            (102.2, 102.6, 101.8, 102.4),
        ])

    def test_run_backtest_shape_with_real_strategy(self):
        candles = sweep_mss_sequence()
        # Extend SYNTHETIC continuation so an L3 trade can resolve.
        price = candles[-1].close
        for i in range(30):
            o = price
            c = price + 0.6
            candles.append(mk(len(candles), o, c + 0.2, o - 0.2, c))
            price = c
        result = run_backtest(
            lambda: LiquiditySweepMSSStrategy("BTCUSDT"), candles, ZERO_COSTS)
        self.assertTrue({"trades", "metrics", "signals"}.issubset(result))
        self.assertIsInstance(result["trades"], list)
        self.assertIsInstance(result["signals"], list)
        self.assertTrue(METRIC_KEYS.issubset(result["metrics"]))

    def test_fill_at_next_candle_open_and_tp2_exit(self):
        result = run_backtest(lambda: StubStrategy(emit_on=2),
                              self._rising_candles(), ZERO_COSTS,
                              exit_at="tp2")
        self.assertEqual(len(result["trades"]), 1)
        trade = result["trades"][0]
        self.assertGreater(trade_r(trade), 0, "TP2 exit must be a win")
        entry = None
        for name in ("entry", "entry_price", "fill_price"):
            entry = trade.get(name) if isinstance(trade, dict) else getattr(
                trade, name, None)
            if entry is not None:
                break
        if entry is not None:
            self.assertAlmostEqual(entry, 100.5,
                                   msg="fill must be next candle open, "
                                       "not the signal entry 100.0")

    def test_stop_loss_first_when_same_candle_hits_both(self):
        candles = build([
            (100.0, 100.3, 99.8, 100.1),
            (100.1, 100.3, 99.9, 100.0),
            (100.0, 100.2, 99.8, 100.0),   # stub emits L3 (SL 99, TP2 102)
            (100.0, 100.4, 99.9, 100.2),   # fill at open 100
            (100.2, 103.0, 98.0, 101.0),   # hits TP2 and SL: SL must win
            (101.0, 101.4, 100.6, 101.2),
        ])
        result = run_backtest(lambda: StubStrategy(emit_on=2), candles,
                              ZERO_COSTS, exit_at="tp2")
        self.assertEqual(len(result["trades"]), 1)
        self.assertLess(trade_r(result["trades"][0]), 0,
                        "same-candle SL+TP must resolve as a loss (SL first)")
        self.assertAlmostEqual(trade_r(result["trades"][0]), -1.0, delta=0.35)

    def test_costs_reduce_net_r(self):
        candles = self._rising_candles()
        free = run_backtest(lambda: StubStrategy(emit_on=2), candles,
                            ZERO_COSTS, exit_at="tp2")
        costly = run_backtest(
            lambda: StubStrategy(emit_on=2), candles,
            Costs(spread=0.10, commission_per_trade=0.05, slippage=0.05,
                  funding_rate_per_day=0.01),
            exit_at="tp2")
        self.assertEqual(len(free["trades"]), 1)
        self.assertEqual(len(costly["trades"]), 1)
        self.assertLess(costly["metrics"]["net_r"], free["metrics"]["net_r"],
                        "spread/commission/slippage must reduce net R")


class ProbabilityLabelTests(unittest.TestCase):
    def test_insufficient_below_min_sample(self):
        label = backtest.probability_label(
            {"total": 10, "win_rate": 0.6, "net_r": 5.0}, min_sample=100)
        self.assertIn("INSUFFICIENT HISTORICAL DATA", str(label))

    def test_sufficient_sample_label(self):
        label = backtest.probability_label(
            {"total": 150, "win_rate": 0.55, "net_r": 40.0}, min_sample=100)
        text = str(label)
        self.assertNotIn("INSUFFICIENT HISTORICAL DATA", text)
        self.assertTrue("55" in text or "%" in text or "150" in text,
                        f"label should report the observed rate/sample: {text}")


class SplitTests(unittest.TestCase):
    def _candles(self, n=100):
        return [mk(i, 100, 100.5, 99.5, 100.1) for i in range(n)]

    def test_in_out_sample_split_sizes_and_order(self):
        candles = self._candles(100)
        in_sample, out_sample = backtest.split_in_out_sample(candles, 0.7)
        self.assertEqual(len(in_sample), 70)
        self.assertEqual(len(out_sample), 30)
        self.assertEqual(in_sample[0].ts, candles[0].ts)
        self.assertEqual(in_sample[-1].ts, candles[69].ts)
        self.assertEqual(out_sample[0].ts, candles[70].ts)
        self.assertEqual(out_sample[-1].ts, candles[-1].ts)

    @staticmethod
    def _fold_parts(fold):
        if isinstance(fold, dict):
            train = next((fold[k] for k in
                          ("train", "in_sample", "train_candles", "fit")
                          if k in fold), None)
            test = next((fold[k] for k in
                         ("test", "out_of_sample", "test_candles", "eval")
                         if k in fold), None)
            return train, test
        if isinstance(fold, (list, tuple)) and len(fold) >= 2:
            return fold[0], fold[1]
        train = next((getattr(fold, k) for k in ("train", "in_sample")
                      if hasattr(fold, k)), None)
        test = next((getattr(fold, k) for k in ("test", "out_of_sample")
                     if hasattr(fold, k)), None)
        return train, test

    def test_walk_forward_fold_count_and_order(self):
        candles = self._candles(100)
        folds = backtest.walk_forward(candles, folds=4)
        self.assertEqual(len(folds), 4)
        test_starts = []
        for fold in folds:
            train, test = self._fold_parts(fold)
            self.assertIsNotNone(train, f"no train part in fold {fold!r}")
            self.assertIsNotNone(test, f"no test part in fold {fold!r}")
            self.assertGreater(len(train), 0)
            self.assertGreater(len(test), 0)
            # Train must end before test begins (no leakage).
            self.assertLess(train[-1].ts, test[0].ts)
            test_starts.append(test[0].ts)
        self.assertEqual(test_starts, sorted(test_starts),
                         "fold test windows must move forward in time")
        self.assertEqual(len(set(test_starts)), 4,
                         "fold test windows must be distinct")


if __name__ == "__main__":
    unittest.main()
