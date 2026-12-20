"""Private atomic storage for the network observer only."""
from __future__ import annotations

import json
from math import isfinite
from pathlib import Path
from .power_shadow_store import _atomic_write

KEY = "nikas_notifications.network_shadow_v1"


def read(path):
    path = Path(path)
    marker = path.with_suffix(path.suffix + ".initialized")
    try:
        if path.stat().st_size > 1_000_000:
            raise ValueError("network ledger too large")
        wrapper = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if marker.exists():
            raise ValueError("initialized network ledger missing") from None
        return None
    if not isinstance(wrapper, dict) or set(wrapper) != {"key", "data"} or wrapper["key"] != KEY:
        raise ValueError("invalid network wrapper")
    data = wrapper["data"]
    if (not isinstance(data, dict) or set(data) != {"mapping", "checkpoint", "probe_history"}
            or not isinstance(data["mapping"], dict) or not isinstance(data["checkpoint"], dict)
            or type(data["checkpoint"].get("revision")) is not int):
        raise ValueError("invalid network data")
    history = data["probe_history"]
    if not isinstance(history, list) or len(history) > 2880:
        raise ValueError("invalid probe history")
    previous = None
    for item in history:
        if (not isinstance(item, dict) or set(item) != {"at", "result", "reason"}
            or type(item["at"]) not in (int, float) or not isfinite(item["at"])
            or (previous is not None and item["at"] < previous)
            or item["result"] not in ("on", "off", "unknown")
            or item["reason"] not in ("expected_response", "unexpected_http_status", "oversize_response",
                                     "unexpected_content", "tls_validation_failed", "target_unreachable",
                                     "probe_unclassified")):
            raise ValueError("invalid probe history item")
        previous = item["at"]
    return data


def save(path, data):
    path = Path(path)
    old = read(path)
    if old is not None and ({k:v for k,v in old["mapping"].items() if k != "secondary_qualified"} !=
                            {k:v for k,v in data["mapping"].items() if k != "secondary_qualified"} or
                           old["checkpoint"]["revision"] >= data["checkpoint"]["revision"]):
        raise ValueError("network mapping changed or stale revision")
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(path, json.dumps({"key": KEY, "data": data}, allow_nan=False))
    if read(path) != data:
        raise OSError("network checkpoint verification failed")
    marker = path.with_suffix(path.suffix + ".initialized")
    if not marker.exists():
        _atomic_write(marker, KEY)
