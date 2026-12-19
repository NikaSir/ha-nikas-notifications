"""Exercise ownership and panel registration with isolated HA boundary doubles."""
import asyncio
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock

# Isolate from the real integration's package initialization.
pkg=types.ModuleType('panel_test_package');pkg.__path__=[]
const=types.ModuleType('panel_test_package.const');const.DOMAIN='nikas_notifications';const.UI_VERSION='0.1.0-beta003';const.UI_STANDARD_VERSION='2.2'
sys.modules[pkg.__name__]=pkg;sys.modules[const.__name__]=const
spec=importlib.util.spec_from_file_location('panel_test_package.panel',Path(__file__).parents[1]/'custom_components/nikas_notifications/panel.py')
panel=importlib.util.module_from_spec(spec);spec.loader.exec_module(panel)

class PanelLifecycle(unittest.IsolatedAsyncioTestCase):
 async def asyncSetUp(self):
  self.hass=types.SimpleNamespace(data={},http=types.SimpleNamespace(async_register_static_paths=AsyncMock()))
  self.exists=panel.frontend.async_panel_exists;self.remove=panel.frontend.async_remove_panel;self.register=panel.panel_custom.async_register_panel
  panel.frontend.async_panel_exists=Mock(return_value=False);panel.frontend.async_remove_panel=Mock();panel.panel_custom.async_register_panel=AsyncMock()
 async def asyncTearDown(self):
  panel.frontend.async_panel_exists=self.exists;panel.frontend.async_remove_panel=self.remove;panel.panel_custom.async_register_panel=self.register
 async def test_register_and_unload_only_owned_panel(self):
  await panel.async_register_panel(self.hass);self.hass.http.async_register_static_paths.assert_awaited_once();panel.panel_custom.async_register_panel.assert_awaited_once();panel.async_unregister_panel(self.hass);panel.frontend.async_remove_panel.assert_called_once()
 async def test_collision_keeps_existing_panel(self):
  panel.frontend.async_panel_exists.return_value=True;await panel.async_register_panel(self.hass);panel.panel_custom.async_register_panel.assert_not_awaited();panel.async_unregister_panel(self.hass);panel.frontend.async_remove_panel.assert_not_called()
 async def test_static_registered_once_across_retry(self):
  await panel.async_register_panel(self.hass);panel.frontend.async_panel_exists.return_value=True;await panel.async_register_panel(self.hass);self.hass.http.async_register_static_paths.assert_awaited_once()
