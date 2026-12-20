"""Offline shadow-registry replay, persistence, correlation and isolation tests."""
from datetime import datetime, timezone
import importlib.util
import pathlib
import tempfile
import sys
import types
from unittest.mock import patch
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1] / "custom_components/nikas_notifications"
PACKAGE = "power_shadow_test_package"
package = types.ModuleType(PACKAGE)
package.__path__ = [str(ROOT)]
sys.modules[PACKAGE] = package
from power_shadow_test_package.power_shadow import (Reading, ShadowLedger, initial_state,
                                                    validate_state, validate_mapping)


def mapping(threshold=None):
    return {"grid": {"online": "binary_sensor.meter", "phase_alarm": "binary_sensor.phase_alarm",
                     "inputs": {p: f"sensor.in_{p}" for p in "abc"},
                     "outputs": {p: f"sensor.out_{p}" for p in "abc"},
                     "phase_loss_below_v": threshold},
            "ups": {"boiler": {"cloud": "binary_sensor.cloud", "stale": "binary_sensor.stale",
                                "sample_time": "sensor.timestamp", "mode": "sensor.mode",
                                "output": "sensor.output", "charge": "sensor.charge"}}}


def readings(t, *, input_a=230, output_a=220, alarm=False, cloud=True,
             stale=False, awaiting=False, mode="line_mode", output=230, charge=100, sample_t=None):
    def r(value, attrs=None):
        return Reading(str(value), t, attrs or {})
    sample_t = t if sample_t is None else sample_t
    rc = {"binary_sensor.meter": r("on"), "binary_sensor.phase_alarm": r("on" if alarm else "off"),
          "binary_sensor.cloud": r("on" if cloud else "off"),
          "binary_sensor.stale": r("on" if stale else "off"),
          "sensor.timestamp": r(datetime.fromtimestamp(sample_t, timezone.utc).isoformat(),
                 {"awaiting_new_sample": awaiting, "last_snapshot_readings": {
                      "output_voltage": output, "battery_capacity": charge}}),
          "sensor.mode": r(mode), "sensor.output": r(output), "sensor.charge": r(charge)}
    rc.update({f"sensor.in_{p}": r(input_a if p == "a" else 230) for p in "abc"})
    rc.update({f"sensor.out_{p}": r(output_a if p == "a" else 220) for p in "abc"})
    return rc


class ShadowTests(unittest.TestCase):
    def test_independent_episodes_restart_recovery(self):
        l = ShadowLedger(initial_state(mapping(30)), 1000)
        for t in (1000, 1060):
            l.evaluate(t, readings(t, input_a=0, alarm=True, mode="battery_mode",charge=25))
        self.assertEqual(len(l.data["open"]), 4)  # phase, input, battery, reserve
        self.assertEqual(l.snapshot()["candidate_count"], 3)
        initial = {k: v["episode_id"] for k,v in l.data["open"].items()}
        l = ShadowLedger(validate_state(l.data), 1200)
        self.assertEqual(l.snapshot()["candidate_count"], 3)
        self.assertTrue(all(x["quality"] == "unknown" for x in l.snapshot()["open"]))
        l.evaluate(1200, {})
        self.assertEqual(initial, {k: v["episode_id"] for k,v in l.data["open"].items()})
        self.assertEqual(l.snapshot()["candidate_count"], 3)
        for t in (1260,1320,1380):
            l.evaluate(t, readings(t, charge=25))
        self.assertEqual(set(l.data["open"]), {"ups/boiler/reserve"})
        for t in (1440,1500,1560):
            l.evaluate(t, readings(t,charge=50))
        self.assertFalse(l.data["open"])
        self.assertEqual({x["episode_id"] for x in l.data["history"]}, set(initial.values()))
        self.assertTrue(all(x["resolution_sample"] for x in l.data["history"]))
        reserve=next(x for x in l.data["history"] if x["key"]=="ups/boiler/reserve")
        self.assertEqual(reserve["resolution_facts"]["charge_percent"],50)
        self.assertEqual(reserve["resolution_facts"]["mode"],"line_mode")
        self.assertEqual(reserve["facts"]["charge_percent"],25)
        validate_state(l.data)

    def test_unverified_phase_policy_and_output(self):
        l = ShadowLedger(initial_state(mapping()), 1000)
        for t in (1000,1060,1120):
            l.evaluate(t, readings(t,input_a=0,alarm=True))
        self.assertEqual(set(l.data["open"]), {"grid/inputs/a"})
        self.assertEqual(l.snapshot()["candidate_count"], 1)

    def test_repeated_vendor_sample_and_awaiting(self):
        l = ShadowLedger(initial_state(mapping()),1000)
        for t in (1000,1060,1120):
            l.evaluate(t, readings(t,mode="battery_mode",charge=20,sample_t=1000))
        self.assertFalse(l.data["open"])
        for t in (1180,1240):
            l.evaluate(t, readings(t,mode="battery_mode",charge=20))
        self.assertIn("ups/boiler/reserve",l.data["open"])
        rec=l.data["open"]["ups/boiler/reserve"]["episode_id"]
        for t in (1300,1360,1420):
            l.evaluate(t,readings(t,mode="line_mode",charge=100,awaiting=True))
        self.assertEqual(l.data["open"]["ups/boiler/reserve"]["episode_id"],rec)
        for t in (1480,1540,1600):
            l.evaluate(t,readings(t,mode="line_mode",charge=100))
        self.assertNotIn("ups/boiler/reserve",l.data["open"])

    def test_snapshot_mismatch_cannot_close(self):
        l=ShadowLedger(initial_state(mapping()),1000)
        for t in (1000,1060):
            l.evaluate(t,readings(t,mode="battery_mode",charge=20))
        for t in (1120,1180,1240):
            r=readings(t,charge=100)
            r["sensor.timestamp"].attrs["last_snapshot_readings"]["battery_capacity"]=20
            l.evaluate(t,r)
        self.assertIn("ups/boiler/reserve",l.data["open"])

    def test_telemetry_debounce_and_restart(self):
        l=ShadowLedger(initial_state(mapping()),1000)
        for i in range(16):
            l.evaluate(1000+i*60,readings(1000+i*60,cloud=False))
        self.assertEqual(set(l.data["open"]),{"ups/boiler/telemetry"})
        rec=l.data["open"]["ups/boiler/telemetry"]["episode_id"]
        l=ShadowLedger(validate_state(l.data),2200)
        self.assertEqual(l.data["open"]["ups/boiler/telemetry"]["episode_id"],rec)
        for i in range(11):
            l.evaluate(2200+i*60,readings(2200+i*60))
        self.assertIn("ups/boiler/telemetry",l.data["open"])  # rolling hour still has 15 bad minutes
        for i in range(11, 51):
            l.evaluate(2200+i*60,readings(2200+i*60))
        self.assertNotIn("ups/boiler/telemetry",l.data["open"])

    def test_urgent_sample_does_not_confirm_emergency(self):
        l=ShadowLedger(initial_state(mapping()),1000)
        l.evaluate(1000,readings(1000,input_a=130))
        l.evaluate(1060,readings(1060,input_a=120))
        self.assertNotIn("grid/inputs/a",l.data["open"])
        l.evaluate(1120,readings(1120,input_a=120))
        self.assertEqual(l.data["open"]["grid/inputs/a"]["severity"],"critical")

    def test_static_template_status_with_fresh_actual_measurements(self):
        l=ShadowLedger(initial_state(mapping(30)),1000)
        for t in (1000,1060,1120):
            r=readings(t,input_a=0,alarm=True)
            r["binary_sensor.meter"]=Reading("on",1,{})
            r["binary_sensor.phase_alarm"]=Reading("on",1,{})
            l.evaluate(t,r)
        self.assertIn("grid/phase_loss",l.data["open"])
        self.assertNotIn("grid/telemetry",l.data["open"])
        self.assertEqual(l.snapshot()["candidate_count"],1)

    def test_missing_telemetry_not_equipment_fault(self):
        l=ShadowLedger(initial_state(mapping()),1000)
        for t in range(1000,2321,60):
            l.evaluate(t,{})
        self.assertEqual(set(l.data["open"]),{"grid/telemetry","ups/boiler/telemetry"})

    def test_bad_mapping_and_corrupt_state(self):
        m=mapping()
        m["ups"]["boiler"]["charge"]="switch.bad"
        with self.assertRaises(ValueError):validate_mapping(m)
        s=initial_state(mapping())
        s["open"]={"ups/boiler/fault": {"bad":"record"}}
        with self.assertRaises(ValueError):validate_state(s)

    def test_paused_no_mutation(self):
        s=initial_state(mapping());s["enabled"]=False
        l=ShadowLedger(s,1000);l.evaluate(1000,readings(1000,input_a=0))
        self.assertEqual(l.data,s)
        self.assertFalse(l.snapshot()["enabled"])


class ShadowStoreTests(unittest.TestCase):
    def test_roundtrip_and_restart(self):
        from power_shadow_test_package.power_shadow_store import _read, _save
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"shadow"
            self.assertIsNone(_read(p))
            l=ShadowLedger(initial_state(mapping()),1000)
            for t in (1000,1060):
                l.evaluate(t,readings(t,mode="battery_mode",charge=20))
            _save(p,l.data)
            self.assertEqual(_read(p),l.data)
            fresh=ShadowLedger(_read(p),2000)
            self.assertEqual(fresh.snapshot()["candidate_count"],2)
            fresh.evaluate(2000,{})
            _save(p,fresh.data)
            self.assertEqual(_read(p),fresh.data)
            self.assertEqual(p.stat().st_mode & 0o777,0o600)

    def test_corruption_and_deleted_initialized_file(self):
        from power_shadow_test_package.power_shadow_store import _read, _save
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"shadow"
            s=initial_state(mapping());s["revision"]=1
            _save(p,s)
            p.write_text("invalid json")
            with self.assertRaises(ValueError):_read(p)
            s["revision"]=2
            with self.assertRaises(ValueError):_save(p,s)
            self.assertEqual(p.read_text(),"invalid json")
            p.unlink()
            with self.assertRaises(ValueError):_read(p)

    def test_revision_and_mapping_guard(self):
        from power_shadow_test_package.power_shadow_store import _read, _save
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"shadow"
            s=initial_state(mapping());s["revision"]=1
            _save(p,s)
            with self.assertRaises(ValueError):_save(p,s)
            other=initial_state(mapping(30));other["revision"]=2
            with self.assertRaises(ValueError):_save(p,other)
            self.assertEqual(_read(p),s)


class ShadowRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_opt_in_isolated_restart(self):
        # Mock only HA scheduling/time and states, not the real ledger/storage.
        # No HA services or bus exist on this fake; any delivery would fail.
        from types import SimpleNamespace
        modules={}
        for name in ("homeassistant","homeassistant.helpers","homeassistant.helpers.event",
                     "homeassistant.util","homeassistant.util.dt"):
            modules[name]=types.ModuleType(name)
        clock=[1000]
        modules["homeassistant.util.dt"].utcnow=lambda:datetime.fromtimestamp(clock[0],timezone.utc)
        canceled=[]
        modules["homeassistant.helpers.event"].async_track_time_interval=lambda *args:lambda:canceled.append(True)
        with patch.dict(sys.modules,modules):
            spec=importlib.util.spec_from_file_location(PACKAGE+".runtime_under_test",ROOT/"power_shadow_runtime.py")
            runtime=importlib.util.module_from_spec(spec);spec.loader.exec_module(runtime)
        with tempfile.TemporaryDirectory() as d:
            class Fake:
                config=SimpleNamespace(path=lambda *parts:str(pathlib.Path(d,*parts)))
                states={}
                async def async_add_executor_job(self, func, *args):
                    return func(*args)
            hass=Fake()
            def set_states(t, **kwargs):
                clock[0]=t
                hass.states={k:SimpleNamespace(state=r.value,
                       last_reported=datetime.fromtimestamp(r.reported,timezone.utc),
                       attributes=r.attrs) for k,r in readings(t,**kwargs).items()}
            manager=runtime.PowerShadowRuntime(hass)
            await manager.async_start()
            self.assertFalse(manager.snapshot()["enabled"])
            await manager.async_tick(datetime.fromtimestamp(clock[0],timezone.utc))
            self.assertFalse(pathlib.Path(manager.path).exists())
            set_states(1000)
            await manager.async_configure(revision=0,enabled=True,mapping=mapping(),duration_minutes=2880)
            self.assertEqual(manager.snapshot()["deadline"],1000+2880*60)
            for t in (1060,1120):
                set_states(t,mode="battery_mode",charge=20)
                await manager.async_tick(datetime.fromtimestamp(t,timezone.utc))
            before=manager.snapshot()
            self.assertEqual(before["candidate_count"],2)
            await manager.async_stop()
            clock[0]=1500
            next_manager=runtime.PowerShadowRuntime(hass)
            await next_manager.async_start()
            self.assertEqual([x["episode_id"] for x in next_manager.snapshot()["open"]],
                             [x["episode_id"] for x in before["open"]])
            self.assertTrue(all(x["quality"]=="unknown" for x in next_manager.snapshot()["open"]))
            clock[0]=1000+2880*60
            await next_manager.async_tick(datetime.fromtimestamp(clock[0],timezone.utc))
            self.assertFalse(next_manager.snapshot()["enabled"])
            self.assertIsNone(next_manager.snapshot()["candidate_count"])
            self.assertEqual(len(next_manager.snapshot()["open"]),2)
            await next_manager.async_stop()
            self.assertEqual(len(canceled),2)


if __name__=="__main__":
    unittest.main()
