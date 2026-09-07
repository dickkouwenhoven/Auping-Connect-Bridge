"""Translates the orchestrator's (action, position) pairs into the exact
state strings Home Assistant's MQTT Cover expects on state_topic.

Why this exists: ha_mqtt_sdk's COVER domain (as of the installed
1.0.0) doesn't expose position_topic/set_position_topic — see the
package README's "Known limitation" section for the detail. So a
cover entity can only ever report one of HA's five fixed state
strings, never a numeric 0-100 position. This module is the single
place that decides which of those five strings applies at any given
moment; everything upstream deals in motion + a 0-100 estimate,
everything downstream just gets a string ready to publish.
"""

from __future__ import annotations

from auping_connect_bridge.auping import MotorAction

# Matches Home Assistant's MQTT Cover defaults exactly (state_open,
# state_closed, state_opening, state_closing, state_stopped) — these
# aren't in ha_mqtt_sdk's allowed COVER fields to override, so the
# defaults are what HA will actually be listening for.
OPEN = "open"
CLOSED = "closed"
OPENING = "opening"
CLOSING = "closing"
STOPPED = "stopped"

# A motor within this many percentage points of an end-stop is
# reported as fully open/closed rather than "stopped" — avoids
# float-rounding noise (e.g. 99.6%) permanently showing "stopped".
_END_STOP_TOLERANCE = 5


def cover_state_for(
    action: MotorAction, position: int | None, *, position_is_confirmed: bool
) -> str:
    """action=UP/DOWN means "still moving"; STOP means "settled" —
    the resting state is then derived from position, but ONLY reported
    as the terminal OPEN/CLOSED states when ``position_is_confirmed``
    is True.

    "Confirmed" means either: a real sensor reading (not a time-based
    guess), or a time-estimated motor that just completed its full
    configured travel duration uninterrupted — measured and verified
    to be the real maximum travel time, so reaching it is as good as a
    physical end-stop confirmation. An early-interrupted time estimate
    is neither, and stays unconfirmed.

    Why this matters: HA disables a cover's up/down button once it
    reports OPEN/CLOSED — treating that as a certain, terminal state.
    An unconfirmed guess can never back up that certainty: it has no
    way to know about movement from the physical remote, for one.
    Reporting OPEN/CLOSED without confirmation risks permanently
    disabling a button the person may still need.
    """
    if action == MotorAction.UP:
        return OPENING
    if action == MotorAction.DOWN:
        return CLOSING

    if not position_is_confirmed or position is None:
        return STOPPED
    if position >= 100 - _END_STOP_TOLERANCE:
        return OPEN
    if position <= _END_STOP_TOLERANCE:
        return CLOSED
    return STOPPED
