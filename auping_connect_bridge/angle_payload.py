"""Parses an angle reading out of a sensor's MQTT payload.

Deliberately permissive about payload shape, since the actual output
format of whatever bridges a WT901EWiFi (or similar) onto MQTT isn't
confirmed — see sensor_feed.py's module docstring. Accepts either a
bare number, or JSON with a configurable key.
"""

from __future__ import annotations

import json


def parse_angle_payload(payload: str, json_key: str = "angle") -> float:
    stripped = payload.strip()

    try:
        return float(stripped)
    except ValueError:
        pass

    try:
        data = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise ValueError(f"could not parse angle from payload: {payload!r}") from exc

    if not isinstance(data, dict) or json_key not in data:
        raise ValueError(f"JSON payload missing key {json_key!r}: {payload!r}")

    value = data[json_key]
    if not isinstance(value, int | float):
        raise ValueError(f"angle value for key {json_key!r} is not numeric: {value!r}")

    return float(value)
