# syntax=docker/dockerfile:1
# ModelPort Lite mock LLM (mock-frontier / mock-sllm share this multi-stage image;
# behaviour comes from MODEL_NAME, BASE_LATENCY_MS, JITTER_MS, FAIL_RATE,
# FORCE_503, UNIT_PRICE_PER_1M and PORT environment variables).
FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt && \
    rm -rf /opt/venv/lib/python*/site-packages/pip* \
           /opt/venv/lib/python*/site-packages/setuptools* \
           /opt/venv/lib/python*/site-packages/wheel* \
           /opt/venv/bin/pip*

FROM python:3.12-slim AS runtime

ARG GIT_SHA=dev
LABEL org.opencontainers.image.title="modelport-mock-llm" \
      org.opencontainers.image.source="https://github.com/Suya020504/modelport-lite" \
      org.opencontainers.image.revision="${GIT_SHA}"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    PORT=8001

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
COPY . ./mock_llm

USER 10001:10001
EXPOSE 8001 8002

HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import os,sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT', '8001'), timeout=2).status == 200 else 1)"]

CMD ["sh", "-c", "exec uvicorn --factory mock_llm.main:create_app --host 0.0.0.0 --port \"${PORT}\" --workers 1 --no-access-log"]
