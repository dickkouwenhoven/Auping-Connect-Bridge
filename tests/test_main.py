from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import auping_connect_bridge.main as main_module


def make_run_mocks(
    monkeypatch: pytest.MonkeyPatch,
    *,
    wait_error: Exception | None = None,
    signal_error: bool = False,
) -> dict[str, object]:
    calls: dict[str, object] = {
        "signals": [],
        "plugins": [],
    }

    config = SimpleNamespace(
        connect_module=SimpleNamespace(
            host="192.0.2.1",
            x_key="test-key",
        ),
        mqtt=SimpleNamespace(
            host="mosquitto",
            port=1883,
            username="user",
            password="password",
            discovery_prefix="homeassistant",
        ),
    )

    monkeypatch.setattr(
        main_module.BridgeConfig,
        "from_yaml",
        staticmethod(lambda path: config),
    )

    class FakeClient:
        def __init__(self, host: str, x_key: str) -> None:
            calls["client_args"] = (host, x_key)

        async def __aenter__(self) -> object:
            calls["client_entered"] = True
            return object()

        async def __aexit__(self, *args: object) -> None:
            calls["client_exited"] = True

    monkeypatch.setattr(main_module, "AupingConnectClient", FakeClient)

    class FakePlugin:
        orchestrator = object()

        async def publish_sensor_reading(self, *args: object) -> None:
            pass

    plugin = FakePlugin()

    monkeypatch.setattr(
        main_module,
        "AupingPlugin",
        lambda config, client: plugin,
    )

    class FakeMQTTSettings:
        def __init__(self, **kwargs: object) -> None:
            calls["mqtt_settings"] = kwargs

    monkeypatch.setattr(main_module, "MQTTSettings", FakeMQTTSettings)

    class FakeMQTTClient:
        def __init__(self, *, config: object) -> None:
            calls["mqtt_client_config"] = config

    monkeypatch.setattr(main_module, "AsyncMQTTClient", FakeMQTTClient)

    class FakeSDK:
        def __init__(self, *, async_mqtt_client: object) -> None:
            calls["sdk_mqtt_client"] = async_mqtt_client

        def use_plugin(self, name: str, registered_plugin: object) -> None:
            calls["plugins"].append((name, registered_plugin))  # type: ignore[union-attr]

        async def run(self) -> None:
            calls["sdk_run"] = True

        async def shutdown(self) -> None:
            calls["sdk_shutdown"] = True

    monkeypatch.setattr(main_module, "AsyncHASDK", FakeSDK)

    class FakeSensorFeed:
        def __init__(
            self,
            settings: object,
            orchestrator: object,
            *,
            on_reading: object,
        ) -> None:
            calls["sensor_feed_args"] = (
                settings,
                orchestrator,
                on_reading,
            )

        async def start(self) -> None:
            calls["sensor_feed_started"] = True

        async def stop(self) -> None:
            calls["sensor_feed_stopped"] = True

    monkeypatch.setattr(main_module, "SensorFeed", FakeSensorFeed)

    class FakeEvent:
        def set(self) -> None:
            calls["event_set"] = True

        async def wait(self) -> None:
            calls["event_waited"] = True
            if wait_error is not None:
                raise wait_error

    class FakeLoop:
        def add_signal_handler(
            self,
            sig: object,
            callback: object,
        ) -> None:
            calls["signals"].append(sig)  # type: ignore[union-attr]
            if signal_error:
                raise NotImplementedError

    monkeypatch.setattr(
        main_module,
        "asyncio",
        SimpleNamespace(
            Event=FakeEvent,
            get_running_loop=lambda: FakeLoop(),
        ),
    )

    calls["config"] = config
    calls["plugin"] = plugin

    return calls


@pytest.mark.asyncio
async def test_run_starts_and_shuts_down_all_components(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = make_run_mocks(monkeypatch)

    await main_module.run("test-config.yaml")

    assert calls["client_args"] == ("192.0.2.1", "test-key")
    assert calls["client_entered"] is True
    assert calls["client_exited"] is True
    assert calls["sdk_run"] is True
    assert calls["sensor_feed_started"] is True
    assert calls["event_waited"] is True
    assert calls["sensor_feed_stopped"] is True
    assert calls["sdk_shutdown"] is True
    assert len(calls["signals"]) == 2  # type: ignore[arg-type]
    assert calls["plugins"][0][0] == "auping"  # type: ignore[index]


@pytest.mark.asyncio
async def test_run_ignores_unsupported_signal_handlers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = make_run_mocks(monkeypatch, signal_error=True)

    await main_module.run("test-config.yaml")

    assert calls["sdk_run"] is True
    assert calls["sensor_feed_stopped"] is True
    assert calls["sdk_shutdown"] is True


@pytest.mark.asyncio
async def test_run_shuts_down_when_wait_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = make_run_mocks(
        monkeypatch,
        wait_error=RuntimeError("test error"),
    )

    with pytest.raises(RuntimeError, match="test error"):
        await main_module.run("test-config.yaml")

    assert calls["sensor_feed_stopped"] is True
    assert calls["sdk_shutdown"] is True
    assert calls["client_exited"] is True


def test_main_uses_environment_config_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = Mock()
    run_coroutine = Mock(return_value="coroutine")

    monkeypatch.setenv("AUPING_BRIDGE_CONFIG", "/tmp/custom.yaml")
    monkeypatch.setattr(main_module.logging, "basicConfig", Mock())
    monkeypatch.setattr(main_module, "run", run_coroutine)
    monkeypatch.setattr(
        main_module,
        "asyncio",
        SimpleNamespace(run=run),
    )

    main_module.main()

    run.assert_called_once_with("coroutine")
    run_coroutine.assert_called_once_with("/tmp/custom.yaml")


def test_main_uses_default_config_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = Mock()
    run_coroutine = Mock(return_value="coroutine")

    monkeypatch.delenv("AUPING_BRIDGE_CONFIG", raising=False)
    monkeypatch.setattr(main_module.logging, "basicConfig", Mock())
    monkeypatch.setattr(main_module, "run", run_coroutine)
    monkeypatch.setattr(
        main_module,
        "asyncio",
        SimpleNamespace(run=run),
    )

    main_module.main()

    run.assert_called_once_with("coroutine")
    run_coroutine.assert_called_once_with("/config/config.yaml")
