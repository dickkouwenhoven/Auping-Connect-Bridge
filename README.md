
# Auping Connect Bridge

A local Home Assistant / MQTT bridge for Auping motorized beds.

The bridge communicates with the Auping Connect module through its local HTTP API and exposes the configured motors to Home Assistant using MQTT discovery.

It supports:
- Independent or synchronized bed configurations.
- Opening, closing and stopping individual motors.
- Time-estimated motor positions.
- Sensor-backed motor positions using external angle measurements.
- Combined position calculation for a motor mounted relative to another motor, such as a headrest mounted on a backrest.
- MQTT discovery and Home Assistant availability reporting.
- Target-position control for sensor-backed motors.

## Architecture

```text
Auping Connect module
        |
        | Local HTTP API
        |
Auping Connect Bridge
        |
        +------ MQTT ------ Home Assistant
        |                    |
        |                    +-- Cover entities
        |                    +-- Position sensors
        |                    +-- Target number entities
        |                    +-- Firmware diagnostic
        |
        +------ MQTT ------ External angle sensors
```

The bridge consists of the following main components:

| Component | Responsibility |
|---|---|
| `auping/` | Local Auping Connect HTTP API client |
| `config.py` | YAML configuration and validation |
| `mapping.py` | Configuration to Home Assistant entities |
| `position.py` | Time-estimated and sensor-backed position providers |
| `orchestrator.py` | Motor commands, motion tracking and position calculation |
| `plugin.py` | Home Assistant entities and MQTT command handling |
| `sensor_feed.py` | Receiving external angle measurements over MQTT |
| `angle.py` | Angle-to-position conversion |
| `angle_payload.py` | Parsing sensor payloads |
| `state_mapping.py` | Mapping motor states to Home Assistant cover states |
| `main.py` | Application entry point |

## Requirements

- Python 3.12 or newer.
- An Auping Connect module accessible over the local network.
- A working MQTT broker.
- Home Assistant with MQTT integration and discovery enabled.

The bridge communicates with the Connect module locally. It does not require the Auping cloud API.

## Installation

Clone the repository:

```bash
git clone https://github.com/dickkouwenhoven/Auping-Connect-Bridge.git
cd Auping-Connect-Bridge
```

Create and activate a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Install the project and development dependencies:

```bash
pip install -e ".[dev]"
```

## Configuration

Copy the example configuration:

```bash
cp config/config.example.yaml config/config.yaml
```

Edit `config/config.yaml`:

```yaml
connect_module:
  ip: 192.168.1.50
  x_key: "YOUR_CONNECT_MODULE_X_KEY"
  topology: independent

beds:
  - id: bed_a
    cbu: 1
    motors:
      # Headrest: time-estimated, relative to the backrest.
      - id: motor_1
        travel_time_up_ms: 13000
        travel_time_down_ms: 13000
        position_source: time_estimate
        relative_to_motor: motor_2
        angle_closed_degrees: 0
        angle_open_degrees: 45

      # Backrest: externally measured angle.
      - id: motor_2
        travel_time_up_ms: 50000
        travel_time_down_ms: 50000
        position_source: sensor
        sensor_topic: sensors/wt901/bed_a/back
        angle_closed_degrees: 0
        angle_open_degrees: 48

      # Legs: time-estimated.
      - id: motor_3
        travel_time_up_ms: 14000
        travel_time_down_ms: 14000

mqtt:
  host: 192.168.1.10
  port: 1883
  username: auping_bridge
  password: "YOUR_MQTT_PASSWORD"
  discovery_prefix: homeassistant

poll_interval_seconds: 30
```

This is an illustrative one-bed configuration. Adapt the IP addresses, X-Key, travel times, calibration angles and MQTT settings to your installation.

### Bed topology

The `topology` setting determines how the bed frames are addressed:

| Value | Description |
|---|---|
| `independent` | Each bed frame has its own entities and CBU (1 or 2). |
| `pushed_together` | Two frames are controlled as one synchronized bed (CBU 0). |
| `single` | One bed frame is controlled (CBU 0). |

For `independent`, each configured bed must have a distinct CBU.

### Motor roles

For beds with one, two or three motors, roles are assigned automatically according to the standard motor-slot convention:

| Motor count | Motor 1 | Motor 2 | Motor 3 |
|---|---|---|---|
| 1 | Back | — | — |
| 2 | Back | Legs | — |
| 3 | Head | Back | Legs |

A role can also be specified explicitly in the configuration.

### Position sources

Each motor can use one of two position sources:

**`time_estimate`**

The position is estimated from the configured motor travel times. This is not a physical measurement. If a motor is stopped before completing its travel, its position remains an estimate.

**`sensor`**

The position is calculated from an external angle measurement. The configuration must specify:
- `sensor_topic`
- `angle_closed_degrees`
- `angle_open_degrees`

The two calibration angles correspond to the motor's fully closed and fully open positions. They do not have to be in ascending order.

### Relative motor positions

Some bed panels are mounted on another moving panel rather than directly on the fixed frame.

For example, the headrest hinges off the backrest. Its absolute angle relative to the frame consists of:

```text
Backrest angle + Headrest angle relative to backrest
```

The bridge supports this configuration using `relative_to_motor`.

The child motor must use `time_estimate`, and its parent must use `sensor`. Both motors need their angle calibration values.

The bridge calculates the combined angle and converts it to a 0–100 position. If the parent sensor has not supplied an angle yet, the relative position is not published as a valid reading.

### External angle sensors

The bridge subscribes to the configured MQTT topics for sensor-backed motors.

A sensor payload can be:
- A bare numeric value, for example `32.5`.
- JSON containing an `angle` field, for example `{"angle": 32.5}`.

The default JSON key is `angle`.

**Important:** The WT901EWiFi does not natively publish MQTT messages. A separate adapter is required to convert its readings into MQTT messages. The WT901-to-MQTT adapter is not part of this repository.

## Home Assistant entities

For every configured motor, the bridge registers:

- A Cover entity for opening, closing and stopping.
- A Position sensor reporting a percentage.

For sensor-backed motors, it additionally registers a Number entity for setting a target percentage.

The Connect module firmware version is exposed as a diagnostic sensor.

### Position and control limitations

The current `ha_mqtt_sdk` COVER schema does not expose the Home Assistant MQTT Cover position-reporting fields required for a numeric position slider.

Consequently:
- The Cover entity reports a discrete state.
- The separate Position sensor reports the percentage.
- A sensor-backed motor also has a Number entity for target-position control.
- Time-estimated motors cannot perform closed-loop target seeking because they have no physical position feedback.

Time-estimated motors do not report a confirmed OPEN or CLOSED state based solely on a travel-time estimate.

## Running

Set the configuration file path:

```bash
export AUPING_BRIDGE_CONFIG=./config/config.yaml
```

Start the bridge:

```bash
python -m auping_connect_bridge.main
```

Alternatively, use the installed command:

```bash
auping-connect-bridge
```

The bridge registers Home Assistant entities, handles commands and periodically checks the Connect module's availability and firmware version.

## Docker

The repository includes Docker Compose configuration.

```bash
cp .env.example .env
cp config/config.example.yaml config/config.yaml
```

Adjust the environment and configuration files, then start:

```bash
docker compose up -d
```

The supplied Compose configuration includes a local Mosquitto broker for isolated testing. For an existing Home Assistant installation, configure the bridge to use the MQTT broker already used by Home Assistant.

## Development

Install development dependencies:

```bash
pip install -e ".[dev]"
```

Run the complete CI checks:

```bash
make check
```

Run tests with coverage:

```bash
make coverage
```

Run individual checks:

```bash
ruff check .
mypy auping_connect_bridge tests
pytest -q
```

See:
- [README_TEST.md](README_TEST.md) for the testing approach.
- [CHANGELOG.md](CHANGELOG.md) for project changes.
