"""Protocol-level enumerations for the Auping Connect local HTTP API."""

from __future__ import annotations

from enum import IntEnum


class MotorAction(IntEnum):
    """Action to apply to a single motor slot."""

    STOP = 0
    UP = 1
    DOWN = 2


class Side(IntEnum):
    """Which CBU (control unit) side a command targets.

    BOTH issues a single request that the Connect module fans out to both
    bed sides in hardware-level sync (no separate merge logic needed on
    our end).
    """

    BOTH = 0
    LEFT = 1
    RIGHT = 2
