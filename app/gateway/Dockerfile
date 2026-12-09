# syntax=docker/dockerfile:1
# ModelPort Lite AI Gateway — W10/W12 standard:
#   multi-stage build (builder venv -> slim runtime), pinned base tag & deps,
#   OCI commit traceability label, numeric non-root UID, curl-free HEALTHCHECK.
FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Dependency layer first -> cached when only application code changes
COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt && \
    rm -rf /opt/venv/lib/python*/site-packages/pip* \
           /opt/venv/lib/python*/site-packages/setuptools* \
           /opt/venv/lib/python*/site-packages/wheel* \
           /opt/venv/bin/pip*

FROM python:3.12-slim AS runtime

ARG GIT_SHA=dev
LABEL org.opencontainers.image.title="modelport-gateway" \
      org.opencontainers.image.source="https://github.com/Suya020504/modelport-lite" \
      org.opencontainers.image.revision="${GIT_SHA}"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

# Apply Debian security patches & strip build-time packaging tools (eliminates setuptools CVE-2025-47273 & shrinks runtime attack surface)
RUN apt-get update -qq && \
    apt-get upgrade -y -qq --no-install-recommends && \
    rm -rf /var/lib/apt/lists/* \
           /usr/local/lib/python*/ensurepip \
           /usr/local/lib/python*/site-packages/pip* \
           /usr/local/lib/python*/site-packages/setuptools* \
           /usr/local/lib/python*/site-packages/wheel* \
           /usr/local/bin/pip*

WORKDIR /srv
COPY --from=builder /opt/venv /opt/venv

# Code is root-owned and read-only for the runtime user (UID 10001)
COPY . ./gateway

USER 10001:10001
EXPOSE 8000

# /healthz is liveness only (no DB/Redis) -> python:3.12-slim has no curl
HEALTHCHECK --interval=10s --timeout=3s --start-period=15s --retries=3 \
  CMD ["python", "-c", "import sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2).status == 200 else 1)"]

# Single worker: 1 vCPU VMs + consistent Prometheus counters per node
CMD ["uvicorn", "--factory", "gateway.main:create_app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]
