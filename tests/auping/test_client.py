from __future__ import annotations

from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from auping_connect_bridge.auping import (
    AupingConnectClient,
    AupingResponseError,
    MotorAction,
    MotorCommand,
    Side,
)

CONFIG_PAYLOAD = {
    "name": "Auping Connect C12B",
    "ip": "10.50.1.151",
    "mac_address": "3C:E1:A1:AA:BB:CC",
    "firmware": "1.05.4",
    "sync": 0,
    "bed_type": 37,
    "cbu_type": 33,
}


def make_app(motor_response: dict[str, Any]) -> web.Application:
    async def config_handler(request: web.Request) -> web.Response:
        assert request.headers.get("X-Key") == "abcdefgh"
        return web.json_response(CONFIG_PAYLOAD)

    async def motor_handler(request: web.Request) -> web.Response:
        assert request.headers.get("X-Key") == "abcdefgh"
        await request.json()  # ensure body parses as JSON
        return web.json_response(motor_response)

    web_app = web.Application()
    web_app.router.add_get("/api/config", config_handler)
    web_app.router.add_post("/api/cbu/motor/extended", motor_handler)
    return web_app


@pytest.mark.asyncio
async def test_get_config_parses_known_fields() -> None:
    server = TestServer(make_app({"success": True}))
    await server.start_server()
    try:
        host = f"{server.host}:{server.port}"
        async with AupingConnectClient(host, "abcdefgh") as client:
            info = await client.get_config()
    finally:
        await server.close()

    assert info.firmware == "1.05.4"
    assert info.has_sync_cable is False


@pytest.mark.asyncio
async def test_send_motor_command_success() -> None:
    server = TestServer(make_app({"success": True}))
    await server.start_server()
    try:
        host = f"{server.host}:{server.port}"
        command = MotorCommand.single_motor(
            Side.LEFT, "motor_2", MotorAction.DOWN, 30_000
        )
        async with AupingConnectClient(host, "abcdefgh") as client:
            await client.send_motor_command(command)
    finally:
        await server.close()


@pytest.mark.asyncio
async def test_send_motor_command_raises_on_failure_payload() -> None:
    server = TestServer(make_app({"success": False}))
    await server.start_server()
    try:
        host = f"{server.host}:{server.port}"
        command = MotorCommand.stop_all(Side.BOTH)
        async with AupingConnectClient(host, "abcdefgh") as client:
            with pytest.raises(AupingResponseError):
                await client.send_motor_command(command)
    finally:
        await server.close()


def test_motor_command_payload_fills_unused_slots_with_stop() -> None:
    command = MotorCommand.single_motor(Side.RIGHT, "motor_1", MotorAction.UP, 5_000)
    payload = command.to_payload()

    assert payload["CBU"] == int(Side.RIGHT)
    assert payload["motor_1"] == {"Action": int(MotorAction.UP), "TimeInMs": 5_000}
    assert payload["motor_2"] == {"Action": int(MotorAction.STOP), "TimeInMs": 0}
    assert payload["motor_3"] == {"Action": int(MotorAction.STOP), "TimeInMs": 0}
