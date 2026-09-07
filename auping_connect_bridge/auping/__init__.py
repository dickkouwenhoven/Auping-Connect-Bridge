"""auping_connect_bridge.auping — async client for the Auping Connect local HTTP API.

This module only talks the local, undocumented protocol spoken by the
Connect module ("Hive") on your LAN. It has no dependency on Home
Assistant or MQTT — everything else in ``auping_connect_bridge``
builds on top of it, but this submodule doesn't know that.
"""

from auping_connect_bridge.auping.client import AupingConnectClient
from auping_connect_bridge.auping.enums import MotorAction, Side
from auping_connect_bridge.auping.exceptions import (
    AupingAuthError,
    AupingConnectError,
    AupingConnectionError,
    AupingResponseError,
)
from auping_connect_bridge.auping.models import ConnectModuleInfo, MotorCommand

__all__ = [
    "AupingConnectClient",
    "MotorAction",
    "Side",
    "AupingAuthError",
    "AupingConnectError",
    "AupingConnectionError",
    "AupingResponseError",
    "ConnectModuleInfo",
    "MotorCommand",
]
