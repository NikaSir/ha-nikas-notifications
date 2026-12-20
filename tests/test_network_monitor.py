"""Pure offline Keenetic acceptance tests."""
import importlib.util
from pathlib import Path
import sys
import unittest

path = Path(__file__).resolve().parents[1] / "custom_components/nikas_notifications/network_monitor.py"
spec = importlib.util.spec_from_file_location("network_monitor_under_test", path)
m = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = m
spec.loader.exec_module(m)

PING=m.ProbeSource("probe_a","example-a","icmp")
HTTPS=m.ProbeSource("probe_b","example-b","https")

def pair(qualified=True):
    return m.ProbePair(PING, HTTPS, qualified)

def snap(t, *, ping="on", secondary="on", router="on", eth="on", lte="on", wan="ethernet",
         rci="on", failure=None, stale_secondary=False):
    def r(value, time=t):
        return m.Reading(value,time) if value is not None else None
    return m.Snapshot(r(ping),r(secondary,0 if stale_secondary else t),r(router),
                      r(eth),r(lte),r(wan),r(rci),r(failure))

def run(mon,start,end,**kw):
    for t in range(start,end+1,60):
        mon.evaluate(t,snap(t,**kw))

class TestNetworkMonitor(unittest.TestCase):
    def test_unqualified_and_duplicate_sources_never_confirm_outage(self):
        for probes in (m.ProbePair(PING),pair(False),
                       m.ProbePair(PING,m.ProbeSource("b","EXAMPLE-A","https"),True),
                       m.ProbePair(PING,m.ProbeSource("b","example-b","icmp"),True),
                       m.ProbePair(PING,m.ProbeSource("probe_a","example-b","https"),True)):
            mon=m.NetworkMonitor(probes,0)
            run(mon,0,1200,ping="off",secondary="off")
            self.assertNotIn("internet_outage",mon.open)
            self.assertIn("probe_degradation",mon.open)
            self.assertEqual(mon.snapshot()["candidate_count"],0)

    def test_both_fresh_outage_recovery_requires_both(self):
        mon=m.NetworkMonitor(pair(),0)
        run(mon,0,120,ping="off",secondary="off")
        self.assertIn("internet_outage",mon.open)
        eid=mon.open["internet_outage"]["id"]
        run(mon,180,600,ping="on",secondary="off")
        self.assertEqual(mon.open["internet_outage"]["id"],eid)
        run(mon,660,960)
        self.assertNotIn("internet_outage",mon.open)
        self.assertEqual(mon.history[0]["id"],eid)

    def test_stale_or_future_second_probe_not_evidence(self):
        mon=m.NetworkMonitor(pair(),0)
        run(mon,0,600,ping="off",secondary="off",stale_secondary=True)
        self.assertNotIn("internet_outage",mon.open)
        for t in range(660,1201,60):
            a=snap(t,ping="off")
            mon.evaluate(t,m.Snapshot(a.ping,m.Reading("off",t+1),a.router,a.ethernet,a.lte,a.active_wan,a.rci_health))
        self.assertNotIn("internet_outage",mon.open)

    def test_conflicting_equal_timestamp_cannot_confirm_or_clear(self):
        mon=m.NetworkMonitor(pair(),0)
        run(mon,0,120,ping="off",secondary="off")
        self.assertIn("internet_outage",mon.open)
        a=snap(180)
        mon.evaluate(180,m.Snapshot(a.ping,m.Reading("on",120),a.router,a.ethernet,a.lte,a.active_wan,a.rci_health))
        self.assertEqual(mon.quality["internet_outage"],"unknown")
        self.assertIn("internet_outage",mon.open)
        run(mon,240,540)
        self.assertNotIn("internet_outage",mon.open)

    def test_gap_resets_pending(self):
        mon=m.NetworkMonitor(pair(),0)
        run(mon,0,60,ping="off",secondary="off")
        run(mon,180,240,ping="off",secondary="off")
        self.assertNotIn("internet_outage",mon.open)
        run(mon,300,300,ping="off",secondary="off")
        self.assertIn("internet_outage",mon.open)

    def test_short_lte_failover_is_history_only(self):
        mon=m.NetworkMonitor(pair(),0)
        run(mon,0,0)
        run(mon,60,300,wan="lte",eth="off")
        run(mon,360,360)
        self.assertEqual(mon.snapshot()["candidate_count"],0)
        self.assertEqual(len(mon.transitions),2)

    def test_primary_failure_and_unknown_cannot_clear(self):
        mon=m.NetworkMonitor(pair(),0)
        run(mon,0,600,wan="lte",eth="off")
        self.assertIn("primary_degraded",mon.open)
        run(mon,660,1200,wan="lte",eth=None)
        self.assertIn("primary_degraded",mon.open)
        run(mon,1260,1560)
        self.assertNotIn("primary_degraded",mon.open)

    def test_link_only_does_not_confirm_primary_recovery_or_healthy_primary(self):
        mon=m.NetworkMonitor(pair(),0)
        run(mon,0,600,wan="lte",eth="off")
        run(mon,660,1260,ping="off",lte="off")
        self.assertIn("primary_degraded",mon.open)
        self.assertNotIn("reserve_unavailable",mon.open)
        run(mon,1320,1620)
        self.assertNotIn("primary_degraded",mon.open)

    def test_unknown_reason_lte_diagnostic(self):
        mon=m.NetworkMonitor(pair(),0)
        run(mon,0,600,wan="lte",eth="on")
        self.assertNotIn("primary_degraded",mon.open)
        self.assertIn("reserve_active_unconfirmed",mon.open)
        self.assertEqual(mon.snapshot()["candidate_count"],0)

    def test_independent_ethernet_failure(self):
        mon=m.NetworkMonitor(pair(),0)
        run(mon,0,600,wan="lte",eth="on",failure="on")
        self.assertIn("primary_degraded",mon.open)

    def test_reserve_unavailable(self):
        mon=m.NetworkMonitor(pair(),0)
        run(mon,0,600,lte="off")
        self.assertIn("reserve_unavailable",mon.open)
        run(mon,660,1200,lte=None)
        self.assertIn("reserve_unavailable",mon.open)
        run(mon,1260,1560)
        self.assertNotIn("reserve_unavailable",mon.open)

    def test_rci_failure_does_not_confirm_wan_or_outage(self):
        mon=m.NetworkMonitor(pair(),0)
        run(mon,0,900,rci="off",wan="lte",eth="off",lte="off")
        self.assertEqual(set(mon.open),{"router_observability"})
        run(mon,960,1260)
        self.assertNotIn("router_observability",mon.open)

    def test_no_data_startup_grace_and_unknown_never_closes(self):
        mon=m.NetworkMonitor(pair(),0)
        for t in range(0,1021,60):
            mon.evaluate(t,m.Snapshot())
        self.assertIn("router_observability",mon.open)
        self.assertNotIn("internet_outage",mon.open)
        self.assertEqual(mon.open["router_observability"]["opened_at"],1020)

    def test_rolling_probe_diagnostic_never_counts(self):
        mon=m.NetworkMonitor(pair(False),0)
        for t in range(0,3601,60):
            mon.evaluate(t,snap(t,ping="off" if (t//60)%2==0 else "on"))
        self.assertIn("probe_degradation",mon.open)
        self.assertEqual(mon.snapshot()["candidate_count"],0)
        run(mon,3660,7200)
        self.assertNotIn("probe_degradation",mon.open)

    def test_duplicate_tick_rejected_and_snapshot_copy(self):
        mon=m.NetworkMonitor(pair(),0)
        mon.evaluate(0,snap(0))
        with self.assertRaises(ValueError):
            mon.evaluate(0,snap(0))
        state=mon.snapshot()
        state["quality"].clear()
        self.assertTrue(mon.quality)

if __name__=="__main__":
    unittest.main()
