# Auping-Connect-Bridge

Home Assistant / MQTT bridge for Auping motorized beds — reads and
drives them over the Auping Connect module's local HTTP API, exposes
them to Home Assistant via MQTT discovery.

One package, one `pyproject.toml`, same pattern as Dirigera-Bridge:

```
auping_connect_bridge/
  auping/          Protocol client for the Auping Connect local HTTP API.
                    No MQTT/HA dependency — the one submodule that's
                    conceptually "the API", same role dirigera_bridge/dirigera/
                    plays in Dirigera-Bridge.

  config.py         Config model: topology, roles, validation.
  mapping.py        Config -> HA entity specs.
  position.py       Time-estimated and sensor-backed position tracking.
  orchestrator.py   Motor command orchestration, motion tracking.
  plugin.py         The ha_mqtt_sdk integration: entities, commands, availability.
  sensor_feed.py    External angle-sensor MQTT ingestion.
  angle.py, angle_payload.py, state_mapping.py   Pure helper logic.
  main.py           Entrypoint.
```

No duplicated logic and no duplicated tooling — one dependency list,
one test suite, one CI pipeline, one Dockerfile.

## Quick start

```bash
make install   # editable install + dev deps
make check     # lint + typecheck + test
```

Or with plain pip:

```bash
pip install -r requirements-dev.txt
```

## Running

```bash
cp config/config.example.yaml config/config.yaml
# ...fill in your Connect module's IP/X-Key and MQTT details...
AUPING_BRIDGE_CONFIG=./config/config.yaml python -m auping_connect_bridge.main
```

Connects to MQTT, registers all entities via HA discovery, subscribes
to command topics, and polls `/api/config` on the configured interval
for availability + firmware. Ctrl-C (SIGINT) or SIGTERM shuts down
cleanly.

## Docker

```bash
cp .env.example .env      # adjust as needed
cp config/config.example.yaml config/config.yaml
docker compose up -d
```

`docker-compose.yml` bundles a local Mosquitto for testing the bridge
in isolation. In production, point `config.yaml`'s `mqtt.host` at
your existing Mosquitto container instead — see the compose file's
comments.

## Configuration

- `topology`: `independent` (two separate bed frames, each gets its
  own entities — your setup), `pushed_together` (two frames driven as
  one), or `single` (one bed frame)
- Motor `role` (head/back/legs) can be omitted for 1/2/3-motor beds —
  sensible defaults apply based on Auping's standard wiring convention
- A sensor-backed motor needs `sensor_topic`, `angle_closed_degrees`,
  and `angle_open_degrees` all set together

See `config/config.example.yaml` for a full example.

## Known limitation: ha_mqtt_sdk 1.0.0's COVER domain

`HADomain.COVER`'s allowed field set doesn't include Home Assistant's
real `position_topic` / `set_position_topic` — only a
`position_command_topic` name HA's MQTT Cover integration doesn't
actually read, and nothing for reporting a number back at all. So a
cover entity here can only ever be `open`/`closed`/`opening`/
`closing`/`stopped` — never a numeric slider.

**Workaround in place:** every motor's cover reports coarse state via
`state_mapping.cover_state_for()`. For sensor-backed motors, a
*separate* `sensor` entity is additionally registered per motor,
reporting the exact 0-100 number — so the real measurement is still
visible in HA (history, graphs, automations), just not inside the
cover widget itself.

If you want a real position slider on the cover, `ha_mqtt_sdk`'s
`COVER` schema would need `position_topic` added, plus a matching
`update_position()`-style manager method — a change to
[HA-MQTT-SDK](https://github.com/dickkouwenhoven/HA-MQTT-SDK) itself,
out of scope for this repo.

## Open item: WT901EWiFi → MQTT

`auping_connect_bridge/sensor_feed.py` subscribes to whatever MQTT topic you configure
per motor and accepts a bare number or JSON with a configurable key
(default `"angle"`). What's **not yet confirmed**: how the
WT901EWiFi's own angle reading actually reaches that topic — the
sensor speaks Witmotion's own WiFi protocol (typically a raw TCP/UDP
IMU stream), not MQTT natively. Something will need to bridge it —
ESPHome, Tasmota, or a small adapter script — before `sensor_feed.py`
has anything real to subscribe to.

## What this bridge does NOT do (by design)

- Favorite positions — build as an HA scene
- Alarm clock — build as an HA automation
- Snoring detection — needs a phone-local microphone; out of scope
- "New firmware available" checks — no known Auping endpoint for
  this; only the currently-installed firmware version is exposed (as
  a diagnostic sensor)

## Development

```bash
pip install -e ".[dev]"
ruff check .
mypy auping_connect_bridge
pytest
```

See `CHANGELOG.md` for what's built and `README_TEST.md` for the
testing approach.
