from __future__ import annotations

from auping_connect_bridge.config import BridgeConfig
from auping_connect_bridge.mapping import build_motor_entity_specs


def test_mapping_without_relative_motor() -> None:
    raw = {
        "connect_module": {
            "ip": "192.168.1.50",
            "x_key": "abcdefgh",
            "topology": "independent",
        },
        "beds": [
            {
                "id": "bed_a",
                "cbu": 1,
                "motors": [
                    {
                        "id": "motor_1",
                        "travel_time_up_ms": 8000,
                        "travel_time_down_ms": 8000,
                    }
                ],
            }
        ],
        "mqtt": {"host": "192.168.1.10"},
    }

    config = BridgeConfig.from_dict(raw)
    specs = build_motor_entity_specs(config)

    assert len(specs) == 1
    assert specs[0].unique_id == "bed_a_motor_1"
    assert specs[0].relative_to_unique_id is None



def test_mapping_uses_shared_device_for_pushed_together_topology() -> None:
    raw = {
        "connect_module": {
            "ip": "192.168.1.50",
            "x_key": "abcdefgh",
            "topology": "pushed_together",
        },
        "beds": [
            {
                "id": "bed_a",
                "motors": [
                    {
                        "id": "motor_1",
                        "travel_time_up_ms": 8000,
                        "travel_time_down_ms": 8000,
                    }
                ],
            },
            {
                "id": "bed_b",
                "motors": [
                    {
                        "id": "motor_1",
                        "travel_time_up_ms": 8000,
                        "travel_time_down_ms": 8000,
                    }
                ],
            },
        ],
        "mqtt": {"host": "192.168.1.10"},
    }

    config = BridgeConfig.from_dict(raw)
    specs = build_motor_entity_specs(config)

    assert len(specs) == 2
    assert all(spec.device_id == "auping_bed" for spec in specs)
    assert all(spec.device_name == "Auping Bed" for spec in specs)
