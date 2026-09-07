from __future__ import annotations

from ha_mqtt_sdk import HADomain
from ha_mqtt_sdk.builders.topic_manager import build_command_topic
from ha_mqtt_sdk.core.entity_factory import build_registration, create_entity

from auping_connect_bridge.mapping import MotorEntitySpec
from auping_connect_bridge.plugin import (
    _connect_module_device_info,
    _device_info_for,
    _parse_command_topic,
)

SPEC = MotorEntitySpec(
    unique_id="bed_a_motor_2",
    device_id="bed_a",
    device_name="Auping Bed (bed_a)",
    entity_name="Back",
    motor_slot="motor_2",
    cbu=1,
    is_time_estimated=False,
    travel_time_up_ms=10000,
    travel_time_down_ms=10000,
    sensor_topic="sensors/bed_a/angle",
    angle_closed_degrees=0.0,
    angle_open_degrees=60.0,
    relative_to_unique_id=None,
)


def test_cover_entity_passes_real_ha_mqtt_sdk_validation() -> None:
    entity = create_entity(
        domain=HADomain.COVER,
        name=SPEC.entity_name,
        unique_id=SPEC.unique_id,
        device_info=_device_info_for(SPEC),
    )
    registration = build_registration(entity, "homeassistant")
    assert registration.command_topic == "homeassistant/cover/bed_a_motor_2/set"
    assert registration.state_topic == "homeassistant/cover/bed_a_motor_2/state"


def test_position_sensor_entity_passes_real_ha_mqtt_sdk_validation() -> None:
    entity = create_entity(
        domain=HADomain.SENSOR,
        name="Back Position",
        unique_id=f"{SPEC.unique_id}_position",
        device_info=_device_info_for(SPEC),
        extra={"unit_of_measurement": "%"},
    )
    registration = build_registration(entity, "homeassistant")
    assert registration.state_topic == "homeassistant/sensor/bed_a_motor_2_position/state"


def test_target_number_entity_passes_real_ha_mqtt_sdk_validation() -> None:
    entity = create_entity(
        domain=HADomain.NUMBER,
        name="Back Target %",
        unique_id=f"{SPEC.unique_id}_target",
        device_info=_device_info_for(SPEC),
        extra={"min": 0, "max": 100, "step": 1, "mode": "slider"},
    )
    registration = build_registration(entity, "homeassistant")
    assert registration.command_topic == "homeassistant/number/bed_a_motor_2_target/set"
    assert registration.state_topic == "homeassistant/number/bed_a_motor_2_target/state"


def test_firmware_entity_passes_real_ha_mqtt_sdk_validation() -> None:
    entity = create_entity(
        domain=HADomain.SENSOR,
        name="Firmware Version",
        unique_id="auping_connect_module_firmware",
        device_info=_connect_module_device_info(),
        extra={"entity_category": "diagnostic", "icon": "mdi:chip"},
    )
    registration = build_registration(entity, "homeassistant")
    assert registration.state_topic is not None


def test_parse_command_topic_round_trips_cover_topic() -> None:
    topic = build_command_topic(HADomain.COVER, "bed_a_motor_2", "homeassistant")
    assert topic is not None
    assert _parse_command_topic(topic) == ("cover", "bed_a_motor_2")


def test_parse_command_topic_round_trips_number_topic() -> None:
    topic = build_command_topic(HADomain.NUMBER, "bed_a_motor_2_target", "homeassistant")
    assert topic is not None
    assert _parse_command_topic(topic) == ("number", "bed_a_motor_2_target")


def test_parse_command_topic_rejects_malformed_topic() -> None:
    assert _parse_command_topic("homeassistant/cover/bed_a_motor_2") is None
    assert _parse_command_topic("homeassistant/cover/bed_a_motor_2/state") is None


def test_device_info_uses_tuple_identifiers() -> None:
    info = _device_info_for(SPEC)
    assert info["identifiers"] == [("auping_connect_bridge", "bed_a")]
