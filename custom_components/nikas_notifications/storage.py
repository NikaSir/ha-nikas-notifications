"""Verified HA-format storage; corruption is never interpreted as an empty ledger."""
from __future__ import annotations

import json
from pathlib import Path

from homeassistant.helpers.storage import Store
from homeassistant.util.file import write_utf8_file_atomic

from .const import STORAGE_KEY
from .protocol import text
from .registry import validate_state


def _read_identity(filename):
    """Keep initialization evidence outside the replaceable main journal."""
    path = Path(filename + ".identity")
    try:
        if path.stat().st_size > 2_048:
            raise ValueError("registry identity exceeds supported size")
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        if any(path.parent.glob(path.name + ".corrupt.*")):
            raise ValueError("previously corrupt registry identity requires restoration") from None
        return None
    try:
        wrapper = json.loads(raw)
    except (ValueError, UnicodeError) as err:
        raise ValueError("corrupt registry identity; original file retained") from err
    if (not isinstance(wrapper, dict) or type(wrapper.get("version")) is not int
            or wrapper["version"] != 1 or type(wrapper.get("minor_version")) is not int
            or wrapper["minor_version"] != 1 or wrapper.get("key") != STORAGE_KEY + ".identity"
            or not isinstance(wrapper.get("data"), dict)
            or set(wrapper["data"]) != {"instance_id"}):
        raise ValueError("unsupported registry identity format")
    return text(wrapper["data"].get("instance_id"), "stored registry identity", 128)


def _ensure_identity(filename, instance_id):
    existing = _read_identity(filename)
    if existing is not None:
        if existing != instance_id:
            raise ValueError("registry identity mismatch; original files retained")
        return
    path = Path(filename + ".identity")
    path.parent.mkdir(parents=True, exist_ok=True)
    wrapper = {"version": 1, "minor_version": 1, "key": STORAGE_KEY + ".identity",
               "data": {"instance_id": instance_id}}
    write_utf8_file_atomic(str(path), json.dumps(wrapper), private=True)
    if _read_identity(filename) != instance_id:
        raise OSError("registry identity write could not be verified on disk")


def _read_registry(filename):
    identity = _read_identity(filename)
    path = Path(filename)
    try:
        if path.stat().st_size > 4_000_000:
            raise ValueError("registry file exceeds supported size")
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        if identity is not None:
            raise ValueError("previously initialized registry is missing; restoration required") from None
        if any(path.parent.glob(path.name + ".corrupt.*")):
            raise ValueError("previously corrupt registry requires restoration") from None
        return None
    try:
        wrapper = json.loads(raw)
    except (ValueError, UnicodeError) as err:
        raise ValueError("corrupt registry JSON; original file retained") from err
    if (not isinstance(wrapper, dict) or type(wrapper.get("version")) is not int
            or wrapper["version"] != 1 or type(wrapper.get("minor_version", 1)) is not int
            or wrapper.get("minor_version", 1) != 1 or wrapper.get("key") != STORAGE_KEY):
        raise ValueError("unsupported registry storage format")
    data = validate_state(wrapper.get("data"))
    if identity is not None and identity != data["instance_id"]:
        raise ValueError("registry identity mismatch; original files retained")
    return data


class RegistryStore(Store):
    """Verify writes and fail closed when an initialized journal is lost."""

    def __init__(self, hass):
        super().__init__(hass, 1, STORAGE_KEY, private=True, atomic_writes=True,
                         serialize_in_event_loop=False)

    async def async_load(self):
        data = await self.hass.async_add_executor_job(_read_registry, self.path)
        if data is not None:
            # Adopt valid journals created before the identity marker existed.
            await self.hass.async_add_executor_job(_ensure_identity, self.path, data["instance_id"])
        return data

    async def async_save(self, data):
        validate_state(data)
        existing = await self.async_load()
        if existing is not None and existing["instance_id"] != data["instance_id"]:
            raise ValueError("registry identity cannot change during a save")
        await super().async_save(data)
        if await self.async_load() != data:
            raise OSError("registry write could not be verified on disk")
