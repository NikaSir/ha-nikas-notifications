"""Network runtime, persistence and HTTPS classification without live HA."""
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import sys
import types
import unittest
from unittest.mock import patch, AsyncMock

import aiohttp

ROOT = Path(__file__).resolve().parents[1] / "custom_components/nikas_notifications"
NAME = "network_runtime_test"
pkg = types.ModuleType(NAME)
pkg.__path__ = [str(ROOT)]
sys.modules[NAME] = pkg

# Mock only HA imports if HA is not installed; use actual runtime module.
try:
    import homeassistant.helpers.event
except ImportError:
    for name in ("homeassistant","homeassistant.helpers","homeassistant.helpers.event",
                 "homeassistant.util","homeassistant.util.dt"):
        sys.modules.setdefault(name, types.ModuleType(name))
    sys.modules["homeassistant.helpers.event"].async_track_time_interval = lambda *a: lambda: None
    sys.modules["homeassistant.util"].dt = sys.modules["homeassistant.util.dt"]

from network_runtime_test import network_shadow_runtime as runtime
from network_runtime_test.network_https import check, TARGET
from network_runtime_test.network_monitor import Reading

MAPPING = {"ping":"binary_sensor.test_ping","router":"binary_sensor.test_router",
           "ethernet":"binary_sensor.test_ethernet","lte":"binary_sensor.test_lte",
           "active_wan":"sensor.test_wan","keenetic_entry_id":"entry",
           "ping_target":"1.1.1.1","secondary_qualified":False}

class FakeHass:
    def __init__(self, path):
        self.config = types.SimpleNamespace(path=lambda *args: str(Path(path).joinpath(*args)))
        self.states = {}
        self.entry = types.SimpleNamespace(domain="keenetic_hero_4g",
            runtime_data=types.SimpleNamespace(last_update_success=True, data={}))
        self.config_entries = types.SimpleNamespace(async_get_entry=lambda _:self.entry)
    async def async_add_executor_job(self, f, *args):
        return f(*args)
    def report(self, t, ping="on"):
        at = datetime.fromtimestamp(t,timezone.utc)
        self.entry.runtime_data.data["rci_telemetry_received_at"] = at.isoformat()
        for role in runtime.ROLES:
            self.states[MAPPING[role]] = types.SimpleNamespace(
                state=ping if role=="ping" else "ethernet" if role=="active_wan" else "on",
                last_reported=at)

class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_lifecycle_and_durable_history(self):
        with tempfile.TemporaryDirectory() as d:
            h=FakeHass(d)
            h.report(100)
            obs=runtime.NetworkShadowRuntime(h)
            clock=[100]
            with patch.object(runtime,"async_track_time_interval",return_value=lambda:None), \
                 patch.object(runtime.NetworkShadowRuntime,"clock",staticmethod(lambda:clock[0])), \
                 patch.object(runtime,"check",new=AsyncMock(return_value=(Reading("off",101),"target_unreachable"))) as probe:
                await obs.async_start()
                await obs.async_tick(None)
                probe.assert_not_called()
                await obs.async_configure(revision=0,enabled=True,mapping=MAPPING,duration_minutes=3)
                for t in (101,161,281):
                    clock[0]=t
                    h.report(t,ping="off")
                    await obs.async_tick(None)
                self.assertFalse(obs.snapshot()["enabled"])
                self.assertEqual(len(obs.snapshot()["probe_history"]),2)
                self.assertNotIn("internet_outage",obs.observer.monitor.open)
                await obs.async_stop()
                resumed=runtime.NetworkShadowRuntime(h)
                clock[0]=300
                await resumed.async_start()
                self.assertFalse(resumed.snapshot()["enabled"])
                self.assertEqual(len(resumed.snapshot()["probe_history"]),2)
                with self.assertRaises(ValueError):
                    await resumed.async_configure(revision=0, enabled=True,duration_minutes=2)
                revision=resumed.snapshot()["revision"]
                await resumed.async_configure(revision=revision,enabled=True,duration_minutes=2,
                    mapping=dict(MAPPING,secondary_qualified=True))
                self.assertTrue(resumed.observer.monitor.probes.independent())
                self.assertEqual(len(resumed.snapshot()["probe_history"]),2)
                await resumed.async_stop()

    async def test_initialized_deletion_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            h=FakeHass(d); h.report(100)
            with patch.object(runtime,"async_track_time_interval",return_value=lambda:None), \
                 patch.object(runtime.NetworkShadowRuntime,"clock",staticmethod(lambda:100)):
                obs=runtime.NetworkShadowRuntime(h); await obs.async_start()
                await obs.async_configure(revision=0,enabled=True,mapping=MAPPING,duration_minutes=1)
                await obs.async_stop()
                Path(obs.path).unlink()
                new=runtime.NetworkShadowRuntime(h); await new.async_start()
                self.assertFalse(new.snapshot()["ready"])
                await new.async_stop()

    def test_rci_cached_failure_never_fabricates_timestamp(self):
        h=FakeHass("."); h.report(123)
        self.assertEqual(runtime.rci_reading(h.entry),Reading("on",123))
        h.entry.runtime_data.last_update_success=False
        self.assertIsNone(runtime.rci_reading(h.entry))
        with self.assertRaises(ValueError):
            runtime.validate_mapping(dict(MAPPING,lte=MAPPING["ethernet"]))

class HTTPSTests(unittest.IsolatedAsyncioTestCase):
    async def test_expected_and_ambiguous_responses(self):
        class Response:
            def __init__(self,status,body):
                self.status=status
                self.content=self
                self.body=body
            async def __aenter__(self): return self
            async def __aexit__(self,*args): return False
            async def iter_chunked(self,n): yield self.body
        for status,body,result in [(200,b"<title>Success</title>","on"),
                                   (302,b"<title>Success</title>",None),
                                   (200,b"<title>Other</title>",None),
                                   (200,b"<title>Success</title>"+b"x"*17000,None)]:
            calls=[]
            def get(target,**kwargs):
                calls.append((target,kwargs))
                return Response(status,body)
            reading,_=await check(types.SimpleNamespace(get=get),lambda:123)
            self.assertEqual(reading.value if reading else None,result)
            self.assertEqual(calls[0][0],TARGET)
            self.assertIs(calls[0][1]["allow_redirects"],False)
            self.assertIs(calls[0][1]["ssl"],True)
    async def test_timeout_and_tls(self):
        def timeout(*a,**k): raise TimeoutError()
        self.assertEqual((await check(types.SimpleNamespace(get=timeout),lambda:9))[0],Reading("off",9))
        def tls(*a,**k): raise aiohttp.ClientSSLError(None,OSError("tls"))
        self.assertIsNone((await check(types.SimpleNamespace(get=tls),lambda:9))[0])

if __name__=="__main__":
    unittest.main()
