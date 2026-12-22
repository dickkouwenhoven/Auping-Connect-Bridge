"""The actual ha_mqtt_sdk integration: an AsyncIntegrationPlugin that
registers cover/number/sensor entities and routes HA commands to the
orchestrator.

Known limitation (ha_mqtt_sdk 1.0.0): HADomain.COVER's allowed field
schema (see ha_mqtt_sdk/config/device_fields.py) doesn't include HA's
real `position_topic` / `set_position_topic` fields — only a
`position_command_topic` name that HA's MQTT Cover integration
doesn't actually recognize, and no field for reporting a numeric
position back at all. So a cover entity here can only ever report one
of HA's five fixed state strings (open/closed/opening/closing/
stopped) — never a 0-100 slider position, regardless of whether the
motor is time-estimated or sensor-backed.

Workaround used here: every cover reports coarse state via
state_mapping.cover_state_for(). For sensor-backed motors, two
*separate* entities are additionally registered per motor:
- a HADomain.SENSOR reporting the exact 0-100 number (dashboards,
  history, graphs)
- a HADomain.NUMBER the person can set a target percentage on, which
  drives the orchestrator's closed-loop set_position() — real slider
  control, since HADomain.NUMBER's schema (unlike COVER's) does
  support a plain settable/reportable value.
Neither is offered for time-estimated motors — there's no trustworthy
position to seek from or report.

Time-estimated motors never report the terminal OPEN/CLOSED cover
states — only STOPPED — since HA disables a cover's button once it
reports OPEN/CLOSED, and a time-based guess can never back up that
certainty (it has no way to know about movement from the physical
remote, for one). Only sensor-backed motors, which measure the real
physical position, report real OPEN/CLOSED. See
state_mapping.cover_state_for's docstring for the full reasoning.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging

from ha_mqtt_sdk import HADomain
from ha_mqtt_sdk.core.async_plugin_interface import AsyncIntegrationPlugin
from ha_mqtt_sdk.core.async_sdk import AsyncHASDK
from ha_mqtt_sdk.models.device_info import DeviceInfo
from ha_mqtt_sdk.models.entity import Entity

from auping_connect_bridge.auping import AupingConnectClient, ConnectModuleInfo, MotorAction
from auping_connect_bridge.config import BridgeConfig
from auping_connect_bridge.mapping import MotorEntitySpec, build_motor_entity_specs
from auping_connect_bridge.orchestrator import BridgeOrchestrator
from auping_connect_bridge.state_mapping import cover_state_for

logger = logging.getLogger(__name__)

_BRIDGE_NAMESPACE = "auping_connect_bridge"

# Suffix distinguishing a motor's "target position" NUMBER entity's
# unique_id from its cover's own unique_id.
_TARGET_SUFFIX = "_target"
_POSITION_PUBLISH_INTERVAL_SECONDS = 0.25


class AupingPlugin(AsyncIntegrationPlugin):
    def __init__(self, config: BridgeConfig, client: AupingConnectClient) -> None:
        self._config = config
        self._orchestrator = BridgeOrchestrator(
            config,
            client,
            on_motion_changed=self._on_motion_changed,
            on_status=self._on_status,
            on_unavailable=self._on_unavailable,
        )
        self._sdk: AsyncHASDK | None = None
        self._cover_entities: dict[str, Entity] = {}
        self._position_sensor_entities: dict[str, Entity] = {}
        self._target_number_entities: dict[str, Entity] = {}
        self._firmware_entity: Entity | None = None
        self._poll_task: asyncio.Task[None] | None = None
        self._position_task: asyncio.Task[None] | None = None
        self._last_position_values: dict[str, int] = {}

    @property
    def orchestrator(self) -> BridgeOrchestrator:
        """Exposed so main.py can wire a SensorFeed against the same
        orchestrator instance this plugin drives.
        """
        return self._orchestrator

    # ------------------------------------------------------------
    # AsyncIntegrationPlugin lifecycle
    # ------------------------------------------------------------

    async def setup(self, sdk: AsyncHASDK) -> None:
        self._sdk = sdk

        for spec in build_motor_entity_specs(self._config):
            device_info = _device_info_for(spec)

            cover_entity = sdk.create_entity(
                domain=HADomain.COVER,
                name=spec.entity_name,
                unique_id=spec.unique_id,
                device_info=device_info,
            )
            await sdk.register(cover_entity, command_callback=self.handle_command)
            self._cover_entities[spec.unique_id] = cover_entity

            position_entity = sdk.create_entity(
                domain=HADomain.SENSOR,
                name=f"{spec.entity_name} Position",
                unique_id=f"{spec.unique_id}_position",
                device_info=device_info,
                extra={"unit_of_measurement": "%"},
            )
            await sdk.register(position_entity)
            self._position_sensor_entities[spec.unique_id] = position_entity

            if not spec.is_time_estimated:
                target_entity = sdk.create_entity(
                    domain=HADomain.NUMBER,
                    name=f"{spec.entity_name} Target %",
                    unique_id=f"{spec.unique_id}{_TARGET_SUFFIX}",
                    device_info=device_info,
                    extra={"min": 0, "max": 100, "step": 1, "mode": "slider"},
                )
                await sdk.register(target_entity, command_callback=self.handle_command)
                self._target_number_entities[spec.unique_id] = target_entity

        self._firmware_entity = sdk.create_entity(
            domain=HADomain.SENSOR,
            name="Firmware Version",
            unique_id="auping_connect_module_firmware",
            device_info=_connect_module_device_info(),
            extra={"entity_category": "diagnostic", "icon": "mdi:chip"},
        )
        await sdk.register(self._firmware_entity)

    async def start(self) -> None:
        self._poll_task = asyncio.create_task(self._orchestrator.poll_status_forever())
        self._position_task = asyncio.create_task(self._publish_positions_forever())

    async def stop(self) -> None:
        if self._poll_task is not None:
            self._poll_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._poll_task
            self._poll_task = None

        if self._position_task is not None:
            self._position_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._position_task
            self._position_task = None

    async def handle_command(self, topic: str, payload: str) -> None:
        parsed = _parse_command_topic(topic)
        if parsed is None:
            logger.warning("Unrecognized command topic: %s", topic)
            return
        domain, unique_id = parsed
        logger.info(
            "HA command received: domain=%s unique_id=%s payload=%r",
            domain,
            unique_id,
            payload,
        )

        if domain == HADomain.COVER.value:
            await self._handle_cover_command(unique_id, payload)
        elif domain == HADomain.NUMBER.value:
            await self._handle_number_command(unique_id, payload)
        else:
            logger.warning("Unrecognized command domain '%s' for topic: %s", domain, topic)

    async def _handle_cover_command(self, unique_id: str, payload: str) -> None:
        command = payload.strip().upper()
        if command == "OPEN":
            await self._orchestrator.open(unique_id)
        elif command == "CLOSE":
            await self._orchestrator.close(unique_id)
        elif command == "STOP":
            await self._orchestrator.stop(unique_id)
        else:
            logger.warning("Unknown cover command for %s: %s", unique_id, payload)

    async def _handle_number_command(self, unique_id: str, payload: str) -> None:
        motor_unique_id = unique_id.removesuffix(_TARGET_SUFFIX)
        try:
            target_percent = round(float(payload.strip()))
        except ValueError:
            logger.warning("Invalid target percentage for %s: %s", unique_id, payload)
            return
        await self._orchestrator.set_position(motor_unique_id, target_percent)

    # ------------------------------------------------------------
    # For SensorFeed: publish a reading to the companion sensor and
    # keep the target-number entity's displayed value in sync too.
    # ------------------------------------------------------------

    async def publish_sensor_reading(
        self,
        spec: MotorEntitySpec,
        position: int,
    ) -> None:
        """Publish a measured position and synchronize its target entity."""
        await self._publish_position(spec, position)

        assert self._sdk is not None
        target_entity = self._target_number_entities.get(spec.unique_id)

        if target_entity is not None:
            await self._sdk.update_state(target_entity, position)

    async def _publish_position(
        self,
        spec: MotorEntitySpec,
        position: int,
    ) -> None:
        """Publish a position only when its value has changed."""
        if self._last_position_values.get(spec.unique_id) == position:
            return

        entity = self._position_sensor_entities.get(spec.unique_id)
        if entity is None:
            return

        assert self._sdk is not None
        await self._sdk.update_state(entity, position)
        self._last_position_values[spec.unique_id] = position

    # ------------------------------------------------------------
    # Orchestrator callbacks
    # ------------------------------------------------------------

    async def _on_motion_changed(
        self,
        spec: MotorEntitySpec,
        action: MotorAction,
        position: int | None,
        position_confirmed: bool,
    ) -> None:
        assert self._sdk is not None
        state = cover_state_for(action, position, position_is_confirmed=position_confirmed)
        logger.info(
            "motion_changed: %s action=%s position=%s confirmed=%s -> state=%s",
            spec.unique_id,
            action,
            position,
            position_confirmed,
            state,
        )
        entity = self._cover_entities[spec.unique_id]
        await self._sdk.update_state(entity, state)

    async def _on_status(self, info: ConnectModuleInfo) -> None:
        assert self._sdk is not None
        if self._firmware_entity is not None and info.firmware is not None:
            await self._sdk.update_state(self._firmware_entity, info.firmware)
        await self._set_all_availability(True)

    async def _on_unavailable(self) -> None:
        await self._set_all_availability(False)

    async def _set_all_availability(self, online: bool) -> None:
        assert self._sdk is not None
        entities = [
            *self._cover_entities.values(),
            *self._position_sensor_entities.values(),
            *self._target_number_entities.values(),
        ]
        if self._firmware_entity is not None:
            entities.append(self._firmware_entity)
        for entity in entities:
            await self._sdk.update_availability(entity, online)

    async def _publish_positions_forever(self) -> None:
        """Publish estimated and measured motor positions to Home Assistant."""
        while True:
            for spec, position in self._orchestrator.position_readings():
                if position is None:
                    continue

                if self._last_position_values.get(spec.unique_id) == position:
                    continue

                entity = self._position_sensor_entities.get(spec.unique_id)
                if entity is None:
                    continue

                assert self._sdk is not None
                await self._publish_position(spec, position)
                self._last_position_values[spec.unique_id] = position

            await asyncio.sleep(_POSITION_PUBLISH_INTERVAL_SECONDS)


def _device_info_for(spec: MotorEntitySpec) -> DeviceInfo:
    return {
        "identifiers": [(_BRIDGE_NAMESPACE, spec.device_id)],
        "manufacturer": "Auping",
        "name": spec.device_name,
    }


def _connect_module_device_info() -> DeviceInfo:
    return {
        "identifiers": [(_BRIDGE_NAMESPACE, "connect_module")],
        "manufacturer": "Auping",
        "name": "Auping Connect Module",
    }


def _parse_command_topic(topic: str) -> tuple[str, str] | None:
    """Parses `{prefix}/{domain}/{unique_id}/set` — matches
    ha_mqtt_sdk.builders.topic_manager.build_command_topic() exactly.
    Returns (domain, unique_id), or None if the topic doesn't match
    that shape.
    """
    parts = topic.split("/")
    if len(parts) != 4 or parts[3] != "set":
        return None
    return parts[1], parts[2]
