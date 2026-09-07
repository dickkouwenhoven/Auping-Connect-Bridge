from __future__ import annotations

from auping_connect_bridge.auping import MotorAction
from auping_connect_bridge.state_mapping import cover_state_for


def test_up_action_is_opening_regardless_of_position() -> None:
    assert cover_state_for(MotorAction.UP, 10, position_is_confirmed=True) == "opening"
    assert cover_state_for(MotorAction.UP, None, position_is_confirmed=False) == "opening"


def test_down_action_is_closing_regardless_of_position() -> None:
    assert cover_state_for(MotorAction.DOWN, 90, position_is_confirmed=True) == "closing"
    assert cover_state_for(MotorAction.DOWN, None, position_is_confirmed=False) == "closing"


def test_stop_with_unknown_position_is_stopped() -> None:
    assert cover_state_for(MotorAction.STOP, None, position_is_confirmed=True) == "stopped"


def test_measured_stop_near_full_open_is_open() -> None:
    assert cover_state_for(MotorAction.STOP, 100, position_is_confirmed=True) == "open"
    assert cover_state_for(MotorAction.STOP, 96, position_is_confirmed=True) == "open"


def test_measured_stop_near_full_closed_is_closed() -> None:
    assert cover_state_for(MotorAction.STOP, 0, position_is_confirmed=True) == "closed"
    assert cover_state_for(MotorAction.STOP, 4, position_is_confirmed=True) == "closed"


def test_measured_stop_in_between_is_stopped() -> None:
    assert cover_state_for(MotorAction.STOP, 50, position_is_confirmed=True) == "stopped"


def test_estimated_stop_never_reports_open_even_at_100() -> None:
    """The core fix: a time-estimated guess must never claim the
    terminal OPEN state, however close to 100 it thinks it is —
    HA would disable the button based on that claim, and the guess
    can't back up the certainty (e.g. the physical remote could have
    moved the bed without the bridge knowing).
    """
    assert cover_state_for(MotorAction.STOP, 100, position_is_confirmed=False) == "stopped"


def test_estimated_stop_never_reports_closed_even_at_0() -> None:
    assert cover_state_for(MotorAction.STOP, 0, position_is_confirmed=False) == "stopped"


def test_estimated_stop_at_any_position_is_always_stopped() -> None:
    for position in (0, 4, 50, 96, 100):
        assert (
            cover_state_for(MotorAction.STOP, position, position_is_confirmed=False)
            == "stopped"
        )
