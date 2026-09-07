"""Position providers for motors exposed as HA cover entities.

The Auping hardware has no built-in position feedback (open-loop,
time-based motors — see auping_connect_bridge.auping's client module). This module
supplies a HA cover's ``current_position`` (0-100) from one of two
sources, decoupled from the motor-control path entirely:

- ``TimeEstimatePositionProvider``: estimates position from elapsed
  drive time against a configured full-travel duration. This is a
  guess, not a measurement — accuracy degrades if the bed is ever
  moved by the physical remote outside the bridge's knowledge.
- ``SensorPositionProvider``: reports whatever the last value pushed
  into it was (e.g. from an external angle sensor's MQTT topic,
  translated to 0-100 by the caller). This provider does no MQTT
  subscribing itself — the orchestrator feeds it values — so it has
  no opinion about *where* the number came from.

Motor control code never imports this module and never needs to;
these providers only exist to answer "what position should the cover
entity currently report", nothing else.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod

from auping_connect_bridge.auping import MotorAction


class PositionProvider(ABC):
    """Reports a cover's current position (0=fully down, 100=fully up)."""

    @abstractmethod
    def current_position(self) -> int | None:
        """Return the current estimated/measured position, or None if unknown."""

    @property
    @abstractmethod
    def is_optimistic(self) -> bool:
        """Whether this provider is guessing (True) or measuring (False).

        Surfaced to the HA cover entity's ``optimistic`` flag.
        """


class TimeEstimatePositionProvider(PositionProvider):
    """Estimates position from elapsed motor-drive time.

    Starts at an unknown position (``None``) until the bridge has
    either driven the motor to a known end-stop (fully up/down and
    then some) or been explicitly reset — matching real-world use,
    where the initial position genuinely isn't known until then.
    """

    def __init__(self, travel_time_up_ms: int, travel_time_down_ms: int) -> None:
        self._travel_up_ms = travel_time_up_ms
        self._travel_down_ms = travel_time_down_ms
        self._position: float | None = None  # 0.0 - 100.0
        self._active_action: MotorAction | None = None
        self._active_since: float | None = None

    @property
    def is_optimistic(self) -> bool:
        return True

    def current_position(self) -> int | None:
        self._settle()
        if self._position is None:
            return None
        return round(self._position)

    def set_known_position(self, position: int) -> None:
        """Force a known position, e.g. after a full end-to-end run."""
        self._position = float(max(0, min(100, position)))

    def on_command_sent(self, action: MotorAction, started_at: float | None = None) -> None:
        """Record that a motor command started, for later position settling."""
        self._settle()
        self._active_action = action if action != MotorAction.STOP else None
        self._active_since = started_at if started_at is not None else time.monotonic()

    def on_stopped(self) -> None:
        self._settle()
        self._active_action = None
        self._active_since = None

    def _settle(self) -> None:
        """Apply elapsed time since the last command to the estimate."""
        if self._active_action is None or self._active_since is None:
            return
        elapsed_ms = (time.monotonic() - self._active_since) * 1000
        travel_ms = (
            self._travel_up_ms
            if self._active_action == MotorAction.UP
            else self._travel_down_ms
        )
        if travel_ms <= 0:
            return
        delta = (elapsed_ms / travel_ms) * 100
        if self._active_action == MotorAction.DOWN:
            delta = -delta

        base = self._position if self._position is not None else 0.0
        self._position = max(0.0, min(100.0, base + delta))
        self._active_since = time.monotonic()


class SensorPositionProvider(PositionProvider):
    """Reports the last value pushed in by the orchestrator/sensor feed."""

    def __init__(self) -> None:
        self._position: int | None = None

    @property
    def is_optimistic(self) -> bool:
        return False

    def current_position(self) -> int | None:
        return self._position

    def update(self, position: int) -> None:
        self._position = max(0, min(100, position))
