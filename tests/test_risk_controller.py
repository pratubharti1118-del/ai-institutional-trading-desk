"""Risk manager + master controller tests (SYNTHETIC signals only)."""
import unittest
from datetime import timedelta

try:
    from tests.helpers import BASE, make_signal
except ImportError:  # unittest discover -s tests
    from helpers import BASE, make_signal

from trading_desk.controller import MasterController
from trading_desk.risk import RiskConfig, RiskManager
from trading_desk.telegram import TelegramSender


def make_config(**overrides):
    fields = dict(
        max_risk_pct_per_trade=1.0,
        max_daily_loss_r=3.0,
        max_open_positions=2,
        max_consecutive_losses=3,
        max_spread=0.5,
        emergency_stop=False,
    )
    fields.update(overrides)
    return RiskConfig(**fields)


def check(manager, signal, open_signals=(), spread=0.1):
    """RiskManager.check tolerating list-of-signals / count / list-of-dicts."""
    open_signals = list(open_signals)
    variants = [
        open_signals,
        len(open_signals),
        [{"instrument": s.instrument, "direction": s.direction,
          "strategy": s.strategy, "setup_id": s.setup_id}
         for s in open_signals],
    ]
    last_exc = None
    for open_positions in variants:
        try:
            result = manager.check(signal, open_positions, spread)
        except Exception as exc:  # wrong shape for this implementation
            last_exc = exc
            continue
        allowed, reason = result
        return bool(allowed), str(reason)
    raise AssertionError(f"RiskManager.check rejected every "
                         f"open_positions shape: {last_exc}")


class RiskManagerTests(unittest.TestCase):
    def test_clean_signal_allowed(self):
        manager = RiskManager(make_config())
        allowed, _reason = check(manager, make_signal())
        self.assertTrue(allowed)

    def test_emergency_stop_blocks_and_releases(self):
        manager = RiskManager(make_config())
        manager.set_emergency_stop(True)
        allowed, reason = check(manager, make_signal())
        self.assertFalse(allowed)
        self.assertTrue(reason, "a blocking reason must be reported")
        manager.set_emergency_stop(False)
        allowed, _ = check(manager, make_signal())
        self.assertTrue(allowed)

    def test_emergency_stop_from_config_blocks(self):
        manager = RiskManager(make_config(emergency_stop=True))
        allowed, _ = check(manager, make_signal())
        self.assertFalse(allowed)

    def test_max_open_positions_blocks(self):
        manager = RiskManager(make_config(max_open_positions=2))
        open_positions = [
            make_signal(instrument="ETHUSDT", setup_id="open-1"),
            make_signal(instrument="SOLUSDT", setup_id="open-2"),
        ]
        allowed, _ = check(manager, make_signal(), open_positions)
        self.assertFalse(allowed, "2 open positions at the cap must block")
        allowed, _ = check(manager, make_signal(), open_positions[:1])
        self.assertTrue(allowed, "1 open position below the cap must pass")

    def test_duplicate_exposure_blocks(self):
        manager = RiskManager(make_config(max_open_positions=10))
        existing = make_signal(setup_id="already-open")  # BTCUSDT BUY, same strat
        candidate = make_signal(setup_id="new-setup")   # same exposure
        allowed, _ = check(manager, candidate, [existing])
        self.assertFalse(allowed,
                         "same instrument/direction exposure must block")
        other = make_signal(instrument="ETHUSDT", setup_id="other")
        allowed, _ = check(manager, candidate, [other])
        self.assertTrue(allowed, "different instrument must not block")

    def test_daily_loss_limit_blocks_after_recorded_losses(self):
        manager = RiskManager(make_config(max_daily_loss_r=3.0,
                                          max_consecutive_losses=10))
        manager.record_result(-2.0, BASE)
        allowed, _ = check(manager, make_signal())
        self.assertTrue(allowed, "-2R is inside a 3R daily limit")
        manager.record_result(-2.0, BASE + timedelta(hours=1))  # total -4R
        allowed, reason = check(manager, make_signal())
        self.assertFalse(allowed, "-4R breaches the 3R daily loss limit")
        self.assertTrue(reason)

    def test_consecutive_losses_block_and_win_resets(self):
        manager = RiskManager(make_config(max_daily_loss_r=100.0,
                                          max_consecutive_losses=3))
        for i in range(2):
            manager.record_result(-1.0, BASE + timedelta(hours=i))
        allowed, _ = check(manager, make_signal())
        self.assertTrue(allowed, "2 consecutive losses < cap of 3")
        manager.record_result(-1.0, BASE + timedelta(hours=2))
        allowed, _ = check(manager, make_signal())
        self.assertFalse(allowed, "3 consecutive losses must block")

        fresh = RiskManager(make_config(max_daily_loss_r=100.0,
                                        max_consecutive_losses=3))
        for i, r in enumerate([-1.0, -1.0, 2.0, -1.0, -1.0]):
            fresh.record_result(r, BASE + timedelta(hours=i))
        allowed, _ = check(fresh, make_signal())
        self.assertTrue(allowed, "a win must reset the loss streak")

    def test_risk_pct_unchanged_after_losses_no_martingale(self):
        manager = RiskManager(make_config(max_daily_loss_r=100.0,
                                          max_consecutive_losses=10))
        before = manager.position_size_risk_pct()
        self.assertGreater(before, 0)
        for i in range(3):
            manager.record_result(-1.0, BASE + timedelta(hours=i))
        after = manager.position_size_risk_pct()
        self.assertEqual(before, after,
                         "risk % must never increase to recover losses")

    def test_wide_spread_blocks(self):
        manager = RiskManager(make_config(max_spread=0.5))
        allowed, _ = check(manager, make_signal(), spread=2.0)
        self.assertFalse(allowed)
        allowed, _ = check(manager, make_signal(), spread=0.1)
        self.assertTrue(allowed)


class RecordingSender:
    """Test double capturing what the controller sends."""

    def __init__(self):
        self.sent = []

    def send(self, text):
        self.sent.append(text)
        return True


class MasterControllerTests(unittest.TestCase):
    def _controller(self, config=None):
        sender = RecordingSender()
        controller = MasterController(RiskManager(config or make_config()),
                                      sender)
        return controller, sender

    def test_controller_sends_l1(self):
        controller, sender = self._controller()
        self.assertTrue(controller.receive(make_signal(level=1)))
        self.assertEqual(len(sender.sent), 1)
        self.assertIn("BTCUSDT", sender.sent[0])

    def test_controller_dedupes_same_setup_and_level(self):
        controller, sender = self._controller()
        signal = make_signal(level=2, setup_id="dup-setup")
        self.assertTrue(controller.receive(signal))
        self.assertFalse(controller.receive(signal),
                         "same setup_id+level must be deduped")
        self.assertEqual(len(sender.sent), 1)

    def test_controller_allows_next_level_of_same_setup(self):
        controller, sender = self._controller()
        self.assertTrue(controller.receive(
            make_signal(level=1, setup_id="progression")))
        self.assertTrue(controller.receive(
            make_signal(level=2, setup_id="progression")))
        self.assertEqual(len(sender.sent), 2)

    def test_controller_l3_blocked_by_risk(self):
        controller, sender = self._controller(
            make_config(emergency_stop=True))
        self.assertFalse(controller.receive(make_signal(level=3)),
                         "L3 must be blocked when risk says no")
        self.assertEqual(sender.sent, [],
                         "a risk-blocked L3 must not be sent")

    def test_controller_l3_sent_when_risk_allows(self):
        controller, sender = self._controller()
        self.assertTrue(controller.receive(make_signal(level=3)))
        self.assertEqual(len(sender.sent), 1)
        self.assertIn("TRADE ACTIVATED", sender.sent[0])

    def test_controller_with_real_dry_run_sender(self):
        controller = MasterController(RiskManager(make_config()),
                                      TelegramSender(dry_run=True))
        self.assertTrue(controller.receive(make_signal(level=1)))


if __name__ == "__main__":
    unittest.main()
