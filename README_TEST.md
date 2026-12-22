
# Testing

This document describes the test strategy, test organization and quality checks for Auping Connect Bridge.

## Testing philosophy

The project aims for:

- Strict mypy type checking.
- Ruff linting and import-order checks.
- Automated unit and integration-style tests.
- High test coverage.
- Real project collaborators wherever practical.
- Mocks and fakes at external I/O boundaries.

Tests must not require a physical Auping bed, a real Connect module, a running MQTT broker or a physical WT901 sensor.

## Test structure

### Auping API

`tests/auping/test_client.py`

Tests the asynchronous HTTP client using a local in-process HTTP test server.

Covers:
- HTTP requests to the Connect module.
- Response handling.
- Error handling.
- Client lifecycle.

`tests/auping/test_models.py`

Tests the Auping protocol data models.

### Configuration

`tests/test_config.py`

Tests:
- YAML configuration loading.
- Topology handling.
- CBU resolution.
- Motor role defaults.
- Sensor configuration.
- Relative motor configuration.
- Invalid configurations and validation errors.

### Position calculation

`tests/test_position.py`

Tests the position providers:
- Time-estimated positions.
- Sensor-backed positions.
- Position updates and state handling.

`tests/test_angle.py`

Tests conversion of angles into 0–100 position percentages.

`tests/test_angle_payload.py`

Tests parsing of numeric and JSON sensor payloads.

### Motor mapping and orchestration

`tests/test_mapping.py`

Tests conversion of configured beds and motors into Home Assistant entity specifications.

`tests/test_orchestrator.py`

Tests motor command orchestration, including:
- Opening.
- Closing.
- Stopping.
- Motion tracking.
- Automatic settling.
- Sensor-backed position seeking.
- Relative motor position calculations.
- Combined angles from a parent sensor and a time-estimated child motor.

### Home Assistant integration

`tests/test_plugin.py`

Tests:
- Home Assistant entity registration.
- Cover, Position sensor and Number entities.
- Command handling.
- Position publication.
- Availability updates.
- Firmware diagnostic information.
- Plugin lifecycle.

The tests use the real `ha_mqtt_sdk` entity creation and registration functions where appropriate, so schema incompatibilities are not hidden by mocks.

`tests/test_state_mapping.py`

Tests conversion of motor actions and position information into Home Assistant cover states.

`tests/test_main.py`

Tests application startup, component wiring, signal handling and shutdown.

### External sensor feed

`tests/test_sensor_feed.py`

Tests MQTT sensor ingestion, including:
- Subscription to configured sensor topics.
- Numeric payloads.
- JSON payload handling.
- Invalid payloads.
- Updating sensor-backed position providers.
- Relative sensor angle handling.
- MQTT client startup and shutdown.

## Running tests

Run the complete test suite:

```bash
pytest -q
```

Or:

```bash
make test
```

Run one test file:

```bash
pytest tests/test_orchestrator.py -q
```

Run one individual test:

```bash
pytest tests/test_orchestrator.py::test_name -q
```

## Coverage

Coverage is measured with `pytest-cov`.

Run:

```bash
pytest --cov=auping_connect_bridge --cov-report=term-missing
```

Or:

```bash
make coverage
```

The latest verified local run reported:

| Metric | Result |
|---|---:|
| Tests | 145 passed |
| Statements | 829 |
| Missed statements | 1 |
| Total coverage | 99% |

The one uncovered statement is the `if __name__ == "__main__": main()` entry point in `main.py`. It is deliberately left uncovered; the application startup functionality is tested separately.

Coverage figures can change as the project develops. The figures above describe the verified run, not a permanent guarantee.

## Static analysis and linting

The project uses strict mypy and Ruff.

Run mypy:

```bash
mypy auping_connect_bridge tests
```

Run Ruff:

```bash
ruff check .
```

Automatically fix supported Ruff issues:

```bash
ruff check . --fix
```

## Complete quality check

Run all checks used by the project's Makefile:

```bash
make check
```

This runs:
1. Ruff linting.
2. Strict mypy type checking.
3. The complete pytest suite.

Coverage is available separately through `make coverage`.

## Continuous integration

GitHub Actions runs the project's automated quality checks.

The CI checks do not communicate with physical Auping hardware or a real MQTT broker. Hardware-dependent behavior must be verified separately on the actual installation.

## Hardware testing

The following require a real installation:

- Communication with the Auping Connect module.
- Motor movement and direction.
- Actual travel times.
- MQTT connectivity in the Home Assistant environment.
- External angle sensor data.
- Calibration of closed and open angles.
- Relative headrest/backrest position accuracy.

In particular, the WT901EWiFi-to-MQTT transport requires a separate adapter. The bridge tests cover the MQTT ingestion side, not the physical sensor's WiFi protocol.
