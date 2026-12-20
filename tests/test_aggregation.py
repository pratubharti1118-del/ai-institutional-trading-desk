"""Aggregation + adapters tests on SYNTHETIC data only (no network)."""
import importlib.util
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

try:
    from tests.helpers import BASE, mk
except ImportError:  # unittest discover -s tests
    from helpers import BASE, mk

from trading_desk import adapters
from trading_desk.aggregation import CandleAggregator, aggregate_candles


def one_minute_candles(n=10):
    """SYNTHETIC 1m candles: minute i opens 100+i, closes 100.5+i."""
    candles = []
    for i in range(n):
        candles.append(mk(
            i, 100 + i, 101 + i, 99 + i, 100.5 + i,
            volume=10.0, buy_volume=6.0, sell_volume=4.0,
            tick_volume=20.0, timeframe_minutes=1,
        ))
    return candles


class AggregateCandlesTests(unittest.TestCase):
    def test_1m_to_5m_ohlcv_correctness(self):
        out = aggregate_candles(one_minute_candles(10), 5)
        self.assertEqual(len(out), 2)
        first, second = out
        self.assertEqual(first.ts, BASE)
        self.assertAlmostEqual(first.open, 100.0)    # first open
        self.assertAlmostEqual(first.high, 105.0)    # max high (101+4)
        self.assertAlmostEqual(first.low, 99.0)      # min low
        self.assertAlmostEqual(first.close, 104.5)   # last close (100.5+4)
        self.assertAlmostEqual(first.volume, 50.0)   # volume sum
        self.assertAlmostEqual(second.open, 105.0)
        self.assertAlmostEqual(second.close, 109.5)
        self.assertEqual(second.ts, BASE + timedelta(minutes=5))
        self.assertEqual(first.timeframe_minutes, 5)
        self.assertEqual(first.symbol, "BTCUSDT")

    def test_volume_sums_include_buy_sell_and_tick(self):
        out = aggregate_candles(one_minute_candles(5), 5)
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(out[0].buy_volume, 30.0)
        self.assertAlmostEqual(out[0].sell_volume, 20.0)
        if out[0].tick_volume is not None:
            self.assertAlmostEqual(out[0].tick_volume, 100.0)
        self.assertAlmostEqual(out[0].delta, 10.0)

    def test_incomplete_bucket_excluded_by_default(self):
        candles = one_minute_candles(7)  # one full 5m bucket + 2 stray minutes
        complete = aggregate_candles(candles, 5)  # complete_only=True default
        self.assertEqual(len(complete), 1)
        everything = aggregate_candles(candles, 5, complete_only=False)
        self.assertEqual(len(everything), 2)
        self.assertAlmostEqual(everything[1].close, 106.5)

    def test_empty_input(self):
        self.assertEqual(aggregate_candles([], 5), [])


class CandleAggregatorTests(unittest.TestCase):
    def test_emits_only_when_later_bucket_arrives_no_lookahead(self):
        agg = CandleAggregator("BTCUSDT", 5)
        candles = one_minute_candles(10)
        for candle in candles[:5]:  # whole first bucket, still forming
            self.assertIsNone(agg.add(candle),
                              "must not emit a bucket before it closes")
        emitted = agg.add(candles[5])  # first candle of the next bucket
        self.assertIsNotNone(emitted)
        self.assertEqual(emitted.ts, BASE)
        self.assertAlmostEqual(emitted.open, 100.0)
        self.assertAlmostEqual(emitted.high, 105.0)
        self.assertAlmostEqual(emitted.low, 99.0)
        self.assertAlmostEqual(emitted.close, 104.5)
        self.assertAlmostEqual(emitted.volume, 50.0)
        self.assertAlmostEqual(emitted.buy_volume, 30.0)
        self.assertAlmostEqual(emitted.sell_volume, 20.0)
        for candle in candles[6:]:
            self.assertIsNone(agg.add(candle))

    def test_flush_emits_final_bucket(self):
        agg = CandleAggregator("BTCUSDT", 5)
        for candle in one_minute_candles(10):
            agg.add(candle)
        flushed = agg.flush()
        self.assertIsNotNone(flushed)
        self.assertEqual(flushed.ts, BASE + timedelta(minutes=5))
        self.assertAlmostEqual(flushed.close, 109.5)
        self.assertAlmostEqual(flushed.volume, 50.0)
        self.assertIsNone(agg.flush(), "second flush has nothing to emit")

    def test_flush_with_nothing_pending(self):
        self.assertIsNone(CandleAggregator("BTCUSDT", 5).flush())


class CsvReplayAdapterTests(unittest.TestCase):
    def test_csv_replay_parses_iso_ohlcv(self):
        # SYNTHETIC csv fixture written to a temp file.
        rows = [
            "timestamp,open,high,low,close,volume",
            "2026-01-05T00:00:00+00:00,100,101,99,100.5,12.5",
            "2026-01-05T00:05:00+00:00,100.5,102,100,101.5,20",
            "2026-01-05T00:10:00+00:00,101.5,101.8,100.8,101,7.25",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "synthetic.csv")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(rows) + "\n")
            candles = adapters.CSVReplayAdapter(path, "BTCUSDT").load()
        self.assertEqual(len(candles), 3)
        first = candles[0]
        self.assertEqual(first.symbol, "BTCUSDT")
        self.assertEqual(first.ts, BASE)
        self.assertIsNotNone(first.ts.tzinfo)
        self.assertAlmostEqual(first.open, 100.0)
        self.assertAlmostEqual(first.high, 101.0)
        self.assertAlmostEqual(first.low, 99.0)
        self.assertAlmostEqual(first.close, 100.5)
        self.assertAlmostEqual(first.volume, 12.5)
        self.assertAlmostEqual(candles[2].close, 101.0)
        self.assertLess(candles[0].ts, candles[1].ts)
        self.assertLess(candles[1].ts, candles[2].ts)


def _health_verdict(result, invert=False):
    """Interpret a FeedHealth check result: True=healthy, False=stale."""
    if isinstance(result, bool):
        return (not result) if invert else result
    if isinstance(result, dict):
        for key in ("healthy", "ok", "is_healthy", "fresh"):
            if key in result:
                return bool(result[key])
        for key in ("stale", "is_stale"):
            if key in result:
                return not bool(result[key])
        result = result.get("status", "")
    text = str(getattr(result, "value", result)).upper()
    if any(t in text for t in ("STALE", "DEAD", "UNHEALTHY", "DOWN", "OLD")):
        return False
    if any(t in text for t in ("OK", "HEALTHY", "FRESH", "LIVE", "GOOD")):
        return True
    return None


class FeedHealthTests(unittest.TestCase):
    def test_feed_health_stale_detection(self):
        """Fresh feed reads healthy; a feed silent for an hour reads stale.

        The contract names FeedHealth record/check only, so several
        plausible call shapes are tried; at least one must show the
        fresh->healthy / old->stale behaviour.
        """
        feed_health = adapters.FeedHealth
        now = datetime.now(timezone.utc)
        constructors = [
            lambda: feed_health(),
            lambda: feed_health(60),
            lambda: feed_health(max_stale_seconds=60),
            lambda: feed_health(stale_after_seconds=60),
            lambda: feed_health(stale_threshold_seconds=60),
            lambda: feed_health("BTCUSDT"),
            lambda: feed_health(symbol="BTCUSDT"),
        ]
        candle = mk(0, 100, 101, 99, 100.5)
        record_shapes = [
            lambda fh, ts: fh.record(ts),
            lambda fh, ts: fh.record("BTCUSDT", ts),
            lambda fh, ts: fh.update(ts),
            lambda fh, ts: fh.heartbeat(ts),
            lambda fh, ts: fh.record_candle(
                mk(0, 100, 101, 99, 100.5, base=ts)),
        ]
        check_shapes = [
            ("check-symbol-staleness",
             lambda fh, ts: fh.check("BTCUSDT", ts, 300), False),
            ("check", lambda fh, ts: fh.check(ts), False),
            ("check-symbol", lambda fh, ts: fh.check("BTCUSDT", ts), False),
            ("is_healthy", lambda fh, ts: fh.is_healthy(ts), False),
            ("status", lambda fh, ts: fh.status(ts), False),
            ("is_stale", lambda fh, ts: fh.is_stale(ts), True),
            ("check-now", lambda fh, ts: fh.check(), False),
            ("status-now", lambda fh, ts: fh.status(), False),
        ]
        attempts = []
        for make in constructors:
            for record in record_shapes:
                for name, check, invert in check_shapes:
                    try:
                        fresh = make()
                        record(fresh, now)
                        fresh_verdict = _health_verdict(
                            check(fresh, now + timedelta(seconds=5)), invert)
                        stale = make()
                        record(stale, now - timedelta(hours=2))
                        stale_verdict = _health_verdict(
                            check(stale, now), invert)
                    except Exception as exc:  # wrong call shape: try next
                        attempts.append(f"{name}: {type(exc).__name__}")
                        continue
                    if fresh_verdict is True and stale_verdict is False:
                        return  # behaviour confirmed under this call shape
                    attempts.append(
                        f"{name}: fresh={fresh_verdict} stale={stale_verdict}")
        self.fail("FeedHealth fresh/stale behaviour not found under any "
                  f"record/check call shape; attempts: {attempts[:12]}")


class Mt5AdapterTests(unittest.TestCase):
    def test_mt5_adapter_guarded_import_on_linux(self):
        adapter_cls = adapters.MT5GoldAdapter  # must import on Linux
        instance, last_exc = None, None
        for make in (lambda: adapter_cls(),
                     lambda: adapter_cls("XAUUSD"),
                     lambda: adapter_cls(symbol="XAUUSD")):
            try:
                instance = make()
                break
            except Exception as exc:
                last_exc = exc
        self.assertIsNotNone(instance,
                             f"MT5GoldAdapter not constructible: {last_exc}")
        available = getattr(instance, "available", None)
        if callable(available):
            available = available()
        if available is None and hasattr(instance, "is_available"):
            available = instance.is_available()
        self.assertIsNotNone(available, "adapter must expose availability")
        if importlib.util.find_spec("MetaTrader5") is None:
            self.assertFalse(available,
                             "without the MetaTrader5 package, available=False")
            connect = getattr(instance, "connect", None)
            if callable(connect):
                try:
                    self.assertFalse(connect())
                except RuntimeError as exc:
                    # Graceful, informative failure is also acceptable:
                    # it must explain the missing package/terminal.
                    self.assertTrue(
                        any(t in str(exc) for t in
                            ("MetaTrader5", "not available", "Windows")),
                        f"uninformative MT5 connect error: {exc}")


if __name__ == "__main__":
    unittest.main()
