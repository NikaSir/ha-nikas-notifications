"""Standalone observer tests: no HA or real network access."""
from pathlib import Path
import sys
import types
import unittest

root = Path(__file__).resolve().parents[1] / "custom_components/nikas_notifications"
pkg = types.ModuleType("network_observation_test")
pkg.__path__ = [str(root)]
sys.modules[pkg.__name__] = pkg
from network_observation_test.network_monitor import ProbePair, ProbeSource, Reading, Snapshot
from network_observation_test.network_observation import NetworkObservation, scrape_reading

PROBES = ProbePair(ProbeSource("a","target-a","icmp"), ProbeSource("b","target-b","https"), True)

def snap(t, value):
    return Snapshot(ping=Reading(value,t),secondary=Reading(value,t))

class ObservationTests(unittest.TestCase):
    def test_scrape_only_positive(self):
        self.assertEqual(scrape_reading("Success", 100), Reading("on",100))
        for value in ("unavailable","unknown","off","failure",None):
            self.assertIsNone(scrape_reading(value,100))
        self.assertIsNone(scrape_reading("Success",float("nan")))

    def test_scrape_failed_does_not_open_outage(self):
        obs = NetworkObservation(PROBES,0,1800)
        for t in range(0,1201,60):
            obs.evaluate_scrape(t,snap(t,"off"),value="unavailable",reported=t)
        self.assertNotIn("internet_outage",obs.monitor.open)

    def test_restart_preserves_identity_requires_new_confirmation(self):
        obs = NetworkObservation(PROBES,0,1800)
        for t in (0,60,120):
            obs.evaluate(t,snap(t,"off"))
        eid = obs.monitor.open["internet_outage"]["id"]
        saved = obs.export()
        new = NetworkObservation(PROBES,180,1800,saved)
        self.assertEqual(new.monitor.open["internet_outage"]["id"],eid)
        new.evaluate(180,snap(120,"on"))
        for t in range(240,541,60):
            new.evaluate(t,snap(t,"on"))
        self.assertNotIn("internet_outage",new.monitor.open)
        self.assertEqual(new.monitor.history[0]["id"],eid)

    def test_deadline_and_mapping(self):
        obs = NetworkObservation(PROBES,0,180)
        obs.evaluate(0,snap(0,"off"))
        out = obs.evaluate(180,snap(180,"off"))
        self.assertTrue(out["paused"])
        self.assertEqual(out,obs.evaluate(240,snap(240,"off")))
        self.assertTrue(NetworkObservation(PROBES,240,180,out).paused)
        with self.assertRaises(ValueError):
            NetworkObservation(ProbePair(PROBES.primary),240,180,out)

    def test_corrupt_checkpoint(self):
        obs = NetworkObservation(PROBES,0,1800)
        for t in (0,60,120):
            obs.evaluate(t,snap(t,"off"))
        saved = obs.export()
        saved["ledger"]["open"][0]["id"]="bad"
        with self.assertRaises(ValueError):
            NetworkObservation(PROBES,180,1800,saved)

if __name__ == "__main__":
    unittest.main()
