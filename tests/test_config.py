from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from auping_connect_bridge.config import BridgeConfig, ConfigError, Topology

EXAMPLE_CONFIG = Path(__file__).parent.parent / "config" / "config.example.yaml"


def base_dict(**overrides: object) -> dict[str, Any]:
    d: dict[str, Any] = {
        "connect_module": {
            "ip": "192.168.1.50",
            "x_key": "abcdefgh",
            "topology": "independent",
        },
        "beds": [
            {
                "id": "bed_a",
                "cbu": 1,
                "motors": [
                    {"id": "motor_1", "travel_time_up_ms": 8000, "travel_time_down_ms": 8000},
                    {"id": "motor_2", "travel_time_up_ms": 10000, "travel_time_down_ms": 10000},
                    {"id": "motor_3", "travel_time_up_ms": 9000, "travel_time_down_ms": 9000},
                ],
            },
            {
                "id": "bed_b",
                "cbu": 2,
                "motors": [
                    {"id": "motor_1", "travel_time_up_ms": 8000, "travel_time_down_ms": 8000},
                ],
            },
        ],
        "mqtt": {"host": "192.168.1.10"},
    }
    d.update(overrides)
    return d


def test_loads_the_example_config_file() -> None:
    config = BridgeConfig.from_yaml(EXAMPLE_CONFIG)
    assert config.topology == Topology.INDEPENDENT
    assert {bed.id for bed in config.beds} == {"bed_a", "bed_b"}


def test_default_roles_applied_for_three_motor_bed() -> None:
    config = BridgeConfig.from_dict(base_dict())
    bed_a = next(b for b in config.beds if b.id == "bed_a")
    roles = {m.motor_slot: m.role for m in bed_a.motors}
    assert roles == {"motor_1": "head", "motor_2": "back", "motor_3": "legs"}


def test_default_role_applied_for_single_motor_bed() -> None:
    config = BridgeConfig.from_dict(base_dict())
    bed_b = next(b for b in config.beds if b.id == "bed_b")
    assert bed_b.motors[0].role == "back"


def test_explicit_role_overrides_default() -> None:
    raw = base_dict()
    raw["beds"][0]["motors"][0]["role"] = "custom_role"
    config = BridgeConfig.from_dict(raw)
    bed_a = next(b for b in config.beds if b.id == "bed_a")
    assert bed_a.motors[0].role == "custom_role"


def test_duplicate_role_within_a_bed_is_rejected() -> None:
    raw = base_dict()
    raw["beds"][0]["motors"][1]["role"] = "head"  # motor_1 already "head"
    with pytest.raises(ConfigError, match="role 'head'"):
        BridgeConfig.from_dict(raw)


def test_independent_topology_requires_distinct_cbu() -> None:
    raw = base_dict()
    raw["beds"][1]["cbu"] = 1  # collides with bed_a
    with pytest.raises(ConfigError, match="distinct cbu"):
        BridgeConfig.from_dict(raw)


def test_independent_topology_requires_cbu_present() -> None:
    raw = base_dict()
    del raw["beds"][0]["cbu"]
    with pytest.raises(ConfigError, match="missing 'cbu'"):
        BridgeConfig.from_dict(raw)


def test_pushed_together_topology_ignores_cbu_and_resolves_to_zero() -> None:
    raw = base_dict()
    raw["connect_module"]["topology"] = "pushed_together"
    for bed in raw["beds"]:
        bed.pop("cbu", None)
    config = BridgeConfig.from_dict(raw)
    assert all(bed.cbu == 0 for bed in config.beds)


def test_sensor_position_source_requires_topic() -> None:
    raw = base_dict()
    raw["beds"][0]["motors"][0]["position_source"] = "sensor"
    with pytest.raises(ConfigError, match="sensor_topic"):
        BridgeConfig.from_dict(raw)


def test_sensor_position_source_requires_angle_bounds() -> None:
    raw = base_dict()
    raw["beds"][0]["motors"][0]["position_source"] = "sensor"
    raw["beds"][0]["motors"][0]["sensor_topic"] = "sensors/bed_a/angle"
    with pytest.raises(ConfigError, match="angle_closed_degrees"):
        BridgeConfig.from_dict(raw)


def test_sensor_position_source_rejects_equal_angle_bounds() -> None:
    raw = base_dict()
    motor = raw["beds"][0]["motors"][0]
    motor["position_source"] = "sensor"
    motor["sensor_topic"] = "sensors/bed_a/angle"
    motor["angle_closed_degrees"] = 10
    motor["angle_open_degrees"] = 10
    with pytest.raises(ConfigError, match="must differ"):
        BridgeConfig.from_dict(raw)


def test_sensor_position_source_with_full_config_succeeds() -> None:
    raw = base_dict()
    motor = raw["beds"][0]["motors"][0]
    motor["position_source"] = "sensor"
    motor["sensor_topic"] = "sensors/bed_a/angle"
    motor["angle_closed_degrees"] = 0
    motor["angle_open_degrees"] = 60
    config = BridgeConfig.from_dict(raw)
    bed_a = next(b for b in config.beds if b.id == "bed_a")
    assert bed_a.motors[0].sensor_topic == "sensors/bed_a/angle"
    assert bed_a.motors[0].angle_open_degrees == 60


def _make_sensor(motor: dict[str, Any], topic: str) -> None:
    motor["position_source"] = "sensor"
    motor["sensor_topic"] = topic
    motor["angle_closed_degrees"] = 0
    motor["angle_open_degrees"] = 60


def test_relative_to_motor_rejects_sensor_position_source() -> None:
    raw = base_dict()
    motor = raw["beds"][0]["motors"][0]
    _make_sensor(motor, "sensors/bed_a/head")
    motor["relative_to_motor"] = "motor_2"
    _make_sensor(raw["beds"][0]["motors"][1], "sensors/bed_a/back")

    with pytest.raises(ConfigError, match="relative_to_motor is set"):
        BridgeConfig.from_dict(raw)


def test_relative_to_motor_rejects_self_reference() -> None:
    raw = base_dict()
    motor = raw["beds"][0]["motors"][0]
    motor["relative_to_motor"] = "motor_1"
    _make_sensor(raw["beds"][0]["motors"][1], "sensors/bed_a/back")

    with pytest.raises(ConfigError, match="cannot reference itself"):
        BridgeConfig.from_dict(raw)


def test_relative_to_motor_requires_existing_motor() -> None:
    raw = base_dict()
    motor = raw["beds"][0]["motors"][0]
    motor["relative_to_motor"] = "motor_99"
    _make_sensor(raw["beds"][0]["motors"][1], "sensors/bed_a/back")

    with pytest.raises(ConfigError, match="does not exist on this bed"):
        BridgeConfig.from_dict(raw)


def test_relative_to_motor_requires_parent_to_be_sensor_backed() -> None:
    raw = base_dict()
    raw["beds"][0]["motors"][0]["relative_to_motor"] = "motor_2"
    # motor_2 blijft time_estimate.

    with pytest.raises(ConfigError, match="must also be sensor-backed"):
        BridgeConfig.from_dict(raw)


def test_relative_to_motor_succeeds_when_valid() -> None:
    raw = base_dict()
    head, back = raw["beds"][0]["motors"][0], raw["beds"][0]["motors"][1]

    # Hoofdsteun: tijdgestuurd, relatief aan de rugleuning.
    head["relative_to_motor"] = "motor_2"
    head["angle_closed_degrees"] = 0
    head["angle_open_degrees"] = 45

    # Rugleuning: sensor-gestuurd.
    _make_sensor(back, "sensors/bed_a/back")

    config = BridgeConfig.from_dict(raw)
    bed_a = next(b for b in config.beds if b.id == "bed_a")

    assert bed_a.motors[0].position_source == "time_estimate"
    assert bed_a.motors[0].relative_to_motor == "motor_2"
    assert bed_a.motors[0].sensor_topic is None
    assert bed_a.motors[1].position_source == "sensor"
    assert bed_a.motors[1].relative_to_motor is None


def test_no_beds_is_rejected() -> None:
    raw = base_dict()
    raw["beds"] = []
    with pytest.raises(ConfigError, match="At least one bed"):
        BridgeConfig.from_dict(raw)



def test_motor_without_default_role_is_rejected() -> None:
    raw = base_dict()
    raw["beds"][0]["motors"] = [
        {
            "id": "motor_4",
            "travel_time_up_ms": 8000,
            "travel_time_down_ms": 8000,
        }
    ]

    with pytest.raises(ConfigError, match="no role and no default"):
        BridgeConfig.from_dict(raw)


def test_independent_topology_rejects_invalid_cbu() -> None:
    raw = base_dict()
    raw["beds"][0]["cbu"] = 3

    with pytest.raises(ConfigError, match="Invalid cbu"):
        BridgeConfig.from_dict(raw)


def test_duplicate_motor_slot_is_rejected() -> None:
    raw = base_dict()
    raw["beds"][0]["motors"][1]["id"] = "motor_1"
    raw["beds"][0]["motors"][1]["role"] = "back"

    with pytest.raises(ConfigError, match="configured more than once"):
        BridgeConfig.from_dict(raw)


def test_relative_to_motor_rejects_cycle() -> None:
    raw = base_dict()
    head = raw["beds"][0]["motors"][0]
    back = raw["beds"][0]["motors"][1]

    head["relative_to_motor"] = "motor_2"

    _make_sensor(back, "sensors/bed_a/back")
    back["relative_to_motor"] = "motor_1"

    with pytest.raises(ConfigError, match="reference each other"):
        BridgeConfig.from_dict(raw)
