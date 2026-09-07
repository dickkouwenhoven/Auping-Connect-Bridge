# Testing

*I'm inferring this file's purpose from its name/convention in
Dirigera-Bridge — if that repo's `README_TEST.md` follows a different
template, tell me and I'll match it exactly instead.*

## Philosophy

Same constraints as Dirigera-Bridge: strict mypy/ruff compliance,
explicit type annotations throughout, real collaborator objects
wherever practical, and mocks/fakes only at the actual network-facing
edges (the Auping device's HTTP API, the MQTT broker) — not between
our own modules.

## Test layout

- `tests/auping/test_client.py` — spins up a real `aiohttp.web` test
  server (via `aiohttp.test_utils.TestServer`) that mimics the
  Connect module's two endpoints, and points a real
  `AupingConnectClient` at it. No mocking library — a real (local,
  in-process) HTTP server is simpler and more representative than
  mocking `aiohttp` internals.
- `tests/test_config.py` — YAML config loading, topology resolution,
  role defaults, all validation rules.
- `tests/test_position.py` — time-estimate and sensor position
  providers, pure logic, no I/O.
- `tests/test_orchestrator.py` — command orchestration, motion
  tracking, auto-settle timing. Uses a small in-file `FakeClient`
  (duck-typed against `AupingConnectClient`) instead of hitting the
  network.
- `tests/test_state_mapping.py`, `test_angle.py`, `test_angle_payload.py`
  — pure conversion/mapping functions, no fixtures needed.
- `tests/test_plugin.py` — builds entities through **the real
  `ha_mqtt_sdk`** (`create_entity`/`build_registration`, not a mock of
  it) to catch drift between this bridge and the SDK's actual schema.
  This is the one place a real upstream dependency's behavior is
  exercised directly, deliberately — mocking it would hide exactly the
  kind of schema mismatch that's already been found once (see the
  README's "Known limitation").

Nothing here talks to a real Auping device, a real MQTT broker, or a
real WT901EWiFi — those require physical hardware and are exercised
manually (`make docker-up` against your real setup), not in CI.

## Running

```bash
make test     # everything
make check    # + lint + typecheck

# or directly:
pytest -q
```

## Coverage

Not yet measured here — Dirigera-Bridge's push to 100% pytest
coverage was a dedicated, systematic pass; this project doesn't have
one yet. `pytest-cov` isn't in the dev dependencies yet — add it
(`pip install pytest-cov`, then `pytest --cov=auping_connect_bridge`) when that pass
happens.
