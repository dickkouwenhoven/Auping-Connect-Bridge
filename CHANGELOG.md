# Changelog

All notable changes to this project are documented here. Format
follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- `auping_connect_bridge.auping`: async client for the Auping Connect local HTTP API — `GET /api/config`, `POST /api/cbu/motor/extended`, models, exception hierarchy
- `auping_connect_bridge.config`: YAML config, topology (`independent`/`pushed_together`/`single`), per-motor role defaults, validation
- `auping_connect_bridge.position`: time-estimated (optimistic) and external-sensor-backed position providers
- `auping_connect_bridge.orchestrator`: open/close/stop with motion tracking and auto-settle after travel time
- `auping_connect_bridge.plugin`: `ha_mqtt_sdk` integration — cover entities per motor, companion position sensors for sensor-backed motors, firmware diagnostic sensor, availability tracking
- `auping_connect_bridge.sensor_feed` + `auping_connect_bridge.angle` + `auping_connect_bridge.angle_payload`: MQTT ingestion for an external angle sensor (e.g. WT901EWiFi), degrees → 0-100 position conversion

### Known limitations
- `ha_mqtt_sdk` 1.0.0's `COVER` domain has no real position-reporting field — see README, "Known limitation"
- WT901EWiFi → MQTT adapter not yet built — see README, "Open item"
