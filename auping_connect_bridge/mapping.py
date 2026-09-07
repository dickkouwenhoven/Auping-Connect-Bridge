"""Builds the set of HA entities implied by a BridgeConfig.

This module intentionally stops short of importing ``ha_mqtt_sdk``
directly. It produces a neutral, fully-resolved intermediate
representation (``MotorEntitySpec``) — everything needed to build the
real ha_mqtt_sdk entities. See ``plugin.py`` for the adapter that
turns these into actual ha_mqtt_sdk Entity objects and wires up
MQTT — that's the layer that depends on ha_mqtt_sdk's API; role
naming, topology, and validation logic here don't.
"""

from __future__ import annotations

from dataclasses import dataclass

from auping_connect_bridge.config import BedConfig, BridgeConfig, MotorConfig


@dataclass(frozen=True, slots=True)
class MotorEntitySpec:
    """Everything needed to create one HA cover entity for one motor."""

    unique_id: str
    device_id: str
    device_name: str
    entity_name: str  # display name, from motor.role
    motor_slot: str  # "motor_1" | "motor_2" | "motor_3"
    cbu: int
    is_time_estimated: bool  # True: time_estimate source, False: sensor source
    travel_time_up_ms: int
    travel_time_down_ms: int
    sensor_topic: str | None
    angle_closed_degrees: float | None
    angle_open_degrees: float | None
    # Resolved unique_id (not just the bare motor_slot) of the motor
    # whose raw angle should be subtracted from this one's before
    # converting to a position — e.g. the back motor, for a head motor
    # mounted on a panel that hinges off the back. None for a motor
    # that doesn't need this correction.
    relative_to_unique_id: str | None


def build_motor_entity_specs(config: BridgeConfig) -> list[MotorEntitySpec]:
    specs: list[MotorEntitySpec] = []
    for bed in config.beds:
        device_id, device_name = _device_identity(config, bed)
        for motor in bed.motors:
            specs.append(_spec_for(device_id, device_name, bed, motor))
    return specs


def _device_identity(config: BridgeConfig, bed: BedConfig) -> tuple[str, str]:
    """One HA device per bed in INDEPENDENT topology; one shared device
    otherwise (PUSHED_TOGETHER / SINGLE), so entities group sensibly.
    """
    from auping_connect_bridge.config import Topology

    if config.topology == Topology.INDEPENDENT:
        return bed.id, f"Auping Bed ({bed.id})"
    return "auping_bed", "Auping Bed"


def _spec_for(
    device_id: str, device_name: str, bed: BedConfig, motor: MotorConfig
) -> MotorEntitySpec:
    return MotorEntitySpec(
        unique_id=f"{device_id}_{motor.motor_slot}",
        device_id=device_id,
        device_name=device_name,
        entity_name=motor.role.title(),
        motor_slot=motor.motor_slot,
        cbu=bed.cbu,
        is_time_estimated=(motor.position_source == "time_estimate"),
        travel_time_up_ms=motor.travel_time_up_ms,
        travel_time_down_ms=motor.travel_time_down_ms,
        sensor_topic=motor.sensor_topic,
        angle_closed_degrees=motor.angle_closed_degrees,
        angle_open_degrees=motor.angle_open_degrees,
        relative_to_unique_id=(
            f"{device_id}_{motor.relative_to_motor}"
            if motor.relative_to_motor is not None
            else None
        ),
    )
