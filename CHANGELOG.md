
# Changelog

All notable changes to this project are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [1.0.0] - 2026-12-23

### Changed

- Version to first release
  
## [1.0.0rc1] - 2026-12-22 

### Added

- Position sensor entities for all configured motors.
- Support for combined position calculation when a time-estimated motor is mounted relative to a sensor-backed parent motor.
- Calculation of a combined absolute angle from the parent motor's measured angle and the child's estimated relative angle.
- Tests for relative motor position calculations.
- Tests for application startup and shutdown.
- Expanded MQTT sensor feed tests.
- Coverage reporting through `pytest-cov` and the Makefile `coverage` target.

### Changed

- Position publication now handles measured, estimated and combined motor positions.
- Position sensors are updated independently of the Cover entity state.
- Sensor-backed motors expose a Number entity for setting a target percentage.
- Target-position control uses sensor feedback rather than a travel-time estimate.
- Test code has been updated to comply with strict mypy checking.
- Ruff import sorting and lint checks are included in the development workflow.

### Fixed

- Mypy issues in the orchestrator and test suite.
- Relative motor position calculation when the estimated child angle is not yet available.
- Test typing and mocking issues involving MQTT clients, asynchronous operations and application startup.

### Quality

- 145 automated tests passing in the latest verified local run.
- 99% total statement coverage in the latest verified local run.
- Strict mypy check successful for all 28 checked source files.
- Ruff check successful.
- GitHub Actions workflows successful.

### Known limitations

- The current `ha_mqtt_sdk` COVER schema does not support Home Assistant's numeric Cover position-reporting fields. A separate Position sensor is used instead.
- Time-estimated motors cannot provide physically confirmed positions or closed-loop target seeking.
- The WT901EWiFi-to-MQTT adapter is not included. An external adapter must publish angle readings to the configured MQTT topics.

## Earlier functionality

### Added

- Asynchronous client for the Auping Connect local HTTP API.
- YAML configuration and validation.
- Support for `independent`, `pushed_together` and `single` bed topologies.
- Automatic motor role defaults.
- Time-estimated and sensor-backed position providers.
- Motor command orchestration for opening, closing and stopping.
- Motion tracking and automatic settling after configured travel times.
- Home Assistant MQTT discovery integration.
- Cover entities for configured motors.
- Firmware diagnostic sensor.
- Availability tracking.
- MQTT ingestion for external angle sensors.
- Angle-to-position conversion.
- Sensor-backed target-position control.
