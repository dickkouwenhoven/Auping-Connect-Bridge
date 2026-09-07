"""Conversion between a raw sensor angle (degrees) and HA's 0-100
cover position scale. Pure and hardware-independent — the WT901EWiFi
(or any other angle sensor) never appears here, only the numbers.
"""

from __future__ import annotations


def degrees_to_position(degrees: float, closed_degrees: float, open_degrees: float) -> int:
    """Linearly maps a measured angle to a 0-100 HA cover position.

    `closed_degrees`/`open_degrees` don't need to be in increasing
    order — whichever end the sensor reads as "closed", the mapping
    direction follows automatically. The result is clamped to 0-100,
    since a sensor reading can briefly overshoot the calibrated
    end-stops (mounting slack, noise).
    """
    if open_degrees == closed_degrees:
        raise ValueError("angle_open_degrees and angle_closed_degrees must differ")

    fraction = (degrees - closed_degrees) / (open_degrees - closed_degrees)
    clamped = max(0.0, min(1.0, fraction))
    return round(clamped * 100)
