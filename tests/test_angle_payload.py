from __future__ import annotations

import pytest

from auping_connect_bridge.angle_payload import parse_angle_payload


def test_parses_bare_number() -> None:
    assert parse_angle_payload("42.5") == 42.5


def test_parses_bare_negative_number() -> None:
    assert parse_angle_payload("-3.2") == -3.2


def test_parses_json_with_default_key() -> None:
    assert parse_angle_payload('{"angle": 17.3}') == 17.3


def test_parses_json_with_custom_key() -> None:
    assert parse_angle_payload('{"pitch": 17.3}', json_key="pitch") == 17.3


def test_strips_whitespace() -> None:
    assert parse_angle_payload("  12.0  \n") == 12.0


def test_raises_on_json_missing_key() -> None:
    with pytest.raises(ValueError, match="missing key"):
        parse_angle_payload('{"yaw": 1.0}', json_key="angle")


def test_raises_on_unparseable_payload() -> None:
    with pytest.raises(ValueError, match="could not parse"):
        parse_angle_payload("not a number or json")


def test_raises_on_non_numeric_json_value() -> None:
    with pytest.raises(ValueError, match="not numeric"):
        parse_angle_payload('{"angle": "north"}')
