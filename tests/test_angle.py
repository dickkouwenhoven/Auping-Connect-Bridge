from __future__ import annotations

import pytest

from auping_connect_bridge.angle import degrees_to_position


def test_maps_closed_end_to_zero() -> None:
    assert degrees_to_position(0, closed_degrees=0, open_degrees=60) == 0


def test_maps_open_end_to_hundred() -> None:
    assert degrees_to_position(60, closed_degrees=0, open_degrees=60) == 100


def test_maps_midpoint_to_fifty() -> None:
    assert degrees_to_position(30, closed_degrees=0, open_degrees=60) == 50


def test_handles_reversed_direction() -> None:
    # "closed" reads as the higher degree value here — should still work.
    assert degrees_to_position(60, closed_degrees=60, open_degrees=0) == 0
    assert degrees_to_position(0, closed_degrees=60, open_degrees=0) == 100


def test_clamps_overshoot_above_open() -> None:
    assert degrees_to_position(75, closed_degrees=0, open_degrees=60) == 100


def test_clamps_undershoot_below_closed() -> None:
    assert degrees_to_position(-5, closed_degrees=0, open_degrees=60) == 0


def test_rejects_equal_bounds() -> None:
    with pytest.raises(ValueError, match="must differ"):
        degrees_to_position(10, closed_degrees=20, open_degrees=20)
