from __future__ import annotations

from ha_mqtt_sdk.config.mqtt import MQTTSettings

from auping_connect_bridge.mapping import MotorEntitySpec
from auping_connect_bridge.position import SensorPositionProvider
from auping_connect_bridge.sensor_feed import SensorFeed

BACK_SPEC = MotorEntitySpec(
    unique_id="bed_a_motor_2",
    device_id="bed_a",
    device_name="Auping Bed (bed_a)",
    entity_name="Back",
    motor_slot="motor_2",
    cbu=1,
    is_time_estimated=False,
    travel_time_up_ms=33000,
    travel_time_down_ms=33000,
    sensor_topic="sensors/bed_a/back",
    angle_closed_degrees=0.0,
    angle_open_degrees=60.0,
    relative_to_unique_id=None,
)

HEAD_SPEC = MotorEntitySpec(
    unique_id="bed_a_motor_1",
    device_id="bed_a",
    device_name="Auping Bed (bed_a)",
    entity_name="Head",
    motor_slot="motor_1",
    cbu=1,
    is_time_estimated=False,
    travel_time_up_ms=13000,
    travel_time_down_ms=13000,
    sensor_topic="sensors/bed_a/head",
    angle_closed_degrees=0.0,
    angle_open_degrees=45.0,
    relative_to_unique_id="bed_a_motor_2",  # head hinges off the back
)


class FakeOrchestrator:
    """Duck-typed against BridgeOrchestrator's SensorFeed-facing surface."""

    def __init__(self, specs: list[MotorEntitySpec]) -> None:
        self._specs = specs
        self._providers = {spec.unique_id: SensorPositionProvider() for spec in specs}

    def motor_specs(self) -> list[MotorEntitySpec]:
        return self._specs

    def sensor_provider_for(self, unique_id: str) -> SensorPositionProvider | None:
        return self._providers.get(unique_id)


def make_feed(
    specs: list[MotorEntitySpec],
) -> tuple[SensorFeed, FakeOrchestrator, list[tuple[str, int]]]:
    orchestrator = FakeOrchestrator(specs)
    readings: list[tuple[str, int]] = []

    async def on_reading(spec: MotorEntitySpec, position: int) -> None:
        readings.append((spec.unique_id, position))

    feed = SensorFeed(
        MQTTSettings(host="localhost"),
        orchestrator,  # type: ignore[arg-type]
        on_reading=on_reading,
    )
    return feed, orchestrator, readings


async def test_motor_without_relative_to_uses_raw_degrees_directly() -> None:
    feed, orchestrator, readings = make_feed([BACK_SPEC])

    await feed._handle_payload(BACK_SPEC, "30")  # midpoint of 0-60

    provider = orchestrator.sensor_provider_for(BACK_SPEC.unique_id)
    assert provider is not None
    assert provider.current_position() == 50
    assert readings == [(BACK_SPEC.unique_id, 50)]


async def test_relative_motor_subtracts_parents_latest_degrees() -> None:
    feed, orchestrator, readings = make_feed([HEAD_SPEC, BACK_SPEC])

    # Back reports first: raw 20 degrees -> stored as the parent's
    # latest known angle for the head's future correction.
    await feed._handle_payload(BACK_SPEC, "20")
    # Head's own sensor reads 35 degrees ABSOLUTE (back's 20 + head's
    # own 15-degree fold) -> corrected should be 35 - 20 = 15, and
    # head's range is 0-45, so 15/45 * 100 = 33%.
    await feed._handle_payload(HEAD_SPEC, "35")

    head_provider = orchestrator.sensor_provider_for(HEAD_SPEC.unique_id)
    assert head_provider is not None
    assert head_provider.current_position() == 33
    assert (HEAD_SPEC.unique_id, 33) in readings


async def test_relative_motor_skipped_until_parent_has_reported() -> None:
    feed, orchestrator, readings = make_feed([HEAD_SPEC, BACK_SPEC])

    # Head reports BEFORE the back ever has — no parent angle to
    # correct against, so this reading must be dropped, not guessed.
    await feed._handle_payload(HEAD_SPEC, "35")

    head_provider = orchestrator.sensor_provider_for(HEAD_SPEC.unique_id)
    assert head_provider is not None
    assert head_provider.current_position() is None
    assert readings == []


async def test_relative_motor_uses_most_recent_parent_reading() -> None:
    feed, orchestrator, readings = make_feed([HEAD_SPEC, BACK_SPEC])

    await feed._handle_payload(BACK_SPEC, "20")
    await feed._handle_payload(HEAD_SPEC, "35")  # corrected: 15 -> 33%

    # Back moves further; head hasn't changed its own fold, but a new
    # head reading should now correct against the UPDATED back angle.
    await feed._handle_payload(BACK_SPEC, "30")
    await feed._handle_payload(HEAD_SPEC, "45")  # corrected: 45-30=15 -> still 33%

    head_provider = orchestrator.sensor_provider_for(HEAD_SPEC.unique_id)
    assert head_provider is not None
    assert head_provider.current_position() == 33
    assert readings[-1] == (HEAD_SPEC.unique_id, 33)
