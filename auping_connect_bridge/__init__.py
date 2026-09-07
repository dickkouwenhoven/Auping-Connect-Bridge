"""Auping-Connect-Bridge — Home Assistant / MQTT bridge for Auping
motorized beds.

``auping_connect_bridge.auping`` is the protocol client (no MQTT/HA
dependency); the rest of ``auping_connect_bridge`` is the bridge built
on top of it, using ``ha_mqtt_sdk`` for MQTT/HA discovery.
"""

__version__ = "0.1.0"
