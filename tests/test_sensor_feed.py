from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import replace
from types import SimpleNamespace
from typing import Any, cast

import aiomqtt
import pytest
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


class FakeOrchestrator:
    """Duck-typed against BridgeOrchestrator's SensorFeed-facing surface."""

    def __init__(self, specs: list[MotorEntitySpec]) -> None:
        self._specs = specs
        self._providers = {
            spec.unique_id: SensorPositionProvider()
            for spec in specs
        }
        self.sensor_angles: dict[str, float] = {}

    def motor_specs(self) -> list[MotorEntitySpec]:
        return self._specs

    def sensor_provider_for(
        self, unique_id: str
    ) -> SensorPositionProvider | None:
        return self._providers.get(unique_id)

    def update_sensor_angle(self, unique_id: str, degrees: float) -> None:
        self.sensor_angles[unique_id] = degrees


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


async def test_back_sensor_converts_raw_degrees_to_position() -> None:
    feed, orchestrator, readings = make_feed([BACK_SPEC])

    await feed._handle_payload(BACK_SPEC, "30")

    provider = orchestrator.sensor_provider_for(BACK_SPEC.unique_id)
    assert provider is not None
    assert provider.current_position() == 50
    assert orchestrator.sensor_angles == {BACK_SPEC.unique_id: 30.0}
    assert readings == [(BACK_SPEC.unique_id, 50)]


async def test_back_sensor_stores_latest_angle() -> None:
    feed, orchestrator, readings = make_feed([BACK_SPEC])

    await feed._handle_payload(BACK_SPEC, "20")
    await feed._handle_payload(BACK_SPEC, "35")

    provider = orchestrator.sensor_provider_for(BACK_SPEC.unique_id)
    assert provider is not None
    assert provider.current_position() == 58
    assert orchestrator.sensor_angles[BACK_SPEC.unique_id] == 35.0
    assert readings == [
        (BACK_SPEC.unique_id, 33),
        (BACK_SPEC.unique_id, 58),
    ]


async def test_invalid_payload_does_not_update_sensor() -> None:
    feed, orchestrator, readings = make_feed([BACK_SPEC])

    await feed._handle_payload(BACK_SPEC, "invalid")

    provider = orchestrator.sensor_provider_for(BACK_SPEC.unique_id)
    assert provider is not None
    assert provider.current_position() is None
    assert orchestrator.sensor_angles == {}
    assert readings == []


async def test_sensor_feed_subscribes_only_to_sensor_motors() -> None:
    feed, _, _ = make_feed([BACK_SPEC])

    assert feed.has_subscriptions


async def test_relative_sensor_subtracts_parent_angle() -> None:
    parent = BACK_SPEC
    child = replace(
        BACK_SPEC,
        unique_id="bed_a_motor_1",
        entity_name="Head",
        motor_slot="motor_1",
        sensor_topic="sensors/bed_a/head",
        relative_to_unique_id=parent.unique_id,
    )
    feed, orchestrator, readings = make_feed([parent, child])

    await feed._handle_payload(parent, "10")
    await feed._handle_payload(child, "40")

    provider = orchestrator.sensor_provider_for(child.unique_id)
    assert provider is not None
    assert provider.current_position() == 50
    assert readings[-1] == (child.unique_id, 50)


async def test_relative_sensor_waits_for_parent_angle() -> None:
    child = replace(
        BACK_SPEC,
        unique_id="bed_a_motor_1",
        sensor_topic="sensors/bed_a/head",
        relative_to_unique_id="bed_a_motor_2",
    )
    feed, orchestrator, readings = make_feed([BACK_SPEC, child])

    await feed._handle_payload(child, "40")

    provider = orchestrator.sensor_provider_for(child.unique_id)
    assert provider is not None
    assert provider.current_position() is None
    assert readings == []


async def test_sensor_feed_handles_missing_provider() -> None:
    feed, orchestrator, readings = make_feed([BACK_SPEC])
    orchestrator._providers.pop(BACK_SPEC.unique_id)

    await feed._handle_payload(BACK_SPEC, "30")

    assert orchestrator.sensor_angles[BACK_SPEC.unique_id] == 30
    assert readings == []


async def test_sensor_feed_without_reading_callback() -> None:
    orchestrator = FakeOrchestrator([BACK_SPEC])
    feed = SensorFeed(
        MQTTSettings(host="localhost"),
        orchestrator,  # type: ignore[arg-type]
    )

    await feed._handle_payload(BACK_SPEC, "30")

    provider = orchestrator.sensor_provider_for(BACK_SPEC.unique_id)
    assert provider is not None
    assert provider.current_position() == 50


async def test_sensor_feed_start_and_stop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clients: list[Any] = []

    class FakeMQTTClient:
        def __init__(self, **kwargs: object) -> None:
            self.subscriptions: list[str] = []
            self.exited = False
            clients.append(self)

        async def __aenter__(self) -> FakeMQTTClient:
            return self

        async def __aexit__(
            self,
            exc_type: object,
            exc: object,
            traceback: object,
        ) -> None:
            self.exited = True

        async def subscribe(self, topic: str) -> None:
            self.subscriptions.append(topic)

        @property
        def messages(self) -> AsyncIterator[Any]:
            async def message_stream() -> AsyncIterator[Any]:
                await asyncio.Event().wait()
                yield None

            return message_stream()

    monkeypatch.setattr(aiomqtt, "Client", FakeMQTTClient)

    feed, _, _ = make_feed([BACK_SPEC])

    await feed.start()

    assert feed._client is not None
    assert clients[0].subscriptions == [BACK_SPEC.sensor_topic]

    await feed.stop()

    assert feed._client is None


async def test_sensor_feed_start_without_subscriptions() -> None:
    feed, _, _ = make_feed([])

    await feed.start()

    assert feed._client is None
    assert feed.has_subscriptions is False


async def test_sensor_feed_stop_without_start() -> None:
    feed, _, _ = make_feed([BACK_SPEC])

    await feed.stop()

    assert feed._client is None


async def test_sensor_feed_listen_processes_messages() -> None:
    feed, orchestrator, readings = make_feed([BACK_SPEC])

    class FakeMQTTClient:
        @property
        def messages(self) -> AsyncIterator[Any]:
            async def message_stream() -> AsyncIterator[Any]:
                yield SimpleNamespace(
                    topic="sensors/unknown",
                    payload=b"30",
                )
                yield SimpleNamespace(
                    topic=BACK_SPEC.sensor_topic,
                    payload=b"30",
                )

            return message_stream()

    feed._client = cast(aiomqtt.Client, FakeMQTTClient())

    await feed._listen()

    provider = orchestrator.sensor_provider_for(BACK_SPEC.unique_id)
    assert provider is not None
    assert provider.current_position() == 50
    assert readings == [(BACK_SPEC.unique_id, 50)]


async def test_sensor_feed_listen_handles_string_payload() -> None:
    feed, orchestrator, readings = make_feed([BACK_SPEC])

    class FakeMQTTClient:
        @property
        def messages(self) -> AsyncIterator[Any]:
            async def message_stream() -> AsyncIterator[Any]:
                yield SimpleNamespace(
                    topic=BACK_SPEC.sensor_topic,
                    payload="30",
                )

            return message_stream()

    feed._client = cast(aiomqtt.Client, FakeMQTTClient())

    await feed._listen()

    provider = orchestrator.sensor_provider_for(BACK_SPEC.unique_id)
    assert provider is not None
    assert provider.current_position() == 50
    assert readings == [(BACK_SPEC.unique_id, 50)]
