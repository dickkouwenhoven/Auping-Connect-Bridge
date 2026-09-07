FROM python:3.12-slim AS base

WORKDIR /app

COPY pyproject.toml README.md ./
COPY auping_connect_bridge ./auping_connect_bridge

RUN pip install --no-cache-dir .

ENV AUPING_BRIDGE_CONFIG=/config/config.yaml

ENTRYPOINT ["auping-connect-bridge"]
