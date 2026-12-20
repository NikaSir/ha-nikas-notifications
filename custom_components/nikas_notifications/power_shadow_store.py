"""Independent observation journal with verified atomic replacement."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile

from .power_shadow import validate_state


def _atomic_write(path, content):
    # mkstemp uses mode 0600. Rename on the same volume is atomic.
    fd, temp = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


KEY = "nikas_notifications.power_shadow_v1"


def _read(path):
    path = Path(path)
    marker = path.with_suffix(path.suffix + ".initialized")
    try:
        if path.stat().st_size > 1_000_000:
            raise ValueError("shadow ledger too large")
        wrapper = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if marker.exists():
            raise ValueError("initialized shadow ledger missing") from None
        return None
    if not isinstance(wrapper, dict) or set(wrapper) != {"key", "data"} or wrapper["key"] != KEY:
        raise ValueError("invalid shadow wrapper")
    return validate_state(wrapper["data"])


def _save(path, data):
    data = validate_state(data)
    path = Path(path)
    existing = _read(path)
    if existing is not None and (existing["mapping"] != data["mapping"] or existing["revision"] >= data["revision"]):
        raise ValueError("shadow mapping changed or stale revision")
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(path, json.dumps({"key": KEY, "data": data}, allow_nan=False))
    if _read(path) != data:
        raise OSError("shadow write not verified")
    marker = path.with_suffix(path.suffix + ".initialized")
    if not marker.exists():
        _atomic_write(marker, KEY)

