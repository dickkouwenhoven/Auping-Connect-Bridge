"""Async client for the Auping Connect module's local HTTP API.

The Connect module ("Hive") runs a plain HTTP server on port 80 and
speaks a small undocumented JSON protocol, reverse-engineered from the
Auping Connect app's traffic. There is no official API reference, so
this client sticks closely to the two endpoints that have been
observed and confirmed working:

    GET  /api/config              -> device/module info
    POST /api/cbu/motor/extended  -> drive one or more motors

Auth is a single non-standard ``X-Key`` header, presumed to be a
per-installation pairing key rather than a per-request secret.
"""

from __future__ import annotations

from types import TracebackType

import aiohttp

from auping_connect_bridge.auping.enums import Side
from auping_connect_bridge.auping.exceptions import (
    AupingConnectionError,
    AupingResponseError,
)
from auping_connect_bridge.auping.models import ConnectModuleInfo, MotorCommand

DEFAULT_TIMEOUT_SECONDS = 5.0


class AupingConnectClient:
    """Talks to a single Auping Connect module at a fixed host/key.

    Can be used as an async context manager to own its own
    :class:`aiohttp.ClientSession`, or constructed with an
    externally-managed session (e.g. one shared across several
    devices/beds by the caller).
    """

    def __init__(
        self,
        host: str,
        x_key: str,
        *,
        session: aiohttp.ClientSession | None = None,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self._host = host
        self._x_key = x_key
        self._timeout = aiohttp.ClientTimeout(total=timeout_seconds)
        self._external_session = session is not None
        self._session = session

    async def __aenter__(self) -> AupingConnectClient:
        if self._session is None:
            self._session = aiohttp.ClientSession(timeout=self._timeout)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if not self._external_session and self._session is not None:
            await self._session.close()

    def _require_session(self) -> aiohttp.ClientSession:
        if self._session is None:
            raise RuntimeError(
                "AupingConnectClient must be used as 'async with ...' or "
                "constructed with an existing aiohttp.ClientSession."
            )
        return self._session

    @property
    def _base_url(self) -> str:
        return f"http://{self._host}"

    @property
    def _headers(self) -> dict[str, str]:
        return {"X-Key": self._x_key, "Accept": "application/json"}

    async def get_config(self) -> ConnectModuleInfo:
        """Fetch the module's current configuration/status.

        Includes the reported firmware version, used for the HA
        diagnostic sensor.
        """
        session = self._require_session()
        url = f"{self._base_url}/api/config"
        try:
            async with session.get(
                url, headers=self._headers, timeout=self._timeout
            ) as response:
                if response.status != 200:
                    raise AupingResponseError(
                        f"Unexpected status from {url}: {response.status}",
                        status_code=response.status,
                    )
                payload = await response.json(content_type=None)
        except aiohttp.ClientError as exc:
            raise AupingConnectionError(
                f"Could not reach Auping Connect module at {self._host}: {exc}"
            ) from exc
        return ConnectModuleInfo.from_json(payload)

    async def send_motor_command(self, command: MotorCommand) -> None:
        """Send a motor command. Raises on any non-success response.

        Callers are responsible for scheduling the follow-up STOP
        command (mirroring what the app does on button release) —
        this client only sends what it's told to send.
        """
        session = self._require_session()
        url = f"{self._base_url}/api/cbu/motor/extended"
        try:
            async with session.post(
                url,
                headers=self._headers,
                json=command.to_payload(),
                timeout=self._timeout,
            ) as response:
                if response.status != 200:
                    raise AupingResponseError(
                        f"Unexpected status from {url}: {response.status}",
                        status_code=response.status,
                    )
                payload = await response.json(content_type=None)
        except aiohttp.ClientError as exc:
            raise AupingConnectionError(
                f"Could not reach Auping Connect module at {self._host}: {exc}"
            ) from exc

        if not payload.get("success", False):
            raise AupingResponseError(f"Device reported failure for {url}: {payload}")

    async def stop(self, side: Side) -> None:
        """Convenience: immediately stop all motors on the given side."""
        await self.send_motor_command(MotorCommand.stop_all(side))
