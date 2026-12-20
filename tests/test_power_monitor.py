"""Offline regression for experimental power notification rules."""
import importlib.util
from pathlib import Path
import sys
import unittest

path = Path(__file__).resolve().parents[1] / "custom_components/nikas_notifications/power_monitor.py"
spec = importlib.util.spec_from_file_location("power_monitor_under_test", path)
m = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = m
spec.loader.exec_module(m)


class TestPowerMonitor(unittest.TestCase):
    def test_voltage_band(self):
        for v in (None, "unavailable", "unknown", float("nan"), -1, True):
            self.assertIsNone(m.voltage(v, verified=True, sample_id=1, upstream=True).active)
        self.assertFalse(m.voltage(150, verified=True, sample_id=1, upstream=True).active)
        self.assertEqual(m.voltage(124, verified=True, sample_id=1, upstream=True).severity, "critical")
        self.assertEqual(m.voltage(134, verified=True, sample_id=1, upstream=True).severity, "urgent")
        self.assertIsNone(m.voltage(208, verified=True, sample_id=1, upstream=False, already_open=True).active)
        self.assertIsNone(m.voltage(220, verified=False, sample_id=1, upstream=False).active)
        self.assertFalse(m.voltage(220, verified=True, sample_id=2, upstream=False, already_open=True).active)

    def test_distinct_samples_unknown_and_recovery(self):
        a, r = m.Episode(), m.Rule(120, 120)
        a.assess(0, m.Evidence(True, 1), r)
        a.assess(60, m.Evidence(True, 1), r)
        a.assess(120, m.Evidence(True, 1), r)
        self.assertFalse(a.active)
        a.assess(121, m.Evidence(True, 2), r)
        self.assertTrue(a.active)
        a.assess(122, m.Evidence(True, 3, "critical"), r)
        self.assertEqual(a.severity, "critical")
        a.assess(123, m.Evidence(None), r)
        self.assertTrue(a.active)
        a.assess(124, m.Evidence(False, 4), r)
        a.assess(200, m.Evidence(None), r)
        a.assess(250, m.Evidence(False, 5), r)
        a.assess(310, m.Evidence(False, 5), r)
        a.assess(369, m.Evidence(False, 6), r)
        self.assertTrue(a.active)
        a.assess(370, m.Evidence(False, 7), r)
        self.assertFalse(a.active)

    def test_phase_confirmation_and_gap(self):
        def phase(alarm, verified, affected):
            return m.phase_loss(phase_alarm=alarm, voltages_verified=verified,
                                affected_phases=affected, sample_id=1)
        self.assertTrue(phase(True, True, ("A",)).active)
        self.assertIsNone(phase(True, False, ("A",)).active)
        self.assertIsNone(phase(False, True, ("A",)).active)
        self.assertFalse(phase(False, True, ()).active)
        a, r = m.Episode(), m.Rule(120, 120)
        a.assess(0, m.Evidence(True, 1), r)
        a.assess(600, m.Evidence(True, 2), r)
        self.assertFalse(a.active)

    def test_stark_replayed_sample(self):
        vals = m.ups_mode("line_mode", cloud_ok=True, fresh=True, awaiting_new_sample=True,
                          sample_id=1, output_voltage=230)
        self.assertTrue(all(v.active is None for v in vals.values()))
        vals = m.ups_mode("line_mode", cloud_ok=True, fresh=True, awaiting_new_sample=False,
                          sample_id=2, output_voltage=230)
        self.assertFalse(vals["battery"].active)
        self.assertFalse(vals["fault"].active)
        self.assertFalse(vals["output"].active)

    def test_stark_mode_and_expected_output(self):
        def mode(value, output):
            return m.ups_mode(value, cloud_ok=True, fresh=True, awaiting_new_sample=False,
                              sample_id=1, output_voltage=output)
        self.assertTrue(mode("battery_mode", 230)["battery"].active)
        self.assertTrue(mode("fault_mode", 0)["fault"].active)
        self.assertTrue(mode("line_mode", 0)["output"].active)
        self.assertIsNone(mode("standby_mode", 0)["output"].active)
        self.assertIsNone(mode("line_mode", None)["battery"].active)
        self.assertIsNone(mode("fault_mode", 230)["output"].active)

    def test_reserve_not_closed_on_mains(self):
        def reserve(n, mode, opened):
            return m.battery_reserve(n, verified=True, mode=mode, sample_id=1, already_open=opened)
        self.assertTrue(reserve(30, "battery_mode", False).active)
        self.assertEqual(reserve(20, "battery_mode", True).severity, "critical")
        self.assertIsNone(reserve(20, "line_mode", True).active)
        self.assertFalse(reserve(50, "line_mode", True).active)
        self.assertIsNone(reserve(101, "line_mode", True).active)

    def test_short_cloud_failures(self):
        w = m.TelemetryWindow()
        for t in range(0, 900, 60):
            self.assertFalse(w.assess(t, t % 180 != 0))

    def test_cloud_flapping_and_recovery(self):
        w = m.TelemetryWindow()
        for t in range(0, 3601, 60):
            w.assess(t, (t//60) % 2 == 1)
        self.assertTrue(w.active)
        for t in range(3660, 6001, 60):
            w.assess(t, True)
        self.assertFalse(w.active)

    def test_15_minutes_and_unobserved_gap(self):
        w = m.TelemetryWindow()
        w.assess(0, False)
        self.assertFalse(w.assess(1800, False))
        for t in range(1860, 2701, 60):
            w.assess(t, False)
        self.assertTrue(w.active)
        w.assess(5000, None)
        self.assertTrue(w.active)

    def test_group_only_proven_and_no_cycle(self):
        keys = {"grid", "ups1_battery", "ups2_battery", "ups2_reserve"}
        self.assertEqual(len(m.group_episodes(keys, {})), 4)
        deps = {"ups1_battery": "grid", "ups2_battery": "grid"}
        self.assertEqual(len(m.group_episodes(keys, deps)), 2)
        self.assertEqual(len(m.group_episodes({"ups2_reserve"}, deps)), 1)
        with self.assertRaises(ValueError):
            m.group_episodes({"a", "b"}, {"a": "b", "b": "a"})


if __name__ == "__main__":
    unittest.main()
