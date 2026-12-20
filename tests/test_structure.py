"""Structure / models / orderflow tests on SYNTHETIC candles only."""
import unittest
from datetime import date, datetime, timedelta, timezone

try:
    from tests.helpers import BASE, build, make_signal, mk, mirror
except ImportError:  # unittest discover -s tests
    from helpers import BASE, build, make_signal, mk, mirror

from trading_desk import orderflow, structure
from trading_desk.models import AggTrade, Candle


def swing_rows():
    # SYNTHETIC: swing high 101.5, swing low 98.0, HH 102.0, HL 99.0.
    return [
        (100.0, 100.2, 99.8, 100.0),
        (100.0, 100.8, 99.2, 100.2),
        (100.2, 101.5, 98.8, 100.4),   # swing high
        (100.4, 100.6, 99.0, 100.1),
        (99.9, 100.0, 98.0, 99.6),     # swing low
        (99.6, 99.8, 98.6, 99.7),
        (99.7, 100.4, 99.2, 100.0),
        (100.0, 101.0, 99.6, 100.6),
        (100.6, 102.0, 100.0, 101.2),  # higher high
        (101.2, 101.2, 99.8, 100.4),
        (100.4, 100.6, 99.4, 100.0),
        (100.0, 100.2, 99.0, 99.8),    # higher low
        (99.8, 100.5, 99.6, 100.2),
        (100.2, 101.0, 100.0, 100.6),
    ]


def kind_of(swing):
    return str(getattr(swing, "kind", "")).upper()


def is_high(swing):
    return kind_of(swing) in ("HIGH", "H", "SWING_HIGH", "SH")


def is_low(swing):
    return kind_of(swing) in ("LOW", "L", "SWING_LOW", "SL")


def extract_high_low(result):
    """Accept (high, low) tuple, dict, or object with high/low-ish attrs."""
    if result is None:
        return None
    if isinstance(result, dict):
        high = next((result[k] for k in
                     ("high", "pdh", "previous_day_high", "session_high")
                     if k in result), None)
        low = next((result[k] for k in
                    ("low", "pdl", "previous_day_low", "session_low")
                    if k in result), None)
        return high, low
    if isinstance(result, (list, tuple)):
        return result[0], result[1]
    high = next((getattr(result, k) for k in
                 ("high", "pdh", "previous_day_high", "session_high")
                 if hasattr(result, k)), None)
    low = next((getattr(result, k) for k in
                ("low", "pdl", "previous_day_low", "session_low")
                if hasattr(result, k)), None)
    return high, low


def call_with_day(func, candles, day, *extra):
    """Call func(candles, *extra, day) tolerating date/datetime/str day."""
    errors = []
    for day_arg in (day, datetime(day.year, day.month, day.day,
                                   tzinfo=timezone.utc), day.isoformat()):
        try:
            return func(candles, *extra, day_arg)
        except (TypeError, ValueError, AttributeError) as exc:
            errors.append(exc)
    raise AssertionError(f"{func.__name__} rejected date/datetime/str day: {errors}")


class ModelTests(unittest.TestCase):
    def test_candle_properties(self):
        c = mk(0, 100, 102, 99, 101, buy_volume=300.0, sell_volume=100.0)
        self.assertAlmostEqual(c.body, 1.0)
        self.assertAlmostEqual(c.range, 3.0)
        self.assertTrue(c.is_bullish)
        self.assertAlmostEqual(c.delta, 200.0)
        bear = mk(1, 101, 102, 99, 100)
        self.assertFalse(bear.is_bullish)
        self.assertAlmostEqual(bear.body, 1.0)

    def test_candle_defaults_and_aware_ts(self):
        c = Candle(symbol="XAUUSD", ts=BASE, open=100, high=101, low=99,
                   close=100.5)
        self.assertEqual(c.volume, 0)
        self.assertIsNone(c.tick_volume)
        self.assertEqual(c.timeframe_minutes, 5)
        self.assertIsNotNone(c.ts.tzinfo)

    def test_signal_risk_reward(self):
        sig = make_signal(entry=100.0, stop_loss=99.0, tp1=101.0, tp2=102.0)
        # RR to TP1 is 1R, to TP2 is 2R; either convention must be exact.
        self.assertTrue(
            any(abs(sig.risk_reward - v) < 1e-9 for v in (1.0, 2.0)),
            f"risk_reward={sig.risk_reward}, expected 1.0 (TP1) or 2.0 (TP2)",
        )

    def test_agg_trade_aggressor_side(self):
        buy = AggTrade(symbol="BTCUSDT", ts=BASE, price=100.0, qty=1.5,
                       is_buyer_maker=False)
        sell = AggTrade(symbol="BTCUSDT", ts=BASE, price=100.0, qty=1.5,
                        is_buyer_maker=True)
        self.assertEqual(str(buy.aggressor_side).upper(), "BUY")
        self.assertEqual(str(sell.aggressor_side).upper(), "SELL")


class SwingTests(unittest.TestCase):
    def test_swing_hh_hl_labelling(self):
        rows = swing_rows()
        swings = structure.find_swings(build(rows), pivot_length=2)
        self.assertGreaterEqual(len(swings), 4)
        first4 = swings[:4]
        self.assertTrue(is_high(first4[0]) and is_low(first4[1])
                        and is_high(first4[2]) and is_low(first4[3]),
                        f"kinds={[kind_of(s) for s in first4]}")
        self.assertAlmostEqual(first4[0].price, 101.5)
        self.assertAlmostEqual(first4[1].price, 98.0)
        self.assertAlmostEqual(first4[2].price, 102.0)
        self.assertAlmostEqual(first4[3].price, 99.0)
        self.assertEqual(str(first4[2].label).upper(), "HH")
        self.assertEqual(str(first4[3].label).upper(), "HL")
        self.assertEqual(first4[2].index, 8)
        self.assertEqual(first4[3].index, 11)

    def test_swing_lh_ll_labelling_mirrored(self):
        rows = swing_rows()
        swings = structure.find_swings(mirror(build(rows)), pivot_length=2)
        self.assertGreaterEqual(len(swings), 4)
        labels = [str(s.label).upper() for s in swings[:4]]
        self.assertEqual(labels[2], "LL")
        self.assertEqual(labels[3], "LH")

    def test_no_swings_in_flat_series(self):
        candles = build([(100, 100.5, 99.5, 100)] * 10)
        self.assertEqual(structure.find_swings(candles, pivot_length=2), [])


class FvgTests(unittest.TestCase):
    def test_bullish_fvg_detected(self):
        candles = build([
            (99.5, 100.0, 99.0, 99.8),
            (100.0, 102.2, 99.9, 102.0),   # displacement leg
            (102.0, 102.5, 101.0, 102.2),  # low 101 > first high 100: gap
        ])
        fvgs = structure.find_fvgs(candles)
        self.assertEqual(len(fvgs), 1)
        fvg = fvgs[0]
        self.assertAlmostEqual(fvg.top, 101.0)
        self.assertAlmostEqual(fvg.bottom, 100.0)
        direction = str(fvg.direction).upper()
        self.assertTrue(any(t in direction for t in
                            ("BULL", "BUY", "LONG", "UP")), direction)

    def test_no_fvg_when_candles_overlap(self):
        candles = build([
            (99.5, 100.0, 99.0, 99.8),
            (99.8, 100.6, 99.4, 100.4),
            (100.4, 100.8, 99.6, 100.2),   # overlaps first candle both ways
        ])
        self.assertEqual(structure.find_fvgs(candles), [])

    def test_bearish_fvg_detected(self):
        candles = build([
            (100.5, 101.0, 100.0, 100.2),
            (100.0, 100.1, 97.8, 98.0),
            (98.0, 99.0, 97.5, 98.2),      # high 99 < first low 100: gap
        ])
        fvgs = structure.find_fvgs(candles)
        self.assertEqual(len(fvgs), 1)
        self.assertAlmostEqual(fvgs[0].top, 100.0)
        self.assertAlmostEqual(fvgs[0].bottom, 99.0)


class DisplacementTests(unittest.TestCase):
    def _series(self, last_body):
        rows = [(100.0, 100.3, 99.8, 100.2)] * 10  # SYNTHETIC body 0.2 each
        rows.append((100.2, 100.2 + last_body + 0.1, 100.1,
                     100.2 + last_body))
        return build(rows)

    def test_displacement_true_for_large_body(self):
        candles = self._series(2.0)  # 10x prior mean body
        self.assertTrue(structure.is_displacement(candles, 10))

    def test_displacement_false_for_normal_body(self):
        candles = self._series(0.25)  # ~1.25x prior mean, below 1.5x
        self.assertFalse(structure.is_displacement(candles, 10))


class EqualLevelTests(unittest.TestCase):
    def test_equal_highs_cluster(self):
        rows = swing_rows()
        rows[2] = (100.2, 101.0, 98.8, 100.4)   # swing high 101.00
        rows[7] = (100.0, 100.7, 99.6, 100.6)
        rows[8] = (100.6, 101.05, 100.0, 100.9)  # swing high 101.05
        rows[9] = (100.9, 100.9, 99.8, 100.4)
        swings = structure.find_swings(build(rows), pivot_length=2)
        highs = [s for s in swings if is_high(s)]
        self.assertGreaterEqual(len(highs), 2)
        result = structure.equal_levels(swings, tolerance=0.1)
        self.assertTrue(result, "equal highs 101.00/101.05 must cluster")
        # Accept clusters of swings, clusters of prices, or flat levels.
        def prices_of(item):
            if isinstance(item, (list, tuple)):
                return [getattr(x, "price", x) for x in item]
            if isinstance(item, dict):
                return [item.get("price", item.get("level"))]
            return [getattr(item, "price", item)]
        flat = [p for item in result for p in prices_of(item)
                if isinstance(p, (int, float))]
        self.assertTrue(
            any(abs(p - 101.0) <= 0.1 for p in flat),
            f"no equal-level cluster near 101.0 in {result!r}",
        )
        clustered = [prices_of(item) for item in result
                     if isinstance(item, (list, tuple)) and len(item) >= 2]
        if clustered:  # cluster form: both equal highs in one cluster
            self.assertTrue(any(
                any(abs(p - 101.0) < 0.01 for p in c)
                and any(abs(p - 101.05) < 0.01 for p in c)
                for c in clustered), f"clusters={clustered}")


class AtrTests(unittest.TestCase):
    def test_atr_known_value_constant_range(self):
        # SYNTHETIC: every true range exactly 2.0 -> ATR 2.0 any smoothing.
        candles = build([(100, 101, 99, 100)] * 20)
        value = structure.atr(candles, 14)
        if isinstance(value, (list, tuple)):
            value = value[-1]
        self.assertAlmostEqual(value, 2.0, places=6)

    def test_atr_scales_with_range(self):
        candles = build([(100, 100.5, 99.5, 100)] * 20)  # TR = 1.0
        value = structure.atr(candles, 14)
        if isinstance(value, (list, tuple)):
            value = value[-1]
        self.assertAlmostEqual(value, 1.0, places=6)


class DayAndSessionTests(unittest.TestCase):
    def _multi_day(self):
        # SYNTHETIC extremes: Jan4 110/90, Jan5 105/95, Jan6 103/97.
        candles = []
        for day_offset, hi, lo in ((0, 110, 90), (1, 105, 95), (2, 103, 97)):
            base = BASE + timedelta(days=day_offset - 1)  # Jan4,5,6
            candles.append(mk(0, 100, hi, lo, 100, base=base))
            candles.append(mk(1, 100, 101, 99, 100, base=base))
        return candles

    def test_previous_day_high_low(self):
        candles = self._multi_day()
        result = call_with_day(structure.previous_day_high_low,
                               candles, date(2026, 1, 6))
        high, low = extract_high_low(result)
        self.assertAlmostEqual(high, 105.0)  # Jan5, not Jan4's 110
        self.assertAlmostEqual(low, 95.0)

    def test_session_high_low_separate_sessions(self):
        # SYNTHETIC: 02:00 Asia 101/99, 10:00 London 105/100, 19:00 NY 103/98.
        candles = [
            mk(0, 100, 101, 99, 100, base=BASE + timedelta(hours=2)),
            mk(0, 102, 105, 100, 104, base=BASE + timedelta(hours=10)),
            mk(0, 100, 103, 98, 101, base=BASE + timedelta(hours=19)),
        ]
        expectations = [
            (("ASIA", "asia", "Asia"), 101.0, 99.0),
            (("LONDON", "london", "London"), 105.0, 100.0),
            (("NEW_YORK", "NY", "new_york", "NEWYORK", "NewYork", "US"), 103.0, 98.0),
        ]
        seen = []
        for names, exp_high, exp_low in expectations:
            result, last_exc = None, None
            for name in names:
                try:
                    result = call_with_day(structure.session_high_low,
                                           candles, date(2026, 1, 5), name)
                except Exception as exc:  # unknown session name: try next
                    last_exc = exc
                    continue
                if result is not None:
                    break
            self.assertIsNotNone(result,
                                 f"no session name in {names} worked: {last_exc}")
            high, low = extract_high_low(result)
            self.assertAlmostEqual(high, exp_high, msg=f"session {names[0]}")
            self.assertAlmostEqual(low, exp_low, msg=f"session {names[0]}")
            seen.append((high, low))
        self.assertEqual(len(set(seen)), 3, "sessions must be separated")


class SweepTests(unittest.TestCase):
    @staticmethod
    def _swept(result):
        if isinstance(result, dict):
            for key in ("swept", "is_sweep", "sweep", "detected"):
                if key in result:
                    return bool(result[key])
            return bool(result)
        for attr in ("swept", "is_sweep", "detected"):
            if hasattr(result, attr):
                return bool(getattr(result, attr))
        return bool(result)

    def _detect(self, candles, index, level, directions):
        """Return the direction token that detects the sweep, else None."""
        for direction in directions:
            try:
                result = structure.detect_sweep(candles, index, level, direction)
            except Exception:
                continue
            if self._swept(result):
                return direction
        return None

    def test_sweep_below_level_bullish(self):
        candles = build([
            (99.5, 100.0, 99.0, 99.8),
            (99.8, 100.2, 99.2, 99.9),
            (99.5, 100.0, 97.0, 99.8),   # wick below 98, close back above
        ])
        token = self._detect(candles, 2, 98.0,
                             ("BUY", "LONG", "BULLISH", "DOWN", "SELL_SIDE"))
        self.assertIsNotNone(token, "bullish sweep below 98 not detected")
        # No reclaim (close below the level) is not a sweep.
        failed = build([
            (99.5, 100.0, 99.0, 99.8),
            (99.8, 100.2, 99.2, 99.9),
            (99.5, 99.7, 97.0, 97.4),
        ])
        self.assertFalse(self._swept(
            structure.detect_sweep(failed, 2, 98.0, token)))

    def test_sweep_above_level_bearish(self):
        candles = build([
            (100.5, 101.0, 100.0, 100.2),
            (100.2, 100.8, 99.8, 100.1),
            (100.5, 103.0, 100.0, 100.2),  # wick above 102, close back below
        ])
        token = self._detect(candles, 2, 102.0,
                             ("SELL", "SHORT", "BEARISH", "UP", "BUY_SIDE"))
        self.assertIsNotNone(token, "bearish sweep above 102 not detected")
        failed = build([
            (100.5, 101.0, 100.0, 100.2),
            (100.2, 100.8, 99.8, 100.1),
            (100.5, 103.0, 102.2, 102.6),
        ])
        self.assertFalse(self._swept(
            structure.detect_sweep(failed, 2, 102.0, token)))


class OrderflowTests(unittest.TestCase):
    def test_delta_series_and_cvd(self):
        trades = [
            AggTrade("BTCUSDT", BASE, 100.0, 10.0, False),   # BUY aggressor
            AggTrade("BTCUSDT", BASE + timedelta(minutes=1), 100.0, 4.0, True),
            AggTrade("BTCUSDT", BASE + timedelta(minutes=6), 100.0, 10.0, True),
        ]
        series = orderflow.delta_series(trades, bucket_minutes=5)
        self.assertEqual(len(series), 2)

        def field(item, *names):
            for name in names:
                if isinstance(item, dict) and name in item:
                    return item[name]
                if hasattr(item, name):
                    return getattr(item, name)
            self.fail(f"none of {names} on {item!r}")

        self.assertAlmostEqual(field(series[0], "delta"), 6.0)
        self.assertAlmostEqual(field(series[0], "cvd", "cumulative_delta"), 6.0)
        self.assertAlmostEqual(field(series[1], "delta"), -10.0)
        self.assertAlmostEqual(field(series[1], "cvd", "cumulative_delta"), -4.0)

    def test_absorption_score_none_without_buy_sell_volume(self):
        plain = mk(0, 99.3, 99.8, 97.8, 99.6, volume=1000.0)
        self.assertIsNone(orderflow.absorption_score(plain, 1.0))
        # 95% sell aggressor flow, small range vs ATR, close near the high:
        # strong absorption under any sensible definition.
        with_vol = mk(0, 99.8, 100.1, 99.5, 100.0, volume=1000.0,
                      buy_volume=50.0, sell_volume=950.0)
        score = orderflow.absorption_score(with_vol, 1.5)
        self.assertIsNotNone(score)
        self.assertGreaterEqual(score, 0.35)  # strong SYNTHETIC absorption

    def test_session_volume_profile_poc_vah_val(self):
        rows = [(100, 100.4, 99.6, 100.1)] * 10
        candles = build(rows)
        for c in candles:
            c.volume = 1000.0
        candles += [mk(10, 98, 98.4, 97.6, 98.1, volume=10.0),
                    mk(11, 102, 102.4, 101.6, 102.1, volume=10.0)]
        profile = orderflow.session_volume_profile(candles, bins=24)

        def field(*names):
            for name in names:
                if isinstance(profile, dict) and name in profile:
                    return profile[name]
                if hasattr(profile, name):
                    return getattr(profile, name)
            self.fail(f"none of {names} on profile {profile!r}")

        poc = field("poc", "point_of_control")
        vah = field("vah", "value_area_high")
        val = field("val", "value_area_low")
        self.assertGreaterEqual(vah, poc)
        self.assertGreaterEqual(poc, val)
        self.assertAlmostEqual(poc, 100.0, delta=1.0)


if __name__ == "__main__":
    unittest.main()
