from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest
from ha_mqtt_sdk import HADomain
from ha_mqtt_sdk.builders.topic_manager import build_command_topic
from ha_mqtt_sdk.core.entity_factory import build_registration, create_entity

import auping_connect_bridge.plugin as plugin_module
from auping_connect_bridge.auping import ConnectModuleInfo, MotorAction
from auping_connect_bridge.config import BridgeConfig
from auping_connect_bridge.mapping import MotorEntitySpec, build_motor_entity_specs
from auping_connect_bridge.plugin import (
    AupingPlugin,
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


PLUGIN_CONFIG = {
    "connect_module": {
        "ip": "10.0.0.1",
        "x_key": "key",
        "topology": "independent",
    },
    "beds": [
        {
            "id": "bed_a",
            "cbu": 1,
            "motors": [
                {
                    "id": "motor_1",
                    "travel_time_up_ms": 10000,
                    "travel_time_down_ms": 10000,
                },
                {
                    "id": "motor_2",
                    "travel_time_up_ms": 10000,
                    "travel_time_down_ms": 10000,
                    "position_source": "sensor",
                    "sensor_topic": "sensors/bed_a/back",
                    "angle_closed_degrees": 0,
                    "angle_open_degrees": 48,
                },
            ],
        }
    ],
    "mqtt": {"host": "10.0.0.2"},
}


@pytest.fixture
def plugin_config() -> BridgeConfig:
    return BridgeConfig.from_dict(PLUGIN_CONFIG)


@pytest.fixture
def sdk_mock() -> Mock:
    sdk = Mock()
    sdk.create_entity.side_effect = create_entity
    sdk.register = AsyncMock()
    sdk.update_state = AsyncMock()
    sdk.update_availability = AsyncMock()
    return sdk


@pytest.mark.asyncio
async def test_setup_registers_position_sensor_for_every_motor(
    plugin_config: BridgeConfig,
    sdk_mock: Mock,
) -> None:
    plugin = AupingPlugin(plugin_config, Mock())

    await plugin.setup(sdk_mock)

    assert set(plugin._position_sensor_entities) == {
        "bed_a_motor_1",
        "bed_a_motor_2",
    }

    assert set(plugin._target_number_entities) == {
        "bed_a_motor_2",
    }


@pytest.mark.asyncio
async def test_time_estimated_position_is_published(
    plugin_config: BridgeConfig,
    sdk_mock: Mock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugin = AupingPlugin(plugin_config, Mock())
    await plugin.setup(sdk_mock)

    specs = build_motor_entity_specs(plugin_config)
    time_spec = next(spec for spec in specs if spec.is_time_estimated)

    plugin.orchestrator.position_readings = lambda: [(time_spec, 42)]

    async def stop_after_first_cycle(delay: float) -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr(
        "auping_connect_bridge.plugin.asyncio.sleep",
        stop_after_first_cycle,
    )

    with pytest.raises(asyncio.CancelledError):
        await plugin._publish_positions_forever()

    entity = plugin._position_sensor_entities[time_spec.unique_id]

    sdk_mock.update_state.assert_awaited_once_with(entity, 42)


@pytest.mark.asyncio
async def test_sensor_position_is_published_without_duplicate(
    plugin_config: BridgeConfig,
    sdk_mock: Mock,
) -> None:
    plugin = AupingPlugin(plugin_config, Mock())
    await plugin.setup(sdk_mock)

    specs = build_motor_entity_specs(plugin_config)
    sensor_spec = next(spec for spec in specs if not spec.is_time_estimated)

    await plugin.publish_sensor_reading(sensor_spec, 70)
    await plugin.publish_sensor_reading(sensor_spec, 70)

    position_entity = plugin._position_sensor_entities[sensor_spec.unique_id]
    target_entity = plugin._target_number_entities[sensor_spec.unique_id]

    sdk_mock.update_state.assert_any_await(position_entity, 70)
    sdk_mock.update_state.assert_any_await(target_entity, 70)

    assert sdk_mock.update_state.await_count == 3


@pytest.mark.asyncio
async def test_handle_cover_open_command(
    plugin_config: BridgeConfig,
    sdk_mock: Mock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugin = AupingPlugin(plugin_config, Mock())
    open_mock = AsyncMock()
    monkeypatch.setattr(plugin.orchestrator, "open", open_mock)

    topic = build_command_topic(
        HADomain.COVER,
        "bed_a_motor_2",
        "homeassistant",
    )

    assert topic is not None
    await plugin.handle_command(topic, "OPEN")

    open_mock.assert_awaited_once_with("bed_a_motor_2")


@pytest.mark.asyncio
async def test_handle_cover_close_command(
    plugin_config: BridgeConfig,
    sdk_mock: Mock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugin = AupingPlugin(plugin_config, Mock())
    close_mock = AsyncMock()
    monkeypatch.setattr(plugin.orchestrator, "close", close_mock)

    topic = build_command_topic(
        HADomain.COVER,
        "bed_a_motor_2",
        "homeassistant",
    )

    assert topic is not None
    await plugin.handle_command(topic, "CLOSE")

    close_mock.assert_awaited_once_with("bed_a_motor_2")


@pytest.mark.asyncio
async def test_handle_cover_stop_command(
    plugin_config: BridgeConfig,
    sdk_mock: Mock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugin = AupingPlugin(plugin_config, Mock())
    stop_mock = AsyncMock()
    monkeypatch.setattr(plugin.orchestrator, "stop", stop_mock)

    topic = build_command_topic(
        HADomain.COVER,
        "bed_a_motor_2",
        "homeassistant",
    )

    assert topic is not None
    await plugin.handle_command(topic, "STOP")

    stop_mock.assert_awaited_once_with("bed_a_motor_2")


@pytest.mark.asyncio
async def test_handle_number_command(
    plugin_config: BridgeConfig,
    sdk_mock: Mock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugin = AupingPlugin(plugin_config, Mock())
    set_position_mock = AsyncMock()
    monkeypatch.setattr(
        plugin.orchestrator,
        "set_position",
        set_position_mock,
    )

    topic = build_command_topic(
        HADomain.NUMBER,
        "bed_a_motor_2_target",
        "homeassistant",
    )

    assert topic is not None
    await plugin.handle_command(topic, "70.6")

    set_position_mock.assert_awaited_once_with("bed_a_motor_2", 71)


@pytest.mark.asyncio
async def test_handle_invalid_number_command(
    plugin_config: BridgeConfig,
    sdk_mock: Mock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugin = AupingPlugin(plugin_config, Mock())
    set_position_mock = AsyncMock()
    monkeypatch.setattr(
        plugin.orchestrator,
        "set_position",
        set_position_mock,
    )

    topic = build_command_topic(
        HADomain.NUMBER,
        "bed_a_motor_2_target",
        "homeassistant",
    )

    assert topic is not None
    await plugin.handle_command(topic, "invalid")

    set_position_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_handle_unrecognized_command_topic(
    plugin_config: BridgeConfig,
    sdk_mock: Mock,
) -> None:
    plugin = AupingPlugin(plugin_config, Mock())

    await plugin.handle_command(
        "homeassistant/cover/bed_a_motor_2",
        "OPEN",
    )


@pytest.mark.asyncio
async def test_on_motion_changed_updates_cover_state(
    plugin_config: BridgeConfig,
    sdk_mock: Mock,
) -> None:
    plugin = AupingPlugin(plugin_config, Mock())
    await plugin.setup(sdk_mock)

    spec = build_motor_entity_specs(plugin_config)[0]
    cover_entity = plugin._cover_entities[spec.unique_id]

    await plugin._on_motion_changed(
        spec,
        MotorAction.UP,
        None,
        False,
    )

    sdk_mock.update_state.assert_awaited()
    args = sdk_mock.update_state.await_args.args

    assert args[0] is cover_entity
    assert args[1] == "opening"


@pytest.mark.asyncio
async def test_on_status_updates_firmware_and_availability(
    plugin_config: BridgeConfig,
    sdk_mock: Mock,
) -> None:
    plugin = AupingPlugin(plugin_config, Mock())
    await plugin.setup(sdk_mock)

    info = ConnectModuleInfo(
        name="Auping",
        ip="192.168.1.100",
        mac_address="00:11:22:33:44:55",
        firmware="1.2.3",
        sync=0,
        bed_type=1,
        cbu_type=1,
    )

    await plugin._on_status(info)

    sdk_mock.update_state.assert_any_await(
        plugin._firmware_entity,
        "1.2.3",
    )

    assert sdk_mock.update_availability.await_count == 6


@pytest.mark.asyncio
async def test_on_unavailable_marks_entities_unavailable(
    plugin_config: BridgeConfig,
    sdk_mock: Mock,
) -> None:
    plugin = AupingPlugin(plugin_config, Mock())
    await plugin.setup(sdk_mock)

    await plugin._on_unavailable()

    assert sdk_mock.update_availability.await_count == 6

    for call in sdk_mock.update_availability.await_args_list:
        assert call.args[1] is False



@pytest.mark.asyncio
async def test_handle_command_unknown_domain(
    plugin_config: BridgeConfig,
    sdk_mock: Mock,
) -> None:
    plugin = AupingPlugin(plugin_config, Mock())

    await plugin.handle_command(
        "homeassistant/sensor/bed_a_motor_1/set",
        "ON",
    )


@pytest.mark.asyncio
async def test_handle_unknown_cover_command(
    plugin_config: BridgeConfig,
    sdk_mock: Mock,
) -> None:
    plugin = AupingPlugin(plugin_config, Mock())

    await plugin._handle_cover_command(
        "bed_a_motor_1",
        "UNKNOWN",
    )


@pytest.mark.asyncio
async def test_handle_number_command_with_whitespace(
    plugin_config: BridgeConfig,
    sdk_mock: Mock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugin = AupingPlugin(plugin_config, Mock())
    set_position = AsyncMock()

    monkeypatch.setattr(
        plugin.orchestrator,
        "set_position",
        set_position,
    )

    await plugin._handle_number_command(
        "bed_a_motor_2_target",
        " 75.4 ",
    )

    set_position.assert_awaited_once_with("bed_a_motor_2", 75)


@pytest.mark.asyncio
async def test_start_creates_background_tasks(
    plugin_config: BridgeConfig,
    sdk_mock: Mock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugin = AupingPlugin(plugin_config, Mock())

    poll_wait = asyncio.Event()
    position_wait = asyncio.Event()

    async def wait_for_poll() -> None:
        await poll_wait.wait()

    async def wait_for_positions() -> None:
        await position_wait.wait()

    monkeypatch.setattr(
        plugin.orchestrator,
        "poll_status_forever",
        wait_for_poll,
    )
    monkeypatch.setattr(
        plugin,
        "_publish_positions_forever",
        wait_for_positions,
    )

    await plugin.start()

    assert plugin._poll_task is not None
    assert plugin._position_task is not None

    await plugin.stop()

    assert plugin._poll_task is None
    assert plugin._position_task is None


@pytest.mark.asyncio
async def test_stop_without_started_tasks(
    plugin_config: BridgeConfig,
    sdk_mock: Mock,
) -> None:
    plugin = AupingPlugin(plugin_config, Mock())

    await plugin.stop()

    assert plugin._poll_task is None
    assert plugin._position_task is None


@pytest.mark.asyncio
async def test_publish_position_skips_unchanged_value(
    plugin_config: BridgeConfig,
    sdk_mock: Mock,
) -> None:
    plugin = AupingPlugin(plugin_config, Mock())
    await plugin.setup(sdk_mock)

    spec = build_motor_entity_specs(plugin_config)[0]

    await plugin._publish_position(spec, 50)
    await plugin._publish_position(spec, 50)

    assert sdk_mock.update_state.await_count == 1


@pytest.mark.asyncio
async def test_publish_position_skips_missing_entity(
    plugin_config: BridgeConfig,
    sdk_mock: Mock,
) -> None:
    plugin = AupingPlugin(plugin_config, Mock())
    await plugin.setup(sdk_mock)

    spec = build_motor_entity_specs(plugin_config)[0]
    plugin._position_sensor_entities.pop(spec.unique_id)

    await plugin._publish_position(spec, 50)

    sdk_mock.update_state.assert_not_awaited()


@pytest.mark.asyncio
async def test_publish_positions_forever_publishes_changed_values(
    plugin_config: BridgeConfig,
    sdk_mock: Mock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugin = AupingPlugin(plugin_config, Mock())
    await plugin.setup(sdk_mock)

    specs = build_motor_entity_specs(plugin_config)
    time_spec = next(spec for spec in specs if spec.is_time_estimated)
    sensor_spec = next(spec for spec in specs if not spec.is_time_estimated)

    plugin._last_position_values[time_spec.unique_id] = 20

    monkeypatch.setattr(
        plugin.orchestrator,
        "position_readings",
        lambda: [
            (time_spec, None),
            (time_spec, 20),
            (time_spec, 35),
            (sensor_spec, 70),
        ],
    )

    async def cancel_after_one_iteration(_: float) -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr(
        plugin_module.asyncio,
        "sleep",
        cancel_after_one_iteration,
    )

    with pytest.raises(asyncio.CancelledError):
        await plugin._publish_positions_forever()

    assert plugin._last_position_values[time_spec.unique_id] == 35
    assert plugin._last_position_values[sensor_spec.unique_id] == 70


@pytest.mark.asyncio
async def test_publish_positions_skips_missing_entity(
    plugin_config: BridgeConfig,
    sdk_mock: Mock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugin = AupingPlugin(plugin_config, Mock())
    await plugin.setup(sdk_mock)

    spec = build_motor_entity_specs(plugin_config)[0]
    plugin._position_sensor_entities.pop(spec.unique_id)

    monkeypatch.setattr(
        plugin.orchestrator,
        "position_readings",
        lambda: [(spec, 50)],
    )

    async def cancel_after_one_iteration(_: float) -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr(
        plugin_module.asyncio,
        "sleep",
        cancel_after_one_iteration,
    )

    with pytest.raises(asyncio.CancelledError):
        await plugin._publish_positions_forever()

    sdk_mock.update_state.assert_not_awaited()


@pytest.mark.asyncio
async def test_on_status_without_firmware(
    plugin_config: BridgeConfig,
    sdk_mock: Mock,
) -> None:
    plugin = AupingPlugin(plugin_config, Mock())
    await plugin.setup(sdk_mock)

    info = Mock()
    info.firmware = None

    await plugin._on_status(info)

    sdk_mock.update_state.assert_not_awaited()
    assert sdk_mock.update_availability.await_count == 6


@pytest.mark.asyncio
async def test_on_motion_changed_without_confirmed_position(
    plugin_config: BridgeConfig,
    sdk_mock: Mock,
) -> None:
    plugin = AupingPlugin(plugin_config, Mock())
    await plugin.setup(sdk_mock)

    spec = build_motor_entity_specs(plugin_config)[0]

    await plugin._on_motion_changed(
        spec,
        MotorAction.STOP,
        None,
        False,
    )

    sdk_mock.update_state.assert_awaited()
