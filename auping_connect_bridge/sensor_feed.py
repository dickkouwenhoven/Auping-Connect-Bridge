"""Bridges an external angle sensor's own MQTT topic(s) into the
orchestrator's sensor-backed position providers.

*** Open question, not yet confirmed: how a WT901EWiFi's angle
*** actually reaches an MQTT topic in the first place. The sensor
*** itself speaks Witmotion's own WiFi protocol (typically a raw
*** TCP/UDP stream of IMU frames), not MQTT — so `sensor_topic` in
*** config assumes *something* (ESPHome, Tasmota, a small adapter
*** script) already republishes its angle onto MQTT as either a bare
*** number or JSON. This module only handles the MQTT side; the
*** WT901 -> MQTT adapter is a separate, currently-unbuilt piece.

Runs its own MQTT connection rather than sharing ha_mqtt_sdk's —
AsyncEntityManager claims the single global message-callback slot on
its AsyncMQTTClient for entity command routing, so a second,
independent connection is the simplest way to also listen for
non-entity topics without reaching into ha_mqtt_sdk internals.

Angle composition (relative_to_motor): a sensor mounted on a panel
that itself hinges off ANOTHER motor's panel — e.g. the head, which
hinges off the back rather than the fixed frame — reads its ABSOLUTE
tilt, not its fold angle relative to the panel it's attached to. If
config marks a motor as relative_to another, this module subtracts
the parent's latest known raw degrees before converting to a
position. This only updates when the CHILD's own reading arrives —
using whatever the parent's most recently reported angle was, not
necessarily the exact instant. Bed motors move over seconds, so
that's an acceptable approximation, not a synchronized reading.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable

import aiomqtt
from ha_mqtt_sdk.config.mqtt import MQTTSettings

from auping_connect_bridge.angle import degrees_to_position
from auping_connect_bridge.angle_payload import parse_angle_payload
from auping_connect_bridge.mapping import MotorEntitySpec
from auping_connect_bridge.orchestrator import BridgeOrchestrator

logger = logging.getLogger(__name__)

# Called after a new reading has been converted to a 0-100 position
# and stored in the provider, so the caller can publish it (e.g. to
# the companion position sensor entity).
ReadingCallback = Callable[[MotorEntitySpec, int], Awaitable[None]]


class SensorFeed:
    def __init__(
        self,
        mqtt_settings: MQTTSettings,
        orchestrator: BridgeOrchestrator,
        *,
        json_key: str = "angle",
        on_reading: ReadingCallback | None = None,
    ) -> None:
        self._settings = mqtt_settings
        self._orchestrator = orchestrator
        self._json_key = json_key
        self._on_reading = on_reading

        self._topic_to_spec: dict[str, MotorEntitySpec] = {
            topic: spec
            for spec in orchestrator.motor_specs()
            if (topic := spec.sensor_topic) is not None
        }

        # Latest raw degree reading per motor unique_id — kept for
        # every sensor-backed motor (not just ones with a child
        # depending on them), since any of them could be referenced as
        # a relative_to_motor parent.
        self._latest_raw_degrees: dict[str, float] = {}

        self._client: aiomqtt.Client | None = None
        self._listen_task: asyncio.Task[None] | None = None

    @property
    def has_subscriptions(self) -> bool:
        return bool(self._topic_to_spec)

    async def start(self) -> None:
        if not self.has_subscriptions:
            logger.info("No sensor-backed motors configured; SensorFeed idle.")
            return

        self._client = aiomqtt.Client(
            hostname=self._settings.host,
            port=self._settings.port,
            username=self._settings.username,
            password=self._settings.password or None,
            keepalive=self._settings.keepalive,
        )
        await self._client.__aenter__()
        for topic in self._topic_to_spec:
            await self._client.subscribe(topic)
            logger.debug("SensorFeed subscribed to: %s", topic)

        self._listen_task = asyncio.create_task(self._listen())

    async def stop(self) -> None:
        if self._listen_task is not None:
            self._listen_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._listen_task
            self._listen_task = None

        if self._client is not None:
            await self._client.__aexit__(None, None, None)
            self._client = None

    async def _listen(self) -> None:
        assert self._client is not None
        async for message in self._client.messages:
            topic = str(message.topic)
            spec = self._topic_to_spec.get(topic)
            if spec is None:
                continue

            raw_payload = message.payload
            if isinstance(raw_payload, bytes | bytearray):
                payload = raw_payload.decode()
            else:
                payload = str(raw_payload)
            await self._handle_payload(spec, payload)

    async def _handle_payload(self, spec: MotorEntitySpec, payload: str) -> None:
        try:
            degrees = parse_angle_payload(payload, self._json_key)
        except ValueError as exc:
            logger.warning("Could not parse angle payload for %s: %s", spec.unique_id, exc)
            return

        # Stored unconditionally — this motor might be someone else's
        # relative_to_motor parent, regardless of whether it has one
        # of its own.
        self._latest_raw_degrees[spec.unique_id] = degrees
        self._orchestrator.update_sensor_angle(spec.unique_id, degrees)

        corrected_degrees = degrees
        if spec.relative_to_unique_id is not None:
            parent_degrees = self._latest_raw_degrees.get(spec.relative_to_unique_id)
            if parent_degrees is None:
                logger.warning(
                    "Skipping reading for %s: no angle yet from its "
                    "relative_to_motor parent (%s)",
                    spec.unique_id, spec.relative_to_unique_id,
                )
                return
            corrected_degrees = degrees - parent_degrees

        assert spec.angle_closed_degrees is not None
        assert spec.angle_open_degrees is not None
        position = degrees_to_position(
            corrected_degrees, spec.angle_closed_degrees, spec.angle_open_degrees
        )

        provider = self._orchestrator.sensor_provider_for(spec.unique_id)
        if provider is None:
            logger.warning("No sensor-backed provider for %s", spec.unique_id)
            return
        provider.update(position)

        if self._on_reading is not None:
            await self._on_reading(spec, position)
