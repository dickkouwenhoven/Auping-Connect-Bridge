"""Data models for the Auping Connect local HTTP API.

These mirror the JSON shapes observed on the wire between the Auping
Connect app and the Connect module (the "Hive"). The device's API is
undocumented by Auping, so field presence is treated defensively —
unknown/missing fields never raise, they just come back as ``None``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from auping_connect_bridge.auping.enums import MotorAction, Side

# Protocol always addresses exactly three motor slots, regardless of how
# many are physically present on a given bed base (1M/2M/3M). Unused
# slots are simply sent as STOP with TimeInMs=0.
MOTOR_SLOTS: tuple[str, ...] = ("motor_1", "motor_2", "motor_3")


@dataclass(frozen=True, slots=True)
class ConnectModuleInfo:
    """Parsed response from ``GET /api/config``."""

    name: str | None
    ip: str | None
    mac_address: str | None
    firmware: str | None
    sync: int | None
    bed_type: int | None
    cbu_type: int | None
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_json(cls, payload: dict[str, Any]) -> ConnectModuleInfo:
        return cls(
            name=payload.get("name"),
            ip=payload.get("ip"),
            mac_address=payload.get("mac_address"),
            firmware=payload.get("firmware"),
            sync=payload.get("sync"),
            bed_type=payload.get("bed_type"),
            cbu_type=payload.get("cbu_type"),
            raw=payload,
        )

    @property
    def has_sync_cable(self) -> bool:
        """Whether this module is paired with a second (Drone) unit.

        A ``sync`` value of 0 means a single Hive controls both sides
        directly; a non-zero value indicates a Hive+Drone pairing.
        Either way, callers of this library don't need to care — motor
        commands are always addressed via ``Side`` regardless.
        """
        return bool(self.sync)


@dataclass(frozen=True, slots=True)
class MotorCommand:
    """A single command sent to ``POST /api/cbu/motor/extended``.

    ``motors`` maps motor slot name (``"motor_1"``, ``"motor_2"``,
    ``"motor_3"``) to the action/duration pair for that slot. Any slot
    not present is sent as STOP/0 — the device expects all three slots
    in every request.
    """

    side: Side
    motors: dict[str, tuple[MotorAction, int]]

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"CBU": int(self.side)}
        for slot in MOTOR_SLOTS:
            action, time_in_ms = self.motors.get(slot, (MotorAction.STOP, 0))
            payload[slot] = {"Action": int(action), "TimeInMs": int(time_in_ms)}
        return payload

    @classmethod
    def stop_all(cls, side: Side) -> MotorCommand:
        """Convenience constructor for an immediate all-motors stop."""
        return cls(side=side, motors={})

    @classmethod
    def single_motor(
        cls, side: Side, motor_slot: str, action: MotorAction, time_in_ms: int
    ) -> MotorCommand:
        """Convenience constructor for driving exactly one motor slot."""
        if motor_slot not in MOTOR_SLOTS:
            raise ValueError(f"Unknown motor slot: {motor_slot!r}")
        return cls(side=side, motors={motor_slot: (action, time_in_ms)})
