"""Configuration model for the Auping Connect Bridge.

Loaded from a YAML file (see ``config/config.example.yaml``). Kept
deliberately independent of both ``auping_connect_bridge.auping`` and ``ha_mqtt_sdk`` —
this module only knows about shapes and validation rules, not
protocol or MQTT details.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

import yaml

PositionSource = Literal["time_estimate", "sensor"]

# Manufacturer convention for role-per-slot, keyed by how many motors
# are physically present. Auping ships each bed with a matching remote,
# so a wiring mismatch would be caught (and fixed) at install time —
# these defaults can be trusted rather than requiring every user to
# individually map their motors.
DEFAULT_ROLES_BY_MOTOR_COUNT: dict[int, dict[str, str]] = {
    1: {"motor_1": "back"},
    2: {"motor_1": "back", "motor_2": "legs"},
    3: {"motor_1": "head", "motor_2": "back", "motor_3": "legs"},
}


class ConfigError(Exception):
    """Raised for structurally or semantically invalid configuration."""


class Topology(StrEnum):
    """How bed sides map to entities and to the CBU protocol value.

    INDEPENDENT: two frames, each gets its own set of entities, each
        addressed with its own CBU (1=left, 2=right).
    PUSHED_TOGETHER: two frames treated as one, single set of entities,
        addressed with CBU=0 (hardware-level sync).
    SINGLE: one frame only. Behaves identically to PUSHED_TOGETHER
        (CBU=0, one entity set) since there's nothing to keep in sync.
    """

    INDEPENDENT = "independent"
    PUSHED_TOGETHER = "pushed_together"
    SINGLE = "single"


@dataclass(frozen=True, slots=True)
class MotorConfig:
    motor_slot: str  # "motor_1" | "motor_2" | "motor_3"
    role: str  # e.g. "head", "back", "legs" — display label only
    travel_time_up_ms: int
    travel_time_down_ms: int
    position_source: PositionSource = "time_estimate"
    sensor_topic: str | None = None  # required when position_source == "sensor"
    # Degree readings (from e.g. a WT901EWiFi) that correspond to this
    # motor's fully-closed and fully-open positions, for converting a
    # raw angle to HA's 0-100 position scale. Both required together
    # with sensor_topic when position_source == "sensor". Don't need
    # to be in increasing order — the sensor's own mounting orientation
    # decides which end reads higher.
    angle_closed_degrees: float | None = None
    angle_open_degrees: float | None = None
    # For a motor whose sensor is mounted on a panel that itself hinges
    # off ANOTHER motor's panel (e.g. head hinges off the back, not off
    # the fixed frame) — the other motor's slot (within the same bed)
    # whose raw angle should be subtracted from this one's before
    # converting to a position. Without this, a head-mounted sensor
    # reads its ABSOLUTE tilt (back angle + head's own fold angle
    # combined), not the head's actual fold angle relative to the back
    # panel it's attached to. Only meaningful when position_source is
    # "sensor"; the referenced motor must also be sensor-backed, since
    # its live raw angle is needed for the subtraction.
    relative_to_motor: str | None = None


@dataclass(frozen=True, slots=True)
class BedConfig:
    id: str
    cbu: int  # 0, 1, or 2 — derived from topology, see resolve_cbu()
    motors: list[MotorConfig]


@dataclass(frozen=True, slots=True)
class ConnectModuleConfig:
    host: str  # "ip" or "ip:port"
    x_key: str


@dataclass(frozen=True, slots=True)
class MqttConfig:
    host: str
    port: int = 1883
    username: str | None = None
    password: str | None = None
    discovery_prefix: str = "homeassistant"


@dataclass(frozen=True, slots=True)
class BridgeConfig:
    connect_module: ConnectModuleConfig
    topology: Topology
    beds: list[BedConfig]
    mqtt: MqttConfig
    poll_interval_seconds: int = 30

    @classmethod
    def from_yaml(cls, path: str | Path) -> BridgeConfig:
        raw = yaml.safe_load(Path(path).read_text())
        return cls.from_dict(raw)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> BridgeConfig:
        topology = Topology(raw["connect_module"]["topology"])
        connect_module = ConnectModuleConfig(
            host=raw["connect_module"]["ip"],
            x_key=raw["connect_module"]["x_key"],
        )
        beds = [_bed_from_dict(bed_raw, topology) for bed_raw in raw["beds"]]
        mqtt_raw = raw.get("mqtt", {})
        mqtt = MqttConfig(
            host=mqtt_raw["host"],
            port=mqtt_raw.get("port", 1883),
            username=mqtt_raw.get("username"),
            password=mqtt_raw.get("password"),
            discovery_prefix=mqtt_raw.get("discovery_prefix", "homeassistant"),
        )
        config = cls(
            connect_module=connect_module,
            topology=topology,
            beds=beds,
            mqtt=mqtt,
            poll_interval_seconds=raw.get("poll_interval_seconds", 30),
        )
        _validate(config)
        return config


def _bed_from_dict(raw: dict[str, Any], topology: Topology) -> BedConfig:
    motor_count = len(raw["motors"])
    defaults = DEFAULT_ROLES_BY_MOTOR_COUNT.get(motor_count, {})

    motors: list[MotorConfig] = []
    for motor_raw in raw["motors"]:
        slot = motor_raw["id"]
        role = motor_raw.get("role") or defaults.get(slot)
        if role is None:
            raise ConfigError(
                f"Bed '{raw['id']}': motor '{slot}' has no role and no "
                f"default exists for a {motor_count}-motor bed. "
                "Specify 'role' explicitly."
            )
        motors.append(
            MotorConfig(
                motor_slot=slot,
                role=role,
                travel_time_up_ms=motor_raw["travel_time_up_ms"],
                travel_time_down_ms=motor_raw["travel_time_down_ms"],
                position_source=motor_raw.get("position_source", "time_estimate"),
                sensor_topic=motor_raw.get("sensor_topic"),
                angle_closed_degrees=motor_raw.get("angle_closed_degrees"),
                angle_open_degrees=motor_raw.get("angle_open_degrees"),
                relative_to_motor=motor_raw.get("relative_to_motor"),
            )
        )

    return BedConfig(
        id=raw["id"],
        cbu=resolve_cbu(raw.get("cbu"), topology),
        motors=motors,
    )


def resolve_cbu(configured_cbu: int | None, topology: Topology) -> int:
    """Work out the actual CBU value to send for a bed, given topology.

    INDEPENDENT beds must specify their own cbu (1 or 2) in config.
    PUSHED_TOGETHER / SINGLE always resolve to 0 (hardware sync),
    regardless of what (if anything) was configured.
    """
    if topology in (Topology.PUSHED_TOGETHER, Topology.SINGLE):
        return 0
    if configured_cbu is None:
        raise ConfigError(
            "Topology is 'independent' but a bed is missing 'cbu' (must be 1 or 2)."
        )
    if configured_cbu not in (1, 2):
        raise ConfigError(
            f"Invalid cbu={configured_cbu!r} for independent topology; must be 1 or 2."
        )
    return configured_cbu


def _validate(config: BridgeConfig) -> None:
    if not config.beds:
        raise ConfigError("At least one bed must be configured.")

    if config.topology == Topology.INDEPENDENT:
        cbus = [bed.cbu for bed in config.beds]
        if len(cbus) != len(set(cbus)):
            raise ConfigError(
                "Independent topology requires each bed to have a distinct cbu."
            )

    for bed in config.beds:
        _validate_bed(bed)


def _validate_bed(bed: BedConfig) -> None:
    seen_roles: set[str] = set()
    seen_slots: set[str] = set()
    for motor in bed.motors:
        if motor.role in seen_roles:
            raise ConfigError(
                f"Bed '{bed.id}': role '{motor.role}' assigned to more than one "
                f"motor. Each role must be unique within a bed."
            )
        seen_roles.add(motor.role)

        if motor.motor_slot in seen_slots:
            raise ConfigError(
                f"Bed '{bed.id}': motor slot '{motor.motor_slot}' configured "
                "more than once."
            )
        seen_slots.add(motor.motor_slot)

        if motor.position_source == "sensor":
            if not motor.sensor_topic:
                raise ConfigError(
                    f"Bed '{bed.id}', motor '{motor.motor_slot}': "
                    "position_source is 'sensor' but no sensor_topic is set."
                )
            if motor.angle_closed_degrees is None or motor.angle_open_degrees is None:
                raise ConfigError(
                    f"Bed '{bed.id}', motor '{motor.motor_slot}': "
                    "position_source is 'sensor' but angle_closed_degrees/"
                    "angle_open_degrees are not both set."
                )
            if motor.angle_closed_degrees == motor.angle_open_degrees:
                raise ConfigError(
                    f"Bed '{bed.id}', motor '{motor.motor_slot}': "
                    "angle_closed_degrees and angle_open_degrees must differ."
                )

    motors_by_slot = {motor.motor_slot: motor for motor in bed.motors}
    for motor in bed.motors:
        if motor.relative_to_motor is None:
            continue
        if motor.position_source != "sensor":
            raise ConfigError(
                f"Bed '{bed.id}', motor '{motor.motor_slot}': relative_to_motor is "
                "set but position_source is not 'sensor'."
            )
        if motor.relative_to_motor == motor.motor_slot:
            raise ConfigError(
                f"Bed '{bed.id}', motor '{motor.motor_slot}': relative_to_motor "
                "cannot reference itself."
            )
        parent = motors_by_slot.get(motor.relative_to_motor)
        if parent is None:
            raise ConfigError(
                f"Bed '{bed.id}', motor '{motor.motor_slot}': relative_to_motor "
                f"'{motor.relative_to_motor}' does not exist on this bed."
            )
        if parent.position_source != "sensor":
            raise ConfigError(
                f"Bed '{bed.id}', motor '{motor.motor_slot}': relative_to_motor "
                f"'{motor.relative_to_motor}' must also be sensor-backed — its "
                "live angle is needed for the subtraction."
            )
        if parent.relative_to_motor == motor.motor_slot:
            raise ConfigError(
                f"Bed '{bed.id}': motors '{motor.motor_slot}' and "
                f"'{parent.motor_slot}' reference each other via "
                "relative_to_motor — that's a cycle, not a chain."
            )
