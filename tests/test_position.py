from __future__ import annotations

import time

from auping_connect_bridge.auping import MotorAction
from auping_connect_bridge.position import (
    SensorPositionProvider,
    TimeEstimatePositionProvider,
)


def test_time_estimate_starts_unknown() -> None:
    provider = TimeEstimatePositionProvider(travel_time_up_ms=1000, travel_time_down_ms=1000)
    assert provider.current_position() is None


def test_time_estimate_moves_up_over_elapsed_time() -> None:
    provider = TimeEstimatePositionProvider(travel_time_up_ms=1000, travel_time_down_ms=1000)
    provider.set_known_position(0)
    provider.on_command_sent(MotorAction.UP, started_at=time.monotonic() - 0.5)
    position = provider.current_position()
    assert position is not None
    assert 40 <= position <= 60  # ~50% up after ~half the travel time


def test_time_estimate_clamped_to_100() -> None:
    provider = TimeEstimatePositionProvider(travel_time_up_ms=1000, travel_time_down_ms=1000)
    provider.set_known_position(90)
    provider.on_command_sent(MotorAction.UP, started_at=time.monotonic() - 5.0)
    assert provider.current_position() == 100


def test_time_estimate_on_stopped_freezes_position() -> None:
    provider = TimeEstimatePositionProvider(travel_time_up_ms=1000, travel_time_down_ms=1000)
    provider.set_known_position(0)
    provider.on_command_sent(MotorAction.UP, started_at=time.monotonic() - 0.5)
    provider.on_stopped()
    frozen = provider.current_position()
    time.sleep(0.1)
    assert provider.current_position() == frozen


def test_time_estimate_is_optimistic() -> None:
    provider = TimeEstimatePositionProvider(travel_time_up_ms=1000, travel_time_down_ms=1000)
    assert provider.is_optimistic is True


def test_sensor_provider_reports_last_update() -> None:
    provider = SensorPositionProvider()
    assert provider.current_position() is None
    provider.update(42)
    assert provider.current_position() == 42
    assert provider.is_optimistic is False


def test_sensor_provider_clamps_to_valid_range() -> None:
    provider = SensorPositionProvider()
    provider.update(150)
    assert provider.current_position() == 100
    provider.update(-10)
    assert provider.current_position() == 0


def test_time_estimate_moves_down_over_elapsed_time() -> None:
    provider = TimeEstimatePositionProvider(
        travel_time_up_ms=1000,
        travel_time_down_ms=1000,
    )
    provider.set_known_position(80)
    provider.on_command_sent(
        MotorAction.DOWN,
        started_at=time.monotonic() - 0.25,
    )

    position = provider.current_position()

    assert position is not None
    assert 50 <= position <= 60


def test_time_estimate_ignores_zero_travel_time() -> None:
    provider = TimeEstimatePositionProvider(
        travel_time_up_ms=0,
        travel_time_down_ms=1000,
    )
    provider.set_known_position(50)
    provider.on_command_sent(
        MotorAction.UP,
        started_at=time.monotonic() - 0.5,
    )

    assert provider.current_position() == 50

