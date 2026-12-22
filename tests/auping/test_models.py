from __future__ import annotations

import pytest

from auping_connect_bridge.auping import (
    MotorAction,
    MotorCommand,
    Side,
)


def test_single_motor_rejects_unknown_motor_slot() -> None:
    with pytest.raises(ValueError, match="Unknown motor slot"):
        MotorCommand.single_motor(
            Side.LEFT,
            "motor_4",
            MotorAction.UP,
            5_000,
        )

