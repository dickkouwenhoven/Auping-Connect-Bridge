from __future__ import annotations

import asyncio
from typing import Any

import pytest

from auping_connect_bridge.auping import (
    AupingConnectError,
    ConnectModuleInfo,
    MotorAction,
    MotorCommand,
)
from auping_connect_bridge.config import BridgeConfig
from auping_connect_bridge.orchestrator import BridgeOrchestrator

# Short travel times keep the auto-settle tests fast.
CONFIG_DICT: dict[str, Any] = {
    "connect_module": {"ip": "10.0.0.1", "x_key": "key", "topology": "independent"},
    "beds": [
        {
            "id": "bed_a",
            "cbu": 1,
            "motors": [
                {"id": "motor_1", "travel_time_up_ms": 50, "travel_time_down_ms": 50},
                {
                    "id": "motor_2",
                    "travel_time_up_ms": 50,
                    "travel_time_down_ms": 50,
                    "position_source": "sensor",
                    "sensor_topic": "sensors/bed_a/angle",
                    "angle_closed_degrees": 0,
                    "angle_open_degrees": 60,
                },
            ],
        },
    ],
    "mqtt": {"host": "10.0.0.2"},
}


class FakeClient:
    """Records every MotorCommand sent instead of hitting the network."""

    def __init__(self) -> None:
        self.sent_commands: list[MotorCommand] = []
        self.config_response: ConnectModuleInfo | None = None
        self.raise_on_get_config: Exception | None = None

    async def send_motor_command(self, command: MotorCommand) -> None:
        self.sent_commands.append(command)

    async def get_config(self) -> ConnectModuleInfo:
        if self.raise_on_get_config is not None:
            raise self.raise_on_get_config
        assert self.config_response is not None
        return self.config_response


@pytest.fixture
def config() -> BridgeConfig:
    return BridgeConfig.from_dict(CONFIG_DICT)


def relative_config() -> BridgeConfig:
    raw: dict[str, Any] = {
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
                        "travel_time_up_ms": 50,
                        "travel_time_down_ms": 50,
                        "relative_to_motor": "motor_2",
                        "angle_closed_degrees": 0,
                        "angle_open_degrees": 45,
                    },
                    {
                        "id": "motor_2",
                        "travel_time_up_ms": 50,
                        "travel_time_down_ms": 50,
                        "position_source": "sensor",
                        "sensor_topic": "sensors/bed_a/back",
                        "angle_closed_degrees": 0,
                        "angle_open_degrees": 60,
                    },
                ],
            }
        ],
        "mqtt": {"host": "10.0.0.2"},
    }
    return BridgeConfig.from_dict(raw)


@pytest.mark.asyncio
async def test_open_sends_up_command_with_full_travel_time(config: BridgeConfig) -> None:
    client = FakeClient()
    orchestrator = BridgeOrchestrator(config, client)  # type: ignore[arg-type]

    await orchestrator.open("bed_a_motor_1")

    assert len(client.sent_commands) == 1
    payload = client.sent_commands[0].to_payload()
    assert payload["CBU"] == 1
    assert payload["motor_1"] == {"Action": 1, "TimeInMs": 50}


@pytest.mark.asyncio
async def test_stop_sends_zero_duration_stop_command(config: BridgeConfig) -> None:
    client = FakeClient()
    orchestrator = BridgeOrchestrator(config, client)  # type: ignore[arg-type]

    await orchestrator.open("bed_a_motor_1")
    await orchestrator.stop("bed_a_motor_1")

    payload = client.sent_commands[-1].to_payload()
    assert payload["motor_1"] == {"Action": 0, "TimeInMs": 0}


@pytest.mark.asyncio
async def test_motion_callback_fires_moving_then_settled(config: BridgeConfig) -> None:
    client = FakeClient()
    events: list[tuple[str, str]] = []

    async def on_motion_changed(spec, action, position, confirmed) -> None:  # type: ignore[no-untyped-def]
        events.append((spec.unique_id, action.name))

    orchestrator = BridgeOrchestrator(
        config,
        client,  # type: ignore[arg-type]
        on_motion_changed=on_motion_changed,
    )

    await orchestrator.open("bed_a_motor_1")
    assert events[-1] == ("bed_a_motor_1", "UP")

    await asyncio.sleep(0.1)  # let the 50ms auto-settle fire
    assert events[-1] == ("bed_a_motor_1", "STOP")


@pytest.mark.asyncio
async def test_explicit_stop_cancels_pending_auto_settle(config: BridgeConfig) -> None:
    client = FakeClient()
    events: list[str] = []

    async def on_motion_changed(spec, action, position, confirmed) -> None:  # type: ignore[no-untyped-def]
        events.append(action.name)

    orchestrator = BridgeOrchestrator(
        config,
        client,  # type: ignore[arg-type]
        on_motion_changed=on_motion_changed,
    )

    await orchestrator.open("bed_a_motor_1")
    await orchestrator.stop("bed_a_motor_1")
    stop_count_right_after = events.count("STOP")

    await asyncio.sleep(0.1)  # auto-settle would have fired here if not canceled

    assert events.count("STOP") == stop_count_right_after


@pytest.mark.asyncio
async def test_auto_settled_time_estimated_motor_reports_confirmed_endpoint(
    config: BridgeConfig,
) -> None:
    """The core of this fix: a time-estimated motor that runs its full,
    measured travel duration uninterrupted IS trustworthy — it should
    report a confirmed position (0 or 100), which cover_state_for then
    reports as real OPEN, correctly graying out the button.
    """
    client = FakeClient()
    events: list[tuple[str, int | None, bool]] = []

    async def on_motion_changed(spec, action, position, confirmed) -> None:  # type: ignore[no-untyped-def]
        if action.name == "STOP":
            events.append((spec.unique_id, position, confirmed))

    orchestrator = BridgeOrchestrator(
        config,
        client,  # type: ignore[arg-type]
        on_motion_changed=on_motion_changed,
    )

    await orchestrator.open("bed_a_motor_1")
    await asyncio.sleep(0.1)  # let the 50ms auto-settle fire naturally, uninterrupted

    assert events[-1] == ("bed_a_motor_1", 100, True)


@pytest.mark.asyncio
async def test_manually_interrupted_time_estimated_motor_is_not_confirmed(
    config: BridgeConfig,
) -> None:
    """The other half of the fix: stopping a time-estimated motor
    BEFORE its full travel duration elapses must NOT be reported as a
    confirmed endpoint, however close the elapsed-time guess is to 100
    — we genuinely don't know it reached the physical end-stop.
    """
    client = FakeClient()
    events: list[tuple[str, bool]] = []

    async def on_motion_changed(spec, action, position, confirmed) -> None:  # type: ignore[no-untyped-def]
        if action.name == "STOP":
            events.append((spec.unique_id, confirmed))

    orchestrator = BridgeOrchestrator(
        config,
        client,  # type: ignore[arg-type]
        on_motion_changed=on_motion_changed,
    )

    await orchestrator.open("bed_a_motor_1")
    await orchestrator.stop("bed_a_motor_1")  # interrupt well before the 50ms travel time

    assert events[-1] == ("bed_a_motor_1", False)


@pytest.mark.asyncio
async def test_sensor_backed_motor_reports_none_until_fed(config: BridgeConfig) -> None:
    client = FakeClient()
    orchestrator = BridgeOrchestrator(config, client)  # type: ignore[arg-type]

    provider = orchestrator.sensor_provider_for("bed_a_motor_2")
    assert provider is not None
    assert provider.current_position() is None

    provider.update(37)
    assert provider.current_position() == 37


@pytest.mark.asyncio
async def test_motor_specs_lists_all_configured_motors(config: BridgeConfig) -> None:
    client = FakeClient()
    orchestrator = BridgeOrchestrator(config, client)  # type: ignore[arg-type]

    unique_ids = {spec.unique_id for spec in orchestrator.motor_specs()}
    assert unique_ids == {"bed_a_motor_1", "bed_a_motor_2"}


@pytest.mark.asyncio
async def test_poll_status_forever_calls_on_status_then_stops() -> None:
    fast_config = BridgeConfig.from_dict(dict(CONFIG_DICT, poll_interval_seconds=0))

    client = FakeClient()
    client.config_response = ConnectModuleInfo.from_json({"firmware": "1.05.4", "sync": 0})
    statuses: list[str | None] = []

    async def on_status(info: ConnectModuleInfo) -> None:
        statuses.append(info.firmware)

    orchestrator = BridgeOrchestrator(
        fast_config,
        client,  # type: ignore[arg-type]
        on_status=on_status,
    )

    task = asyncio.create_task(orchestrator.poll_status_forever())
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert statuses[0] == "1.05.4"


# --- set_position (closed-loop seek, sensor-backed motors only) -----------


@pytest.mark.asyncio
async def test_set_position_ignored_for_time_estimated_motor(config: BridgeConfig) -> None:
    client = FakeClient()
    orchestrator = BridgeOrchestrator(config, client)  # type: ignore[arg-type]

    await orchestrator.set_position("bed_a_motor_1", 50)

    assert client.sent_commands == []


@pytest.mark.asyncio
async def test_set_position_ignored_when_no_sensor_reading_yet(config: BridgeConfig) -> None:
    client = FakeClient()
    orchestrator = BridgeOrchestrator(config, client)  # type: ignore[arg-type]

    await orchestrator.set_position("bed_a_motor_2", 50)

    assert client.sent_commands == []


@pytest.mark.asyncio
async def test_set_position_noop_when_already_at_target(config: BridgeConfig) -> None:
    client = FakeClient()
    orchestrator = BridgeOrchestrator(config, client)  # type: ignore[arg-type]
    provider = orchestrator.sensor_provider_for("bed_a_motor_2")
    assert provider is not None
    provider.update(50)

    await orchestrator.set_position("bed_a_motor_2", 50)

    assert client.sent_commands == []


@pytest.mark.asyncio
async def test_set_position_drives_up_and_stops_on_arrival(
    config: BridgeConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    import auping_connect_bridge.orchestrator as orchestrator_module

    monkeypatch.setattr(orchestrator_module, "_SEEK_POLL_INTERVAL_SECONDS", 0.01)

    client = FakeClient()
    orchestrator = BridgeOrchestrator(config, client)  # type: ignore[arg-type]
    provider = orchestrator.sensor_provider_for("bed_a_motor_2")
    assert provider is not None
    provider.update(0)

    await orchestrator.set_position("bed_a_motor_2", 80)

    assert len(client.sent_commands) == 1
    payload = client.sent_commands[0].to_payload()
    assert payload["motor_2"]["Action"] == int(MotorAction.UP)

    await asyncio.sleep(0.02)
    provider.update(80)  # simulate the sensor reporting arrival
    await asyncio.sleep(0.05)  # let the seek task's poll loop notice and stop

    assert len(client.sent_commands) == 2
    stop_payload = client.sent_commands[-1].to_payload()
    assert stop_payload["motor_2"] == {"Action": 0, "TimeInMs": 0}


@pytest.mark.asyncio
async def test_set_position_drives_down_when_target_is_lower(config: BridgeConfig) -> None:
    client = FakeClient()
    orchestrator = BridgeOrchestrator(config, client)  # type: ignore[arg-type]
    provider = orchestrator.sensor_provider_for("bed_a_motor_2")
    assert provider is not None
    provider.update(80)

    await orchestrator.set_position("bed_a_motor_2", 20)

    payload = client.sent_commands[0].to_payload()
    assert payload["motor_2"]["Action"] == int(MotorAction.DOWN)


@pytest.mark.asyncio
async def test_manual_stop_cancels_pending_seek(
    config: BridgeConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    import auping_connect_bridge.orchestrator as orchestrator_module

    monkeypatch.setattr(orchestrator_module, "_SEEK_POLL_INTERVAL_SECONDS", 0.01)

    client = FakeClient()
    orchestrator = BridgeOrchestrator(config, client)  # type: ignore[arg-type]
    provider = orchestrator.sensor_provider_for("bed_a_motor_2")
    assert provider is not None
    provider.update(0)

    await orchestrator.set_position("bed_a_motor_2", 100)
    await orchestrator.stop("bed_a_motor_2")
    commands_after_manual_stop = len(client.sent_commands)

    # Even if the sensor later "reaches" the original target, the
    # canceled seek task must not also send its own stop.
    provider.update(100)
    await asyncio.sleep(0.05)

    assert len(client.sent_commands) == commands_after_manual_stop


def test_position_readings_returns_all_motor_positions(
    config: BridgeConfig,
) -> None:
    orchestrator = BridgeOrchestrator(config, FakeClient())  # type: ignore[arg-type]

    readings = orchestrator.position_readings()

    assert len(readings) == 2
    assert all(position is None for _, position in readings)


def test_position_readings_waits_for_parent_sensor_angle() -> None:
    orchestrator = BridgeOrchestrator(
        relative_config(),
        FakeClient(),  # type: ignore[arg-type]
    )

    readings = orchestrator.position_readings()

    head_reading = next(
        position for spec, position in readings if spec.unique_id == "bed_a_motor_1"
    )
    assert head_reading is None


def test_position_readings_combines_parent_and_child_angles() -> None:
    orchestrator = BridgeOrchestrator(
        relative_config(),
        FakeClient(),  # type: ignore[arg-type]
    )
    orchestrator.update_sensor_angle("bed_a_motor_2", 30)

    readings = orchestrator.position_readings()

    head_reading = next(
        position for spec, position in readings if spec.unique_id == "bed_a_motor_1"
    )
    assert head_reading == 29


def test_estimated_angle_degrees_returns_none_for_unknown_motor(
    config: BridgeConfig,
) -> None:
    orchestrator = BridgeOrchestrator(config, FakeClient())  # type: ignore[arg-type]

    assert orchestrator.estimated_angle_degrees("unknown") is None


def test_estimated_angle_degrees_returns_none_for_sensor_motor(
    config: BridgeConfig,
) -> None:
    orchestrator = BridgeOrchestrator(config, FakeClient())  # type: ignore[arg-type]

    assert orchestrator.estimated_angle_degrees("bed_a_motor_2") is None


def test_estimated_angle_degrees_returns_none_without_position(
    config: BridgeConfig,
) -> None:
    orchestrator = BridgeOrchestrator(config, FakeClient())  # type: ignore[arg-type]

    assert orchestrator.estimated_angle_degrees("bed_a_motor_1") is None


def test_estimated_angle_degrees_returns_none_without_angle_bounds(
    config: BridgeConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    orchestrator = BridgeOrchestrator(config, FakeClient())  # type: ignore[arg-type]
    runtime = orchestrator._motors["bed_a_motor_1"]

    monkeypatch.setattr(runtime.provider, "current_position", lambda: 50)

    assert orchestrator.estimated_angle_degrees("bed_a_motor_1") is None


def test_estimated_angle_degrees_calculates_angle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    orchestrator = BridgeOrchestrator(
        relative_config(),
        FakeClient(),  # type: ignore[arg-type]
    )
    runtime = orchestrator._motors["bed_a_motor_1"]

    monkeypatch.setattr(runtime.provider, "current_position", lambda: 50)

    assert orchestrator.estimated_angle_degrees("bed_a_motor_1") == 22.5


@pytest.mark.asyncio
async def test_close_sends_down_command(config: BridgeConfig) -> None:
    client = FakeClient()
    orchestrator = BridgeOrchestrator(config, client)  # type: ignore[arg-type]

    await orchestrator.close("bed_a_motor_1")

    payload = client.sent_commands[0].to_payload()
    assert payload["motor_1"] == {"Action": 2, "TimeInMs": 50}


@pytest.mark.asyncio
async def test_open_sensor_motor_uses_maximum_command_duration(
    config: BridgeConfig,
) -> None:
    client = FakeClient()
    orchestrator = BridgeOrchestrator(config, client)  # type: ignore[arg-type]

    await orchestrator.open("bed_a_motor_2")

    payload = client.sent_commands[0].to_payload()
    assert payload["motor_2"] == {"Action": 1, "TimeInMs": 50_000}


@pytest.mark.asyncio
async def test_seek_continues_when_sensor_reading_is_none(
    config: BridgeConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import auping_connect_bridge.orchestrator as orchestrator_module

    monkeypatch.setattr(
        orchestrator_module,
        "_SEEK_POLL_INTERVAL_SECONDS",
        0.001,
    )

    client = FakeClient()
    orchestrator = BridgeOrchestrator(config, client)  # type: ignore[arg-type]
    provider = orchestrator.sensor_provider_for("bed_a_motor_2")
    assert provider is not None

    readings = iter([None, 80])
    monkeypatch.setattr(provider, "current_position", lambda: next(readings))

    await orchestrator._seek_to_target(
        orchestrator._motors["bed_a_motor_2"],
        provider,
        MotorAction.UP,
        80,
        100,
    )

    assert len(client.sent_commands) == 1
    assert client.sent_commands[0].to_payload()["motor_2"] == {
        "Action": 0,
        "TimeInMs": 0,
    }


@pytest.mark.asyncio
async def test_seek_timeout_sends_stop_command(
    config: BridgeConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import auping_connect_bridge.orchestrator as orchestrator_module

    monkeypatch.setattr(
        orchestrator_module,
        "_SEEK_POLL_INTERVAL_SECONDS",
        0.001,
    )

    client = FakeClient()
    orchestrator = BridgeOrchestrator(config, client)  # type: ignore[arg-type]
    provider = orchestrator.sensor_provider_for("bed_a_motor_2")
    assert provider is not None

    await orchestrator._seek_to_target(
        orchestrator._motors["bed_a_motor_2"],
        provider,
        MotorAction.UP,
        80,
        1,
    )

    assert len(client.sent_commands) == 1
    assert client.sent_commands[0].to_payload()["motor_2"] == {
        "Action": 0,
        "TimeInMs": 0,
    }


@pytest.mark.asyncio
async def test_poll_status_calls_unavailable_callback() -> None:
    fast_config = BridgeConfig.from_dict(dict(CONFIG_DICT, poll_interval_seconds=3600))
    client = FakeClient()
    client.raise_on_get_config = AupingConnectError("Connection failed")

    unavailable = asyncio.Event()

    async def on_unavailable() -> None:
        unavailable.set()

    orchestrator = BridgeOrchestrator(
        fast_config,
        client,  # type: ignore[arg-type]
        on_unavailable=on_unavailable,
    )

    task = asyncio.create_task(orchestrator.poll_status_forever())

    await asyncio.wait_for(unavailable.wait(), timeout=1)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
