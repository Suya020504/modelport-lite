# syntax=docker/dockerfile:1
# ModelPort Lite mock LLM (mock-frontier / mock-sllm share this image;
# behaviour comes from MODEL_NAME, BASE_LATENCY_MS, JITTER_MS, FAIL_RATE,
# FORCE_503, UNIT_PRICE_PER_1M and PORT environment variables).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8001

WORKDIR /srv
COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY . ./mock_llm

USER 10001:10001
EXPOSE 8001 8002

HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import os,sys,urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT', '8001'), timeout=2).status == 200 else 1)"]

CMD ["sh", "-c", "exec uvicorn --factory mock_llm.main:create_app --host 0.0.0.0 --port \"${PORT}\" --workers 1 --no-access-log"]
