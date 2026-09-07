"""Entrypoint for the Auping Connect Bridge.

Wires together: config -> AupingConnectClient -> AupingPlugin
(entities + motor control) -> AsyncHASDK (MQTT/HA discovery) plus a
SensorFeed for the optional external angle sensor. Runs until
SIGINT/SIGTERM, then shuts everything down in reverse order.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal

from ha_mqtt_sdk.config.mqtt import MQTTSettings
from ha_mqtt_sdk.core.async_sdk import AsyncHASDK
from ha_mqtt_sdk.mqtt.async_client import AsyncMQTTClient

from auping_connect_bridge.auping import AupingConnectClient
from auping_connect_bridge.config import BridgeConfig
from auping_connect_bridge.plugin import AupingPlugin
from auping_connect_bridge.sensor_feed import SensorFeed

logger = logging.getLogger(__name__)


async def run(config_path: str) -> None:
    config = BridgeConfig.from_yaml(config_path)

    async with AupingConnectClient(
        config.connect_module.host, config.connect_module.x_key
    ) as client:
        plugin = AupingPlugin(config, client)

        mqtt_settings = MQTTSettings(
            host=config.mqtt.host,
            port=config.mqtt.port,
            username=config.mqtt.username,
            password=config.mqtt.password,
            discovery_prefix=config.mqtt.discovery_prefix,
        )
        mqtt_client = AsyncMQTTClient(config=mqtt_settings)
        sdk = AsyncHASDK(async_mqtt_client=mqtt_client)
        sdk.use_plugin("auping", plugin)

        sensor_feed = SensorFeed(
            mqtt_settings,
            plugin.orchestrator,
            on_reading=plugin.publish_sensor_reading,
        )

        stop_event = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            with contextlib.suppress(NotImplementedError):
                # Not implemented on Windows; fine to skip there.
                loop.add_signal_handler(sig, stop_event.set)

        await sdk.run()  # connect -> plugin.setup() registers entities -> plugin.start()
        await sensor_feed.start()
        logger.info("Auping Connect Bridge running.")

        try:
            await stop_event.wait()
        finally:
            logger.info("Shutting down.")
            await sensor_feed.stop()
            await sdk.shutdown()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    config_path = os.environ.get("AUPING_BRIDGE_CONFIG", "/config/config.yaml")
    asyncio.run(run(config_path))


if __name__ == "__main__":
    main()
