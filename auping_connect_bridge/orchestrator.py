"""Ties together the Auping client, position providers, and the bridge
config into the actual runtime behavior — independent of MQTT/HA
wiring, which is injected as plain async callbacks. This keeps the
control logic testable without a real broker or ha_mqtt_sdk instance.

Motion tracking: the physical motor auto-stops itself after the
commanded TimeInMs (see auping_connect_bridge.auping.client). To keep
HA's cover state accurate without polling, this orchestrator schedules
its own "auto-settle" after the same duration — publishing a
transient UP/DOWN (moving) state immediately, then a STOP (settled)
state once travel completes, unless an explicit stop() arrives first
and preempts it.

Closed-loop seeking (sensor-backed motors only): set_position() drives
toward a target percentage and polls the sensor-backed provider until
the measured position crosses the target, then stops — real feedback
control, not a duration guess. Deliberately not offered for
time-estimated motors, which have no ground truth to seek against.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from auping_connect_bridge.angle import degrees_to_position
from auping_connect_bridge.auping import (
    AupingConnectClient,
    AupingConnectError,
    ConnectModuleInfo,
    MotorAction,
    MotorCommand,
)
from auping_connect_bridge.auping.enums import Side
from auping_connect_bridge.config import BridgeConfig
from auping_connect_bridge.mapping import MotorEntitySpec, build_motor_entity_specs
from auping_connect_bridge.position import (
    PositionProvider,
    SensorPositionProvider,
    TimeEstimatePositionProvider,
)

logger = logging.getLogger(__name__)

# Called on every motion change: UP/DOWN when a drive command is sent
# (moving), STOP once settled (auto-settled after travel time, or an
# explicit stop). `position` is the provider's best current estimate.
# `position_confirmed` is True when that position can be trusted as a
# real endpoint — either because it's sensor-measured, or because a
# time-estimated motor just ran its full configured travel duration
# uninterrupted (see _auto_settle). It's False for a time-estimated
# motor stopped early, where the position is only ever a guess.
MotionCallback = Callable[[MotorEntitySpec, MotorAction, int | None, bool], Awaitable[None]]

# Called on each successful availability poll, with the parsed device
# info — used to publish availability + the firmware diagnostic sensor.
StatusCallback = Callable[[ConnectModuleInfo], Awaitable[None]]

# Called when a poll fails, so the caller can mark the device offline.
UnavailableCallback = Callable[[], Awaitable[None]]

# How often to check the sensor-backed provider's latest reading while
# seeking toward a target percentage. Bed motors move over seconds,
# not milliseconds, so this doesn't need to be fast — just frequent
# enough to stop close to the target rather than overshooting badly.
_SEEK_POLL_INTERVAL_SECONDS = 0.25

# The device command's TimeInMs (and our own seek timeout) is padded
# beyond the estimated travel time, since we're the ones deciding when
# to stop (via live sensor readings) — better to send a generously
# long window and stop early than risk the device auto-stopping itself
# before we detect arrival.
_SEEK_SAFETY_MARGIN = 1.5
_SEEK_MIN_MARGIN_MS = 1000
_SENSOR_COMMAND_MAX_DURATION_MS = 50_000


@dataclass
class _MotorRuntime:
    spec: MotorEntitySpec
    provider: PositionProvider
    settle_task: asyncio.Task[None] | None = field(default=None)
    seek_task: asyncio.Task[None] | None = field(default=None)


class BridgeOrchestrator:
    def __init__(
        self,
        config: BridgeConfig,
        client: AupingConnectClient,
        *,
        on_motion_changed: MotionCallback | None = None,
        on_status: StatusCallback | None = None,
        on_unavailable: UnavailableCallback | None = None,
    ) -> None:
        self._config = config
        self._client = client
        self._on_motion_changed = on_motion_changed
        self._on_status = on_status
        self._on_unavailable = on_unavailable

        specs = build_motor_entity_specs(config)
        self._motors: dict[str, _MotorRuntime] = {
            spec.unique_id: _MotorRuntime(spec=spec, provider=_make_provider(spec))
            for spec in specs
        }
        self._sensor_angles: dict[str, float] = {}

    def sensor_provider_for(self, unique_id: str) -> SensorPositionProvider | None:
        """Look up a motor's provider if it's sensor-backed, for feeding
        in externally-measured values (e.g. from the WT901EWiFi topic).
        """
        provider = self._motors[unique_id].provider
        return provider if isinstance(provider, SensorPositionProvider) else None

    def motor_specs(self) -> list[MotorEntitySpec]:
        """All motor specs this orchestrator manages, e.g. for wiring up
        external sensor subscriptions keyed by sensor_topic.
        """
        return [runtime.spec for runtime in self._motors.values()]

    def position_readings(self) -> list[tuple[MotorEntitySpec, int | None]]:
        """Return measured, estimated, or combined motor positions."""
        readings: list[tuple[MotorEntitySpec, int | None]] = []

        for runtime in self._motors.values():
            spec = runtime.spec

            if spec.relative_to_unique_id is None:
                readings.append((spec, runtime.provider.current_position()))
                continue

            parent_degrees = self._sensor_angles.get(spec.relative_to_unique_id)
            if parent_degrees is None:
                readings.append((spec, None))
                continue

            parent = self._motors[spec.relative_to_unique_id].spec

            assert parent.angle_closed_degrees is not None
            assert parent.angle_open_degrees is not None
            assert spec.angle_closed_degrees is not None
            assert spec.angle_open_degrees is not None

            head_degrees = self.estimated_angle_degrees(spec.unique_id)
            if head_degrees is None:
                head_degrees = spec.angle_closed_degrees

            total_degrees = parent_degrees + head_degrees

            closed_degrees = (
                parent.angle_closed_degrees + spec.angle_closed_degrees
            )
            open_degrees = parent.angle_open_degrees + spec.angle_open_degrees

            position = degrees_to_position(
                total_degrees,
                closed_degrees,
                open_degrees,
            )
            readings.append((spec, position))

        return readings

    def estimated_angle_degrees(self, unique_id: str) -> float | None:
        """Return the estimated angle of a time-estimated motor."""
        runtime = self._motors.get(unique_id)

        if runtime is None or not isinstance(
            runtime.provider, TimeEstimatePositionProvider
        ):
            return None

        position = runtime.provider.current_position()
        if position is None:
            return None

        spec = runtime.spec
        if spec.angle_closed_degrees is None or spec.angle_open_degrees is None:
            return None

        return spec.angle_closed_degrees + (
            position / 100.0
        ) * (spec.angle_open_degrees - spec.angle_closed_degrees)

    def update_sensor_angle(self, unique_id: str, degrees: float) -> None:
        """Store the latest raw angle reported by a sensor."""
        self._sensor_angles[unique_id] = degrees

    async def open(self, unique_id: str) -> None:
        await self._drive(unique_id, MotorAction.UP)

    async def close(self, unique_id: str) -> None:
        await self._drive(unique_id, MotorAction.DOWN)

    async def stop(self, unique_id: str) -> None:
        runtime = self._motors[unique_id]
        self._cancel_pending_settle(runtime)
        self._cancel_pending_seek(runtime)
        await self._send_stop_command(runtime)

    async def set_position(self, unique_id: str, target_percent: int) -> None:
        """Closed-loop seek to a target percentage — sensor-backed
        motors only. Silently refuses (with a log warning) for
        time-estimated motors or when no sensor reading has ever been
        received, since there's no trustworthy position to seek from.
        """
        runtime = self._motors[unique_id]
        provider = runtime.provider
        if not isinstance(provider, SensorPositionProvider):
            logger.warning(
                "set_position ignored for %s: not a sensor-backed motor", unique_id
            )
            return

        current = provider.current_position()
        if current is None:
            logger.warning(
                "set_position ignored for %s: no sensor reading received yet", unique_id
            )
            return

        target = max(0, min(100, target_percent))
        if target == current:
            return

        action = MotorAction.UP if target > current else MotorAction.DOWN

        command_duration_ms = _SENSOR_COMMAND_MAX_DURATION_MS

        # distance = abs(target - current)
        # base_travel_ms = (
        #     runtime.spec.travel_time_up_ms
        #    if action == MotorAction.UP
        #    else runtime.spec.travel_time_down_ms
        # )
        # estimated_ms = base_travel_ms * (distance / 100)
        # command_duration_ms = int(estimated_ms * _SEEK_SAFETY_MARGIN) + _SEEK_MIN_MARGIN_MS

        self._cancel_pending_settle(runtime)
        self._cancel_pending_seek(runtime)

        command = MotorCommand.single_motor(
            Side(runtime.spec.cbu), runtime.spec.motor_slot, action, command_duration_ms
        )
        await self._client.send_motor_command(command)
        # confirmed is irrelevant for an UP/DOWN publish (see _drive) —
        # always sensor-backed here anyway, since set_position is
        # gated to that.
        await self._publish_motion(runtime, action, confirmed=True)

        runtime.seek_task = asyncio.create_task(
            self._seek_to_target(runtime, provider, action, target, command_duration_ms)
        )

    async def _seek_to_target(
        self,
        runtime: _MotorRuntime,
        provider: SensorPositionProvider,
        action: MotorAction,
        target: int,
        timeout_ms: int,
    ) -> None:
        deadline = time.monotonic() + timeout_ms / 1000
        while time.monotonic() < deadline:
            await asyncio.sleep(_SEEK_POLL_INTERVAL_SECONDS)
            current = provider.current_position()
            if current is None:
                continue
            reached = current >= target if action == MotorAction.UP else current <= target
            if reached:
                await self._send_stop_command(runtime)
                return

        # Timed out without confirming arrival — the device likely
        # auto-stopped itself already (end-stop or its own TimeInMs).
        # Publish current state so HA reflects reality instead of
        # staying "opening"/"closing" indefinitely. Always sensor-backed
        # here (set_position is gated to that), so the reading is
        # trustworthy regardless of how it ended.
        logger.warning(
            "set_position timed out before confirming arrival at %s%% for %s",
            target, runtime.spec.unique_id,
        )
        # await self._publish_motion(runtime, MotorAction.STOP, confirmed=True)
        await self._send_stop_command(runtime)

    async def _send_stop_command(self, runtime: _MotorRuntime) -> None:
        """The actual STOP command + position finalization + publish.
        Shared by the public stop() and the seek watcher's own
        completion — callers own their own task bookkeeping, this
        doesn't touch settle_task/seek_task.

        `confirmed` is True for sensor-backed motors (a real reading is
        trustworthy regardless of how the motor stopped) and False for
        time-estimated ones interrupted here — an early manual stop
        never got the chance to reach a known endpoint, unlike
        _auto_settle's own natural completion.
        """
        command = MotorCommand.single_motor(
            Side(runtime.spec.cbu), runtime.spec.motor_slot, MotorAction.STOP, 0
        )
        await self._client.send_motor_command(command)
        confirmed = not isinstance(runtime.provider, TimeEstimatePositionProvider)
        if isinstance(runtime.provider, TimeEstimatePositionProvider):
            runtime.provider.on_stopped()
        await self._publish_motion(runtime, MotorAction.STOP, confirmed=confirmed)

    async def _drive(self, unique_id: str, action: MotorAction) -> None:
        runtime = self._motors[unique_id]
        self._cancel_pending_settle(runtime)
        self._cancel_pending_seek(runtime)

        spec = runtime.spec
        sensor_backed = isinstance(runtime.provider, SensorPositionProvider)

        if sensor_backed:
            # The sensor determines the actual position.
            # TimeInMs is only a safety limit; HA STOP ends manual movement.
            duration_ms = _SENSOR_COMMAND_MAX_DURATION_MS
        else:
            duration_ms = (
                spec.travel_time_up_ms
                if action == MotorAction.UP
                else spec.travel_time_down_ms
            )

        command = MotorCommand.single_motor(
            Side(spec.cbu),
            spec.motor_slot,
            action,
            duration_ms,
        )

        await self._client.send_motor_command(command)

        if isinstance(runtime.provider, TimeEstimatePositionProvider):
            runtime.provider.on_command_sent(action)

        confirmed = sensor_backed

        await self._publish_motion(runtime, action, confirmed=confirmed)

        if not sensor_backed:
            runtime.settle_task = asyncio.create_task(
                self._auto_settle(runtime, duration_ms, action)
            )

    async def _auto_settle(
        self, runtime: _MotorRuntime, duration_ms: int, action: MotorAction
    ) -> None:
        """Mirrors the device's own auto-stop after `duration_ms`,
        so HA's cover state settles to open/closed/stopped without
        needing to poll for it.

        For a time-estimated motor, reaching this point means the full
        configured travel duration elapsed uninterrupted — the one
        case where we can be confident it hit the real physical
        end-stop, not just guess from elapsed time. That's forced here
        via set_known_position() (100 for a completed UP, 0 for a
        completed DOWN) rather than trusting the general elapsed-time
        math, and published as confirmed — this motor's estimate is
        NOT trusted this way if stop() interrupts it early instead.
        """
        await asyncio.sleep(duration_ms / 1000)
        if isinstance(runtime.provider, TimeEstimatePositionProvider):
            runtime.provider.on_stopped()
            runtime.provider.set_known_position(100 if action == MotorAction.UP else 0)
        await self._publish_motion(runtime, MotorAction.STOP, confirmed=True)

    def _cancel_pending_settle(self, runtime: _MotorRuntime) -> None:
        if runtime.settle_task is not None and not runtime.settle_task.done():
            runtime.settle_task.cancel()
        runtime.settle_task = None

    def _cancel_pending_seek(self, runtime: _MotorRuntime) -> None:
        if runtime.seek_task is not None and not runtime.seek_task.done():
            runtime.seek_task.cancel()
        runtime.seek_task = None

    async def _publish_motion(
        self, runtime: _MotorRuntime, action: MotorAction, *, confirmed: bool
    ) -> None:
        if self._on_motion_changed is None:
            return
        await self._on_motion_changed(
            runtime.spec, action, runtime.provider.current_position(), confirmed
        )

    async def poll_status_forever(self) -> None:
        """Runs until canceled. Polls /api/config on an interval,
        reporting availability + firmware version via callbacks.
        """
        interval = self._config.poll_interval_seconds
        while True:
            try:
                info = await self._client.get_config()
            except AupingConnectError as exc:
                logger.warning("Auping Connect module unreachable: %s", exc)
                if self._on_unavailable is not None:
                    await self._on_unavailable()
            else:
                if self._on_status is not None:
                    await self._on_status(info)
            await asyncio.sleep(interval)


def _make_provider(spec: MotorEntitySpec) -> PositionProvider:
    if spec.sensor_topic:
        return SensorPositionProvider()
    return TimeEstimatePositionProvider(
        travel_time_up_ms=spec.travel_time_up_ms,
        travel_time_down_ms=spec.travel_time_down_ms,
    )
