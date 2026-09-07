"""Exception hierarchy for auping_connect_bridge.auping."""

from __future__ import annotations


class AupingConnectError(Exception):
    """Base class for all errors raised by this library."""


class AupingConnectionError(AupingConnectError):
    """Raised when the Connect module cannot be reached (network-level)."""


class AupingAuthError(AupingConnectError):
    """Raised when the device rejects the configured X-Key."""


class AupingResponseError(AupingConnectError):
    """Raised when the device responds with an unexpected payload or a
    non-success status (e.g. ``{"success": false}`` or a non-2xx code).
    """

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
